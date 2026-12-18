from copy import deepcopy
from hashlib import sha256
from itertools import product
import json
from pathlib import Path
import subprocess
import sys

import pytest

from tools.experience_lab import ExperienceStore
from tools.experience_rules import propose, verify


ROOT = Path(__file__).resolve().parents[2]
TARGET = "ivel"
FIELDS = ("acceso", "innestato", "ruvido", "opaco")


def example(identifier, attributes, outcome, *, verdict="success"):
    subject = f"elemento-{identifier}"
    facts = [
        {"subject": subject, "predicate": field, "object": value, "premises": [identifier]}
        for field, value in attributes.items()
    ]
    facts.append({"subject": subject, "predicate": TARGET, "object": outcome, "premises": [identifier]})
    return [
        dict(id=identifier, experience=identifier, type="stimulus",
             source={"kind": "dataset", "ref": identifier},
             data={"text": f"Osservazione di {subject}", "context": "Laboratorio sintetico"}),
        dict(id=identifier + "-lettura", experience=identifier, type="interpretation",
             source={"kind": "local", "ref": "trascrizione"},
             data={"conclusion": "Relazioni osservate.", "relations": facts}),
        dict(id=identifier + "-riscontro", experience=identifier, type="evidence",
             source={"kind": "dataset", "ref": "misure-" + identifier}, data={"text": "Scheda verificata."}),
        dict(id=identifier + "-verifica", experience=identifier, type="assessment",
             source={"kind": "human", "ref": "revisore"},
             data={"interpretation": identifier + "-lettura", "verdict": verdict,
                   "reason": "Confronto con la scheda.", "evidence": [identifier + "-riscontro"]}),
    ]


def observations(prefix, vectors, relation):
    return [
        event
        for i, vector in enumerate(vectors)
        for event in example(f"{prefix}-{i}", dict(zip(FIELDS, vector)), relation(*vector))
    ]


def make_store(tmp_path, name, events):
    store = ExperienceStore(tmp_path / name)
    store.create()
    store.append(events)
    return store


@pytest.fixture
def formation(tmp_path):
    vectors = [(state, state, texture, False) for state, texture in product((False, True), repeat=2)]
    return make_store(tmp_path, "training", observations("train", vectors, lambda a, b, c, d: a and b))


@pytest.fixture
def validation(tmp_path):
    vectors = [(*flags, True) for flags in product((False, True), repeat=3)]
    return make_store(tmp_path, "validation", observations("test", vectors, lambda a, b, c, d: a and b))


def test_new_combinations_disambiguate_rules_and_record_counterexamples(formation, validation):
    proposal = propose(formation, TARGET, FIELDS)
    assert proposal["status"] == "ambiguous"
    assert len(proposal["candidates"]) > 1
    for case in proposal["discriminating_cases"]:
        assert case not in [row["attributes"] for row in proposal["formation"]["observations"]]
        predictions = {
            (all if rule["operator"] == "all" else any)(case[k] is v for k, v in rule["conditions"].items())
            for rule in proposal["candidates"]
        }
        assert predictions == {False, True}

    report = verify(proposal, validation)
    assert report["status"] == "verified_candidate"
    assert report["selected"] == {"operator": "all", "conditions": {"acceso": True, "innestato": True}}
    confirmed = [trial for trial in report["trials"] if not trial["counterexamples"]]
    assert len(confirmed) == 1 and len(confirmed[0]["matches"]) == 8
    assert all(trial["counterexamples"] for trial in report["trials"] if trial not in confirmed)
    assert len(report["validation"]["observations"]) == 8
    first = report["validation"]["observations"][0]
    assert first["provenance"]["assessments"] == ["test-0-verifica"]
    assert first["provenance"]["evidence"] == [
        {"id": "test-0-riscontro", "source": {"kind": "dataset", "ref": "misure-test-0"}}
    ]


def test_surviving_alternatives_do_not_become_a_selected_rule(formation, tmp_path):
    vectors = [(state, state, texture, True) for state, texture in product((False, True), repeat=2)]
    checks = make_store(tmp_path, "still-ambiguous", observations("check", vectors, lambda a, b, c, d: a))
    report = verify(propose(formation, TARGET, FIELDS), checks)
    assert report["status"] == "ambiguous" and report["selected"] is None
    assert report["discriminating_cases"]


def test_validation_rejects_all_candidates_when_evidence_refutes_them(formation, tmp_path):
    vectors = [(*flags, True) for flags in product((False, True), repeat=3)]
    checks = make_store(tmp_path, "different-relation", observations("xor", vectors, lambda a, b, c, d: a != b))
    report = verify(propose(formation, TARGET, FIELDS), checks)
    assert report["status"] == "refuted"
    assert report["selected"] is None and all(row["counterexamples"] for row in report["trials"])


def test_repeated_facts_cannot_fill_training_and_validation_quotas(formation, tmp_path):
    vectors = [(state, state, texture, False) for state, texture in product((False, True), repeat=2)]
    duplicate_set = make_store(
        tmp_path, "repeat", observations("recopied", vectors, lambda a, b, c, d: a)
    )
    report = verify(propose(formation, TARGET, FIELDS), duplicate_set)
    assert report["status"] == "insufficient_validation"
    assert report["validation"]["observations"] == []
    assert {row["reason"] for row in report["validation"]["excluded"]} == {"seen_in_formation"}
    repeated = make_store(tmp_path, "same", observations("same", [vectors[0]] * 4, lambda a, b, c, d: a))
    proposal = propose(repeated, TARGET, FIELDS)
    assert proposal["status"] == "insufficient_examples"
    assert len(proposal["formation"]["observations"]) == 1
    assert len(proposal["formation"]["excluded"]) == 3


def test_an_experience_cannot_be_in_both_archives(formation):
    with pytest.raises(ValueError, match="entrambi gli archivi"):
        verify(propose(formation, TARGET, FIELDS), formation)


def test_opposite_evidence_on_a_seen_configuration_is_a_conflict(formation, tmp_path):
    counterevidence = make_store(tmp_path, "negative-check", [
        *example("new-negative", dict(zip(FIELDS, (True, True, False, False))), False)
    ])
    report = verify(propose(formation, TARGET, FIELDS), counterevidence)
    assert report["status"] == "conflicting_validation"
    assert report["selected"] is None
    assert report["validation"]["observations"][0]["experience"] == "new-negative"
    assert all(trial["counterexamples"] == ["new-negative"] for trial in report["trials"])


def test_unverified_corrected_and_wrong_interpretations_are_excluded(tmp_path):
    attrs = dict.fromkeys(FIELDS, False)
    events = example("verified", attrs, False)
    correction = deepcopy(events[1])
    correction["id"] = "pending-revision"
    correction["data"].update(revises=events[1]["id"], reason="Nuova lettura da verificare.")
    archive = make_store(tmp_path, "mixed", [
        *events, correction, *example("wrong", attrs, True, verdict="error"),
        *example("unsure", attrs, True, verdict="uncertain"),
    ])
    report = propose(archive, TARGET, FIELDS)
    assert report["formation"]["observations"] == []
    assert {row["experience"]: row["reason"] for row in report["formation"]["excluded"]} == {
        "verified": "no_verified_target", "wrong": "no_verified_target", "unsure": "no_verified_target",
    }


def test_conflicting_verified_labels_for_one_configuration_stop_formation(tmp_path):
    attributes = dict.fromkeys(FIELDS, False)
    archive = make_store(tmp_path, "conflict", [
        *example("positive", attributes, True), *example("negative", attributes, False)
    ])
    proposal = propose(archive, TARGET, FIELDS)
    assert proposal["status"] == "conflicting_examples"
    assert proposal["candidates"] == []
    assert len(proposal["formation"]["observations"]) == 2


def test_missing_and_non_boolean_facts_are_not_assumed_false(tmp_path):
    archive = make_store(tmp_path, "partial", [
        *example("missing", {"acceso": True}, True),
        *example("numerico", dict.fromkeys(FIELDS, 1), False),
    ])
    proposal = propose(archive, TARGET, FIELDS)
    assert proposal["formation"]["observations"] == []
    assert {row["reason"] for row in proposal["formation"]["excluded"]} == {
        "missing_attributes", "non_boolean_fact",
    }


def test_forms_outside_the_hypothesis_space_are_detected(tmp_path):
    archive = make_store(tmp_path, "xor", [
        event for index, (a, b) in enumerate(product((False, True), repeat=2))
        for event in example(f"xor-{index}", {"a": a, "b": b}, a != b)
    ])
    assert propose(archive, TARGET, ("a", "b"))["status"] == "out_of_scope"


def test_a_candidate_invented_in_a_modified_report_is_rejected(formation, validation):
    proposal = propose(formation, TARGET, FIELDS)
    proposal["candidates"].append({"operator": "all", "conditions": {"opaco": True}})
    with pytest.raises(ValueError, match="Rapporto di formazione non valido"):
        verify(proposal, validation)


def test_cli_separate_processes_derive_the_same_candidates_and_preserve_both_archives(
    formation, validation, tmp_path
):
    def run(store, *args):
        trial = subprocess.run(
            [sys.executable, "-E", "-S", "-m", "tools.experience_rules",
             "--archive", str(store.path.parent), *map(str, args)],
            cwd=ROOT, text=True, capture_output=True, check=True, timeout=15,
        )
        return json.loads(trial.stdout)

    paths = (formation.path, validation.path)
    digests = [sha256(path.read_bytes()).digest() for path in paths]
    first = run(formation, "propose", "--target", TARGET, "--attributes", *FIELDS)
    assert first == run(formation, "propose", "--target", TARGET, "--attributes", *reversed(FIELDS))
    proposal_file = tmp_path / "candidates.json"
    proposal_file.write_text(json.dumps(first), encoding="utf-8")
    report = run(validation, "verify", proposal_file)
    assert report == verify(first, validation)
    assert report["status"] == "verified_candidate"
    assert [sha256(path.read_bytes()).digest() for path in paths] == digests
