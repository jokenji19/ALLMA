"""Persist verified rules and suspend them when checked observations refute them."""

from contextlib import closing, contextmanager
import json
from pathlib import Path
import sqlite3

from . import rules
from .archive import _identifier


_APPLICATION_ID = 0x414C534B
_SCHEMA_VERSION = 2


def _dump(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False)


def _rule(document):
    thresholds = (document["threshold"],) if "threshold" in document else document.get("thresholds", ())
    groups = (document["group"],) if "group" in document else document.get("groups", ())
    return rules.Rule(document["operator"], tuple(document["conditions"].items()),
                      tuple(rules.Threshold(**item) for item in thresholds),
                      tuple(_rule(group) for group in groups))


class CompetenceStore:
    def __init__(self, directory):
        self.path = Path(directory) / "competences.sqlite3"

    @contextmanager
    def _connect(self, *, write=False):
        if not write and not self.path.is_file():
            yield None
            return
        if write:
            self.path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        uri = self.path.resolve().as_uri() + ("?mode=rwc" if write else "?mode=ro")
        with closing(sqlite3.connect(uri, uri=True, timeout=10)) as db, db:
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            identity = db.execute("PRAGMA application_id").fetchone()[0]
            if identity == 0 and write and not db.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone():
                db.execute("""CREATE TABLE competence (
                    study TEXT PRIMARY KEY NOT NULL,
                    proof TEXT NOT NULL,
                    suspension TEXT
                )""")
                db.execute(f"PRAGMA application_id={_APPLICATION_ID}")
                db.execute("PRAGMA user_version=1")
            elif identity != _APPLICATION_ID or db.execute("PRAGMA user_version").fetchone()[0] not in (1, _SCHEMA_VERSION):
                raise ValueError("Archivio delle competenze non riconosciuto")
            if write and db.execute("PRAGMA user_version").fetchone() == (1,):
                db.execute("""CREATE TABLE competence_revision (
                    study TEXT NOT NULL REFERENCES competence(study),
                    version INTEGER NOT NULL,
                    proof TEXT NOT NULL,
                    suspension TEXT,
                    PRIMARY KEY(study, version)
                )""")
                db.execute(f"PRAGMA user_version={_SCHEMA_VERSION}")
            yield db

    @staticmethod
    def _history(db, study):
        row = db.execute("SELECT proof, suspension FROM competence WHERE study=?", (study,)).fetchone()
        if row is None:
            return []
        rows = [(1, *row)]
        if db.execute("PRAGMA user_version").fetchone() == (_SCHEMA_VERSION,):
            rows.extend(db.execute(
                "SELECT version, proof, suspension FROM competence_revision WHERE study=? ORDER BY version",
                (study,),
            ))
        return [{
            **json.loads(proof), "rule_revision": version,
            "status": "suspended" if suspension else "active",
            "revision": version + 1 if suspension else version,
            "suspension": json.loads(suspension) if suspension else None,
        } for version, proof, suspension in rows]

    def read(self, study):
        history = self.history(study)
        return history[-1] if history else None

    def history(self, study):
        study = _identifier(study)
        with self._connect() as db:
            return self._history(db, study) if db is not None else []

    @staticmethod
    def _proof(study, target, attributes, formation, validation):
        proposal = rules.propose(formation, target, attributes)
        evaluation = rules.verify(proposal, validation)
        if evaluation["status"] != "verified_candidate":
            return None
        return {
            "study": study,
            "target": proposal["target"],
            "attributes": proposal["attributes"],
            "rule": evaluation["selected"],
            "proposal_sha256": evaluation["proposal_sha256"],
            "formation": proposal["formation"]["observations"],
            "validation": evaluation["validation"]["observations"],
        }

    def consolidate(self, study, target, attributes, formation, validation):
        """Only a unique candidate rederived from the two archives becomes reusable."""
        study = _identifier(study)
        proof = self._proof(study, target, attributes, formation, validation)
        if proof is None:
            return None
        with self._connect(write=True) as db:
            existing = db.execute("SELECT proof FROM competence WHERE study=?", (study,)).fetchone()
            document = _dump(proof)
            if existing is None:
                db.execute("INSERT INTO competence(study, proof) VALUES (?, ?)", (study, document))
            elif existing[0] != document:
                raise ValueError("Questa prova appartiene a un altro esperimento")
            return self._history(db, study)[-1]

    def predict(self, study, values):
        entry = self.read(study)
        if entry is None:
            return {"status": "unknown", "prediction": None, "revision": None}
        result = {"status": entry["status"], "prediction": None, "revision": entry["revision"]}
        if entry["status"] == "active":
            if values.keys() != set(entry["attributes"]) or not all(type(v) is bool for v in values.values()):
                result["status"] = "outside_scope"
            else:
                result["prediction"] = _rule(entry["rule"]).matches(values)
        return result

    def review(self, study, evidence):
        """Store verified counterexamples as a new, non-applicable revision."""
        history = self.history(study)
        current = history[-1] if history else None
        if current is None or current["status"] == "suspended":
            return current
        samples = rules._samples(
            evidence, current["target"], tuple(current["attributes"]),
            separate_from=self._seen(history),
        )
        rule = _rule(current["rule"])
        refuted = []
        for case in samples["observations"]:
            prediction = rule.matches(case["attributes"])
            if prediction is not case["outcome"]:
                refuted.append({**case, "prediction": prediction})
        if not refuted:
            return self.read(study)
        with self._connect(write=True) as db:
            latest = self._history(db, study)[-1]
            if latest["revision"] != current["revision"]:
                return latest
            version = current["rule_revision"]
            suspension = _dump({"rule_revision": version, "counterexamples": refuted})
            if version == 1:
                db.execute("UPDATE competence SET suspension=? WHERE study=?", (suspension, study))
            else:
                db.execute("UPDATE competence_revision SET suspension=? WHERE study=? AND version=?",
                           (suspension, study, version))
            return self._history(db, study)[-1]

    @staticmethod
    def _seen(history):
        return {row["experience"] for entry in history for group in (
            entry["formation"], entry["validation"],
            entry["suspension"]["counterexamples"] if entry["suspension"] else [],
        ) for row in group}

    def replace(self, study, expected_revision, formation, validation):
        """Require a fresh, unique rule that reproduces every checked counterexample."""
        history = self.history(study)
        if not history:
            return None
        previous = history[-1]
        if previous["status"] != "suspended" or previous["revision"] != expected_revision:
            return None
        archives = set(formation.experience_ids()) | set(validation.experience_ids())
        if archives & self._seen(history):
            raise ValueError("La revisione richiede nuovi riscontri")
        proof = self._proof(study, previous["target"], previous["attributes"], formation, validation)
        if proof is None:
            return None
        confirmed = {(tuple(row["attributes"][name] for name in previous["attributes"]), row["outcome"])
                     for row in proof["validation"]}
        for row in previous["suspension"]["counterexamples"]:
            signature = (tuple(row["attributes"][name] for name in previous["attributes"]), row["outcome"])
            if signature not in confirmed:
                return None
        proof["replaces_revision"] = previous["rule_revision"]
        with self._connect(write=True) as db:
            current = self._history(db, study)[-1]
            if current["revision"] != expected_revision:
                return None
            db.execute("INSERT INTO competence_revision(study, version, proof) VALUES (?, ?, ?)",
                       (study, expected_revision + 1, _dump(proof)))
            return self._history(db, study)[-1]
