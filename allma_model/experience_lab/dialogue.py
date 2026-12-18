"""A dialogue over one learned rule, with subject-scoped grounded premises."""

import re
import unicodedata

from .phrases import ATTRIBUTES, _attribute, _CLAUSES


_OBJECT = r"(?:(?:il )?(?:modulo|dispositivo)|(?:l['’])?unità) (?P<name>[A-Z][A-Z0-9-]{0,20})\b"
_SUBJECT = re.compile(_OBJECT, re.I)
_QUERY_OBJECT = re.compile(r"(?:e |vale per |si applica a )?" + _OBJECT + r"\?$", re.I)
_QUERY_TERM = re.compile(
    r"(?:(?:la parola|il termine) [«\"'](?P<term_a>[a-z]{3,24})[»\"'] (?:vale|si applica)"
    r"|(?:vale|si applica) [«\"'](?P<term_b>[a-z]{3,24})[»\"'])\?$", re.I
)
_CORRECTION = re.compile(
    r"^(?:mi correggo|correzione|anzi|in realtà|adesso|ora)(?:[\s,:]+)", re.I
)
_MAX_SUBJECTS = 16
_LOCAL = object()


def new_state():
    return {"focus": None, "subjects": {}, "turn": 0}


def _read_turn(text):
    question = text.endswith("?")
    if question:
        split = max(text.rfind(".", 0, -1), text.rfind(";", 0, -1), text.rfind("\n", 0, -1))
        body, query = text[:split + 1].strip(), " ".join(text[split + 1:].split())
    else:
        body, query = text, ""
    correction = _CORRECTION.match(body)
    if correction:
        body = body[correction.end():]
    matches = list(_SUBJECT.finditer(body))
    if len(matches) > 1:
        return "ambiguous", None, {}, question, None, False
    observation_subject = None
    if matches:
        match = matches[0]
        if body[:match.start()].strip().casefold() not in ("", "per"):
            return "unrecognized", None, {}, question, None, False
        observation_subject = match["name"]
        body = body[match.end():].lstrip(" :—–,")
    query_subject = term = None
    if question:
        if match := _QUERY_OBJECT.fullmatch(query):
            query_subject = match["name"]
        elif match := _QUERY_TERM.fullmatch(query):
            term = (match["term_a"] or match["term_b"]).casefold()
        elif query.casefold() not in ("vale?", "si applica?", "quindi vale?", "e adesso?"):
            return "unrecognized", observation_subject, {}, question, None, False
    if observation_subject and query_subject and observation_subject.casefold() != query_subject.casefold():
        return "ambiguous", None, {}, question, None, False
    subject = observation_subject or query_subject
    observations = {}
    if body:
        for clause in _CLAUSES.split(body.removesuffix(".").removesuffix(";").strip()):
            quote = clause.strip()
            try:
                attribute, value = _attribute(" ".join(quote.casefold().split()))
            except ValueError:
                return "unrecognized", subject, {}, question, term, False
            if attribute in observations and observations[attribute]["value"] is not value:
                return "conflict", subject, {}, question, term, False
            observations[attribute] = {"value": value, "quote": quote}
    elif not question:
        return "unrecognized", subject, {}, question, None, False
    return None, subject, observations, question, term, bool(correction)


def _apply(rule, evidence):
    conditions = rule["conditions"]
    missing, agreed, refuted = [], [], []
    for key, expected in conditions.items():
        if key not in evidence:
            missing.append(key)
        elif evidence[key]["value"] is expected:
            agreed.append(evidence[key])
        else:
            refuted.append(evidence[key])
    conjunctive = rule["operator"] == "all"
    decisive = refuted if conjunctive else agreed
    if decisive:
        return not conjunctive, [], decisive[:1]
    if missing:
        return None, missing, agreed + refuted
    return conjunctive, [], agreed + refuted


def send(state, competence, text, *, model_facts=_LOCAL):
    """Apply a turn to the isolated state. Optional model proposals must agree with local evidence."""
    state["turn"] += 1
    turn = state["turn"]
    subject = state["focus"]
    facts, trace, missing = {}, [], []
    value = None
    revision = competence.get("revision") if competence else None
    if not competence or competence["status"] != "active":
        status = "suspended"
    elif not isinstance(text, str) or not text.strip() or len(text) > 800:
        status = "unrecognized"
    else:
        status, explicit, observations, ask, term, correction = _read_turn(
            unicodedata.normalize("NFC", text.strip())
        )
        subject = explicit or subject
        proposed = {key: item["value"] for key, item in observations.items()}
        key = subject.casefold() if subject else None
        remembered = state["subjects"].get(key, {})
        if status:
            if status == "ambiguous":
                subject = None
        elif term and term != competence["target"].casefold():
            status = "unknown_term"
        elif not subject:
            status = "no_subject"
        elif key not in state["subjects"] and len(state["subjects"]) >= _MAX_SUBJECTS:
            status = "too_many_subjects"
        elif not correction and any(name in remembered and remembered[name]["value"] is not found
                                    for name, found in proposed.items()):
            status = "conflict"
        elif model_facts is not _LOCAL and (
            not isinstance(model_facts, dict) or any(type(item) is not bool for item in model_facts.values())
            or model_facts != proposed
        ):
            status = "model_disagreement"
        else:
            state["focus"] = subject
            facts = proposed
            evidence = state["subjects"].setdefault(key, {})
            for name, claim in observations.items():
                evidence[name] = {**claim, "attribute": name, "turn": turn, "source": "user_statement"}
            if ask:
                value, missing, trace = _apply(competence["rule"], evidence)
                status = "missing" if value is None else "answer"
            else:
                status = "recorded"
                trace = [evidence[name] for name in observations]

    wording = {
        "answer": "Sì, per questo modulo la parola vale." if value else "No, per questo modulo la parola non vale.",
        "recorded": f"Ho registrato gli stati del modulo {subject}.",
        "missing": "Per decidere mi serve sapere se il modulo è " + " o ".join(
            f"{name} oppure {ATTRIBUTES[name]}" for name in missing[:1]
        ) + ".",
        "ambiguous": "Indica un solo modulo per volta, così posso tenere distinti i loro stati.",
        "conflict": "Questo stato è in conflitto con quello precedente. Quale dei due devo usare per il modulo?",
        "unknown_term": "Questa prova si riferisce alla parola «" + str((competence or {}).get("target", "")) + "».",
        "no_subject": "Di quale modulo stai parlando?",
        "unrecognized": "Puoi indicarmi il modulo e il suo stato attuale in una frase più diretta?",
        "too_many_subjects": "Per provare altri moduli, apri un nuovo dialogo.",
        "model_disagreement": "La lettura proposta richiede un riscontro prima di modificare le premesse.",
        "suspended": "La competenza è sospesa. Per ora mi astengo.",
    }
    return {"text": wording[status], "status": status, "subject": subject, "facts": facts,
            "prediction": value, "premises": trace, "missing": missing, "revision": revision, "turn": turn}
