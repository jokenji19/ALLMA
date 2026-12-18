"""A controlled-language experiment with a synthetic evaluator and held-out cases."""

from datetime import datetime, timezone
from hashlib import sha256
from itertools import product
from pathlib import Path
from secrets import SystemRandom
from tempfile import TemporaryDirectory
from uuid import uuid4

from . import archive, competences, phrases, rules
from .competences import CompetenceStore
from .phrases import ATTRIBUTES, interpret


def _learner_digest():
    digest = sha256()
    for module in (archive, rules, phrases, competences):
        digest.update(Path(module.__file__).read_bytes())
    return digest.hexdigest()


def _sentence(subject, values, rng, *, variant):
    states = [name if value else ATTRIBUTES[name] for name, value in values.items()]
    rng.shuffle(states)
    verb = "risulta" if variant else "è"
    return f"Il modulo {subject} {verb} {', '.join(states[:-1])} e {states[-1]}."


def _paraphrase(subject, values, index):
    states = [name if value else ATTRIBUTES[name] for name, value in values.items()]
    if index % 2:
        return f"Per il dispositivo {subject}: {'; '.join(states)}."
    leading, following = states[:2], states[2:]
    return f"Il modulo {subject} è {' e '.join(leading)}. Rimane {', '.join(following[:-1])} e {following[-1]}."


def _evaluator(report, revision):
    source = report["evaluator_rule"]
    operator, conditions = source["operator"], tuple(source["conditions"].items())
    if ((revision - 1) // 2) % 2:
        operator = "any" if operator == "all" else "all"
        conditions = tuple((name, not value) for name, value in conditions)
    return rules.Rule(operator, conditions)


def _observations(store, vectors, *, phase, target, order, truth, rng, verdict="success"):
    events, examples = [], []
    for index, vector in enumerate(vectors, 1):
        identifier = f"{phase}-{index}"
        subject = f"{phase[0].upper()}{index:02d}"
        expected = truth(vector[:2])
        values = dict(zip(order, vector))
        phrase = _sentence(subject, values, rng, variant=phase == "verifica")
        phrase += f" La parola «{target}» {'vale' if expected else 'non vale'}."
        read_subject, read_values, read_term, answer = interpret(phrase)
        if (read_subject, read_values, read_term, answer) != (subject, values, target, expected):
            raise ValueError("Lettura della frase incompatibile con la scheda sintetica")
        observations = {**read_values, read_term: answer}
        relations = [
            {"subject": read_subject, "predicate": key, "object": value, "premises": [identifier]}
            for key, value in observations.items()
        ]
        reading, proof = identifier + "-lettura", identifier + "-riscontro"
        records = (
            (identifier, "stimulus", "dataset", "esempio-" + identifier, {"text": phrase}),
            (reading, "interpretation", "local", "lettura-testuale", {
                "conclusion": f"Per {subject} la parola {'vale' if answer else 'non vale'}.",
                "relations": relations,
            }),
            (proof, "evidence", "dataset", "scheda-" + identifier, {
                "text": ", ".join(name if value else ATTRIBUTES[name] for name, value in values.items())
                        + f". Esito atteso: {'sì' if expected else 'no'}.",
            }),
            (identifier + "-verifica", "assessment", "tool", "valutatore-sintetico", {
                "interpretation": reading, "verdict": verdict, "evidence": [proof],
                "reason": ("Gli stati e l’esito letti corrispondono alla scheda dell’esperimento."
                           if verdict == "success" else "L’osservazione è ancora da confermare."),
            }),
        )
        events.extend({"id": key, "experience": identifier, "type": kind, "data": data,
                       "source": {"kind": role, "ref": origin}}
                      for key, kind, role, origin, data in records)
        examples.append({"id": identifier, "text": phrase, "expected": expected})
    store.append(events)
    return examples


def run_experiment(directory, progress, *, rng=None):
    """Evaluate one drawn relation and return a self-contained synthetic report."""
    digest = _learner_digest()
    rng = rng if rng is not None else SystemRandom()
    order = rng.sample(list(ATTRIBUTES), len(ATTRIBUTES))
    operator = rng.choice(("all", "any"))
    truth = all if operator == "all" else any
    target = "".join(rng.choices(("ne", "lu", "ve", "ra", "ti", "mo", "se", "fi"), k=3))
    correlated = [(state, state, extra, False, False) for state, extra in product((False, True), repeat=2)]
    distinct = [(first, second, extra, True, extra)
                for first, second, extra in product((False, True), repeat=3)]

    directory = Path(directory)
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    study = uuid4().hex
    with TemporaryDirectory(prefix="esperimento-", dir=directory) as workspace:
        formation = archive.ExperienceStore(Path(workspace) / "formazione")
        validation = archive.ExperienceStore(Path(workspace) / "verifica")
        formation.create()
        validation.create()
        progress("baseline")
        baseline = rules.propose(formation, target, order)
        progress("formation")
        observed = _observations(formation, correlated, phase="esempio", target=target,
                                 order=order, truth=truth, rng=rng)
        proposal = rules.propose(formation, target, order)
        progress("verification")
        checked = _observations(validation, distinct, phase="verifica", target=target,
                                order=order, truth=truth, rng=rng)
        evaluation = rules.verify(proposal, validation)
        progress("transfer")
        picked = evaluation["selected"]
        rule = rules.Rule(picked["operator"], tuple(picked["conditions"].items())) if picked else None
        unseen = []
        for index, (first, second) in enumerate(product((False, True), repeat=2), 1):
            vector = (first, second, False, False, True)
            phrase = _sentence(f"N{index:02d}", dict(zip(order, vector)), rng, variant=True)
            _, values, _, _ = interpret(phrase)
            answer = rule.matches(values) if rule else None
            expected = truth(vector[:2])
            unseen.append({"id": f"nuovo-{index}", "text": phrase, "prediction": answer, "expected": expected})
        if picked and all(row["prediction"] is row["expected"] for row in unseen):
            progress("consolidation")
            CompetenceStore(directory).consolidate(study, target, order, formation, validation)
        return {
            "schema": 1, "id": study,
            "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "target": target, "learner_sha256": digest, "attribute_states": ATTRIBUTES,
            "baseline_count": len(baseline["candidates"]),
            "observed": observed, "checked": checked, "unseen": unseen,
            "proposal": proposal, "evaluation": evaluation,
            "evaluator_rule": {"operator": operator, "conditions": {name: True for name in order[:2]}},
            "archive": {"formation": formation.snapshot(), "validation": validation.snapshot()},
        }


def reuse_experiment(directory, report):
    """Run a fresh bank through the persisted rule and two exact-recall controls."""
    vault = CompetenceStore(directory)
    study = report["id"]
    entry = vault.read(study)
    if entry is None:
        raise ValueError("Avvia un nuovo esperimento per salvare una competenza")
    evaluator = _evaluator(report, entry["rule_revision"])
    attributes = tuple(entry["attributes"])
    examples = {
        tuple(row["attributes"][name] for name in attributes): row["outcome"]
        for row in [*entry["formation"], *entry["validation"]]
    }
    used = set(examples)
    for unseen in report["unseen"]:
        values = interpret(unseen["text"])[1]
        used.add(tuple(values[name] for name in attributes))
    count = {True: 0, False: 0}
    checks = []
    with TemporaryDirectory(prefix="controllo-", dir=directory) as empty:
        baseline = CompetenceStore(empty)
        for vector in product((False, True), repeat=len(attributes)):
            if vector in used:
                continue
            values = dict(zip(attributes, vector))
            expected = evaluator.matches(values)
            if count[expected] >= 2:
                continue
            count[expected] += 1
            phrase = _paraphrase(f"R{len(checks) + 1:02d}", values, len(checks))
            parsed = interpret(phrase)[1]
            row = vault.predict(study, parsed)
            checks.append({"text": phrase, "expected": expected, "empty": baseline.predict(study, parsed)["prediction"],
                           "examples_only": examples.get(vector), **row})
    return checks


def simulate_review(directory, report):
    """Demonstrate the difference between an unconfirmed report and checked contrary evidence."""
    vault = CompetenceStore(directory)
    study, target = report["id"], report["target"]
    entry = vault.read(study)
    if entry is None or entry["status"] != "active":
        raise ValueError("Serve una competenza attiva per simulare il controesempio")
    attributes = tuple(entry["attributes"])
    example = reuse_experiment(directory, report)[0]
    values = interpret(example["text"])[1]
    vector = tuple(values[name] for name in attributes)
    def opposite(_):
        return not example["expected"]
    rng = SystemRandom()
    with TemporaryDirectory(prefix="riesame-", dir=directory) as workspace:
        pending = archive.ExperienceStore(Path(workspace) / "segnalazione")
        pending.create()
        version = entry["rule_revision"]
        _observations(pending, [vector], phase=f"segnalazione-{version}", target=target,
                      order=attributes, truth=opposite, rng=rng, verdict="uncertain")
        before = vault.review(study, pending)
        checked = archive.ExperienceStore(Path(workspace) / "controprova")
        checked.create()
        rows = _observations(checked, [vector], phase=f"controprova-{version}", target=target,
                             order=attributes, truth=opposite, rng=rng)
        after = vault.review(study, checked)
        return {"reported_status": before["status"], "checked_status": after["status"],
                "observation": rows[0], "prediction_after": vault.predict(study, values),
                "archive": {"report": pending.snapshot(), "verification": checked.snapshot()}}


def simulate_replacement(directory, report):
    """Re-observe the simulated change before testing a replacement candidate."""
    vault = CompetenceStore(directory)
    study = report["id"]
    previous = vault.read(study)
    if previous is None or previous["status"] != "suspended":
        raise ValueError("Prima verifica un controesempio")
    revision = previous["revision"]
    evaluator = _evaluator(report, revision + 1)
    first, second = evaluator.conditions
    order = [first[0], second[0], *(name for name in previous["attributes"] if name not in (first[0], second[0]))]
    contrary = previous["suspension"]["counterexamples"][0]["attributes"]
    same = contrary[order[2]] is contrary[order[4]]
    exposed = [(first[1] is state, second[1] is state, extra, not contrary[order[3]], False)
               for state, extra in product((False, True), repeat=2)]
    checked = [(a, b, extra, contrary[order[3]], extra if same else not extra)
               for a, b, extra in product((False, True), repeat=3)]

    def label(pair):
        return evaluator.matches(dict(zip(order, pair)))

    rng = SystemRandom()
    with TemporaryDirectory(prefix="revisione-", dir=directory) as workspace:
        formation = archive.ExperienceStore(Path(workspace) / "formazione")
        validation = archive.ExperienceStore(Path(workspace) / "verifica")
        formation.create()
        validation.create()
        examples = _observations(formation, exposed, phase=f"riesame-{revision}", target=previous["target"],
                                 order=order, truth=label, rng=rng)
        checks = _observations(validation, checked, phase=f"ricontrollo-{revision}", target=previous["target"],
                               order=order, truth=label, rng=rng)
        result = vault.replace(study, revision, formation, validation)
        return {
            "status": "active" if result else "suspended",
            "revision": (result or previous)["revision"],
            "examples": examples, "checks": checks,
            "archive": {"formation": formation.snapshot(), "validation": validation.snapshot()},
        }
