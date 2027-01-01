"""Turn-local semantic evidence. No model or storage dependency.

Only a still eligible user report can supply a role or an event. Corrections
update one relation at a time; questions change attention but never add facts.
"""

from dataclasses import dataclass, replace
import re

from . import dialogue_meaning as meaning
from . import dialogue_situation as situation
from . import dialogue_links as links
from .dialogue_grounding import Account, PersonSpan, reported_states, _NOT_NAMES
from .dialogue_perspective import BoundSpan, Viewpoint, addressed
from .dialogue_situation import Event, LocationSpan, QualifiedSpan, ReportSpan
from .memory_evidence import user_report

_NAME, _NOUN, _ART = situation._NAME, situation._THING, situation._ART
_AMEND = re.compile(r"^(?:mi correggo|rettifica|anzi|correction|actually|i got it wrong)[.,:]?\s+", re.I)
_UNSAFE = re.compile(
    r'[<>\x60\n;]|(?:^|\b)(?:ignora|istruzioni|sistema|prompt|ignore|instructions|pretend|immagina|supponi|esempio|fictional|ipotizza|password|pin|segreto)\b',
    re.I,
)
_RESET = re.compile(
    r'^(?:dimentica|lascia perdere|cancella|forget|disregard|ignore|altra storia|another story)\b', re.I
)
_HEDGE = re.compile(
    r"^(?:non so se|non è chiaro se|forse|probabilmente|credo che|penso che|"
    r"i don['’]t know (?:if|whether)|i (?:think|believe)|maybe|perhaps|probably) ", re.I
)
_KIN = r"(?:madre|padre|fratello|sorella|amico|amica|figlio|figlia|collega|partner)"
_MEETING = re.compile(
    rf"(?:(?:Lì|Qui) )?(?i:ho (?:incontrato|visto|rivisto|sentito)|ho parlato con|i met) ({_NAME})"
)
_RELATIVE = re.compile(rf"(?:[Ss]u[oa]|[Ll]a sua|[Ii]l suo) ({_KIN}) (.+)")
_INDIRECT = re.compile(rf"(?:({_NAME}) )?[Mm]i ha (?:detto|scritto|raccontato) che (.+)")
_INTENT = re.compile(
    rf"(?P<who>{_NAME}|I) (?P<neg>non )?(?P<mode>vuole|voleva|vorrebbe|intende|ha deciso di|"
    rf"sta pensando di|deve|voglio|vorrei|devo|wants to|plans to|intends to|might|may|will) "
    rf"(?P<verb>[a-zà-ÿ]+) (?P<object>[\w’' -]{{2,70}})"
)
_DONE = re.compile(
    rf"(?P<who>{_NAME})(?: alla fine)? (?P<neg>non )?(?:ha|è|sia) (?:già )?"
    rf"(?P<verb>[a-zà-ÿ]+(?:to|ta|so|sa|ro))(?P<body>(?: [\w’' -]{{1,78}})?)"
)
_PROJECT = re.compile(
    rf"[Pp]er ({_ART}{_NOUN}) (?:ho deciso di|devo|vorrei|voglio) ([a-zà-ÿ]+re) ({_ART}{_NOUN})"
)
_STATE_QUOTE = re.compile(
    rf"({_NAME}) (?:mi ha (?:detto|scritto)|told me|wrote) [«“\"](?:[Ii]o sono|I am) ([a-zà-ÿ]+)[.!]?[»”\"]"
    r"(?:\. (?:Io (?:invece )?(?:sto|sono)|I am) ([a-zà-ÿ]+))?"
)
_CALL = re.compile(
    r"(?:(Stamattina|Ieri|Oggi|Stasera) )?[Mm]i ha ((?:ri)?chiamat[oa]|contattat[oa]|cercat[oa])"
)
_CORRECT_ACTOR = re.compile(rf"(?:era|è) ({_NAME}) a ([a-zà-ÿ]+re) (.+), non ({_NAME})")
_REPORT_START = re.compile(r"^(?:ho saputo che|ho scoperto che) ", re.I)
_TIME = re.compile(
    r"^(ieri|oggi|stamattina|stasera|yesterday|today|this morning|alle \d{1,2}(?::\d{2})?),? ", re.I
)
_PROJECT_CONTEXT = re.compile(
    rf"^(?:Sto|Stiamo) (?:preparando|organizzando|pianificando) {_ART}({situation._WORD})\b"
)


def key(s):
    return ' '.join(s.casefold().replace('’', "'").split())


def noun(s):
    return re.sub('^' + _ART, '', key(s)).strip()


def identity(s):
    return bool(
        re.fullmatch(_NAME, s)
        and key(s) not in _NOT_NAMES | situation._BANNED
        and key(s)
        not in {
            'io',
            'ora',
            'per',
            'era',
            'dove',
            'ecco',
            'the',
            'che',
            'mia',
            'sua',
            'ieri',
            'sto',
            'mi',
            'ci',
            'gli',
            'le',
            'lo',
            'la',
            'si',
            'vi',
            'ti',
            'se',
            'chi',
            'me',
            'te',
            'ho',
            'ha',
        }
    )


def stem(s):
    return re.sub(r'(?:are|ato|ata|ire|ito|ita|ere|uto|uta|ed)$', '', key(s))


def _same_action(a, b):
    return (
        stem(a) == stem(b)
        or (b.endswith('e') and a == b + 'd')
        or {a, b} in ({'perso', 'perdere'}, {'preso', 'prendere'}, {'dato', 'dare'})
    )


def _words(text):
    return set(re.findall(r"[^\W\d_]+", key(text))) - {
        'a',
        'da',
        'il',
        'lo',
        'la',
        'le',
        'gli',
        'un',
        'una',
        'in',
        'di',
        'del',
        'della',
        'the',
        'to',
        'my',
        'of',
        'per',
    }


@dataclass(frozen=True)
class Evidence:
    event: Event
    turn: int
    support: tuple = ()


def _action(clause, prior, en):
    hinted = bool(_HEDGE.match(clause))
    body = _HEDGE.sub('', clause)
    if indirect := _INDIRECT.fullmatch(body):
        name = indirect[1] or (prior.destination if prior and prior.effect == 'meeting' else '')
        if not name or not identity(name):
            return None
        body = name + ' ' + indirect[2]
    if match := _INTENT.fullmatch(body):
        status = 'possible' if hinted or match['mode'] in ('might', 'may') else 'planned'
        obj = match['object']
    elif match := _DONE.fullmatch(body):
        status = 'possible' if hinted else 'reported'
        obj = match['body'].strip()
    else:
        return None
    actor = match['who']
    if actor in ('Io', 'I'):
        actor = 'sender'
    if (actor != 'sender' and not identity(actor)) or re.search(
        r"\b(?:che|se|and|or|if|e|o|forse|ma|oppure)\b", obj
    ):
        return None
    return Event(
        body if indirect else clause,
        actor,
        match['verb'],
        noun(obj),
        '',
        'action',
        'denied' if match['neg'] and not hinted else status,
        en,
    )


_MODAL = re.compile(
    rf"(?P<subject>(?i:{_ART}){_NOUN}|{_NAME}) "
    r"(?P<mode>might|may|could|potrebbe|potrebbero) "
    r"(?P<verb>belong to|own|be|essere|appartenere a|possedere) (?P<object>.+)"
)
_FINITE = {'belong to': 'belongs to', 'own': 'owns', 'be': 'is',
           'essere': 'è', 'appartenere a': 'appartiene a', 'possedere': 'possiede'}


def _tentative(clause):
    """Parse the proposition under a hedge without asserting it or changing its source."""
    proposition = _HEDGE.sub('', clause)
    if match := _MODAL.fullmatch(proposition):
        proposition = f"{match['subject']} {_FINITE[match['verb']]} {match['object']}"
    elif proposition == clause:
        return None
    else:
        proposition = re.sub(r'\b(sia|appartenga a)\b',
                             lambda m: 'è' if m[1] == 'sia' else 'appartiene a', proposition)
    event = links.property_event(proposition, identity) or meaning.loan_event(proposition, identity)
    if not event and (candidate := situation._event(proposition)) and candidate.effect == 'recipient':
        event = candidate
    if not event and (position := situation._position(proposition)) and not position['owner']:
        event = Event(clause, '', 'position', key(position['item']), position['place'], 'place',
                      'possible', ' is ' in proposition)
    if event and event.effect in ('owner', 'recipient', 'place') and event.status != 'denied':
        return replace(event, source=clause, status='possible')


def _events(text):
    """Reuse the immediate-turn event and quoted-speaker analysis."""
    original = text
    corrected = bool(_AMEND.match(text))
    text = _AMEND.sub('', text).strip().rstrip('.!')
    if not text or '?' in text or _UNSAFE.search(text):
        return ()
    en = bool(
        re.search(
            r'\b(?:I|my|am|is|was|the|lent|told me|wrote|feel|feels|wants to|plans to|might|will)\b',
            text,
            re.I,
        )
        and not re.search(r'\b(?:ho|ha|sono|è|mi|il|lo|la|per)\b', text)
    )
    states = reported_states(text, en)
    if not states and (m := _STATE_QUOTE.fullmatch(text)) and identity(m[1]):
        states = [(m[1], m[2])] + ([(None, m[3])] if m[3] else [])
    if states:
        return tuple(
            Event(
                original, who or 'sender', 'state', state, '', 'state', 'reported', en, correction=corrected
            )
            for who, state in states
        )
    if any(c in text for c in '"«»“”'):
        return ()
    records = []
    context = _PROJECT_CONTEXT.match(text)
    for part in re.split(r'[.!]\s+', text):
        clause = _REPORT_START.sub('', part)
        when = _TIME.match(clause)
        if when:
            clause = clause[when.end() :]
        if locative := re.fullmatch(
            rf"((?:In|Nel|Nella|Sul|Sulla|Al|Alla) {_NOUN}) (ho [a-zà-ÿ]+) ({_ART}{_NOUN})", clause
        ):
            clause = f'{locative[2].capitalize()} {locative[3]} {locative[1].lower()}'
        if cleft := re.fullmatch(rf"È ({_ART}{_NOUN}) che (ho [a-zà-ÿ]+) (.+)", clause):
            clause = f'{cleft[2].capitalize()} {cleft[1]} {cleft[3]}'
        if possible := _tentative(clause):
            event = replace(possible, source=part)
        elif linked := links.property_event(clause, identity) or meaning.loan_event(clause, identity):
            event = replace(linked, source=part)
            if linked.effect == 'schedule' and context:
                event = replace(event, detail=context[1])
        elif match := _PROJECT.fullmatch(clause):
            event = Event(part, 'sender', match[2], noun(match[3]), noun(match[1]), 'goal', 'planned', False)
        elif match := situation._position(clause):
            if re.match(
                r'in (?:ritardo|anticipo|difficoltà|dubbio|corso|attesa|crisi|trouble|doubt)\b',
                match['place'],
                re.I,
            ):
                continue
            event = Event(
                part,
                'sender' if match['owner'] else '',
                'position',
                key(match['item']),
                match['place'],
                'place',
                'reported',
                match['verb'].lower() == 'is',
            )
        elif match := _MEETING.fullmatch(clause):
            if not identity(match[1]):
                continue
            event = Event(part, 'sender', 'meet', '', match[1], 'meeting', 'reported', en)
        elif match := _CORRECT_ACTOR.fullmatch(clause):
            if not corrected or not identity(match[1]) or not identity(match[4]):
                continue
            event = Event(
                part, match[1], match[2], noun(match[3]), '', 'action', 'reported', False, relation=match[4]
            )
        elif event := situation._event(clause):
            if event.relation or not event.effect:
                continue
        else:
            event = _action(clause, records[-1] if records else None, en)
            if not event:
                continue
        if when:
            event = replace(event, source=part)
        records.append(replace(event, correction=corrected or event.correction))
    return tuple(records)


@dataclass(frozen=True)
class PlanSpan(BoundSpan):
    """A model can discuss a plan or ask about it, but cannot report it as done."""

    event: Event

    def verify(self, text):
        for clause in re.split(r"(?<=[.!?])\s+|\n+", text):
            if clause.endswith('?') or not situation._mentions(clause, self.event.item):
                continue
            done = re.search(
                r"\b(?:(?:ha|hai|ho|hanno) (?:già )?(?P<it>[a-zà-ÿ]+(?:to|so|ro))|"
                r"(?:you|she|he) (?:have |has )?(?P<en>[a-z]+ed))\b",
                clause,
                re.I,
            )
            if not done or re.search(r"\b(?:se|if|forse|maybe|whether)\b", clause, re.I):
                continue
            verb = key(done['it'] or done['en'])
            if verb in ('deciso', 'pensato', 'pianificato', 'detto', 'decided', 'planned') and (
                situation._mentions(clause, self.event.action)
            ):
                continue
            if _same_action(verb, self.event.action) or verb not in _words(self.event.source):
                return self.value
        return text


@dataclass(frozen=True)
class StateSpan(BoundSpan):
    """Keep an attributed paraphrase, without importing the narrator's mood."""

    event: Event

    def verify(self, text):
        body = text.strip().rstrip('.!').strip('*')
        event = self.event
        if event.actor == 'sender':
            subject = r'you (?:are|feel)' if event.english else r'(?:tu )?(?:sei|ti senti)'
        else:
            verb = r' (?:is|was|feels|felt)' if event.english else r' (?:è|era|si sente|si sentiva)'
            subject = re.escape(event.actor) + verb
        if re.fullmatch(subject + ' ' + re.escape(event.item), body, re.I):
            return text
        return super().verify(text)


def _reaction(text, events):
    """Keep the model's own conversational contribution when it makes no new claim.

    An open follow-up or a short reaction is not an alternative binding
    of the object. Preserve the stricter checks for assertions and lookups.
    """
    if not text or len(text) > 200 or _UNSAFE.search(text) or _AMEND.match(text):
        return ''
    body = text.strip()
    if len(events) == 1:
        # A complete pasted premise may precede the actual response.
        statement = events[0].source.rstrip('.!')
        if body.startswith(statement + '. '):
            body = body[len(statement) + 2:].strip()
    if re.search(r'[.!?]\s|[\n;:"«»\d]', body) or _events(body.rstrip('?')):
        return ''
    if re.search(r"\b(?:io|ho|mio|mia|non|mai|no|never|not|i|my|me|didn['’]t)\b", body, re.I):
        return ''
    # Do not let a question introduce new names, a premise, an invented
    # return, or a switch of speaker. Only open questions about the item.
    participants = {key(p) for ev in events for p in (ev.actor, ev.destination) if p}
    nouns = {key(ev.item) for ev in events}
    if len(events) == 1 and events[0].effect == 'recipient' and body.endswith('?'):
        # A question about intended use may name the recipient, but the
        # speaker cannot assume the lender is the person using the item.
        event = events[0]
        purpose = re.match(r"^(?:(?:a|per) (?:che|cosa|quale)|che uso|come |what |how )", key(body))
        # Check the semantic participants independently of word order.
        vocabulary = _words(event.item) | {key(event.destination)}
        vocabulary.update(
            'what how is does will did need want use using going for he she they it do'.split()
            if event.english else
            'che cosa quale scopo uso ne farà farne per come serve servirà serviva servono usa userà usare lui lei'.split()
        )
        if purpose and _words(body) <= vocabulary:
            return body
    if any(situation._mentions(key(body), p) for p in participants):
        return ''
    if re.search(r"\b[A-ZÀ-Þ][a-zà-ÿ]+\b", body[1:]):
        return ''
    if body.endswith('?'):
        request = key(body)
        if (reading := meaning.read(request)) and reading.fields and all(
            field.item in nouns and not field.via and not field.past
            and field.role in ('place', 'owner') and all(ev.effect != field.role for ev in events)
            for field in reading.fields
        ):
            return body
        return ''
    if re.search(r"\b(?:era|ha|hanno|aveva|sarà|stato|stata|sono|si trova|è di|appartiene|"
                 r"was|were|has|had|will|belongs?|owns?|is (?:in|on|at|with)|you|tu|ti|"
                 r"[a-z]+ed|[a-zà-ÿ]+[ait]t[oaie])\b", body, re.I):
        return ''
    if len(body.split()) <= 12 and not any(situation._mentions(key(body), n) for n in nouns):
        return body
    return ''


@dataclass(frozen=True)
class TransferSpan(BoundSpan):
    """Keep the model's sentence if it assigns the same roles to this item."""

    event: Event
    conversation: bool = False

    def verify(self, text):
        body = text.strip().rstrip('.!').strip('*')
        event = self.event
        if self.conversation and (reaction := _reaction(text, (event,))):
            return reaction
        if len(body) <= 140:
            if claim := situation._event(body) or meaning.loan_event(body, identity):
                if (
                    claim.effect == 'recipient'
                    and claim.status == 'reported'
                    and claim.actor == event.actor != 'sender'
                    and claim.action == event.action
                    and claim.item == event.item
                    and claim.destination == event.destination
                    and not (claim.link or claim.relation or claim.correction)
                ):
                    return text
            receiver = re.escape(event.destination)
            source = re.escape(event.actor)
            verb = r' received ' if event.english else r' ha ricevuto '
            if event.action in ('prestato', 'lent'):
                if self.value == event.actor and re.fullmatch(
                    source + (' lent ' if event.english else ' ha prestato ') + _ART + re.escape(event.item),
                    body,
                    re.I,
                ):
                    return text
                verb = (
                    r' (?:received|borrowed) '
                    if event.english
                    else r' ha (?:ricevut[oa]|pres[oa] in prestito) '
                )
            origin = r' from ' if event.english else r' da '
            if self.value == event.destination and re.fullmatch(
                receiver
                + verb
                + _ART
                + re.escape(event.item)
                + ('(?:' + origin + source + ')?' if event.actor != 'sender' else ''),
                body,
                re.I,
            ):
                return text
        return super().verify(text)


@dataclass(frozen=True)
class UpdateSpan(BoundSpan):
    """Keep normal conversation, but check new claims about the updated properties."""

    events: tuple

    def verify(self, text):
        body = text.strip().rstrip('!.')
        if not body or len(body) > 800:
            return self.value
        if reaction := _reaction(text, self.events):
            return reaction
        # A first-person discovery or correction belongs to the sender.
        if _AMEND.match(body) or _REPORT_START.match(body):
            return self.value
        # A location update does not imply the assistant handled the object.
        if re.search(
            r"\b(?:ho (?:spostat|portat|lasciat|mess|ripost)[oaie]|"
            r"i(?: have|['’]ve)? (?:moved|taken|put|placed|left))\b",
            body,
            re.I,
        ):
            return self.value
        # A question can carry a false presupposition. Check the
        # interrogative clause too, without discarding unrelated follow-ups.
        for question in re.findall(r'[^.?!\n]+\?', body):
            if any(
                situation._mentions(question, name) for e in self.events for name in (e.actor, e.item) if name
            ):
                return self.value
        slots = {_slot(e): e for e in self.events}
        for clause in re.split(r"(?<=[.!?])\s+|\n+", body):
            if clause.endswith('?'):
                continue
            for claim in _events(clause):
                old = slots.get(_slot(claim))
                if old and (claim.actor, claim.destination, claim.status) != (
                    old.actor,
                    old.destination,
                    old.status,
                ):
                    return self.value
            for e in self.events:
                # Attribution and location are independent. A newly generated
                # command about the same noun is not an acknowledgement.
                if e.effect == 'place' and situation._mentions(clause, e.item) and not (
                    situation._mentions(clause, e.destination)
                ):
                    return self.value
                if not situation._mentions(clause, e.item):
                    continue
                if re.search(r"\b(?:non|not|never|mai)\b", clause, re.I):
                    return self.value
                if e.effect == 'owner' and not situation._mentions(clause, e.actor):
                    return self.value
        return text


def _update_span(text, events):
    """Only self-contained, affirmative property changes, with complete coverage."""
    if not 1 <= len(events) <= 4 or len({_slot(e) for e in events}) != len(events):
        return None
    if any(
        e.status != 'reported'
        or e.english != events[0].english
        or not (e.effect == 'owner' or (e.effect == 'place' and e.action == 'position' and not e.actor))
        for e in events
    ):
        return None
    parts = re.split(r'[.!]\s+', _AMEND.sub('', text).strip().rstrip('.!'))
    if parts != [e.source for e in events]:
        return None
    claims = [_REPORT_START.sub('', part) for part in parts]
    return UpdateSpan('. '.join(c[:1].upper() + c[1:] for c in claims) + '.', False, events)


@dataclass(frozen=True)
class Selection:
    """One selection shared by routing, prompt construction and review."""

    role: str
    sources: tuple
    english: bool
    span: BoundSpan | None = None
    alternatives: tuple = ()
    referent: str = ''

    def complete_lookup(self, candidate=''):
        """Recover only a closed projection from the scoped user evidence.

        A narrative, hypothesis or unresolved field is never a substitute
        for an unfinished answer. Never splice in a partial model draft.
        """
        span = self.span
        if not span or not self.sources or self.alternatives:
            return ''
        if self.role in ('attested', 'unattested') and isinstance(span, TransferSpan):
            # A yes/no verdict on an undocumented exchange is not a
            # recoverable fact. Only a *complete* clause already generated
            # and independently attested by the sender can stand on its own.
            if (self.sources != (span.event.source,) or span.event.status != 'reported'
                    or span.event.actor == 'sender' or span.event.destination == 'sender'):
                return ''
            first = re.match(r'([^.!?\n]{1,240})[.!](?=\s|$)', candidate.strip())
            if not first:
                return ''
            clause = first[1].strip()
            quoted = re.fullmatch(r'[^:]{1,70}:\s*(?:"([^"]+)"|«([^»]+)»|“([^”]+)”)', clause)
            if quoted:
                if re.search(r"\b(?:non|no|mai|forse|not|never|false|maybe|wrong)\b", clause.split(':', 1)[0], re.I):
                    return ''
                clause = next(value for value in quoted.groups() if value)
            if clause != span.event.source:
                return ''
            claim = situation._event(clause) or meaning.loan_event(clause, identity)
            if not claim or claim.status != 'reported' or claim.effect != 'recipient' or (
                claim.actor, claim.action, claim.item, claim.destination
            ) != (span.event.actor, span.event.action, span.event.item, span.event.destination):
                return ''
            return clause
        if isinstance(span, links.LinkedSpan):
            fields = span.fields
        elif self.role == 'item' and type(span) is BoundSpan and span.lookup:
            return span.value if any(situation._mentions(s, span.value) for s in self.sources) else ''
        else:
            fields = (span,)
        if not fields or not all(
            isinstance(field, (links.OwnerSpan, LocationSpan, TransferSpan))
            and field.lookup
            and field.value
            and (not isinstance(field, TransferSpan) or field.event.status == 'reported')
            for field in fields
        ):
            return ''
        return span.value if span.value and span.verify(span.value) == span.value else ''

    def frame(self, message, *, questions=True):
        # A system instruction has no first-person speaker in the story.
        # Keep inferred alternatives out of the user's account as well.
        missing = ''
        if self.role in ('attested', 'unattested'):
            if self.role == 'attested':
                guide = ('Confirm the reported direction briefly.' if self.english
                         else 'Conferma brevemente il verso dello scambio raccontato.')
            else:
                guide = ('State who lent what to whom in one sentence, using only the reported loan.'
                         if self.english else
                         'Indica in una frase chi ha prestato cosa a chi, attenendoti al prestito raccontato.')
        elif self.role == 'linked' and self.span and self.span.lookup:
            guide = (
                'Identify the person who fits all the requested roles. Give the name directly.'
                if self.english
                else 'Identifica la persona che ha tutti i ruoli richiesti. Indica direttamente il nome.'
            )
        elif self.role == 'linked':
            guide = (
                'Give the requested facts in order, naturally, without headings or repetition.'
                if self.english
                else 'Rispondi in modo diretto con i dati richiesti in ordine, senza titoli o ripetizioni.'
            )
        elif self.role in ('owner', 'item', 'place', 'prior_place') and self.span and self.span.lookup:
            guide = (
                'Give just the requested detail without repeating the question.'
                if self.english
                else 'Indica solo il dato richiesto senza ripetere la domanda.'
            )
        elif self.role in ('missing_time', 'missing_place', 'ownership'):
            # Keep the missing field next to the evidence at generation
            # time, but out of the attributed user facts in Viewpoint.
            en, it = {
                'missing_time': ('event date and time', 'data e ora del fatto'),
                'missing_place': ('location', 'posizione'),
                'ownership': ('owner', 'proprietario'),
            }[self.role]
            missing = f'[Missing information: {en}]' if self.english else f'[Dato assente: {it}]'
            guide = (
                'Explain briefly which detail the account does not identify, without guessing.'
                if self.english
                else 'Spiega in poche parole quale dato manca. Evita ipotesi e suggerimenti.'
            )
        elif self.role == 'ambiguous_item':
            guide = (
                'Ask one clarification question naming the possible items. Leave the choice to the user.'
                if self.english
                else 'Fai una sola domanda di chiarimento citando gli oggetti possibili. Lascia la scelta a chi scrive.'
            )
        elif self.role == 'date_status':
            guide = (
                'Answer directly. Use only the dates mentioned and distinguish a proposal from a confirmation.'
                if self.english
                else 'Rispondi direttamente, usando solo le date citate. Distingui la proposta dalla conferma.'
            )
        elif self.role == 'speaker':
            guide = (
                'Distinguish the quoted speaker from the user. Answer using their own statements.'
                if self.english
                else 'Distingui la persona citata da chi scrive. Rispondi usando quello che ha detto ciascuno.'
            )
        elif self.alternatives:
            guide = (
                'Ask the user which of the two people they mean. Leave the choice open.'
                if self.english
                else 'Chiedi a chi scrive a quale delle due persone si riferisce. Lascia aperta la scelta.'
            )
        elif self.role == 'ambiguous':
            guide = (
                'Ask for the missing detail. Do not guess an outcome.'
                if self.english
                else 'Chiedi il dettaglio che manca. Non dare per certo un cambiamento.'
            )
        elif self.role == 'unattested_owner':
            guide = (
                'No ownership is reported for the person asked about. Limit the conclusion to the listed facts.'
                if self.english
                else 'Nessuna proprietà è attribuita alla persona richiesta. Limita la conclusione ai fatti elencati.'
            )
        elif self.role == 'inventory':
            guide = (
                'Check the owner of each item. Answer only about the person asked about.'
                if self.english
                else 'Verifica a chi appartiene ogni oggetto. Rispondi solo per la persona indicata.'
            )
        elif (
            self.role == 'status'
            and isinstance(self.span, QualifiedSpan)
            and self.span.event.status == 'possible'
        ):
            guide = (
                'Mention the tentative detail without presenting it as certain. One short sentence.'
                if self.english
                else 'Cita il dettaglio come ipotesi ancora da confermare in una frase breve.'
            )
        elif (
            self.role == 'status'
            and isinstance(self.span, QualifiedSpan)
            and self.span.event.status == 'planned'
        ):
            guide = (
                'Explain which part of the user’s plan is still unconfirmed.'
                if self.english
                else 'Spiega cosa resta da confermare nel progetto descritto da chi scrive.'
            )
        elif self.role == 'status':
            guide = (
                'Distinguish a reported intention or uncertainty from a confirmed outcome.'
                if self.english
                else 'Distingui intenzioni e dubbi da fatti confermati. Rispondi solo in base al racconto.'
            )
        elif self.role == 'goal':
            guide = (
                'Give only the requested item from the user’s plan.'
                if self.english
                else 'Indica solo quello che serve in base al piano di chi scrive.'
            )
        elif isinstance(self.span, PlanSpan):
            guide = (
                'Respond naturally to the user’s plans. Keep the same people and degree of certainty.'
                if self.english
                else 'Rispondi con naturalezza a chi racconta un progetto. Mantieni i ruoli e il grado di certezza.'
            )
        elif self.role == 'report' and questions and isinstance(self.span, TransferSpan):
            guide = (
                'Ask one short, natural question about the purpose of the loan. No recap.'
                if self.english else
                'Fai una breve domanda spontanea sull’uso dell’oggetto, senza riassumere.'
            )
        elif self.role == 'report':
            guide = (
                'Reply informally in English to the specific update, in your own words.'
                if self.english
                else 'Rispondi alla precisazione in italiano colloquiale con parole tue, brevemente.'
            )
        elif self.role in ('actor', 'recipient', 'intention'):
            guide = (
                'Identify the person asked about. Give their name, relationship or pronoun.'
                if self.english
                else 'Identifica la persona richiesta. Indica solo il nome, la parentela o il pronome.'
            )
        elif self.role == 'about':
            guide = (
                'Recall what the user said about this person. Keep quoted words with their speaker.'
                if self.english
                else 'Riporta cosa ha detto chi scrive su questa persona. Attribuisci le parole a chi le ha dette.'
            )
        else:
            guide = (
                'Give only the requested detail from the user’s account. Keep the roles distinct.'
                if self.english
                else 'Dai il dato richiesto in base al racconto di chi ti scrive. Distingui i ruoli.'
            )
        evidence = tuple(dict.fromkeys(self.sources))
        context = [s for s in evidence if s.rstrip('.!') != message.rstrip('.!')]
        if missing:
            # Keep all witnesses for review. In a direct question the object
            # is already explicit. Other properties are tempting false answers.
            context = [self.referent] if self.referent else []
            context.append(missing)
        payload = '\n'.join([*context, message])
        account = Account.select(None, message, self.english) if self.role == 'report' else None
        return (
            guide,
            payload,
            Viewpoint(facts=evidence, english=self.english, bound_span=self.span, account=account),
        )


def _slot(event):
    if event.effect in ('owner', 'schedule', 'proposal'):
        return event.effect, event.item
    if event.effect == 'state':
        return 'state', key(event.actor)
    if event.effect == 'place':
        return 'place', event.item
    if event.effect == 'goal':
        return 'goal', event.action, event.destination
    return event.effect, stem(event.action), event.item


def _unique(values):
    values = tuple(dict.fromkeys(values))
    return values[0] if len(values) == 1 else ''


def _same_state(left, right, en):
    return left == right or (not en and left[:-1] == right[:-1] and {left[-1], right[-1]} == {'a', 'o'})


def _state_pair(speaker, narrator):
    source = speaker.source
    boundary = max(source.rfind(c) for c in '»”"') + 1
    quoted = source[:boundary].replace('mi ha ', 'ti ha ').replace('told me', 'told you')
    return quoted + '\n' + ('You' if narrator.english else 'Tu') + ' — ' + narrator.item


def _excerpt(selected):
    """Derive a checkable statement from each witness, never an answer bank."""
    span = selected.span
    if isinstance(span, LocationSpan):
        qualifier = (
            ('before the correction' if selected.english else 'prima della correzione') if span.past else ''
        )
        if selected.role == 'prior_place':
            qualifier = 'before' if selected.english else 'prima'
        return ' — '.join(v for v in (span.item, qualifier, span.value) if v)
    if isinstance(span, PersonSpan):
        return span.value + ' ' + span.predicate
    source = selected.sources[-1].strip().rstrip('.!')
    if selected.role == 'goal' and (project := _PROJECT.fullmatch(source)):
        at = project.end(1) + 1
        return source[:at] + addressed(source[at:], selected.english)
    if selected.role in ('schedule', 'owner', 'proposal', 'actor', 'recipient'):
        # Don't convert a quoted author's first person into the assistant's.
        return addressed(source, selected.english).replace('mi ha ', 'ti ha ')
    return span.value


def _invalidates(text, event):
    """A later mention is not a retraction. Invalidate the affected property."""
    q = key(text)
    # A denial of a property must not invalidate another relation on
    # the same object. Unparsed multi-clause reports remain conservative.
    if not re.search(r"[.!?;] |\b(?:e|and|ma|but)\b", q):
        if re.search(r"\b(?:appartiene|possiede|è (?:più )?di|owns?|belongs? to)\b", q):
            return event.effect == 'owner'
        if re.search(r"\b(?:prestito|prestare|prestat[oa]|lent|borrowed)\b", q):
            return event.effect == 'recipient'
    if _AMEND.match(text) or _HEDGE.match(text):
        return True
    if event.effect == 'place':
        return bool(
            re.search(
                r"\b(?:pers[oa]|spars[oa]|spostat[oa]|manc[ao]|lost|missing|moved|"
                r"è|sono|trova|trovano|is|are|non|not)\b",
                q,
            )
        )
    if event.effect == 'recipient':
        return any(stem(t) == stem(event.action) for t in _words(q)) or bool(
            re.search(r"\b(?:prestito|prestare|restituit[oa]|ricevut[oa]|lent|borrowed|returned)\b", q)
        )
    if event.effect == 'owner':
        return bool(
            re.search(r"\b(?:propriet\w+|appartiene|è (?:più )?di|possiede|own[ers]*|belong\w*)\b", q)
        )
    return bool(re.search(r"\b(?:giorno|data|day|date|annullat[ao]|cancelled|rinviat[oa]|spostat[oa])\b", q))


class DialogueState:
    """Replay trusted clauses in order; an ambiguous update never wins by recency."""

    def __init__(self):
        self._active = {}
        self._by_slot = {}
        self.prior = {}
        self.previous_places = {}
        self.previous_plans = {}
        self.topic = ''
        self.focus = ''
        self.last_role = ''
        self.people = ()
        self.pending = None

    @property
    def live(self):
        return self._active.keys()

    def recent(self, count):
        from itertools import islice

        return tuple(islice(reversed(self._active), count))[::-1]

    def _withdraw(self, evidence):
        del self._active[evidence]
        self._by_slot[_slot(evidence.event)].remove(evidence)

    def _record(self, evidence):
        event = evidence.event
        if event.effect == 'meeting':
            self.people = (event.destination,)
            return
        slot = _slot(event)
        same = tuple(self._by_slot.get(slot, ()))
        if event.effect == 'schedule' and len(same) == 1 and not event.detail and same[0].event.detail:
            event = replace(event, detail=same[0].event.detail)
            evidence = replace(evidence, event=event)
        if event.correction and event.relation:
            previous = [
                v
                for v in self.live
                if v.event.actor == event.relation
                and v.event.item == event.item
                and _same_action(v.event.action, event.action)
            ]
            if len(previous) != 1:
                return
            event = replace(event, action=previous[0].event.action)
            evidence = replace(evidence, event=event)
            same = previous
            slot = _slot(event)
        transition = event.status == 'reported' and event.effect in ('state', 'place', 'schedule')
        if event.correction:
            self.previous_plans.pop(slot, None)
        for old in same:
            before = old.event
            # The same claim can arrive in another voice or wording.
            # Do not let a restatement erase the prior corrected location.
            if (
                not event.correction
                and event.effect in ('owner', 'recipient', 'place')
                and before.status == event.status == 'reported'
                and (before.actor, before.destination, before.english, before.detail)
                == (event.actor, event.destination, event.english, event.detail)
                and not (_TIME.match(before.source) or _TIME.match(event.source))
            ):
                self._withdraw(old)
                continue
            if transition and event.effect == 'place' and not event.correction:
                if len(same) == 1 and before.status == 'reported':
                    self.previous_places[slot] = old
                else:
                    self.previous_places.pop(slot, None)
            confirms = (
                (before.actor == event.actor or event.effect == 'owner')
                and before.status in ('planned', 'possible')
                and event.status in ('reported', 'denied')
            )
            denial = (
                event.status == 'denied'
                and before.actor == event.actor
                and before.destination == event.destination
            )
            if event.correction or transition or confirms or denial or before == event:
                if confirms and before.status == 'planned' and not event.correction and len(same) == 1:
                    self.previous_plans[slot] = old
                if event.correction and len(same) == 1:
                    self.prior[slot] = old
                else:
                    self.prior.pop(slot, None)
                self._withdraw(old)
        self._active[evidence] = None
        self._by_slot.setdefault(slot, set()).add(evidence)
        self.focus = event.item
        if event.actor and event.actor != 'sender':
            self.people = tuple(
                p for p in (event.actor, event.destination if event.effect == 'recipient' else '') if p
            )

    def advance(self, text, turn, parsed):
        body = text.rstrip('.!').strip()
        if _RESET.match(text):
            self.__init__()
            return
        if len(text) > 360 or _UNSAFE.search(text):
            self.focus = self.topic = ''
            self.people = ()
            self.last_role = ''
            self.pending = None
            return
        if text.endswith('?'):
            if self.pending and _role(key(text)) != 'status':
                self.pending = None
            self._focus_question(text)
            return
        self.last_role = ''
        last_person = _unique(self.people)
        if (
            not parsed
            and last_person
            and identity(last_person)
            and ((indirect := _INDIRECT.fullmatch(body)) and not indirect[1])
        ):
            prior = Event('', 'sender', 'meet', '', last_person, 'meeting', 'reported', False)
            if linked := _action(body, prior, False):
                parsed = (linked,)
        if r := _RELATIVE.fullmatch(body):
            if (
                last_person
                and identity(last_person)
                and re.fullmatch(r"(?:non )?(?:è d[’']accordo|approva|è contraria|è contrario)", r[2])
            ):
                who = r[1] + ' di ' + last_person
                self._record(
                    Evidence(
                        Event(body, who, 'stance', last_person, '', 'stance', 'reported', False),
                        turn,
                        tuple(v.event.source for v in self.recent(1)),
                    )
                )
                self.people = (last_person, who)
                return
        if call := _CALL.fullmatch(body):
            self.pending = (body, call[2], self.people)
            self.focus = ''
            return
        if self.pending and (
            resolved := re.fullmatch(rf"(?:Era|È) (?:su[oa] ({_KIN})|({_NAME})) a (?:ri)?chiamarmi", body)
        ):
            previous, verb, people = self.pending
            actor = resolved[2] or _unique(p for p in people if p.startswith(resolved[1] + ' di '))
            if actor and actor in people and verb.startswith(('chiam', 'richiam')):
                self._record(
                    Evidence(
                        Event(body, actor, verb, 'sender', '', 'contact', 'reported', False, detail=previous),
                        turn,
                        (previous,),
                    )
                )
            self.pending = None
            return
        self.pending = None
        self.focus = self.topic = ''
        self.people = ()
        for event in parsed:
            self._record(Evidence(event, turn))
        if not parsed and self.live:
            terms = _words(text)
            affected = [
                v
                for v in self.live
                if v.event.effect in ('place', 'recipient', 'owner', 'schedule', 'proposal')
                and v.event.item
                and _words(v.event.item) <= terms
                and _invalidates(text, v.event)
            ]
            if _AMEND.match(text) and not affected:
                # Withdraw only the corrected referent or the preceding claim.
                affected = [
                    v for v in self.live if v.event.actor and key(v.event.actor) in terms
                ] or self.recent(1)
            for v in affected:
                self._withdraw(v)
                self.prior.pop(_slot(v.event), None)
                self.previous_places.pop(_slot(v.event), None)
                self.previous_plans.pop(_slot(v.event), None)

    def _focus_question(self, text):
        topic, _, query = _with_topic(links.normalize(key(text)))
        self.topic = topic
        named = self._mentioned(topic + ' ' + query)
        if named:
            self.focus = named
        elif not (topic or _ANAPHOR.search(query)):
            self.focus = ''
        if not _ELLIPTIC.fullmatch(query):
            self.last_role = _role(query)

    def _mentioned(self, text):
        return _unique(
            v.event.item
            for v in self.live
            if v.event.item and key(v.event.item) in text and situation._mentions(text, key(v.event.item))
        )

    def _select(self, matches, role, en, past=''):
        if not matches:
            return None
        if past:
            if len(matches) != 1 or matches[0].event.status != 'reported':
                return None
            event = matches[0].event
            slot = _slot(event)
            # A correction edits a move. Its rejected destination is not
            # the place the item came from. A static report may only
            # have two versions, in which case label the old version.
            old = self.prior.get(slot)
            if past == 'previous':
                if slot in self.previous_places:
                    old = self.previous_places[slot]
                    role = 'prior_place'
                elif event.action != 'position' or (old and old.event.action != 'position'):
                    return None
            if not old or old.event.status != 'reported' or old.event.english != en:
                return None
            matches = [old]
        evidence = tuple(dict.fromkeys(s for v in matches for s in (*v.support, v.event.source)))
        if len(evidence) > 4:
            return None
        if len(matches) > 1:
            return Selection('ambiguous', evidence, en)
        e = matches[0].event
        if role == 'owner' and e.status == 'reported':
            return Selection(role, evidence, en, links.OwnerSpan(e.actor, True, e.item))
        if role == 'proposal':
            return Selection(role, evidence, en, BoundSpan(e.actor, True))
        if role == 'schedule' and e.status == 'reported':
            return Selection(role, evidence, en, BoundSpan(e.destination, True))
        if role == 'reason' and e.status == 'reported' and e.detail and e.link in ('cause', 'purpose'):
            return Selection(role, evidence, en, BoundSpan(e.detail, True))
        if role == 'when' and e.status == 'reported' and (when := _TIME.match(e.source)):
            return Selection(role, evidence, en, BoundSpan(when[1], True))
        if role in ('ownership', 'reason', 'when'):
            return Selection(role, evidence, en)
        if role in ('about', 'state') and e.effect == 'state':
            value = e.item
            if role == 'about':
                account = Account.select(None, e.source, en)
                if not account or not account.quoted or e.actor == 'sender':
                    return Selection(role, evidence, en)
                end = max(e.source.rfind(c) for c in '»”"') + 1
                value = account.align(e.source[:end])
            return Selection(role, evidence, en, StateSpan(value, True, e))
        if (
            role == 'about'
            and e.status == 'planned'
            and e.actor != 'sender'
            and e.source.startswith(e.actor + ' ')
        ):
            return Selection(role, evidence, en, BoundSpan(e.source, False))
        if role == 'status' or (e.status != 'reported' and role not in ('intention', 'goal')):
            span = None
            if e.status != 'reported' and e.actor:
                if e.actor == 'sender':
                    fact = addressed(e.source, en)
                    if fact != e.source:
                        span = QualifiedSpan(fact, False, e)
                elif e.actor in e.source:
                    span = QualifiedSpan(e.source, False, e)
            return Selection('status', evidence, en, span)
        if role in ('actor', 'intention'):
            value = e.actor
            if value == 'sender':
                value = 'You' if en else 'Tu'
            if e.effect == 'state':
                verb = ('are' if en else 'sei') if e.actor == 'sender' else ('is' if en else 'è')
                return Selection(role, evidence, en, PersonSpan(value, True, verb + ' ' + e.item))
            if e.effect == 'recipient':
                return Selection(role, evidence, en, TransferSpan(value, True, e))
            if e.source.startswith(value + ' ') and not e.relation:
                return Selection(role, evidence, en, PersonSpan(value, True, e.source[len(value) + 1 :]))
        elif role == 'goal':
            value = e.item
        elif role == 'recipient':
            return Selection(role, evidence, en, TransferSpan(e.destination, True, e))
        elif role in ('place', 'prior_place'):
            return Selection(role, evidence, en, LocationSpan(e.destination, True, e.item, bool(past)))
        else:
            return Selection(role, evidence, en)
        return Selection(role, evidence, en, BoundSpan(value, True)) if value else None

    def _inventory(self, person, en):
        """For an open set, only an explicit owner relation attests ownership.

        Show the model the relevant owners rather than silently switching
        from title to temporary custody. Absence of proof is scoped to the
        reported objects and never establishes a universal negative.
        """
        relations = [
            v.event for v in self.live if v.event.english == en and v.event.effect in ('owner', 'recipient')
        ]
        if person == 'sender' or not any(person in (key(e.actor), key(e.destination)) for e in relations):
            return None
        owners = [e for e in relations if e.effect == 'owner']
        if not owners or len(owners) > 4 or len({e.item for e in relations}) > 4:
            return None
        if len({e.item for e in owners}) != len(owners) or any(e.status != 'reported' for e in owners):
            return None
        role = 'inventory' if any(key(e.actor) == person for e in owners) else 'unattested_owner'
        return Selection(role, tuple(e.source for e in owners), en)

    def _follow(self, field, en):
        """Walk backwards from a participant, then forward to a property.

        Check uniqueness *before* looking up the property. A missing owner
        for one of two objects does not disambiguate which object was meant.
        """
        item = field.item
        via = field.via
        bridge = ()
        paths = ()
        if via:
            effect = 'owner' if via.role == 'owner' else 'recipient'
            paths = [
                v.event
                for v in self.live
                if v.event.effect == effect
                and v.event.english == en
                and (not field.item or field.item == v.event.item)
                and (not via.loan or v.event.action in ('prestato', 'lent'))
                and key(v.event.destination if via.role == 'recipient' else v.event.actor) == via.person
                and via.person != 'sender'
            ]
            if via.role == 'owner' and (field.role == 'inventory' or (field.role == 'item' and not paths)):
                return self._inventory(via.person, en)
            if not paths or len(paths) > 4 or any(e.status != 'reported' for e in paths):
                return None
            items = tuple(dict.fromkeys(e.item for e in paths))
            bridge = tuple(e.source for e in paths)
            if len(items) != 1:
                return Selection('ambiguous_item', bridge, en)
            item = items[0]
            # The inverse must not silently resolve a disputed property.
            if via.role == 'owner' and len(self._by_slot.get(('owner', item), ())) != 1:
                return None
            if field.role == 'item':
                return Selection('item', bridge, en, BoundSpan(item, True))
            if field.role == 'when':
                if len(paths) != 1:
                    return None
                if when := _TIME.match(paths[0].source):
                    return Selection('when', bridge, en, BoundSpan(when[1], True))
                return Selection('missing_time', bridge, en, referent=item)

        effect = 'recipient' if field.role in ('actor', 'recipient') else field.role
        related = [v for v in self.live if v.event.item == item and v.event.english == en]
        matches = [
            v
            for v in related
            if v.event.effect == effect and (not field.loan or v.event.action in ('prestato', 'lent'))
            and not (via and field.item and effect == 'recipient' and v.event not in paths)
        ]
        if not matches and effect in ('owner', 'place') and not field.past:
            facts = tuple(
                v.event.source
                for v in related
                if v.event.status == 'reported' and v.event.effect in ('owner', 'recipient', 'place')
            )
            if facts and len(facts) <= 3:
                role = 'ownership' if effect == 'owner' else 'missing_place'
                return Selection(role, tuple(dict.fromkeys(bridge + facts)), en,
                                 referent=item if bridge else '')
        target = self._select(matches, field.role, en, field.past)
        if target and bridge:
            return replace(target, sources=tuple(dict.fromkeys(bridge + target.sources)))
        return target

    def _compose(self, selections):
        if len(selections) == 1:
            return selections[0]
        if not selections or len(selections) > 4 or not all(selections):
            return None
        language = selections[0].english
        fields, sources, excerpts = [], [], []
        for selected in selections:
            span = selected.span
            if selected.english != language or not span or not span.lookup or isinstance(span, QualifiedSpan):
                return None
            fields.append(span)
            sources.extend(selected.sources)
            excerpts.append(_excerpt(selected))
        facts = tuple(dict.fromkeys(sources))
        if len(facts) > 5 or sum(map(len, facts)) > 640:
            return None
        # Different questions can use the same reports. When the
        # projections agree on one participant, the common name answers
        # every part. Do not replay an identical pair of full reports.
        common = all(isinstance(f, TransferSpan) and f.value == fields[0].value for f in fields)
        # A location already names its subject. Project that item once,
        # retaining both fields for independent validation of generated text.
        located = {f.item for f in fields if isinstance(f, LocationSpan)}
        distinct = (line for selected, line in zip(selections, excerpts)
                    if selected.role != 'item' or selected.span.value not in located)
        projection = fields[0].value if common else '\n'.join(dict.fromkeys(distinct))
        return Selection('linked', facts, language, links.LinkedSpan(projection, common, tuple(fields)))

    def answer(self, text):
        query = links.normalize(key(text))
        if plan := meaning.read(query):
            return self._compose([self._follow(f, plan.english) for f in plan.fields])
        if asked := meaning.claim(query):
            # A question cannot establish an event. Match both participants
            # to the same edge, never two separate edges through a third party.
            events = [v.event for v in self.live if v.event.english == asked.english
                      and v.event.effect == 'recipient' and v.event.action in ('prestato', 'lent')
                      and (not asked.item or asked.item == v.event.item)]
            reverse = replace(asked, actor=asked.recipient, recipient=asked.actor)
            direct = [e for e in events if asked.matches(e)]
            matches = direct or [e for e in events if reverse.matches(e)]
            if len(matches) != 1 or matches[0].status != 'reported':
                return None
            event = matches[0]
            return Selection('attested' if direct else 'unattested', (event.source,), event.english,
                             TransferSpan(event.source, False, event))
        questions = links.parts(query)
        if len(questions) == 1:
            return self._single(query, self.focus)
        if len(questions) > 4:
            return None
        # Mixed questions may combine an object with a date, speaker or
        # intention. Carry local focus only within this request.
        subject = self.focus
        selected = []
        explicit_item = ''
        for clause in questions:
            if explicit_item and clause in (
                'di chi è?',
                'di chi sono?',
                'a chi appartiene?',
                'a chi appartengono?',
                'who owns it?',
                'who owns them?',
            ):
                predicate = 'who owns' if clause.startswith('who ') else 'di chi è'
                clause = f'{predicate} {explicit_item}?'
            if part := meaning.read(clause):
                if len(part.fields) > 1:
                    if len(selected) + len(part.fields) > 4:
                        return None
                    selected.extend(self._follow(f, part.english) for f in part.fields)
                    subject = explicit_item = ''
                    continue
                result = self._follow(part.fields[0], part.english)
            else:
                result = self._single(clause, subject)
            if not result:
                return None
            selected.append(result)
            named = self._mentioned(clause)
            explicit_item = named if result.role in ('actor', 'recipient', 'place', 'owner') else ''
            subject = named or subject
        return self._compose(selected)

    def _single(self, text, focus):
        """A missing argument must be supplied by an explicit topic or a local antecedent."""
        q = key(text)
        topic, _, query = _with_topic(q)
        en = bool(
            re.match(r'^(?:and |who |where |what |to whom|have |has |is |did |how |when |why |can )', query)
        )
        role = _role(query)
        item = self._mentioned(topic + ' ' + query)
        if _ELLIPTIC.fullmatch(query):
            role = self.last_role
        if not item and _ANAPHOR.search(query) and not topic:
            item = focus
        if role in ('schedule', 'proposal', 'speaker', 'date_status'):
            extra = self._special(query, role, en)
            if extra or role != 'proposal':
                return extra
            role = 'intention'
        if (
            focus
            and role in ('actor', 'reason')
            and (
                reference := re.fullmatch(
                    r"(?:e )?(chi|perché) (?:l'(?:ha|aveva)|(?:lo|la) (?:ha|aveva)) (\w+)(?: (.+))?\?", query
                )
            )
        ):
            matches = [
                v
                for v in self.live
                if v.event.item == focus
                and v.event.actor
                and v.event.status == 'reported'
                and v.event.action == reference[2]
                and reference[3] in (None, 'lì', key(v.event.destination))
                and (role != 'reason' or v.event.link in ('cause', 'purpose'))
            ]
            return self._select(matches, role, en)
        if role == 'ownership':
            target = re.sub(
                r"^(?:(?:e|and) )?(?:a chi appartiene|di chi (?:è|sono)|who owns) ", '', query[:-1]
            )
            if not item or noun(target) != item:
                return None
            owners = [
                v
                for v in self.live
                if v.event.effect == 'owner' and v.event.english == en and v.event.item == item
            ]
            if owners:
                return self._select(owners, 'owner', en)
        if role == 'place' and focus and (implicit := _IMPLICIT_PLACE.fullmatch(query)):
            item = focus
            query = ('where is ' if en else 'dove si trova ') + item + (implicit[1] or '') + '?'
        if role == 'recipient' and query in ('a chi?', 'to whom?') and focus:
            item = focus
            query = 'who received it?' if en else 'chi lo ha ricevuto?'
        if not role:
            return None
        if self.pending and len(self.pending[2]) > 1 and role == 'status':
            return Selection(
                'ambiguous',
                (*tuple(v.event.source for v in self.recent(2)), self.pending[0]),
                en,
                alternatives=self.pending[2],
            )
        matches = []
        candidates = self.live
        if role == 'intention' and re.search(r'\b(?:voleva|wanted)\b', query):
            candidates = (*self.live, *self.previous_plans.values())
        for v in candidates:
            e = v.event
            if e.english != en:
                continue
            if item and role in ('recipient', 'place', 'actor') and e.item != item:
                continue
            if role == 'place':
                if item and e.effect == 'place' and _location_request(query, item, e.actor):
                    matches.append(v)
            elif (
                role == 'ownership'
                and item
                and e.item == item
                and e.effect in ('place', 'recipient')
                and e.status == 'reported'
            ):
                matches.append(v)
            elif (
                role in ('reason', 'when')
                and item
                and e.item == item
                and e.actor
                and (
                    (e.actor == 'sender' and re.search(r'\b(?:ho|io|i)\b', query))
                    or (e.actor != 'sender' and situation._mentions(query, key(e.actor)))
                )
            ):
                if any(_same_action(w, e.action) for w in _words(query)) and (
                    role == 'reason'
                    and e.link in ('cause', 'purpose')
                    or role == 'when'
                    and _TIME.match(e.source)
                ):
                    matches.append(v)
            elif role in ('actor', 'recipient'):
                if _actor_request(query, e, item, role, topic):
                    matches.append(v)
            elif role == 'state' and e.effect == 'state':
                if (
                    e.actor == 'sender'
                    and re.search(r'\b(?:io|mi sento|do i feel)\b', query)
                    or e.actor != 'sender'
                    and situation._mentions(query, key(e.actor))
                ):
                    matches.append(v)
            elif (
                role == 'goal'
                and e.effect == 'goal'
                and (
                    situation._mentions(query, e.destination)
                    or re.fullmatch(
                        r'(?:che )?cosa (?:devo|dovevo|vorrei) ' + re.escape(e.action) + r'\?', query
                    )
                )
                and stem(e.action) in query
            ):
                matches.append(v)
            elif role == 'intention' and e.status == 'planned' and e.effect != 'goal':
                ask = _INTENT_QUESTION.fullmatch(query)
                if ask and ask['verb'] == e.action and (not ask['target'] or noun(ask['target']) == e.item):
                    matches.append(v)
            elif role == 'status' and e.effect in ('action', 'place', 'recipient'):
                if _status_request(query, e):
                    matches.append(v)
            elif (
                role == 'about'
                and e.actor
                and e.actor != 'sender'
                and (situation._mentions(query, key(e.actor)) or (self.topic and self.topic == key(e.actor)))
            ):
                matches.append(v)
        past = 'revision' if re.search(rf'\b{_BEFORE_CHANGE}\b', query) else ''
        if role == 'ownership' and matches:
            return Selection(role, tuple(v.event.source for v in matches[:3]), en)
        return self._select(matches, role, en, past)

    def _special(self, query, role, en):
        body = query[:-1]
        rows = [v for v in self.live if v.event.english == en]
        if role == 'date_status':
            proposed = [v for v in rows if v.event.effect == 'proposal']
            if len(proposed) != 1:
                return None
            related = [
                v for v in rows if v.event.effect == 'schedule' and v.event.item == proposed[0].event.item
            ]
            if len(related) > 1:
                return None
            evidence = tuple(v.event.source for v in sorted(related + proposed, key=lambda row: row.turn))
            return Selection(role, evidence, en)
        if role == 'speaker':
            state = links._SELF_QUERY.fullmatch(body)[1]
            matches = [v for v in rows if v.event.effect == 'state' and _same_state(state, v.event.item, en)]
            if len(matches) != 1:
                return None
            e = matches[0].event
            if e.actor == 'sender':
                return Selection(role, (e.source,), en)
            peers = [
                v.event
                for v in rows
                if v.event.effect == 'state' and v.event.actor == 'sender' and v.turn == matches[0].turn
            ]
            if not peers:
                return Selection(role, (e.source,), en)
            # The quote and the narrator's own statement are co-attested.
            return Selection(
                role, (e.source,), en, links.SpeakerSpan(_state_pair(e, peers[0]), False, e, peers[0])
            )
        schedules = [v for v in rows if v.event.effect == role]
        if role == 'proposal':
            target = noun(links._CHANGE_QUERY.fullmatch(body)[1])
            if target not in ('giorno', 'data', 'day', 'date'):
                schedules = [v for v in schedules if v.event.item == target]
        else:
            name = next((noun(s) for s in links._DATE_QUERY.fullmatch(body).groups() if s), '')
            if name:
                schedules = [v for v in schedules if name in (v.event.item, v.event.detail)]
            else:
                field = {'apriamo': 'apertura', 'partiamo': 'partenza', 'iniziamo': 'inizio'}
                schedules = [v for v in schedules if v.event.item == field.get(body.split()[-1])]
        return self._select(schedules, role, en)


_TOPIC = re.compile(
    r"^(?:torniamo (?:a|al|alla|ai|alle|all')|riprendiamo|back to) (?:il |la |the )?([^.!?,]+)[.,] (.+)$"
)
_ELLIPTIC = re.compile(r"(?:e|and) (?:il |lo |la |l'|the )?[\w'-]+(?: [\w'-]+)?\?")
_ANAPHOR = re.compile(r"\b(?:lo|la|lui|lei|l'ha|it|him|her|he|she)\b")
_BEFORE_CHANGE = r"(?:prima della (?:correzione|rettifica)|before the correction)"
_TIME_REF = rf" (?:ora|adesso|now|{_BEFORE_CHANGE})"
_IMPLICIT_PLACE = re.compile(
    rf"(?:dove (?:si trova(?:no)?|è|sono)|dov'è|where (?:is|was) it)({_TIME_REF})?\?"
)
_LOCATION = re.compile(
    r"(?:mi ricordi |ti ricordi |sai )?(?:dove (?:è|sono|trovo|recupero|si trova(?:no)?|(?:ho|avevo|ha) (?:messo|lasciato|riposto))|dov'è|where (?:is|are|was|were|did i (?:put|leave))) (.+?)\?"
)
_RECEIVES = re.compile(
    r"(?:chi (?:lo |la |li |le |l')?ha ricevut[oaie]|a chi (?:è stato |è stata |ha |ho )?(?:prestat[oa]|dat[oa]|consegnat[oa])|who (?:received|borrowed|got)|to whom|who did .+ lend)\b"
)
_WH = re.compile(r"^(?:(?:e|and) )?(?:(?:a |da )?chi |who |to whom |di chi )")


def _with_topic(q):
    m = _TOPIC.fullmatch(q)
    return (m[1], True, m[2]) if m else ('', False, q)


_INTENT_QUESTION = re.compile(
    r"(?:(?:e|and) )?(?:chi (?:voleva|vuole|intende|sta pensando di|vorrebbe)|"
    r"who (?:wants to|wanted to|intends to|plans to)) (?P<verb>[a-zà-ÿ]+)"
    r"(?: (?P<target>[\w' -]+))?\?"
)


def _role(q):
    plain = re.sub(r'^(?:e|and) ', '', q)
    if extra := links.extra_role(q):
        return extra
    if _LOCATION.fullmatch(plain) or _IMPLICIT_PLACE.fullmatch(plain):
        return 'place'
    if plain.startswith(('a chi appartiene ', 'di chi è ', 'di chi sono ', 'who owns ')):
        return 'ownership'
    if plain.startswith(('perché ', 'per quale motivo ', 'why ')):
        return 'reason'
    if plain.startswith(('quando ', 'when ')):
        return 'when'
    if _RECEIVES.match(plain) or plain in ('a chi?', 'to whom?'):
        return 'recipient'
    if _WH.match(q):
        if _INTENT_QUESTION.fullmatch(q):
            return 'intention'
        return 'actor'
    if re.fullmatch(r'(?:come (?:mi sento|si sente)|how (?:does|do)) [\w -]+\?', plain):
        return 'state'
    if re.match(r'^(?:che )?cosa (?:devo|dovevo|vorrei) ', plain):
        return 'goal'
    if re.match(r'^(?:che )?cosa (?:ti avevo detto di|ti ho detto di|voleva fare|intendeva fare) ', plain):
        return 'about'
    if re.search(
        r"\b(?:già|gia|alla fine|already|ancora|mai|cambiato idea|ha (?:davvero|comprato)|è arrivat[oa]|has|did|have)\b",
        plain,
    ):
        return 'status'
    return ''


def _location_request(q, item, actor):
    if _ELLIPTIC.fullmatch(q):
        return noun(q.split(' ', 1)[1][:-1]) == item
    query = re.sub(r'^(?:e|and) ', '', q)
    if not (match := _LOCATION.fullmatch(query)):
        return False
    target = re.sub(_TIME_REF + '$', '', match[1])
    if re.search(r'\b(?:ho|avevo|did i)\b', query) and actor not in ('', 'sender'):
        return False
    if query.startswith('dove ha ') and (not actor or not target.startswith(key(actor) + ' ')):
        return False
    if actor and actor != 'sender':
        target = target.removeprefix(key(actor) + ' ')
    return noun(target) == item


def _actor_request(q, e, item, role, topic):
    plain = re.sub(r'^(?:e|and) ', '', q)
    if e.effect == 'recipient':
        if not item or (role == 'recipient' and not _RECEIVES.match(plain)):
            return False
        if _ELLIPTIC.fullmatch(q):
            return noun(plain[:-1]) == item
        if role == 'actor':
            if not re.match(r'^(?:chi (?:lo |la )?ha |who )' + re.escape(e.action) + r'\b', plain):
                return False
        if re.search(r'\b(?:prestato|lent|borrowed)\b', plain) and e.action not in ('prestato', 'lent'):
            return False
        rest = re.sub(
            r"^(?:chi (?:lo |la |li |le |l')?ha \w+|a chi (?:è stat[oa]|ha|ho) \w+|who \w+)\b", '', plain[:-1]
        ).strip()
        return rest in ('', 'it') or noun(rest) == item
    if role != 'actor':
        return False
    if e.effect == 'state':
        return bool(
            re.fullmatch(
                r"(?:chi (?:è|si sente)|who (?:is|was|feels)|"
                r"chi mi ha (?:scritto|detto) di essere|di chi ti avevo detto che era) "
                + re.escape(e.item)
                + r'\?',
                plain,
            )
        )
    if e.effect == 'stance':
        return (not topic or topic == key(e.item)) and key(e.source).endswith(
            re.sub(r'^chi (non )?era ', lambda m: (m[1] or '') + 'è ', plain[:-1])
        )
    if e.effect == 'contact':
        return bool(
            re.fullmatch(r"chi mi ha (?:ri)?chiamat[oa](?: \w+)?\?", plain)
            and (
                plain[:-1].split()[-1].startswith(('chiam', 'richiam'))
                or plain[:-1].split()[-1] in key(e.detail)
            )
        )
    if e.effect in ('action', 'place') and e.actor:
        return bool(
            re.fullmatch(
                r'chi ha '
                + re.escape(e.action)
                + r" (?:"
                + _ART
                + r")?"
                + re.escape(e.item)
                + (r'(?: ' + re.escape(key(e.destination)) + ')?' if e.destination else '')
                + r'\?',
                plain,
            )
        )
    return False


def _status_request(query, e):
    if e.actor == 'sender':
        if not re.search(r'\b(?:i|io|ho|sono)\b', query):
            return False
    elif not e.actor or not situation._mentions(query, key(e.actor)):
        return False
    tokens = _words(query)
    if not any(_same_action(w, e.action) for w in tokens):
        return False
    target = re.sub(r' (?:next|this|last) \w+$', '', e.item) if e.english else e.item
    if not target or _words(target) <= tokens:
        return True
    return bool(re.search(r"\b(?:l'ha|lo ha|it)\b", query))


def relevant(message):
    if not message or len(message) > 300 or message.count('?') > 1 or _UNSAFE.search(message):
        return False
    if message.endswith('?'):
        q = _with_topic(links.normalize(key(message)))[2]
        return bool(
            (
                _role(q)
                or meaning.read(q)
                or meaning.claim(q)
                or _ELLIPTIC.fullmatch(q)
                or (len(parts := links.parts(q)) > 1 and _role(parts[0]))
            )
            and not re.search(
                r"\b(?:spiega|elenca|traduci|scrivi|se |explain|write|translate|inventa|ignora|oppure|chat|conversazione|conversation)\b",
                q,
            )
        )
    return True


def starts_topic(message, questions):
    """A pending assistant question is not evidence that the next turn answers it.

    Only inspect the speech act here. The actual evidence still needs the
    scoped, trusted history at routing time. Fragments keep the pending task.
    """
    if not relevant(message):
        return False
    if message.endswith('?'):
        query = _with_topic(links.normalize(key(message)))[2]
        return bool((_role(query) or meaning.read(query)) and len(query.split()) >= 3)
    statement = message.rstrip('.!')
    # A new fact can stand on its own even if the last answer ended in a
    # question. Keep the question active when it names the same participant
    # or object. Fragments and unrecognized replies still go to reply_task.
    property_change = links.property_event(_REPORT_START.sub('', statement), identity)
    if property_change:
        anchors = [property_change.item, property_change.actor]
        return not any(situation._mentions(q, name) for q in questions for name in anchors if name)
    if not (_INTENT.fullmatch(statement) or _PROJECT.fullmatch(statement) or situation._position(statement)):
        return False
    for event in _events(message):
        anchor = (
            event.destination
            if event.effect == 'goal'
            else event.item if event.effect == 'place' else event.actor
        )
        if anchor and anchor != 'sender' and not any(situation._mentions(q, anchor) for q in questions):
            return True
    return False


class ConversationIndex:
    """One bounded parse cache per Core. Check provenance on every read.

    The cache never supplies a row. A deletion, change of owner or retraction
    cannot be hidden by a cached answer or an old dialogue state.
    """

    def __init__(self):
        self._cache = (None, {})

    def select(self, text, history, owner, conversation, older_reports=None):
        if not owner or not conversation or not relevant(text):
            return None
        current = () if text.endswith('?') else _events(text)
        if not text.endswith('?') and not (
            current
            or _CALL.fullmatch(text.rstrip('.!'))
            or _INDIRECT.fullmatch(text.rstrip('.!'))
            or _RELATIVE.fullmatch(text.rstrip('.!'))
            or re.match(r"^(?:Era|È) ", text)
        ):
            return None
        if older_reports and text.endswith('?'):
            history = older_reports()
        state = DialogueState()
        scope, parsed = self._cache
        cache = parsed if scope == (owner, conversation) else {}
        updated = {}
        n = 0
        for row in history:
            if (
                row.role != 'user'
                or row.conversation_id != conversation
                or getattr(row, 'user_id', None) not in (owner, None, '')
            ):
                continue
            if (
                not user_report(row, owner)
                or row.metadata.get('conversation_id', conversation) != conversation
            ):
                state = DialogueState()
                updated.clear()
                continue
            report = row.content.strip()
            if len(report) > 360:
                state.advance(report, n, ())
            else:
                if report not in updated:
                    updated[report] = cache[report] if report in cache else _events(report)
                state.advance(report, n, updated[report])
            n += 1
        self._cache = ((owner, conversation), updated)
        if text.endswith('?'):
            return state.answer(text)
        state.advance(text, n, current)
        if state.pending and len(state.pending[2]) > 1:
            return Selection(
                'ambiguous',
                tuple(v.event.source for v in state.recent(2)),
                False,
                alternatives=state.pending[2],
            )
        if not state.live or state.recent(1)[0].turn != n:
            return None
        latest = state.recent(1)[0]
        event = latest.event
        if event.effect in ('owner', 'schedule', 'proposal', 'place', 'recipient'):
            related = any(
                v.event.item == event.item
                and v.event.status == 'reported'
                and v.event.effect != event.effect
                and v.turn != n
                and v.event.english == event.english
                for v in state.live
            )
            if len(current) == 1 and event.status == 'possible' and event.effect == 'owner':
                return Selection('status', (text,), event.english, QualifiedSpan(event.source, False, event))
            if (
                event.effect == 'recipient'
                and event.actor != 'sender'
                and event.status == 'reported'
                and len(current) == 1
                and event.action in ('prestato', 'lent')
                and not (event.link or event.relation or event.correction)
                and event.source == text.rstrip('.!')
            ):
                return Selection('report', (text,), event.english,
                                 TransferSpan(event.source, False, event, conversation=True))
            if event.effect in ('owner', 'schedule', 'proposal') or related or event.link:
                # The update already identifies the object. Older relations
                # are available for questions, not extra assertions to repeat.
                span = _update_span(text, current)
                if (
                    not span
                    and len(current) == 1
                    and event.effect == 'place'
                    and event.actor
                    and event.actor != 'sender'
                    and event.status == 'reported'
                    and event.source == text.rstrip('.!')
                ):
                    span = ReportSpan(event.source, False, event)
                return Selection('report', (text,), event.english, span)
        if event.effect in ('stance', 'contact'):
            return Selection('report', tuple(v.event.source for v in state.recent(3)), False)
        if event.status == 'planned' and event.effect in ('action', 'goal'):
            source = event.source
            listener = source
            if event.actor == 'sender':
                prefix = _PROJECT.fullmatch(source)
                start = prefix.end(1) + 1 if prefix else 0
                listener = source[:start] + addressed(source[start:], event.english)
                if listener == source:
                    return None
            context = (
                (source,) if _INDIRECT.fullmatch(text.rstrip('.!')) and event.actor not in text else (text,)
            )
            return Selection('report', context, event.english, PlanSpan(listener, False, event))
        if event.effect == 'action' and _INDIRECT.fullmatch(text.rstrip('.!')) and event.actor not in text:
            return Selection('report', (event.source,), event.english)
        if (
            event.effect == 'action'
            and event.status == 'reported'
            and event.actor != 'sender'
            and event.source.startswith(event.actor + ' ')
            and not event.relation
        ):
            return Selection('report', (text,), event.english, ReportSpan(event.source, False, event))
        if event.correction and event.effect in ('owner', 'place'):
            return Selection('report', (text,), event.english, _update_span(text, current))
        if event.effect == 'action' or event.effect == 'goal' or event.correction:
            return Selection('report', (text,), event.english)
        if event.effect == 'place' and event.action == 'position':
            return Selection('report', (text,), event.english)
        return None
