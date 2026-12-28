"""Conservative, turn-local custody evidence. Never infer ownership from a loan."""
from dataclasses import dataclass, replace
import re

_NAME = r"[A-ZÀ-Þ][a-zà-ÿ]{1,28}"
_NAME_PATTERN = re.compile(_NAME)
_KIN = r"(?:mi[oa]|su[oa]) (?:fratello|sorella|madre|padre|amico|amica)"
_PERSON = rf"(?:{_NAME}|{_KIN}|my (?:mother|father|brother|sister))"
_LOAN = re.compile(
    rf"(?:(?:Io )?[Hh]o prestato (?:il|lo|la|un|una|la mia|il mio) |I lent (?:my|the|a) )"
    rf"(?P<item>[a-zà-ÿ]{{2,28}}(?: [a-zà-ÿ]{{2,20}})?) (?:a|to) (?P<initial>{_PERSON})")
_RETURN = re.compile(
    rf"(?P<actor>{_PERSON}) (?:(?:lo|la) ha (?:restituit[oa]|ridat[oa]|consegnat[oa]) a |"
    rf"l[’']ha restituit[oa] a |(?:returned|gave|handed) it to )(?P<final>{_PERSON})")
_SPLIT = re.compile(r"(?:[.;]|,? (?:ma|poi|e poi|but|then) )\s*")
_AMEND = re.compile(r"^(?:anzi|mi correggo|actually|correction)[:,]?\s+", re.I)
_ASK = re.compile(r"^(?:e |and )?(?:chi |a chi |who |to whom |da chi |ce l[’']ha ).{1,88}\?$", re.I)
_FIELDS = (
    ("actor", re.compile(r"^(?:e |and )?(?:chi (?:lo |la |l[’'])?ha (?:restituit[oa]|ridat[oa]|consegnat[oa])|who (?:returned|gave|handed))\b", re.I)),
    ("initial", re.compile(r"^(?:e |and )?(?:a chi (?:ho|avevo) prestato|who (?:borrowed|did I lend))\b", re.I)),
    ("final", re.compile(r"^(?:e |and )?(?:chi (?:ce l[’']ha|ha ricevuto|ha ora|ha adesso)|a chi (?:lo |la |l[’'])?ha restituit[oa]|who (?:has|received|got))\b", re.I)),
)


@dataclass(frozen=True)
class Transfer:
    item: str
    initial: str
    actor: str = ""
    final: str = ""
    clause: str = ""



_ACTION = re.compile(r"\b(?:prestato|lent|restituit[oa]|ridat[oa]|consegnat[oa]|returned it|gave it|handed it)\b")


def is_statement(text):
    return len(text) <= 400 and not text.endswith('?') and _ACTION.search(text)


def parse(turns):
    """Stop at a topic change, incompatible update or ambiguous antecedent."""
    state = None
    for report in turns:
        if len(report) > 400:
            state = None
            continue
        if _ASK.fullmatch(report):
            if state and not _field(report, state.item):
                state = None
            continue
        amended = bool(_AMEND.match(report))
        for clause in _SPLIT.split(_AMEND.sub("", report).rstrip(".!")):
            if loan := _LOAN.fullmatch(clause):
                state = Transfer(clause=clause, **loan.groupdict())
            elif state and (not state.final or amended) and (event := _RETURN.fullmatch(clause)):
                state = replace(state, clause=clause, **event.groupdict())
            else:
                state = None
                break
    return state


def _field(request, item):
    if not _ASK.fullmatch(request):
        return None
    field = next((name for name, pattern in _FIELDS if pattern.search(request)), None)
    if not field:
        return None
    # Only a bare pronoun, a time qualifier or this object is licensed.
    # An unrelated person, another subject or a different predicate resets scope.
    pattern = dict(_FIELDS)[field]
    suffix = pattern.sub('', request).rstrip('?').strip()
    suffix = re.sub(r"^(?:(?:il|lo|la|un|una|my|the|a) )?" + re.escape(item) + r"\b", "", suffix, flags=re.I)
    if not re.fullmatch(r"(?:it|ora|adesso|alla fine|all[’']inizio|now|in the end|to|it to)?", suffix.strip(), re.I):
        return None
    return field


def identify(request, turns):
    if not _ASK.fullmatch(request):
        return None
    state = parse(turns)
    field = _field(request, state.item) if state else None
    if not field or not getattr(state, field) or not unambiguous(state):
        return None
    return state, field


_UNRESOLVED = re.compile(r"^(?:lui|lei|loro|tu|io|noi|voi|chi|qualcuno|nessuno|he|she|they|you|someone|nobody)$", re.I)


def unambiguous(state):
    if any(_UNRESOLVED.fullmatch(value) for value in (state.initial, state.actor, state.final)):
        return False
    if state.initial.startswith(('sua ', 'suo ')) or state.final.startswith(('sua ', 'suo ')):
        return False
    return not state.actor.startswith(('sua ', 'suo ')) or bool(_NAME_PATTERN.fullmatch(state.initial))


def person(state, field):
    value = getattr(state, field)
    if field == "actor" and value.startswith(("sua ", "suo ")) and _NAME_PATTERN.fullmatch(state.initial):
        value = value.split(" ", 1)[1] + " di " + state.initial
    value = re.sub(r"^mi([oa]) ", r"tu\1 ", value)
    return re.sub(r"^my ", "your ", value)


def report_span(state):
    """Change only speaker coordinates in the last attested clause, never invent a verb."""
    if not state.actor:
        clause = re.sub(r"^(?:Io )?[Hh]o ", "Hai ", state.clause)
        clause = re.sub(r"^I lent ", "You lent ", clause)
        clause = re.sub(r"^You lent my ", "You lent your ", clause)
        clause = re.sub(r"^Hai prestato (il|la) mi([oa]) ", r"Hai prestato \1 tu\2 ", clause)
        return clause[:-len(state.initial)] + person(state, "initial")
    # Keep a possessive attached to its original antecedent, even after a correction.
    actor = person(state, "actor")
    if state.actor.startswith(('sua ', 'suo ')):
        actor = ("La " if actor.split()[0].endswith("a") or actor.startswith("madre ") else "Il ") + actor
    predicate = state.clause[len(state.actor):-len(state.final)]
    return actor[:1].upper() + actor[1:] + predicate + person(state, "final")


def evidence(state, field, english):
    labels = (("borrower", "returned by", "received at end") if english else
              ("destinatario iniziale", "autore della restituzione", "destinatario finale"))
    value = person(state, field)
    label = labels[("initial", "actor", "final").index(field)]
    return f"{state.item} — {label}: {value}"
