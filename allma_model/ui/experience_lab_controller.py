"""Expose the local experiment to the settings page."""

import json
import logging
import os
from pathlib import Path
import sqlite3
from threading import Lock, Thread

from allma_model.experience_lab.competences import CompetenceStore
from allma_model.experience_lab.dialogue import new_state, send
from allma_model.experience_lab.experiment import reuse_experiment, run_experiment, simulate_replacement, simulate_review
from allma_model.experience_lab import procedure_composition, procedure_experiment
from allma_model.experience_lab.procedures import Inputs
from allma_model.utils.persistence import atomic_write_json


_ACTIONS = {
    "experience_lab_run": "baseline", "experience_lab_reuse": "reuse",
    "experience_lab_review": "review", "experience_lab_replace": "replacement",
}


class ExperienceLabController:
    def __init__(self, directory, emit, emit_dialogue=None):
        self.directory = Path(directory)
        self.emit = emit
        self.emit_dialogue = emit_dialogue
        self.lock = Lock()
        self.phase = None
        self.report = None
        self.error = None
        self.competence = None
        self.latest = self.directory / "latest.json"
        self.dialogue_path = self.directory / "dialogue.json"
        try:
            with self.latest.open(encoding="utf-8") as handle:
                report = json.load(handle)
            if not isinstance(report, dict) or report.get("schema") != 1:
                raise ValueError("Invalid laboratory report version")
            self.report = report
        except FileNotFoundError:
            pass
        except (OSError, ValueError):
            self.error = "Non riesco a leggere l’ultima prova. Puoi avviarne un’altra."
        self._refresh_competence()

    def handle_dialogue(self, action, text=None):
        if self.emit_dialogue is None:
            return
        with self.lock:
            if self.phase is not None or not self.report:
                self.emit_dialogue({"available": False, "error": "Attendi una prova del Laboratorio completata."})
                return
            study = self.report["id"]
            try:
                competence = CompetenceStore(self.directory).read(study)
                if competence is None:
                    self.emit_dialogue({"available": False, "error": "Avvia un esperimento con una regola verificata."})
                    return
                blank = {"schema": 1, "study": study, "state": new_state(), "history": []}
                if action == "experience_dialogue_reset" or not self.dialogue_path.exists():
                    saved = blank
                else:
                    with self.dialogue_path.open(encoding="utf-8") as handle:
                        saved = json.load(handle)
                    if not isinstance(saved, dict) or saved.get("schema") != 1:
                        raise ValueError("Invalid laboratory dialogue")
                    if saved.get("study") != study:
                        saved = blank
                if action == "experience_dialogue_send":
                    if not isinstance(text, str) or not text.strip() or len(text) > 800:
                        self.emit_dialogue({"available": True, "error": "Scrivi una frase di massimo 800 caratteri."})
                        return
                    reply = send(saved["state"], competence, text.strip())
                    saved["history"] = [*saved["history"], {"input": text.strip(), "reply": reply}][-24:]
                if action != "experience_dialogue_status":
                    atomic_write_json(self.dialogue_path, saved)
                self.emit_dialogue({"available": True, "study": study, "target": competence["target"],
                                    "revision": competence["revision"], "status": competence["status"],
                                    "history": saved["history"]})
            except (TypeError, KeyError, OSError, ValueError, sqlite3.Error):
                self.emit_dialogue({"available": True, "error": "Dialogo non disponibile. Puoi iniziare una nuova prova."})

    def _refresh_competence(self):
        self.competence = None
        if self.report:
            try:
                entry = CompetenceStore(self.directory).read(self.report["id"])
                if entry:
                    self.competence = {key: entry[key] for key in ("status", "revision", "rule", "suspension")}
            except (KeyError, OSError, ValueError, sqlite3.Error):
                self.error = "Non riesco a leggere la regola salvata."

    def handle_procedures(self, action, arguments):
        store = procedure_experiment.ProcedureStore(self.directory / "procedure")
        with self.lock:
            snapshot = None
            try:
                stored = store.latest()
                snapshot = store.display(stored)
                if action == "experience_procedure_status":
                    return {"study": snapshot}
                if action in ("experience_procedure_run", "experience_procedure_run_conditional"):
                    return {"study": procedure_experiment.start(
                        store, conditional=action == "experience_procedure_run_conditional")}
                if action == "experience_procedure_run_composition":
                    return {"study": procedure_composition.run_comparison(store)}
                if (action == "experience_procedure_revalidate" and snapshot
                        and arguments.get("name") == snapshot["name"]):
                    changed = arguments.get("changed_outcomes")
                    if type(changed) is not bool:
                        raise ValueError("Esiti di prova richiesti")
                    return {"study": procedure_composition.correct_and_revalidate(
                        store, stored, changed_outcomes=changed, alternative_scenario=arguments.get("alternative_scenario"))}
                if action == "experience_procedure_apply":
                    request = arguments.get("values")
                    required = {"initial", "amount", "rate"}
                    if not isinstance(request, dict) or not required <= request.keys() <= required | {"conditional_rate"}:
                        raise ValueError("Valori richiesti")
                    result = store.predict(arguments.get("name"), Inputs(**request))
                    return {"study": snapshot, "application": result}
                operations = {
                    "experience_procedure_verify": procedure_experiment.verify,
                    "experience_procedure_reuse": procedure_experiment.reuse,
                    "experience_procedure_review": procedure_experiment.simulate_counterexample,
                }
                if snapshot and snapshot.get("family") == "composition":
                    operations = {"experience_procedure_suspend_source": procedure_composition.suspend_source}
                if snapshot and arguments.get("name") == snapshot["name"] and action in operations:
                    return {"study": operations[action](store, snapshot)}
                raise ValueError("Esperimento non disponibile")
            except ValueError:
                return {"study": snapshot, "error": "Controlla i valori o lo stato della prova."}
            except (OSError, sqlite3.Error):
                logging.getLogger(__name__).exception("Procedure experiment storage failed")
                return {"study": snapshot, "error": "L’archivio delle procedure non è disponibile."}

    def _publish(self):
        # The full source events stay in the local report. The UI receives the
        # observations, their provenance, and the evaluation of each rule.
        summary = {key: value for key, value in self.report.items() if key != "archive"} if self.report else None
        if summary:
            for name in ("review", "replacement"):
                if name in summary:
                    summary[name] = {key: value for key, value in summary[name].items() if key != "archive"}
        self.emit({"phase": self.phase, "report": summary, "error": self.error, "competence": self.competence})

    def handle(self, action):
        with self.lock:
            start = (action in _ACTIONS and self.phase is None
                     and (action == "experience_lab_run" or self.competence is not None))
            if start:
                required = {"experience_lab_review": "active", "experience_lab_replace": "suspended"}.get(action)
                if required and self.competence["status"] != required:
                    self._publish()
                    return
                self.phase = _ACTIONS[action]
                self.error = None
            self._publish()
        if start:
            Thread(target=self._run, args=(action,), name="ALLMA-ExperienceLab", daemon=True).start()

    def _progress(self, phase):
        with self.lock:
            if self.phase != phase:
                self.phase = phase
                self._publish()

    def _run(self, action):
        complete = None
        error = None
        try:
            if action == "experience_lab_run":
                report = run_experiment(self.directory, self._progress)
                report["learning_process"] = os.getpid()
            elif action == "experience_lab_reuse":
                report = {**self.report, "reuse": reuse_experiment(self.directory, self.report),
                          "reuse_process": os.getpid()}
            elif action == "experience_lab_review":
                report = {**self.report, "review": simulate_review(self.directory, self.report)}
            else:
                report = {**self.report, "replacement": simulate_replacement(self.directory, self.report)}
            atomic_write_json(self.latest, report)
            complete = report
        except Exception:
            logging.getLogger(__name__).exception("Experience experiment did not complete")
            error = "La prova si è interrotta. Puoi riprovare."
        finally:
            with self.lock:
                if complete is not None:
                    self.report = complete
                self.phase = None
                self.error = error
                self._refresh_competence()
                self._publish()
