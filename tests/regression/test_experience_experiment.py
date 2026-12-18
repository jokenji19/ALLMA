import json
from pathlib import Path
from random import Random
from threading import Event

import pytest

from allma_model.experience_lab.experiment import interpret, run_experiment
from allma_model.ui.experience_lab_controller import ExperienceLabController


@pytest.mark.parametrize("seed", range(8))
def test_experiment_acquires_the_drawn_rule_and_applies_it_to_unseen_phrases(tmp_path, seed):
    phases = []
    report = run_experiment(tmp_path, phases.append, rng=Random(seed))
    assert phases == ["baseline", "formation", "verification", "transfer", "consolidation"]
    assert report["baseline_count"] == 0
    assert report["proposal"]["status"] == "ambiguous"
    assert len(report["observed"]) == 4 and len(report["checked"]) == 8
    assert report["evaluation"]["status"] == "verified_candidate"
    assert report["evaluation"]["selected"] == report["evaluator_rule"]
    assert sum(not row["counterexamples"] for row in report["evaluation"]["trials"]) == 1
    assert {row["expected"] for row in report["unseen"]} == {True, False}
    seen = {tuple(sorted(interpret(row["text"])[1].items())) for row in report["observed"] + report["checked"]}
    for row in report["unseen"]:
        assert row["prediction"] is row["expected"]
        _, values, term, outcome = interpret(row["text"])
        assert term is None and outcome is None
        assert tuple(sorted(values.items())) not in seen
    assert len(report["archive"]["formation"]) == 4
    assert len(report["archive"]["validation"]) == 8


@pytest.mark.parametrize("sentence", [
    "Il modulo A è attivo, spento, carico, chiuso e allineato.",
    "Il modulo A è spento, scarico, chiuso e allineato.",
    "Il modulo A è attivo, usurato, aperto, allineato e stabile.",
])
def test_controlled_language_requires_complete_consistent_states(sentence):
    with pytest.raises(ValueError):
        interpret(sentence)


def test_paraphrases_preserve_negation_and_distinguish_a_question_from_its_answer():
    sentence = ("Per il dispositivo A: carico; attivo=no; chiuso; disallineato; stabile. "
                "Il termine \"lativa\" non si applica?")
    subject, flags, term, outcome = interpret(sentence)
    assert subject == "A" and term == "lativa" and outcome is None
    assert flags == {"attivo": False, "carico": True, "chiuso": True, "allineato": False, "stabile": True}


def test_controller_persists_the_last_complete_experiment_and_reopens_it(tmp_path):
    updates = []
    complete = Event()

    def emit(payload):
        updates.append(payload)
        if payload["report"] and payload["phase"] is None:
            complete.set()

    controller = ExperienceLabController(tmp_path, emit)
    controller.handle("experience_lab_status")
    assert updates[-1] == {"phase": None, "report": None, "error": None, "competence": None}
    controller.handle("experience_lab_run")
    assert complete.wait(8)
    saved = json.loads((tmp_path / "latest.json").read_text())
    assert saved["id"] == updates[-1]["report"]["id"]
    assert updates[-1]["competence"]["status"] == "active"
    assert "archive" not in updates[-1]["report"]
    assert len(saved["archive"]["validation"]) == 8
    complete.clear()
    ExperienceLabController(tmp_path, emit).handle("experience_lab_status")
    assert complete.is_set()
    assert saved["id"] == updates[-1]["report"]["id"]
    assert updates[-1]["competence"]["revision"] == 1


def test_android_page_exposes_only_the_dedicated_lab_actions():
    root = Path(__file__).resolve().parents[2]
    bridge = (root / "allma_model/ui/webview_bridge.py").read_text()
    assets = root / "assets/web"
    html = (assets / "index.html").read_text()
    js = (assets / "experience_lab_ui.js").read_text()
    assert "data-settings-page=\"laboratory\"" in html
    assert "appNav.go('settings/laboratory')" in html
    assert "experience_lab_ui.js" in html and "experience_lab_ui.js" in bridge
    assert 'self.core.procedure_store_dir.parent' in bridge
    chat_view = (root / "allma_model/ui/chat_view.py").read_text()
    assert 'getNoBackupFilesDir()' in chat_view and "'experience_lab' / 'procedure'" in chat_view
    assert "experience_lab_status" in js and "experience_lab_run" in js
    assert "innerHTML" not in js and "fetch(" not in js
