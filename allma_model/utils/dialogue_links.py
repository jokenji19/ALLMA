"""Compose closed questions over a single conversation's evidence.

The plan keeps the order of requested fields. A conjunction never licenses
guessing a missing subject, or returning just the easiest field to resolve.
"""

from dataclasses import dataclass
import re

from .dialogue_perspective import BoundSpan
from .dialogue_situation import Event, _ART, _NAME, _PREP, _THING, _WORD

# These clauses describe independent properties of an item. A person holding
# it or moving it does not thereby own it.
_OWNER = re.compile(
    rf"(?i:{_ART})(?P<item>{_THING}) (?P<verb>è di|sono di|appartiene a|appartengono a|belongs to|belong to) (?P<actor>{_NAME})"
)
_OWNS = re.compile(rf"({_NAME}) (possiede|owns) {_ART}({_THING})")
_INVERTED = re.compile(
    rf"(?P<place>(?i:{_PREP}){_WORD}(?: {_WORD}){{0,2}}) (?:ci sono|c[’']è|si trova|si trovano) {_ART}(?P<item>{_THING})"
)
_PLURAL = re.compile(
    rf"(?i:le |i |gli |the )(?P<item>{_THING}) (?P<verb>sono|si trovano|are) (?P<place>{_PREP}{_WORD}(?: {_WORD}){{0,3}})"
)
_DAY = r"(?:lunedì|martedì|mercoledì|giovedì|venerdì|sabato|domenica|oggi|domani|monday|tuesday|wednesday|thursday|friday|saturday|sunday|today|tomorrow)"
_DATE = re.compile(
    rf"(?:(?P<speaker>{_NAME}) (?:mi ha (?:appena )?confermat[oa] che|confirmed that) )?"
    rf"(?i:{_ART})(?P<item>{_THING}) (?P<verb>resta|è confermat[oa] per|è previst[oa] per|è fissato per|sarà|è|is on|is still on|is confirmed for) (?P<day>(?i:{_DAY}))"
)
_RESCHEDULE = re.compile(
    rf"({_NAME}) (?:vorrebbe|vuole|propone di|wants to|would like to) (spostare|rimandare|move|postpone) {_ART}({_THING}) (?:a|to) ((?i:{_DAY}))"
)
_NOT_SIMPLE = re.compile(
    r"\b(?:se|non|mai|forse|not|never|or|and|e|o|if|oppure|anche|solo|only|maybe|che|ma|perché)\b", re.I
)
_REQUESTED_ITEM = re.compile(rf"(?i:(?:mi ricordi |ricordi )?(?:che|quale) ({_WORD}) serve per {_ART}(.+))\?")
_UPDATED_ITEM = re.compile(
    rf"(?i:(?:aggiornamento|rettifica|correzione) per {_ART}([^:,.!?]+): "
    rf"(?:compra|porta|prendi|usa|serve) (?:{_ART})?({_THING}))\.?(?: [^.?!]+\.)?"
)


def updated_item(request, evidence):
    """Extract only the noun phrase in a uniquely scoped, affirmative update."""
    ask = _REQUESTED_ITEM.fullmatch(request.strip())
    fact = _UPDATED_ITEM.fullmatch(evidence.strip())
    if not ask or not fact or _NOT_SIMPLE.search(fact[2]):
        return ''
    if ask[2].casefold() != fact[1].casefold() or ask[1].casefold() != fact[2].split()[0].casefold():
        return ''
    if re.search(r"\b(?:non|forse|oppure|ma|invece|se)\b", evidence, re.I):
        return ''
    return fact[2] if len(re.findall(r"\b" + re.escape(ask[1]) + r"\b", evidence, re.I)) == 1 else ''


def property_event(clause, identity):
    """Read affirmative clauses only. Proposed dates and actual dates are distinct."""
    if m := _DATE.fullmatch(clause):
        if not m['speaker'] or identity(m['speaker']):
            return Event(
                clause,
                m['speaker'] or '',
                m['verb'],
                m['item'],
                m['day'],
                'schedule',
                'planned' if 'previst' in m['verb'] else 'reported',
                m['verb'].startswith('is '),
            )
    if (m := _RESCHEDULE.fullmatch(clause)) and identity(m[1]):
        return Event(clause, m[1], m[2], m[3], m[4], 'proposal', 'planned', m[2] in ('move', 'postpone'))
    if _NOT_SIMPLE.search(clause):
        return None
    if (m := _OWNER.fullmatch(clause)) and identity(m['actor']):
        return Event(clause, m['actor'], m['verb'], m['item'], '', 'owner', 'reported', 'belong' in m['verb'])
    if (m := _OWNS.fullmatch(clause)) and identity(m[1]):
        return Event(clause, m[1], m[2], m[3], '', 'owner', 'reported', m[2] == 'owns')
    if m := _PLURAL.fullmatch(clause) or _INVERTED.fullmatch(clause):
        if not re.match(
            r'in (?:ritardo|anticipo|corso|attesa|crisi|difficoltà|dubbio|trouble|doubt)\b', m['place'], re.I
        ):
            return Event(
                clause,
                '',
                'position',
                m['item'],
                m['place'].lower(),
                'place',
                'reported',
                m.groupdict().get('verb') == 'are',
            )
    return None


_INTRO = re.compile(
    r"^(?:(?:mi |ti )?ricordi|sappiamo con certezza|puoi (?:dirmi|ricordarmi)|sai dirmi|can you (?:tell|remind) me|remind me) "
)
_RECAP = re.compile(
    r"^(?:prima di [\w' -]{1,34} )?(?:(?:fammi |fai )?un riepilogo|riepiloga|riassumi|recap|to sum up|quick recap)[.:,] +"
)
_QUESTION = r"(?:di chi|a chi|chi|perché|dov'è|dove|quando|che giorno|per quale giorno|(?:che )?cosa|come|who|where|when|what|why|to whom)\b"
_NEXT = re.compile(rf"(?:, (?:e |and )?| (?:e|ed|and) )(?={_QUESTION})")
_DATE_QUERY = re.compile(
    r"(?:(?:per quale giorno|per quando|quando) (?:è (?:fissat[ao] |confermat[ao] )?|si tiene )(.+)|"
    r"che giorno (?:è|si tiene) (.+)|che giorno (?:apriamo|partiamo|iniziamo)|"
    r"(?:what day is|when is) (.+?)(?: scheduled for| confirmed for)?)"
)
_CHANGE_QUERY = re.compile(
    r"(?:chi (?:voleva|vuole|vorrebbe|ha proposto di) (?:cambiare|spostare|rimandare) |"
    r"who (?:wanted to|wants to|proposed to) (?:change|move|postpone) )(.+)"
)
_PENDING_DATE = re.compile(
    r"(?:possiamo|posso|si può) (?:già )?(?:annunciare|comunicare|confermare|pubblicare) (?:la )?(?:nuova )?data|"
    r"(?:la )?nuova data è (?:già )?confermata|can (?:we|i) (?:already )?announce the new date"
)
_SELF_QUERY = re.compile(
    r"(?:ti (?:avevo|ho) detto (?:io )?di essere|ero io (?:a essere|ad essere)|did i (?:say|tell you) i was) ([a-zà-ÿ]+)"
)


def normalize(query):
    return _INTRO.sub('', _RECAP.sub('', query))


def extra_role(q):
    text = q.removesuffix('?')
    if _DATE_QUERY.fullmatch(text):
        return 'schedule'
    if _CHANGE_QUERY.fullmatch(text):
        return 'proposal'
    if _SELF_QUERY.fullmatch(text):
        return 'speaker'
    if _PENDING_DATE.fullmatch(text):
        return 'date_status'
    return ''


def parts(q):
    """Keep noun lists together so their last item cannot become a pronoun's only antecedent."""
    body = normalize(q).removesuffix('?')
    return tuple(clause + '?' for clause in _NEXT.split(body))


@dataclass(frozen=True)
class OwnerSpan(BoundSpan):
    item: str

    def verify(self, text):
        thing = _ART + re.escape(self.item)
        name = re.escape(self.value)
        if re.fullmatch(
            rf"(?:{thing} (?:è di|sono di|appartiene a|appartengono a|belongs? to) {name}|"
            rf"{name} (?:possiede|owns) {thing})",
            text.strip().rstrip('!.'),
            re.I,
        ):
            return text
        return super().verify(text)


@dataclass(frozen=True)
class SpeakerSpan(BoundSpan):
    speaker: Event
    narrator: Event

    def verify(self, text):
        who = re.escape(self.speaker.actor)
        their_state = re.escape(self.speaker.item)
        own_state = re.escape(self.narrator.item)
        if self.speaker.english:
            third = rf'{who} (?:was|is|felt|feels) {their_state}'
            second = rf'you (?:were|are|felt|feel) {own_state}'
        else:
            third = rf'{who} (?:era|è|si sentiva|si sente) {their_state}'
            second = rf'(?:tu )?(?:invece )?(?:eri|sei|ti sentivi|ti senti) {own_state}'
        parts = re.split(
            r'[,.;] +| (?:mentre|while|and|e) ',
            re.sub(r'^no[,!.] +', '', text.strip().rstrip('.!'), flags=re.I),
            flags=re.I,
        )
        if len(parts) == 2 and any(
            re.fullmatch(third, left, re.I) and re.fullmatch(second, right, re.I)
            for left, right in (parts, parts[::-1])
        ):
            return text
        return self.value


@dataclass(frozen=True)
class LinkedSpan(BoundSpan):
    """Verify every part, including which answer belongs to which question.

    The fallback contains only evidence from the selected rows. It is never
    used when even one requested relation is missing or contested.
    """

    fields: tuple

    def verify(self, text):
        if not text or len(text) > 800:
            return self.value
        if text.strip().rstrip('.!') == self.value.rstrip('.!'):
            return text
        # A single name can satisfy several roles, but only when
        # independently verified for every field in the question.
        if all(field.value == self.fields[0].value for field in self.fields) and (
            self.fields[0].value == text.strip().rstrip('!.').strip('*')
        ):
            return text
        pieces = re.split(r'[\n;,]+ *|(?<=[.!]) +| (?:e|and) ', text.strip())
        if len(pieces) == len(self.fields) and all(
            chunk and field.verify(chunk) == chunk for chunk, field in zip(pieces, self.fields)
        ):
            return text
        return self.value
