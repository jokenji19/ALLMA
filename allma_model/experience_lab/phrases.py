"""Read Italian equipment descriptions in a bounded experimental vocabulary."""

import re
import unicodedata


ATTRIBUTES = {
    "attivo": "spento",
    "carico": "scarico",
    "chiuso": "aperto",
    "allineato": "disallineato",
    "stabile": "instabile",
}
STATES = {state: (name, state == name) for name, opposite in ATTRIBUTES.items()
          for state in (name, opposite)}
STATES["acceso"] = ("attivo", True)
STATES.update({word[:-1] + "a": value for word, value in tuple(STATES.items()) if word.endswith("o")})

_VERBS = r"(?:è|risulta|si presenta|rimane|resta)"
_HEAD = re.compile(
    r"(?:(?:per )?(?:il )?(?:modulo|dispositivo)|(?:l['’])?unità) "
    r"(?P<subject>[A-Z][A-Z0-9-]{0,20})(?:\s*[:—–]\s*|\s+(?=(?:non )?" + _VERBS + r"\s))",
    re.I,
)
_COPULA = re.compile(r"^(?:(?P<negative>non) )?" + _VERBS + r" (?:ancora )?", re.I)
_CLAUSES = re.compile(r"\s*[.,;]\s*|\s+(?:e|ma|però)\s+", re.I)
_FIELD = re.compile(r"(\w+)\s*[:=]\s*(sì|no)$")
_LABEL = re.compile(
    r"[.;]\s*(?:la parola|il termine) (?:«(?P<angled>[a-z]{3,24})»|"
    r"\"(?P<double>[a-z]{3,24})\"|'(?P<single>[a-z]{3,24})') "
    r"(?P<negative>non )?(?:vale|si applica)(?P<punctuation>[.?])?$", re.I
)


def _attribute(clause):
    match = _COPULA.match(clause)
    negative = bool(match and match["negative"])
    if match:
        clause = clause[match.end():]
    if clause.startswith("non "):
        if negative:
            raise ValueError("Negazione ambigua")
        negative = True
        clause = clause[4:]
    field = _FIELD.fullmatch(clause)
    if field and field[1] in ATTRIBUTES and not negative:
        return field[1], field[2] == "sì"
    if clause not in STATES:
        raise ValueError("Stato o qualificazione fuori ambito")
    attribute, value = STATES[clause]
    return attribute, value != negative


def interpret(text):
    text = " ".join(unicodedata.normalize("NFC", text).split())
    head = _HEAD.match(text)
    if not head:
        raise ValueError("Frase del laboratorio fuori formato")
    body = text[head.end():]
    label = _LABEL.search(body)
    term = outcome = None
    if label:
        term = (label["angled"] or label["double"] or label["single"]).casefold()
        if label["punctuation"] != "?":
            outcome = label["negative"] is None
        body = body[:label.start()]
    values = {}
    for clause in _CLAUSES.split(body.removesuffix(".").casefold()):
        attribute, value = _attribute(clause.strip())
        if attribute in values and values[attribute] is not value:
            raise ValueError("Stati incompatibili per lo stesso attributo")
        values[attribute] = value
    if values.keys() != ATTRIBUTES.keys():
        raise ValueError("Manca un attributo del modulo")
    return head["subject"], values, term, outcome
