"""Read bounded relational questions, without consulting dialogue or model.

A role is a projection on an event. Its target can be a named object, a
local pronoun, or another relation traversed backwards from a participant.
Only complete readings are returned. The caller must still check provenance,
cardinality, status, language and time against the live conversation.
"""

from dataclasses import dataclass
import re

from .dialogue_situation import Event, _ART, _NAME, _THING, _WORD


@dataclass(frozen=True)
class Path:
    role: str
    person: str
    loan: bool = False


@dataclass(frozen=True)
class Field:
    role: str
    item: str = ''
    via: Path | None = None
    loan: bool = False
    past: str = ''  # previous position or superseded report


@dataclass(frozen=True)
class Reading:
    english: bool
    fields: tuple


@dataclass(frozen=True)
class Claim:
    """Roles in a question, never evidence to store in the conversation."""

    english: bool
    actor: str
    item: str
    recipient: str

    def matches(self, event):
        return (event.actor.casefold() == self.actor and event.destination.casefold() == self.recipient
                and (not self.item or self.item == event.item))


# The same predicates can occur under a relative pronoun, after an
# interrogative or coordinated with another predicate.
_LEND = r"(?:prestat[oaie]|dat[oaie] in prestito|lent|lend)"
_BORROW = r"(?:pres[oaie] in prestito|si è fatt[oaie] prestare|in prestito|borrowed|borrow)"
_RECEIVE = r"(?:ricevut[oaie]|received|receive)"
_LINK = re.compile(
    rf"(?:l'|la |il |lo |the )?(?:oggetto|cosa|strumento|quell[oa]|ciò|item|thing|one|what)"
    rf" (?:che |that |which )?(?P<clause>.+)"
)
_PARTICIPLE = re.compile(rf"({_LEND}|{_BORROW}|{_RECEIVE}) (da|by|a|to) ({_WORD})")
_OWNER = r"(?:di chi (?:è|sono)|a chi appart(?:iene|engono)|chi possiede|who owns)"
_TITLE = r"(?:chi (?:ne )?è (?:il proprietario|la proprietaria)|who is the owner)"
_PLACE = (
    r"(?:dov'è|dov'era|dove (?:è|era|erano|sono|si trov(?:a|ano|ava|avano)|trovo|"
    r"(?:posso|devo) (?:trovare|cercare|cercarl[oaie])|l'avevo (?:indicat[oa]|mess[oa]))|"
    r"where (?:is|are|was|were|can i find))"
)
_LOCATE = re.compile(rf"{_PLACE}(?: finit[oaie])?(?: (.+))?")
_PREVIOUS = re.compile(r" (?:prima(?: della (?:rettifica|correzione))?|before(?: the correction)?)$")
_PRIOR_SUBJECT = re.compile(r"^prima (?=(?:il |lo |la |i |gli |le |l'))")
_CURRENT = re.compile(r"\b(?:adesso|ora|now)\b")
_DET = r"(?:il |lo |la |i |gli |le |l'|the )"
_ARTICLE = re.compile('^' + _DET)
_POSSESSIVE = re.compile(r"^(?:del |della |di |dell'|dello |dei |delle |of )")
_NP = rf"{_DET}?{_THING}"
_FRONT = re.compile(rf"({_NP}(?: (?:e|and) {_NP}){{0,3}}),? ({_OWNER}|{_TITLE}|{_PLACE})(?: finit[oaie])?")
_JOIN = re.compile(r",? (?:e|ed|and) (?:poi |then )?")
_WHO = re.compile(r"^(?:chi (?:è che )?|who )")
_OMITTED = re.compile(r"^(?:ce )?(?:l'|lo |la |li |le )?(?:ha )?")
_PASSIVE = re.compile(rf"a chi (?:è stat[oa] ({_LEND})|(è andat[oa]))(?: (.+))?")
_EN_PASSIVE = re.compile(r"who (?:was|is) (.+) lent to")
_ITEM = re.compile(
    r"(?:quale|che cosa|cosa|which|what)(?: dei due)?(?: oggett[oi]| item| thing| object)? (?:did )?(.+)"
)
_HINT = re.compile(
    r"\b(?:qual è|qual era|di chi|a chi|dov'è|dov'era|dove|where|quale|which|what|cosa|who|chi|proprietari[oa])\b"
)
_UNSUPPORTED = re.compile(r"\b(?:non|se|forse|mai|oppure|anche|not|never|if|maybe|or|only|except)\b")


def candidate(q):
    """Cheap routing gate, including fronted subjects."""
    return bool(_HINT.search(q) and not _UNSUPPORTED.search(q))


def _predicate(verb):
    if re.fullmatch(_LEND, verb):
        return 'actor', True
    if re.fullmatch(_BORROW, verb):
        return 'recipient', True
    if re.fullmatch(_RECEIVE, verb):
        return 'recipient', False
    return '', False


def _path(body):
    if match := re.fullmatch(rf"(?:appartiene a|belongs to) ({_WORD})", body):
        return Path('owner', match[1])
    if match := _PARTICIPLE.fullmatch(re.sub(r"^(?:was|è stat[oa]) ", "", body)):
        role, loan = _predicate(match[1])
        if match[2] in ('a', 'to'):
            if role != 'actor':
                return None
            role = 'recipient'
        elif match[2] == 'da' and role == 'recipient':
            # Italian "ricevuto da" can mean received from or received by.
            return None
        return Path(role, match[3], loan)
    # Verb-final and subject-final clauses have the same directed edge.
    if ' ' not in body:
        return None
    for person, verb in (body.split(' ', 1), body.rsplit(' ', 1)[::-1]):
        role, loan = _predicate(verb.removeprefix('ha '))
        if role and re.fullmatch(_WORD, person):
            return Path(role, person, loan)
    return None


def _target(role, obj, previous, *, loan=False, past=''):
    if obj in ('', 'it', 'them'):
        if previous:
            yield Field(role, previous.item, previous.via, loan, past)
        return
    if relative := _LINK.fullmatch(obj):
        if via := _path(relative['clause']):
            yield Field(role, via=via, loan=loan, past=past)
        return
    names = [_ARTICLE.sub('', v) for v in _JOIN.split(obj.replace(', ', ' e '))]
    if all(re.fullmatch(_THING, v) for v in names):
        for name in names:
            yield Field(role, name, loan=loan, past=past)


def _clause(body, previous):
    if m := _FRONT.fullmatch(body):
        body = m[2] + ' ' + m[1]
    if m := re.fullmatch(rf"{_OWNER}(?: (.+))?", body):
        return _target('owner', m[1] or '', previous)
    if m := re.fullmatch(rf"{_TITLE}(?: (.+))?", body):
        return _target('owner', _POSSESSIVE.sub('', m[1] or ''), previous)
    if m := _LOCATE.fullmatch(body):
        past = ''
        subject = m[1] or ''
        # A temporal adverb may separate a past-tense verb from its
        # subject. Do not remove it inside a noun ("la prima edizione").
        if re.match(r"(?:dov'era|dove (?:era(?:no)?|si trovava(?:no)?))\b", body) and _PRIOR_SUBJECT.match(subject):
            if _PREVIOUS.search(subject):
                return ()
            past, subject = 'previous', _PRIOR_SUBJECT.sub('', subject)
        if when := _PREVIOUS.search(body):
            past = 'previous' if when[0].strip() in ('prima', 'before') else 'revision'
        if past and _CURRENT.search(body):
            return ()
        if not past and re.match(r"(?:dov'era|dove (?:era|si trovava)|where (?:was|were))\b", body):
            return ()
        obj = _CURRENT.sub('', _PREVIOUS.sub('', ' ' + subject)).strip()
        return _target('place', obj, previous, past=past)
    if m := _ITEM.fullmatch(body):
        via = _path(m[1])
        return (Field('item', via=via),) if via else ()
    if m := _EN_PASSIVE.fullmatch(body):
        return _target('recipient', m[1], previous, loan=True)
    if m := _PASSIVE.fullmatch(body):
        return _target('recipient', m[3] or '', previous, loan=bool(m[1]))
    if body in ('a chi', 'to whom') and previous and previous.role == 'actor':
        return _target('recipient', '', previous, loan=previous.loan)
    if _WHO.match(body) or (previous and previous.role in ('actor', 'recipient')):
        predicate = _OMITTED.sub('', _WHO.sub('', body))
        if m := re.fullmatch(r"dat[oaie] (.+) in prestito", predicate):
            predicate = 'dato in prestito ' + m[1]
        if m := re.fullmatch(rf"({_LEND}|{_BORROW}|{_RECEIVE})(?: (.+))?", predicate):
            role, loan = _predicate(m[1])
            if m[2] and (bound := re.fullmatch(rf"{_DET}({_THING}) (da|from|a|to) ({_WORD})", m[2])):
                expected = ('a', 'to') if role == 'actor' else ('da', 'from')
                if bound[2] not in expected:
                    return ()
                via = Path('recipient' if role == 'actor' else 'actor', bound[3], loan)
                return (Field(role, item=bound[1], via=via, loan=loan),)
            return _target(role, m[2] or '', previous, loan=loan)
    return ()


_FOCUS = re.compile(
    rf"(?:mi riferisco (?:al |alla |all'|a )|parlo (?:del |della |dell'|di )|i mean (?:the )?)({_THING})"
)
# A preamble may disambiguate a referent. It can never create a new
# location: both versions still need independent evidence in the index.
_LOCATIONS = re.compile(
    rf"(?:prima della (?:rettifica|correzione) e (?:ora|adesso) )?"
    rf"(?:ho|ci sono|abbiamo) (?:due|più) (?:posti|luoghi|posizioni|ubicazioni)(?: divers[ei])? per ({_NP})"
)
_VERSION = re.compile(
    r"qual(?:e| è| era) (?:quell[oa] )?(?:(?P<current>giust[oa]|attuale|corrett[oa])|"
    r"prima|precedente|(?:ti )?avevo (?:detto|indicat[oa]|scritt[oa]))"
)


_ANY_OWNER = re.compile(
    rf"(?:({_WORD}) possiede (?:qualcosa|(?:almeno )?un[oa] (?:di questi|di queste|dei due|delle due)(?: {_WORD})?)"
    rf"|does ({_WORD}) own (?:anything|(?:any|either) of (?:them|these|the two)(?: {_WORD})?))"
)


_WHEN = re.compile(
    rf"(quando|(?:in |di )?(?:che|quale) giorno|when did|(?:on )?what day did) "
    rf"({_WORD}) (?:ha )?({_LEND}|{_RECEIVE}|{_BORROW}) {_DET}({_THING})"
)


_CERTAINTY = re.compile(
    r"^(?:(?:sappiamo|sai|si sa|ricordi)(?: (?:già|davvero|con certezza|di sicuro))?|"
    r"(?:do (?:we|you) know|can (?:we|you) (?:tell|confirm))(?: for (?:sure|certain))?) "
)
_DIRECTION = re.compile(
    rf"(?P<lead>did |è stat[oa] )?(?P<subject>{_WORD}) "
    rf"(?P<verb>lend|borrow|ha prestat[oa]|a prestare|ha pres[oa] in prestito) "
    rf"(?:(?:{_DET})(?P<item>{_THING})|anything|something|qualcosa) "
    rf"(?P<prep>to|from|a|da) (?P<object>{_WORD})"
)


def claim(q):
    """Map active and inverse questions to the same directed relation."""
    if not q.endswith('?') or len(q) > 300 or _UNSUPPORTED.search(q) or _WHO.match(q):
        return None
    m = _DIRECTION.fullmatch(q[:-1])
    if not m or m['subject'] == m['object']:
        return None
    if bool(m['lead'] and m['lead'].startswith('è ')) != (m['verb'] == 'a prestare'):
        return None
    en = m['lead'] == 'did '
    inverse = m['verb'] == 'borrow' or 'in prestito' in m['verb']
    if en != (m['verb'] in ('lend', 'borrow')) or m['prep'] != (
        ('from' if inverse else 'to') if en else ('da' if inverse else 'a')
    ):
        return None
    a, b = m['subject'], m['object']
    return Claim(en, b if inverse else a, m['item'] or '', a if inverse else b)


def read(q):
    if len(q) > 300 or not q.endswith('?'):
        return None
    body = q[:-1].removeprefix('e ').removeprefix('and ')
    body = _CERTAINTY.sub('', body)
    if when := _WHEN.fullmatch(body):
        role, loan = _predicate(when[3])
        return Reading(when[1].endswith('did'), (Field('when', when[4], Path(role, when[2], loan)),))
    if 'possiede' in body or ' own ' in body:
        if check := _ANY_OWNER.fullmatch(body):
            return Reading(bool(check[2]), (Field('inventory', via=Path('owner', check[1] or check[2])),))
    if body.startswith("cos'ha "):
        body = 'cosa ha ' + body[7:]
    if not candidate(body):
        return None
    english = bool(re.search(r"\b(?:who|what|which|where|whom)\b", body))
    topic = None
    locations = False
    if '. ' in body:
        context, body = body.split('. ', 1)
        if match := _FOCUS.fullmatch(context):
            topic = Field('', match[1])
        elif match := _LOCATIONS.fullmatch(context):
            topic = Field('place', _ARTICLE.sub('', match[1]))
            locations = True
        else:
            return None
    # Split only between predicates. A conjunction inside the argument
    # list distributes the same predicate over every named object.
    if front := _FRONT.fullmatch(body):
        body = front[2] + ' ' + front[1]
    clauses = []
    for part in _JOIN.split(body):
        if clauses and not (candidate(part) or re.match(rf"(?:{_LEND}|{_RECEIVE}|{_BORROW})\b", part)):
            clauses[-1] += (' and ' if english else ' e ') + part
        else:
            clauses.append(part)
    fields = []
    previous = topic
    for part in clauses:
        if locations and (version := _VERSION.fullmatch(part)):
            args = (Field('place', topic.item, past='' if version['current'] else 'revision'),)
        else:
            args = tuple(_clause(part, previous))
        if not args or len(fields) + len(args) > 4:
            return None
        # A singular pronoun cannot pick the last item in a list.
        previous = args[0] if len(args) == 1 else None
        fields.extend(args)
    return Reading(english, tuple(fields))


# Canonicalize direction on input as well as on questions. A borrower is
# never promoted to lender or owner. Preserve the actual words as evidence.
_FROM = re.compile(
    rf"({_NAME}) (ha pres[oa] in prestito|si è fatt[oa] prestare|borrowed) {_ART}({_THING}) (da|from) ({_NAME})"
)
_TO = re.compile(
    rf"({_NAME}) ha dato (?:in prestito {_ART}({_THING})|{_ART}({_THING}) in prestito) a ({_NAME})"
)
_BY = re.compile(rf"(?i:{_ART})({_THING}) (è stat[oa] prestat[oa] da|was lent by) ({_NAME}) (a|to) ({_NAME})")


def loan_event(clause, identity):
    if match := _FROM.fullmatch(clause):
        receiver, verb, item, prep, actor = match.groups()
        english = verb == 'borrowed'
        if english != (prep == 'from'):
            return None
    elif match := _BY.fullmatch(clause):
        item, verb, actor, prep, receiver = match.groups()
        english = verb == 'was lent by'
        if english != (prep == 'to'):
            return None
    elif match := _TO.fullmatch(clause):
        actor, item, receiver = match[1], match[2] or match[3], match[4]
        english = False
    else:
        return None
    if not (identity(actor) and identity(receiver)) or re.search(
        r'\b(?:non|not|or|and|e|o|if|se|che)\b', item
    ):
        return None
    return Event(
        clause, actor, 'lent' if english else 'prestato', item, receiver, 'recipient', 'reported', english
    )
