from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import subprocess
import sys

import pytest

from tools.experience_lab import DATABASE, ExperienceStore


ROOT = Path(__file__).resolve().parents[2]
CLI = ROOT / "tools/experience_lab.py"
DEMO = ROOT / "tools/experience_lab_demo.json"


@pytest.fixture
def events():
    return json.loads(DEMO.read_text(encoding="utf-8"))


@pytest.fixture
def store(tmp_path):
    archive = ExperienceStore(tmp_path / "laboratory")
    archive.create()
    return archive


def assessment(events, identifier, interpretation, verdict, evidence):
    record = deepcopy(events[-1])
    record["id"] = identifier
    record["data"].update(interpretation=interpretation, verdict=verdict, evidence=evidence)
    return record


def test_cli_restarts_preserve_stimulus_provenance_and_the_correction(tmp_path, events):
    archive = tmp_path / "lab"
    batch = tmp_path / "events.json"

    def run(*args, directory=archive):
        response = subprocess.run(
            [sys.executable, "-I", "-S", str(CLI), "--archive", str(directory), *map(str, args)],
            cwd=tmp_path, check=True, text=True, capture_output=True, timeout=15,
        )
        return json.loads(response.stdout)

    run("init")
    assert run("list") == {"experiences": []}
    batch.write_text(json.dumps(events[:5]), encoding="utf-8")
    assert run("append", batch) == {"added": 5}
    initial = run("show", "gettoni")
    assert initial["interpretations"] == [
        {"id": "prima-lettura", "current": True, "verification": "error",
         "assessments": ["verifica-prima"]}
    ]

    batch.write_text(json.dumps(events[5:6]), encoding="utf-8")
    assert run("append", batch) == {"added": 1}
    corrected = run("show", "gettoni")
    assert corrected["interpretations"][1]["verification"] == "unverified"
    assert corrected["timeline"][:5] == initial["timeline"]

    assert run("append", DEMO) == {"added": 1}
    final = run("show", "gettoni")
    assert [entry["verification"] for entry in final["interpretations"]] == ["error", "success"]
    assert [entry["current"] for entry in final["interpretations"]] == [False, True]
    assert [row["source"] for row in final["timeline"]] == [row["source"] for row in events]
    assert [row["sequence"] for row in final["timeline"]] == list(range(1, 8))
    assert all(row["recorded_at"].endswith("Z") for row in final["timeline"])
    assert final["timeline"][5]["data"]["relations"][0]["premises"] == [
        "gettoni", "conteggio", "riscontro"
    ]
    assert run("append", DEMO) == {"added": 0}
    assert run("show", "gettoni") == final

    control = tmp_path / "empty-control"
    run("init", directory=control)
    assert run("list", directory=control) == {"experiences": []}


def test_model_repetitions_do_not_confirm_an_interpretation(store, events):
    store.append(events[:3])
    evidence = [
        {
            "id": f"ripetizione-{i}", "experience": "gettoni", "type": "evidence",
            "source": {"kind": "model", "ref": f"modello-sessione-{i}"},
            "data": {"text": "Restano 9 gettoni."},
        }
        for i in range(3)
    ]
    store.append(evidence)
    ids = [row["id"] for row in evidence]
    check = assessment(events, "verifica", "prima-lettura", "success", ids)
    with pytest.raises(ValueError, match="origine distinta"):
        store.append([check])
    assert store.read("gettoni")["interpretations"][0]["verification"] == "unverified"

    check["data"]["verdict"] = "uncertain"
    assert store.append([check]) == 1
    assert store.read("gettoni")["interpretations"][0]["verification"] == "uncertain"


def test_review_with_the_same_origin_is_not_independent(store, events):
    store.append(events[:2])
    evidence = deepcopy(events[3])
    evidence["source"] = {"kind": "human", "ref": " Modello-simulato "}
    with pytest.raises(ValueError, match="origine distinta"):
        store.append([evidence, events[4]])
    assert len(store.read("gettoni")["timeline"]) == 2


def test_model_review_and_self_reported_outcome_cannot_stand_in_for_verification(store, events):
    store.append(events[:4])
    check = deepcopy(events[4])
    check["source"] = {"kind": "model", "ref": "modello-simulato"}
    with pytest.raises(ValueError, match="Provenienza incompatibile"):
        store.append([check])
    check["source"] = events[4]["source"]
    check["data"]["evidence"] = ["conteggio"]
    with pytest.raises(ValueError, match="Tipo di riferimento"):
        store.append([check])


def test_late_invalid_reference_rolls_back_the_whole_import(store, events):
    invalid = deepcopy(events[-1])
    invalid["data"]["evidence"] = ["non-esiste"]
    with pytest.raises(ValueError, match="Riferimento assente"):
        store.append([*events[:-1], invalid])
    assert store.experience_ids() == []
    assert store.append(events) == 7


def test_references_stay_inside_the_experience(store, events):
    other_stimulus = dict(events[0], id="altro", experience="altro")
    other_interpretation = dict(events[1], id="altra-lettura", experience="altro")
    store.append(events[:4])
    with pytest.raises(ValueError, match="Riferimento assente"):
        store.append([other_stimulus, other_interpretation])
    assert store.experience_ids() == ["gettoni"]


def test_different_payload_cannot_reuse_an_event_id(store, events):
    store.append(events)
    modified = deepcopy(events[0])
    modified["data"]["text"] = "Inventario diverso."
    with pytest.raises(ValueError, match="già assegnato"):
        store.append([modified])
    assert store.read("gettoni")["timeline"][0]["data"] == events[0]["data"]


def test_conflicting_assessments_remain_visible(store, events):
    store.append(events)
    counterevidence = {
        "id": "secondo-riscontro", "experience": "gettoni", "type": "evidence",
        "source": {"kind": "observer", "ref": "secondo-osservatore"},
        "data": {"text": "Il secondo osservatore dichiara di aver contato sette gettoni."},
    }
    check = assessment(events, "contestazione", "correzione", "error", ["secondo-riscontro"])
    check["data"]["reason"] = "Il secondo resoconto è incompatibile con la correzione."
    store.append([counterevidence, check])
    assert store.read("gettoni")["interpretations"][1] == {
        "id": "correzione", "current": True, "verification": "conflicting",
        "assessments": ["verifica-correzione", "contestazione"],
    }


def test_concurrent_revisions_cannot_both_replace_the_same_interpretation(store, events):
    store.append(events[:5])

    def revise(event):
        try:
            return ExperienceStore(store.path.parent).append([event])
        except ValueError as error:
            assert "ultima versione" in str(error)
            return 0

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(revise, [dict(events[5], id=f"correzione-{i}") for i in range(2)]))
    assert sorted(results) == [0, 1]
    assert len(store.read("gettoni")["interpretations"]) == 2


def test_sqlite_prevents_updates_and_deletes(store, events):
    store.append(events)
    with closing(sqlite3.connect(store.path)) as db:
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            db.execute("UPDATE lab_event SET record='{}'")
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            db.execute("DELETE FROM lab_event")
    assert len(store.read("gettoni")["timeline"]) == 7


def test_unrelated_database_is_left_untouched(tmp_path, events):
    database = tmp_path / DATABASE
    with closing(sqlite3.connect(database)) as db:
        db.execute("CREATE TABLE unrelated (text TEXT)")
    before = sha256(database.read_bytes()).hexdigest()
    archive = ExperienceStore(tmp_path)
    with pytest.raises(FileExistsError):
        archive.create()
    with pytest.raises(ValueError, match="non è un archivio"):
        archive.append(events)
    assert sha256(database.read_bytes()).hexdigest() == before
