"""Store and replay laboratory experiences using a dedicated SQLite archive."""

import argparse
from contextlib import closing, contextmanager
from itertools import groupby
import json
from pathlib import Path
import re
import sqlite3
import sys


DATABASE = "experiences.sqlite3"
APPLICATION_ID = 0x414C4558
SCHEMA_VERSION = 1
SOURCES = {
    "stimulus": {"dataset", "human", "observer"},
    "interpretation": {"human", "local", "model"},
    "outcome": {"observer", "tool", "human", "local", "model"},
    "evidence": {"dataset", "observer", "tool", "human", "local", "model"},
    "assessment": {"human", "tool"},
}
EXTERNAL_EVIDENCE = {"dataset", "observer", "tool", "human"}


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False)


def _reject_constant(value):
    raise ValueError(f"Valore JSON non valido: {value}")


def _fields(value, names, context, optional=()):
    required = set(names)
    if not isinstance(value, dict) or not required <= value.keys() <= required.union(optional):
        raise ValueError(f"Campi non validi per {context}")


def _text(value, label, limit=12000):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError(f"Testo non valido per {label}")


def _identifier(value):
    if not isinstance(value, str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,95}", value):
        raise ValueError("Identificatore di evento non valido")
    return value


def _record(db, identifier, experience, kinds):
    row = db.execute(
        "SELECT record FROM lab_event WHERE event_id=? AND experience_id=?",
        (_identifier(identifier), experience),
    ).fetchone()
    if row is None:
        raise ValueError(f"Riferimento assente nell’esperienza: {identifier}")
    event = json.loads(row[0])
    if event["type"] not in kinds:
        raise ValueError(f"Tipo di riferimento non valido: {identifier}")
    return event


def _references(db, ids, experience, kinds):
    if not isinstance(ids, list):
        raise ValueError("I riferimenti devono essere una lista di identificatori")
    references = [_record(db, identifier, experience, kinds) for identifier in ids]
    if len(set(ids)) != len(ids):
        raise ValueError("Un riferimento non può essere contato due volte")
    return references


def _interpretation(db, data, experience):
    _fields(data, ("conclusion", "relations"), "interpretazione", ("revises", "reason"))
    _text(data["conclusion"], "conclusione")
    relations = data["relations"]
    if not isinstance(relations, list):
        raise ValueError("Le relazioni devono essere una lista")
    for relation in relations:
        _fields(relation, ("subject", "predicate", "object", "premises"), "relazione")
        _text(relation["subject"], "soggetto")
        _text(relation["predicate"], "relazione")
        if type(relation["object"]) not in (str, bool, int, float):
            raise ValueError("Il valore della relazione deve essere un testo, un numero o un booleano")
        if not _references(db, relation["premises"], experience, {"stimulus", "outcome", "evidence"}):
            raise ValueError("Ogni relazione deve indicare almeno una premessa")
    if "revises" in data:
        _text(data.get("reason"), "motivo della correzione")
        _record(db, data["revises"], experience, {"interpretation"})
        if db.execute("SELECT 1 FROM lab_event WHERE revises=?", (data["revises"],)).fetchone():
            raise ValueError("La correzione deve riferirsi all’ultima versione")
    elif "reason" in data:
        raise ValueError("Specificare quale interpretazione viene corretta")


def _assessment(db, data, experience):
    _fields(data, ("interpretation", "verdict", "evidence", "reason"), "verifica")
    _text(data["reason"], "motivo della verifica")
    interpretation = _record(db, data["interpretation"], experience, {"interpretation"})
    evidence = _references(db, data["evidence"], experience, {"evidence"})
    verdict = data["verdict"]
    if verdict not in ("success", "error", "uncertain"):
        raise ValueError("Esito della verifica non valido")
    source_ref = interpretation["source"]["ref"].strip().casefold()
    independent = any(
        item["source"]["kind"] in EXTERNAL_EVIDENCE
        and item["source"]["ref"].strip().casefold() != source_ref
        for item in evidence
    )
    if verdict != "uncertain" and not independent:
        raise ValueError("Un esito conclusivo richiede evidenza di origine distinta dall’interpretazione")


def _validate(db, event):
    experience = _identifier(event["experience"])
    kind, source, data = event["type"], event["source"], event["data"]
    _fields(source, ("kind", "ref"), "provenienza")
    _text(source["ref"], "riferimento della fonte", 512)
    if not isinstance(kind, str) or kind not in SOURCES:
        raise ValueError("Tipo di evento non valido")
    if not isinstance(source["kind"], str) or source["kind"] not in SOURCES[kind]:
        raise ValueError(f"Provenienza incompatibile con {kind}")
    if kind == "stimulus":
        if experience != event["id"]:
            raise ValueError("Lo stimolo apre l’esperienza con il proprio identificatore")
    else:
        _record(db, experience, experience, {"stimulus"})

    if kind == "stimulus":
        _fields(data, ("text",), kind, ("context",))
        _text(data["text"], kind)
        if "context" in data:
            _text(data["context"], "contesto")
    elif kind == "evidence":
        _fields(data, ("text",), kind)
        _text(data["text"], kind)
    elif kind == "interpretation":
        _interpretation(db, data, experience)
    elif kind == "outcome":
        _fields(data, ("interpretation", "action", "result"), "esito")
        _record(db, data["interpretation"], experience, {"interpretation"})
        _text(data["action"], "azione")
        _text(data["result"], "risultato")
    else:
        _assessment(db, data, experience)


def _verification(assessments):
    verdicts = {event["data"]["verdict"] for event in assessments}
    decisive = verdicts & {"success", "error"}
    if len(decisive) == 2:
        return "conflicting"
    if decisive:
        return next(iter(decisive))
    return "uncertain" if verdicts else "unverified"


def _experience(experience, rows):
    timeline = [
        dict(json.loads(record), recorded_at=recorded_at, sequence=seq)
        for seq, record, recorded_at in rows
    ]
    interpretations = [event for event in timeline if event["type"] == "interpretation"]
    revised = {event["data"].get("revises") for event in interpretations}
    assessments = {}
    for event in timeline:
        if event["type"] == "assessment":
            assessments.setdefault(event["data"]["interpretation"], []).append(event)
    return {
        "experience": experience,
        "timeline": timeline,
        "interpretations": [
            {
                "id": event["id"],
                "current": event["id"] not in revised,
                "verification": _verification(assessments.get(event["id"], ())),
                "assessments": [check["id"] for check in assessments.get(event["id"], ())],
            }
            for event in interpretations
        ],
    }


class ExperienceStore:
    def __init__(self, directory):
        self.path = Path(directory) / DATABASE

    def create(self):
        self.path.parent.mkdir(mode=0o700)
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript(f"""
                BEGIN IMMEDIATE;
                CREATE TABLE lab_event (
                    seq INTEGER PRIMARY KEY,
                    event_id TEXT NOT NULL UNIQUE,
                    experience_id TEXT NOT NULL REFERENCES lab_event(event_id),
                    revises TEXT UNIQUE REFERENCES lab_event(event_id),
                    record TEXT NOT NULL,
                    recorded_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
                );
                CREATE INDEX lab_experience ON lab_event(experience_id, seq);
                CREATE TRIGGER lab_no_update BEFORE UPDATE ON lab_event
                BEGIN SELECT RAISE(ABORT, 'Lab events are append-only'); END;
                CREATE TRIGGER lab_no_delete BEFORE DELETE ON lab_event
                BEGIN SELECT RAISE(ABORT, 'Lab events are append-only'); END;
                PRAGMA application_id={APPLICATION_ID};
                PRAGMA user_version={SCHEMA_VERSION};
                COMMIT;
            """)

    @contextmanager
    def _connect(self, mode):
        if self.path.is_symlink() or not self.path.is_file():
            raise ValueError("Archivio del laboratorio non trovato")
        uri = self.path.resolve().as_uri() + "?mode="
        with closing(sqlite3.connect(uri + "ro", uri=True)) as reader:
            if reader.execute("PRAGMA application_id").fetchone() != (APPLICATION_ID,):
                raise ValueError("Il file non è un archivio del laboratorio")
            if reader.execute("PRAGMA user_version").fetchone() != (SCHEMA_VERSION,):
                raise ValueError("Versione dell’archivio non supportata")
            if mode == "ro":
                yield reader
                return
        with closing(sqlite3.connect(uri + "rw", uri=True, timeout=10)) as db:
            db.execute("PRAGMA foreign_keys=ON")
            yield db

    def append(self, events):
        if not isinstance(events, list) or not events:
            raise ValueError("Fornire una lista non vuota di eventi")
        added = 0
        with self._connect("rw") as db, db:
            db.execute("BEGIN IMMEDIATE")
            for event in events:
                _fields(event, ("id", "experience", "type", "source", "data"), "evento")
                event_id = _identifier(event["id"])
                record = _json(event)
                previous = db.execute(
                    "SELECT record FROM lab_event WHERE event_id=?", (event_id,)
                ).fetchone()
                if previous is not None:
                    if previous[0] != record:
                        raise ValueError(f"Identificatore già assegnato a un evento diverso: {event_id}")
                    continue
                _validate(db, event)
                revises = event["data"].get("revises") if event["type"] == "interpretation" else None
                db.execute(
                    "INSERT INTO lab_event(event_id, experience_id, revises, record) VALUES (?, ?, ?, ?)",
                    (event_id, event["experience"], revises, record),
                )
                added += 1
        return added

    def experience_ids(self):
        with self._connect("ro") as db:
            return [row[0] for row in db.execute(
                "SELECT event_id FROM lab_event WHERE event_id=experience_id ORDER BY seq"
            )]

    def read(self, experience):
        with self._connect("ro") as db:
            rows = db.execute(
                "SELECT seq, record, recorded_at FROM lab_event WHERE experience_id=? ORDER BY seq",
                (_identifier(experience),),
            ).fetchall()
        if not rows:
            raise ValueError(f"Esperienza non trovata: {experience}")
        return _experience(experience, rows)

    def snapshot(self):
        """Read the whole laboratory through a single SQLite read snapshot."""
        with self._connect("ro") as db:
            rows = db.execute(
                "SELECT experience_id, seq, record, recorded_at FROM lab_event ORDER BY experience_id, seq"
            )
            return [
                _experience(experience, (row[1:] for row in group))
                for experience, group in groupby(rows, key=lambda row: row[0])
            ]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True, help="directory dell’archivio sperimentale")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("init")
    commands.add_parser("list")
    commands.add_parser("append").add_argument("events", type=Path)
    commands.add_parser("show").add_argument("experience")
    args = parser.parse_args(argv)
    store = ExperienceStore(args.archive)
    try:
        if args.command == "init":
            store.create()
            result = {"schema": SCHEMA_VERSION, "archive": str(store.path)}
        elif args.command == "append":
            events = json.loads(args.events.read_text(encoding="utf-8"), parse_constant=_reject_constant)
            result = {"added": store.append(events)}
        elif args.command == "show":
            result = store.read(args.experience)
        else:
            result = {"experiences": store.experience_ids()}
        print(json.dumps(result, ensure_ascii=False, indent=2))
    except (OSError, sqlite3.Error, ValueError) as error:
        print(f"Archivio esperienze: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
