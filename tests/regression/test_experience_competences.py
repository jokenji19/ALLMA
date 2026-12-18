import json
from pathlib import Path
from itertools import product
from random import Random
import sqlite3
import subprocess
import sys

from allma_model.experience_lab.archive import ExperienceStore
from allma_model.experience_lab.competences import CompetenceStore
from allma_model.experience_lab.experiment import (
    _observations, interpret, reuse_experiment, run_experiment, simulate_replacement, simulate_review,
)


ROOT = Path(__file__).resolve().parents[2]


def test_empty_and_ambiguous_archives_cannot_consolidate(tmp_path):
    training = ExperienceStore(tmp_path / "training")
    validation = ExperienceStore(tmp_path / "validation")
    training.create()
    validation.create()
    vault = CompetenceStore(tmp_path)
    assert vault.consolidate("study", "term", ["closed"], training, validation) is None
    assert vault.predict("study", {"closed": True})["status"] == "unknown"
    assert not vault.path.exists()


def test_reuse_in_a_new_process_reads_only_the_consolidated_rule(tmp_path):
    report = run_experiment(tmp_path, lambda _: None, rng=Random(72))
    cases = reuse_experiment(tmp_path, report)
    assert len(cases) == 4 and {row["expected"] for row in cases} == {True, False}
    assert all(row["empty"] is row["examples_only"] is None for row in cases)
    utterances = [row["text"] for row in cases]
    request = json.dumps({"directory": str(tmp_path), "id": report["id"], "phrases": utterances})
    command = """
import json, sys
from allma_model.experience_lab.competences import CompetenceStore
from allma_model.experience_lab.experiment import interpret
request = json.load(sys.stdin)
archive = CompetenceStore(request["directory"])
print(json.dumps([archive.predict(request["id"], interpret(text)[1]) for text in request["phrases"]]))
"""
    read = subprocess.run([sys.executable, "-E", "-S", "-c", command], cwd=ROOT, input=request,
                          text=True, capture_output=True, check=True, timeout=15)
    results = json.loads(read.stdout)
    assert [row["prediction"] for row in results] == [row["expected"] for row in cases]
    assert all(row["revision"] == 1 for row in results)
    assert set(p.name for p in tmp_path.iterdir()) == {"competences.sqlite3"}


def test_missing_or_unexpected_attributes_require_abstention(tmp_path):
    study = run_experiment(tmp_path, lambda _: None)["id"]
    archive = CompetenceStore(tmp_path)
    assert archive.predict(study, {"attivo": False}) == {
        "status": "outside_scope", "prediction": None, "revision": 1,
    }


def test_checked_contradiction_suspends_only_its_own_study_and_retains_the_original_proof(tmp_path):
    first = run_experiment(tmp_path, lambda _: None, rng=Random(1))
    second = run_experiment(tmp_path, lambda _: None, rng=Random(2))
    archive = CompetenceStore(tmp_path)
    original = archive.read(first["id"])
    review = simulate_review(tmp_path, first)
    assert review["reported_status"] == "active"
    assert review["checked_status"] == "suspended"
    assert review["prediction_after"] == {"status": "suspended", "prediction": None, "revision": 2}
    reopened = CompetenceStore(tmp_path)
    stored = reopened.read(first["id"])
    assert stored["rule"] == original["rule"]
    assert stored["proposal_sha256"] == original["proposal_sha256"]
    contradiction, = stored["suspension"]["counterexamples"]
    assert contradiction["prediction"] is not contradiction["outcome"]
    assert contradiction["provenance"]["assessments"]
    assert reopened.read(second["id"])["status"] == "active"
    assert all(row["prediction"] is None for row in reuse_experiment(tmp_path, first))
    assert all(row["prediction"] is row["expected"] for row in reuse_experiment(tmp_path, second))


def test_replacement_requires_the_checked_counterexample_and_preserves_a_legacy_rule(tmp_path):
    report = run_experiment(tmp_path, lambda _: None, rng=Random(72))
    vault = CompetenceStore(tmp_path)
    study = report["id"]
    old = vault.read(study)
    with sqlite3.connect(vault.path) as db:
        db.execute("DROP TABLE competence_revision")
        db.execute("PRAGMA user_version=1")
    assert vault.read(study) == old
    simulate_review(tmp_path, report)
    formation = ExperienceStore(tmp_path/"training")
    validation = ExperienceStore(tmp_path/"validation")
    formation.create()
    validation.create()
    a, b = old["rule"]["conditions"]
    order = [a, b, *(name for name in old["attributes"] if name not in (a, b))]
    truth = all if old["rule"]["operator"] == "all" else any
    exposed = [(state,state,extra,False,False) for state,extra in product((False,True),repeat=2)]
    checked = [(x,y,z,True,z) for x,y,z in product((False,True),repeat=3)]
    for store, vectors, phase in [(formation, exposed, "new-exposure"), (validation, checked, "new-check")]:
        _observations(store, vectors, phase=phase, target=report["target"], order=order, truth=truth, rng=Random(3))
    assert vault.replace(study, 1, formation, validation) is None
    assert vault.replace(study, 2, formation, validation) is None
    assert vault.read(study)["status"] == "suspended"

    replacement = simulate_replacement(tmp_path, report)
    assert replacement["status"] == "active" and replacement["revision"] == 3
    first, revised = CompetenceStore(tmp_path).history(study)
    assert first["rule"] == old["rule"] and first["status"] == "suspended"
    assert revised["rule"] != first["rule"] and revised["replaces_revision"] == 1
    assert all(case["revision"] == 3 and case["prediction"] is case["expected"]
               for case in reuse_experiment(tmp_path, report))


def test_second_suspension_applies_to_the_current_replacement(tmp_path):
    report = run_experiment(tmp_path, lambda _: None, rng=Random(18))
    simulate_review(tmp_path, report)
    simulate_replacement(tmp_path, report)
    review = simulate_review(tmp_path, report)
    assert review["prediction_after"] == {"status": "suspended", "prediction": None, "revision": 4}
    old, latest = CompetenceStore(tmp_path).history(report["id"])
    assert old["suspension"]["rule_revision"] == 1
    assert latest["suspension"]["rule_revision"] == 3
