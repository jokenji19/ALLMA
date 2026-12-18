import json
from random import Random

from allma_model.experience_lab.dialogue import new_state, send
from allma_model.experience_lab.experiment import run_experiment, simulate_review
from allma_model.ui.experience_lab_controller import ExperienceLabController


def competence(operator="all"):
    return {"target": "seluro", "status": "active", "revision": 1,
            "rule": {"operator": operator, "conditions": {"chiuso": True, "attivo": False}}}


def test_partial_evidence_refutes_a_conjunction_and_correction_updates_the_quote():
    state = new_state()
    rule = competence()
    initial = send(state, rule, "Il modulo A è aperto. Vale?")
    assert initial["prediction"] is False and initial["missing"] == []
    assert [(p["turn"], p["quote"]) for p in initial["premises"]] == [(1, "è aperto")]
    contradiction = send(state, rule, "È chiuso. Vale?")
    assert contradiction["status"] == "conflict" and contradiction["facts"] == {}
    corrected = send(state, rule, "Mi correggo: è chiuso. Vale?")
    assert corrected["status"] == "missing" and corrected["missing"] == ["attivo"]
    assert [(p["turn"], p["quote"]) for p in corrected["premises"]] == [(3, "è chiuso")]
    completed = send(state, rule, "È spento. Vale?")
    assert completed["prediction"] is True
    assert {p["turn"] for p in completed["premises"]} == {3, 4}


def test_partial_evidence_can_also_confirm_a_disjunction():
    state = new_state()
    assert send(state, competence("any"), "Il modulo A è spento. Vale?")["prediction"] is True


def test_questions_and_subject_switches_do_not_transfer_facts():
    state = new_state()
    rule = competence()
    send(state, rule, "Modulo A: chiuso e spento.")
    switched = send(state, rule, "E il modulo B?")
    assert switched["status"] == "missing" and switched["subject"] == "B" and not switched["premises"]
    assert send(state, rule, "È aperto. Vale?")["prediction"] is False
    assert send(state, rule, "La parola «tivera» vale?")["status"] == "unknown_term"
    restored = send(state, rule, "Vale per il modulo A?")
    assert restored["prediction"] is True and {p["turn"] for p in restored["premises"]} == {1}


def test_model_cannot_supply_a_missing_or_misread_fact():
    state = new_state()
    turn = "Il modulo A è spento. Vale?"
    assert send(state, competence(), turn, model_facts={"attivo": False, "chiuso": True})["status"] == "model_disagreement"
    assert state["subjects"] == {}
    tentative = send(state, competence(), turn, model_facts={"attivo": False})
    assert tentative["status"] == "missing" and tentative["missing"] == ["chiuso"]


def test_laboratory_dialogue_survives_reopen_and_uses_the_current_rule_status(tmp_path):
    report = run_experiment(tmp_path, lambda _: None, rng=Random(32))
    latest = tmp_path / "latest.json"
    latest.write_text(json.dumps(report))
    events = []
    first = ExperienceLabController(tmp_path, lambda _: None, events.append)
    first.handle_dialogue("experience_dialogue_send", "Il modulo A è aperto.")
    assert len(events[-1]["history"]) == 1
    assert json.loads(latest.read_text()) == report

    reopened = ExperienceLabController(tmp_path, lambda _: None, events.append)
    reopened.handle_dialogue("experience_dialogue_status")
    assert events[-1]["history"][0]["reply"]["facts"] == {"chiuso": False}
    simulate_review(tmp_path, report)
    reopened.handle_dialogue("experience_dialogue_send", "Vale?")
    assert events[-1]["history"][-1]["reply"]["status"] == "suspended"
    assert events[-1]["revision"] == 2
    reopened.handle_dialogue("experience_dialogue_reset")
    assert events[-1]["history"] == []
    assert events[-1]["status"] == "suspended"
