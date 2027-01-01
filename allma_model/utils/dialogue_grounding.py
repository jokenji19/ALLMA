"""Speaker and event evidence shared by dialogue planning and answer review.

No model dependencies. Evidence comes only from eligible user reports, never
from an earlier assistant prediction or a proposed response.
"""
from dataclasses import dataclass, replace
import re

from .dialogue_perspective import (
    BoundSpan, addressed, attested_action_owner, attribution, beneficiary_action, direct_report,
    event_conflict, grounded_view, reorient_account,
)


# Resolve only a closed question on the same predicate. Negations, changes
# of tense, quotations, coordination and additional possible owners abstain.
_QUERY = re.compile(
    r"^(?:(?:e|and) )?(?P<who>chi|who) (?P<verb>è|era|ha|aveva|sta|si sente|is|was|has|had|did|feels) "
    r"(?P<body>[^?!.]{2,100})\s*\?$", re.I)
_UNSAFE = re.compile(
    r'[«»“”"`<>?\n]|\b(?:né|non|mai|forse|se|secondo|dice|detto|supponi|credo|penso|pare|'
    r'anche|oppure|anzi|solo|apparentemente|direi|sarebbe|sembra|nessun\w*|perché|prima|dopo|not|never|if|either|or|maybe|only|seems?|apparently|thinks?|'
    r'said|says|before|after|actually|because|also)\b', re.I)
_CLAUSE = re.compile(r"\s*(?:[,;.!]+\s*|\s+(?:ma|mentre|but|while)\s+)(?=\S)", re.I)
_PERSON = re.compile(
    r"^(?P<subject>(?:[A-ZÀ-Þ][a-zà-ÿ]{1,28}|(?i:io|i|(?:(?:il |la )?mi[oa]|my) "
    r"(?:[a-zà-ÿ]+ ){0,1}[a-zà-ÿ]+)))(?: invece)? "
    r"(?P<verb>sono|ero|ho|avevo|sto|è|era|ha|aveva|sta|am|is|was|has|have) (?P<body>.+)$")
_VERBS = {'è': 'sono', 'era': 'ero', 'ha': 'ho', 'aveva': 'avevo', 'sta': 'sto',
          'is': 'am', 'was': 'was', 'has': 'have'}
_NOT_NAMES = frozenset('lui lei tu egli essa ieri oggi domani quando poi questa questo tutto he she it you then today'.split())


def _plain(text):
    return ' '.join(text.casefold().replace('’', "'").split())


@dataclass(frozen=True)
class PersonSpan(BoundSpan):
    predicate: str

    def verify(self, text):
        # A fluent answer is already grounded if it states the same
        # person and predicate, with no additional qualifiers or claims.
        if _plain(text.rstrip('.!')) == _plain(self.value + ' ' + self.predicate):
            return text
        return super().verify(text)


def _listener_owner(subject):
    return re.sub(r'\b(?:mi([oa])|my)\b', lambda m: 'tu' + m[1] if m[1] else 'your',
                  subject.lower(), count=1).capitalize()


@dataclass(frozen=True)
class PersonReference:
    """A topic match permits a follow-up. Only a unique fact can bind the answer."""
    report: str
    question: str
    span: PersonSpan | None


def person_reference(report, query):
    if not report or len(query) > 240 or not (q := _QUERY.fullmatch(query.strip())):
        return None
    if span := _feeling_owner(report, q):
        return PersonReference(report, query, span)
    if not any(re.search(r'\b' + re.escape(word) + r'\b', report, re.I)
               for word in re.findall(r'[^\W\d_]{5,}', q['body'])):
        return None
    return PersonReference(report, query, _bind(report, query, q))


def person_span(report, query):
    """Return one attested subject, expressed from the listener's perspective."""
    q = _QUERY.fullmatch(query.strip())
    return (_feeling_owner(report, q) or _bind(report, query, q)) if q else None


_QUOTED_STATE = re.compile(
    r'(?P<actor>[A-ZÀ-Þ][a-zà-ÿ]{1,28}) (?P<said>mi ha (?:scritto|detto)|ha detto|'
    r'said|wrote|told me|texted me)[:,]? [«“"][^"«»“”\n]{2,65}[»”"]'
    r'(?:(?:[.!;,]|(?<=[.!][»”"])) (?:[Mm]a |[Bb]ut )?(?P<narrator>[^.!?,;]{3,48}))?[.!]?')


def _feeling_owner(report, q):
    en = q['who'].lower() == 'who'
    verb, state = _plain(q['verb']), _plain(q['body'])
    if (len(report) > 240 or verb not in (('is', 'feels') if en else ('è', 'si sente'))
            or not re.fullmatch(r'[a-zà-ÿ]{3,30}', state)):
        return None
    matches = [actor for actor, feeling in reported_states(report, en) if feeling == state]
    if len(matches) != 1:
        return None
    actor = matches[0]
    reply_verb = verb if actor else {'è': 'sei', 'si sente': 'ti senti', 'is': 'are', 'feels': 'feel'}[verb]
    return PersonSpan(actor or ('You' if en else 'Tu'), True, reply_verb + ' ' + state)


def reported_states(report, en):
    """Keep 'I' local to the quote. None denotes the narrator outside it.

    Only complete, affirmative clauses qualify. A state may be recognized
    through different copulas, but the adjective itself must match exactly.
    """
    first = r"i(?: am| feel|'m)" if en else r"(?:io )?(?:sono|mi sento|sto)"
    third = r"is|feels" if en else r"è|si sente"
    candidates = []
    if quote := _QUOTED_STATE.fullmatch(report):
        source = attribution(report)
        if not source or source[0] != quote['actor'] or _plain(source[0]) in _NOT_NAMES:
            return ()
        if en != quote['said'].startswith(('said', 'wrote', 'told', 'texted')):
            return ()
        candidates.append((source[0], source[2].rstrip('.!'), first))
        if other := quote['narrator']:
            candidates.append((None, re.sub(r'\b(?:invece|instead) ', '', other, flags=re.I), first))
    else:
        if _UNSAFE.search(report):
            return ()
        for clause in _CLAUSE.split(report.strip().rstrip('.!')):
            clause = re.sub(r'^(?:ma|but) ', '', clause, flags=re.I)
            clause = re.sub(r'\b(invece|instead) ', '', clause, flags=re.I)
            if re.match(first + ' ', _plain(clause)):
                candidates.append((None, clause, first))
            elif (m := _PERSON.fullmatch(clause)) and re.match(r'(?i)^(?:il |la )?(?:mi[oa]|my) ', m[1]):
                candidates.append((_listener_owner(m[1]), m[2] + ' ' + m[3], third))
            elif (m := re.fullmatch(r'([A-ZÀ-Þ][a-zà-ÿ]{1,28}) (.+)', clause)) and _plain(m[1]) not in _NOT_NAMES:
                candidates.append((m[1], m[2], third))
            else:
                return ()
    from allma_model.emotional_system.emotion_analysis import PATTERNS
    states = []
    for who, clause, predicate in candidates:
        # A circumstance can qualify a state without supplying a new
        # subject. Keep it in the source and reject extra predicates.
        modifier = (r"(?: (?:about|for) the [a-z]+)?" if en else
                    r"(?: per (?:il|la|lo|i|gli|le) [a-zà-ÿ]+)?")
        m = re.fullmatch(rf"(?:{predicate}) ([a-zà-ÿ]+){modifier}", _plain(clause))
        if not m or any(actor == who for actor, _ in states):
            return ()
        if not any(pattern.fullmatch(m[1]) for _, _, pattern in PATTERNS) and m[1] not in ('bene','fine','well'):
            return ()
        states.append((who, m[1]))
    return tuple(states)


def _bind(report, query, q):
    if (len(report) > 360 or len(query) > 110 or len(q['body']) > 86
            or q['verb'].casefold() not in _VERBS):
        return None
    if _UNSAFE.search(report) or _UNSAFE.search(query.rstrip(' ?')):
        return None
    body, verb = _plain(q['body']), q['verb'].casefold()
    if len(body) < 4 or re.search(r'\b(?:e|and|che|that|con|with)\b', body):
        return None
    # Another occurrence might be a correction, ellipsis or a second owner.
    report = report.strip().rstrip(' .!')
    occurrence = r'(?<!\w)' + re.escape(body) + r'(?!\w)'
    if len(re.findall(occurrence, _plain(report))) != 1:
        return None
    en = q['who'].lower() == 'who'
    if en != (verb in ('is', 'was', 'has')):
        return None
    hit = None
    for part in _CLAUSE.split(report):
        part = re.sub(r'^(?:ma|mentre|but|while)\s+', '', part, flags=re.I)
        # An unknown clause may qualify or retract the fact.
        m = _PERSON.fullmatch(part)
        if not m or re.search(r'\b(?:e|and|che|that|o|tranne|except)\b', part, re.I):
            return None
        owner = m['subject']
        if _plain(owner) in _NOT_NAMES:
            return None
        predicate = _plain(m['body'])
        if not re.match('^' + occurrence, predicate):
            continue
        # A word prefix is not an entitlement to delete a condition or
        # change a noun phrase. Allow only an explicit circumstance.
        rest = predicate[len(body):]
        if rest and not re.fullmatch(r' (?:per|a|in|al|alla|for|at|about) [^,;:.!?]{1,60}', rest):
            return None
        sender = owner.lower() == ('i' if en else 'io')
        if (_plain(m['verb']) != (_VERBS[verb] if sender else verb)
                or owner.lower() == ('io' if en else 'i')):
            return None
        if sender:
            value = 'You' if en else 'Tu'
        elif re.match(r'(?i)^(?:il |la )?(?:mi[oa]|my) ', owner):
            value = _listener_owner(owner)
        else:
            value = owner
        response_verb = verb
        if sender:
            response_verb = {'è': 'sei', 'era': 'eri', 'ha': 'hai', 'aveva': 'avevi',
                             'sta': 'stai', 'is': 'are', 'was': 'were', 'has': 'have'}[verb]
        hit = PersonSpan(value, True, response_verb + ' ' + body)
        if not sender and _plain(owner).split()[0] in ('io','i','tu','you','noi'):
            return None
    return hit


def viewpoint(reading, request):
    """Anchor a follow-up to the original account rather than its appraisal."""
    reports = reading.reports
    view = grounded_view(reports, request, reading.english)
    if reading.intent == 'person_lookup' and len(reports) == 1:
        reference = getattr(reading, 'reference', None)
        if reference and reference.report == reports[0] and reference.question == request.strip():
            subject = reference.span
        else:
            subject = person_span(reports[0], request)
        if subject:
            view = replace(view, bound_span=subject)
    return view


def evidence_for_review(reading, request):
    # A reported question is a third party's speech, never a self-report.
    if reading and reading.intent == 'personal_story':
        return request
    if reading and reading.intent in ('irony', 'relief', 'setback', 'joy', 'mixed', 'listening', 'tension',
                                      'reconnection', 'distinct_feelings', 'gesture'):
        if reading.intent == 'listening' and len(reading.reports) == 2:
            return reading.reports[0]
        return reading.reports[0] if len(reading.reports) == 1 else ''
    return request if not reading else ''


_POSSESSION = re.compile(r"\b(mi[oae]|miei|my) ([a-zà-ÿ]{3,30})\b", re.I)
_CHANGE_OF_VOICE = re.compile(
    r'["«»“”\x60<>\[\]{}:]|\b(?:cit[oa]|dici|dice|detto|scriv[ei]|scritto|disse|parole di|'
    r'anch[’\x27]io|anche io|come me|nei miei|said|wrote|says?|quote|me too|i also|like me)\b', re.I)
_WITNESS = re.compile(
    r"(?:^|[.!;,]\s+)(?:io )?(?:ho (?:visto|incontrato|accompagnato|ritirato|portato|comprato)|"
    r"i (?:saw|met|picked up|bought|brought)) (?:(?:il|lo|la|le|gli|un|una|the|a|an) )?(?:tu[oa] |your )?"
    r"(?!(?:il|lo|la|le|gli|un|una|the|a|an|tu[oa]|your|che|come|cosa|messaggio|testo|foto|"
    r"message|photo|what|that|how)\b)[a-zà-ÿ]+", re.I)


@dataclass(frozen=True)
class Account:
    """Source of a plain conversation turn, shared by planning and both reviews."""
    source: str
    possessions: tuple
    english: bool
    states: tuple
    quoted: bool = False
    earlier: tuple[str, ...] = ()

    @classmethod
    def select(cls, reading, request, english):
        source = evidence_for_review(reading, request)
        if not reading and len(source) <= 240 and _QUOTED_STATE.fullmatch(source):
            # The words in the quotation have their own speaker. Never run
            # the ordinary pronoun substitutions inside them.
            if states := reported_states(source, english):
                return cls(source, (), english, states, quoted=True)
        if (not source or len(source) > 540 or _CHANGE_OF_VOICE.search(source)
                or re.search(r'\b(?:tu|tuo|tua|tuoi|tue|you|your)\b|\?', source, re.I)):
            return None
        earlier = ()
        if reading and reading.intent == 'personal_story':
            earlier = tuple(line for line in reading.reports[:-1]
                            if direct_report(line) and not _CHANGE_OF_VOICE.search(line)
                            and not re.search(r'\b(?:tu|tuo|tua|tuoi|tue|you|your)\b', line, re.I))
        # A previous "my little ..." is not ownership evidence for every
        # noun that could follow. Limit carry-over to closed noun phrases.
        owned = tuple(m[0].lower() for line in (*earlier, source) for m in _POSSESSION.finditer(line)
                      if m[2].islower() and m[2] not in ('sono','sento','hanno','aveva','disse')
                      and (line == source or not line[m.end():].strip(' .!?,;')))
        states = reported_states(source, english) if reading and reading.intent == 'distinct_feelings' else ()
        return cls(source, owned, english, states, earlier=earlier)

    def direction(self):
        if self.quoted:
            return ('The quoted speaker is the named person. Address the narrator as you.' if self.english else
                    'Nelle virgolette parla la persona nominata. Dai del tu a chi racconta.')
        if self.possessions:
            return ('Keep the user’s relationships in second person.' if self.english else
                    'Distingui chi racconta dalle persone citate.')
        return ('The user told you about this. Address them as you.' if self.english else
                'Usa la seconda persona.')

    def align(self, text):
        """Only change an attested phrase, never a new participant or a quotation."""
        if self.quoted:
            quote = _QUOTED_STATE.fullmatch(self.source)
            if not quote or len(text) > 800 or '?' in text:
                return text
            # Do not change the addressee of an unrelated message by the
            # same actor. Require the exact attributed opening and quotation.
            end = max(self.source.rfind(c) for c in '»”"') + 1
            verb = quote['said'].replace('mi ha ', 'ti ha ').replace('told me', 'told you').replace(
                'texted me', 'texted you')
            addressed_quote = self.source[:quote.start('said')] + verb + self.source[quote.end('said'):end]
            head = next((h for h in (self.source[:end], addressed_quote) if text.startswith(h)), None)
            if not head or not re.match(r'^(?:$|[.,!;]| (?:mentre|while|e|and) )', text[len(head):]):
                return text
            tail = text[len(head):]
            if narrator := quote['narrator']:
                tail = re.sub(r'^([.!;,]? (?:(?:ma|but|mentre|while|e|and) )?)(' + re.escape(narrator) + r')(?=[.!;,]|$)',
                              lambda m: m[1] + addressed(m[2], self.english), tail, flags=re.I)
            return addressed_quote + tail
        if len(text) > 800 or _CHANGE_OF_VOICE.search(text):
            return text
        if corrected := attested_action_owner(self.source, text):
            return corrected
        if (text.rstrip('!.') == self.source.rstrip('!.') and (benefit := beneficiary_action(self.source))
                and len(re.findall(r'\bme\b', self.source, re.I)) == 1):
            start, end = benefit.span('it' if benefit['it'] else 'en')
            return text[:start] + ('per te' if benefit['it'] else 'for you') + text[end:]

        def owner(m, copied=False):
            if (not copied and m[0].lower() not in self.possessions) or not m[2].islower():
                return m[0]
            token = 'your' if m[1].lower() == 'my' else 'tu' + m[1][2:]
            return (token.capitalize() if m[1][0].isupper() else token) + ' ' + m[2]
        if self.possessions and not re.search(r'\b(?:se|if|my own|invece di|al posto di|anche la mia|anche il mio)\b', text, re.I):
            text = _POSSESSION.sub(owner, text)
            if re.search(r'\b(?:non|not)\b', text, re.I):
                from .dialogue_situation import denied_position
                if correction := denied_position(self.source, text):
                    return correction
        # Compare whole event openings *after* normalizing the possessive.
        # A model may correctly say "your" but still claim the action as "I".
        # A question or reaction after the boundary belongs to the generator.
        # A generator can copy several earlier turns before its own
        # reaction. Only advance through consecutive, complete matches.
        # Stop on the first new word, including a change in polarity.
        if self.earlier:
            text = self._align_history(text, lambda m: owner(m, copied=True))
        if event := _personal_event(self.source, self.english):
            original = self.source.rstrip('!.')
            normalized = _POSSESSION.sub(owner, original)
            event = _POSSESSION.sub(owner, event)
            for opening in (original, normalized):
                # The answer can omit a leading time or place adverb.
                # Change the subject only for an otherwise complete echo.
                lead = _EVENT_LEAD.match(opening).end()
                for offset in (0, lead) if lead else (0,):
                    claim = opening[offset:]
                    if (_plain(text[:len(claim)]) == _plain(claim) and
                            (len(text) == len(claim) or text[len(claim)] in '.!')):
                        reply = event[offset:].rstrip('!.')
                        if offset:
                            reply = reply[0].upper() + reply[1:]
                        return reply + text[len(claim):]
        if len(self.states) == 2:
            text = self._reconcile_pair(text)
        # A first-person object pronoun is not covered by subject inflection.
        # Match the entire assertion, including negation, in both messages.
        for clause in _CLAUSE.split(self.source.rstrip('.!')):
            if not re.fullmatch(r'(?:non )?mi (?:ha|hanno|aveva|avevano) [a-zà-ÿ]{4,24}', clause, re.I):
                continue
            pattern = r'(?P<lead>^|[.,;!] | (?:ma|e) )(?P<claim>' + re.escape(clause) + r')(?=[.,;!]|$)'
            text = re.sub(pattern, lambda m: m['lead'] + re.sub(
                r'\bmi\b', lambda p: 'Ti' if p[0][0].isupper() else 'ti', m['claim'], flags=re.I), text, flags=re.I)
        return text

    def _align_history(self, text, owner):
        parts = []
        for line in self.earlier:
            original = line.rstrip('!.')
            normalized = _POSSESSION.sub(owner, original)
            claim = original if _plain(text[:len(original)]) == _plain(original) else normalized
            n = len(claim)
            if not n or _plain(text[:n]) != _plain(claim) or (text[n:] and text[n] not in '.!'):
                continue
            event = _personal_event(line, self.english)
            if not event and not self.english:
                # The past auxiliary also occurs after an elided object
                # ("l'ho") or before a relative clause. Change only that
                # auxiliary. Never inflect an embedded verb or a new actor.
                hit = re.fullmatch(
                    r"((?:quando |poi )?(?:l['’])?)ho ((?:appena )?[a-zà-ÿ]+(?:t[oaie]|s[oaie]|ro) [\w ’'-]+)",
                    claim, re.I)
                if hit and not re.search(r"\b(?:io|ho|mi|me|sono|avevo|ero|tu|noi|se|non)\b", hit[2], re.I):
                    event = hit[1] + ('hai ' if hit[1] else 'Hai ') + hit[2]
            sep = re.match(r'[.!]?\s*', text[n:])[0]
            parts.append((_POSSESSION.sub(owner, event).rstrip('.!') if event else text[:n]) + sep)
            text = text[n + len(sep):]
        return ''.join(parts) + text

    def _reconcile_pair(self, text):
        """Repair only a complete transposition, keeping both generated clauses."""
        sender = 'you' if self.english else 'tu'
        states = {(actor or sender).lower(): state for actor, state in self.states}
        if sender not in states or len(set(states.values())) != 2:
            return text
        # A first-person echo can attribute a feeling to the assistant.
        # Only inflect a whole clause that the narrator directly attested.
        if states[sender] not in ('bene', 'fine', 'well'):
            copy = r"I (?:am|feel)" if self.english else r"(?:io )?(?:sono|mi sento)"
            match = re.fullmatch(copy + ' ' + re.escape(states[sender]) + r'[.!]?', text, re.I)
            if match:
                return addressed(text, self.english)
        other = re.escape(next(name for name in states if name != sender))
        actor = rf'(you) (?:are|feel)|({other}) (?:is|feels)' if self.english else (
            rf'(tu) (?:sei|ti senti)|({other}) (?:è|si sente)')
        part = rf'(?:{actor}) ([a-zà-ÿ]+)'
        pair = re.fullmatch(part + r'(?:, |\. | (?:ma|mentre|but|while) )' + part + r'[.!]?', text, re.I)
        if not pair:
            return text
        a, b = (pair[1] or pair[2]).lower(), (pair[4] or pair[5]).lower()
        if a == b or (pair[3].lower(), pair[6].lower()) != (states[b], states[a]):
            return text
        return (text[:pair.start(3)] + states[a] + text[pair.end(3):pair.start(6)]
                + states[b] + text[pair.end(6):])

    def conflict(self, text, request):
        if not text or len(text) > 800 or _CHANGE_OF_VOICE.search(text) or '?' in text:
            return False
        if _WITNESS.search(text):
            return True
        from .output_contract import borrowed_user_experience
        return self.source != request and borrowed_user_experience(text, self.source)


_CONSEQUENCE = re.compile(
    r"(?P<lead>[^,;.!?\n]{10,240}),\s+(?:leaving you |forcing you to |so you had to |"
    r"costringendoti a |lasciandoti |così hai dovuto |per cui hai dovuto )"
    r"(?P<effect>[^.!?\n]{3,160})[.!]$", re.I,
)


def grounded_clause(source, answer):
    """Keep a model's attested statement when it invents a definite sequel.

    This concerns direct event acknowledgements, never speculation, advice,
    paraphrases, requests, multi-sentence answers or a partial match.
    """
    if not source or len(source) > 360 or _UNSAFE.search(source) or _UNSAFE.search(answer):
        return ''
    match = _CONSEQUENCE.fullmatch(answer.strip())
    if not match or re.search(r"\b(?:might|maybe|probably|likely|forse|probabilmente|sembra)\b",
                              answer, re.I):
        return ''
    report = source.strip().rstrip('!.')
    en = bool(re.search(r"\b(?:my|i|the|our)\b", report, re.I))
    restated = addressed(report, en)
    def key(text):
        return re.sub(r"^your ", "the ", _plain(text)) if en else _plain(text)
    if key(match['lead']) != key(restated):
        return ''
    # Only use a self-contained, directly attested lead.
    return match['lead'] + '.'


def _paired_restatement(report, followup, clauses):
    """Check a direct two-person recap, not advice or an emotional response.

    Both completed actions would have to be replaced, in the same actor
    order, with the same concrete object. Retain the supplied predicates
    and change only the two grammatical subjects and their agreement.
    """
    sender = _PERSON.fullmatch(followup)
    if (not sender or sender['subject'].casefold() != 'io' or sender['verb'] not in ('sono', 'ho')
            or report['verb'] not in ('è', 'ha')):
        return ''
    bodies = report['body'], sender['body']
    if any(not re.match(r"^[a-zà-ÿ]+(?:to|ta|so|sa) ", body)
           or re.search(r"\b(?:io|tu|mi|ti|ci|mio|mia|tuo|tua|e|o|che|poi)\b", body, re.I)
           for body in bodies):
        return ''
    owner = _listener_owner(report['subject'])
    first, second = map(_plain, clauses)
    if not first.startswith(_plain(owner)):
        first = re.sub(r'^(?:il|la) ', '', first)
    prefix = _plain(owner) + ' '
    if not first.startswith(prefix) or not second.startswith('tu '):
        return ''
    # A proposal, hedge, time change or partial overlap is not a
    # contradiction. Restrict this to two plain present-tense predicates.
    predicates = first[len(prefix):], second[3:]
    if re.search(r"\b(?:ora|oggi|poi|già|domani|magari|probabilmente|mentre|e|che|o)\b", first+' '+second):
        return ''
    if not (re.fullmatch(r'[a-zà-ÿ]{3,}(?:a|e) .+', predicates[0])
            and re.fullmatch(r'[a-zà-ÿ]{3,}i .+', predicates[1])):
        return ''
    if any(_plain(body).split()[0][:3] == pred[:3] for body, pred in zip(bodies, predicates)):
        return ''
    # Require the full object, not just a word similar to the input.
    obj = _plain(bodies[0]).split(' ', 1)[1]
    if len(obj) < 4 or predicates[0].split(' ', 1)[1] != obj:
        return ''
    aux = 'sei' if sender['verb'] == 'sono' else 'hai'
    return f"{owner} {report['verb']} {bodies[0]}. Tu {aux} {bodies[1]}."


def _collapsed_actors(report, followup, claim, en):
    """Two distinct completed actions, both attributed to the listener."""
    sender = _PERSON.fullmatch(followup)
    if not sender or _plain(sender['subject']) != ('i' if en else 'io'):
        return ''
    forms = {'has': 'have', 'have': 'have'} if en else {'è': 'sei', 'sono': 'sei', 'ha': 'hai', 'ho': 'hai'}
    if report['verb'] not in forms or sender['verb'] not in (('have',) if en else ('sono', 'ho')):
        return ''
    bodies = report['body'], sender['body']
    if _plain(bodies[0]) == _plain(bodies[1]) or any(
        not re.fullmatch(r"[a-zà-ÿ]+(?:to|ta|so|sa|ed|en) [\w’' -]+", body)
        or re.search(r"\b(?:io|tu|mi|ti|ci|mio|mia|tuo|tua|e|o|che|poi|i|you|my|your|and|or)\b", body, re.I)
        for body in bodies
    ):
        return ''
    listener = 'you' if en else 'tu'
    other, own = (f"{listener} {forms[part['verb']]} {part['body']}" for part in (report, sender))
    for pair in ((other, own), (own, other)):
        if _plain(claim) == _plain((' and ' if en else ' e ').join(pair)):
            subject = _listener_owner(report['subject'])
            return f"{subject} {report['verb']} {bodies[0]}. {own[0].upper() + own[1:]}."
    return ''


def _reorient_possessive(source, answer):
    """Align the owner of an exactly repeated subject, even across a join."""
    if len(source) > 360 or len(answer) > 480 or _UNSAFE.search(source):
        return ''
    parts = _CLAUSE.split(source.strip().rstrip('!.'))
    if len(parts) not in (1, 2):
        return ''
    report = _PERSON.fullmatch(parts[0])
    if not report or not re.fullmatch(r'(?:(?:il |la )?mi[oa]|my) [a-zà-ÿ]+', report['subject'], re.I):
        return ''
    if re.search(r'\b(?:my|your|our|you|i|me|mi|mio|mia|tu|io|ti|tuo|tua|e|and|che|that)\b',
                 report['body'], re.I):
        return ''
    en = report['subject'].casefold().startswith('my ')
    if report['verb'] not in (('is', 'was', 'has') if en else ('è', 'era', 'ha', 'aveva', 'sta')):
        return ''
    # A second clause must already refer to the correct listener. Never
    # carry the change across a quotation, comparison or unverified sequel.
    answer = answer.strip()
    if len(parts) == 2:
        claim = re.sub(r"^(?:(?:mi dispiace, ma )?non è vero|that is false): ", '', answer, flags=re.I)
        if repaired := _collapsed_actors(report, parts[1], claim.rstrip('.!'), en):
            return repaired
    if _UNSAFE.search(answer):
        return ''
    clauses = _CLAUSE.split(answer.rstrip('!.'))
    if len(clauses) != len(parts):
        return ''
    if len(parts) == 2:
        if not parts[1].casefold().startswith('i ' if en else 'io '):
            return ''
        if _plain(clauses[1]) != _plain(addressed(parts[1], en)):
            if not en and ' mentre ' in answer.casefold():
                return _paired_restatement(report, parts[1], clauses)
            return ''
    incoming = _plain(clauses[0])
    expected = _plain(parts[0])
    if not en and expected.startswith(('mio ', 'mia ')):
        incoming = incoming.removeprefix('il ' if expected.startswith('mio ') else 'la ')
    if incoming != expected or not (echo := _PERSON.fullmatch(clauses[0])):
        return ''
    return _listener_owner(report['subject']) + answer[echo.end('subject'):]


def check_event(reading, request, answer):
    source = evidence_for_review(reading, request)
    if not source:
        return None
    if corrected := grounded_clause(source, answer):
        return corrected, 'verified_event_clause'
    if corrected := event_conflict(source, answer):
        return corrected, 'verified_event_polarity'
    if corrected := _reorient_possessive(source, answer) or reorient_account(source, answer):
        return corrected, 'verified_event_speaker'
    return None


_EVENT_LEAD = re.compile(r'(?:(?:oggi|ieri|stamattina|stasera|lì|qui|today|yesterday|there|this morning) )?', re.I)


def _personal_event(text, english):
    """Inflect an attested first-person action, preserving any initial adverb."""
    if not direct_report(text) or not re.fullmatch(r"[\w ’'-]{4,210}[.!]?", text):
        return ''
    lead = _EVENT_LEAD.match(text).end()
    body = text[lead:]
    if not re.match(r"(?:ho (?:appena )?[a-zà-ÿ]+(?:to|so|ro)|sono (?:stat|andat|tornat)[oa] (?:in|al|alla|a|dal|dalla)|"
                    r"I (?:[a-z]+ed|lost|got|made|saw|met|went to|was at)) ", body, re.I):
        return ''
    if re.search(r'\b(?:che|se|lui|lei|dice|detto|chiede|e|ma|if|that|said|and|but)\b', body, re.I):
        return ''
    changed = addressed(body, english)
    return text[:lead] + changed if changed != body else ''


def reanchor_copied_report(reading, answer):
    """Align a verbatim user action in a follow-up, never an inferred speaker.

    Only paraphrase the grammatical person of an exact, complete opening.
    The rest of the generated response still has to pass candidate review.
    """
    if not reading or reading.intent not in ('accumulation', 'motive', 'reported_question'):
        return ''
    if len(reading.reports) < 2 or not answer or len(answer) > 800:
        return ''
    report = reading.reports[0].strip()
    if not direct_report(report) or not report.endswith(('.', '!')):
        return ''
    opening = answer[:len(report)]
    if not opening.endswith(('.', '!')) or _plain(opening[:-1]) != _plain(report[:-1]):
        return ''
    tail = answer[len(report):]
    if tail and not tail[0].isspace():
        return ''
    if re.match(r'^(?:oggi|ieri) ho ', opening, re.I) and (event := _personal_event(opening, reading.english)):
        return event + tail
    # Require explicit first-person past action, no inferred role or
    # ambiguous "sono", reported speech, code, or unverified insertions.
    if not re.search(r"(?i)(?:^| e )ho [a-zà-ÿ]+(?:to|so|ro)\b|(?:^| and )I (?:[a-z]+ed|lost|got|made|saw|met)\b", opening):
        return ''
    if re.search(r'[<>{}\[\]:\n]|\b(?:citato|diceva|chiesto|riportato|detto|asked|quoted|said)\b', opening, re.I):
        return ''
    changed = addressed(opening, reading.english)
    return changed + tail if changed != opening else ''


def reviewed_recall(answer, history):
    """Retain a complete answer about missing evidence, not an invented exchange.

    Only a local, explicitly scoped lookup with no prior assistant turn.
    Never join fragments or use this to generate a statement of absence.
    """
    if any(row.role == 'assistant' for row in history) or len(answer) > 720:
        return ''
    match = re.fullmatch(
        r"(?P<detail>(?:non mi hai (?:detto|riferito|indicato|specificato)|"
        r"you (?:did not|didn['’]t|haven['’]t) (?:say|tell|mention|specify)) [^.!?\n]{4,190}\.)\s+"
        r"(?:ti ho (?:già )?chiesto|ho (?:semplicemente |già )?chiesto|i (?:already )?asked you)\b"
        r"[^.!?\n]{2,360}[.!]", answer.strip(), re.I)
    return match['detail'] if match else ''


def separate_echo(payload, text):
    """Keep the original reply if the generator also pasted the whole exchange.

    Two complete paragraphs are required. No partial quotes, sentence splicing
    or guesses about the intended end of a fragment.
    """
    if not payload or len(text) > 1600 or '\n' not in payload:
        return text
    parts = re.split(r'\n[ \t]*\n', text.strip())
    if len(parts) != 2:
        return text
    for copied, reply in (parts, reversed(parts)):
        if (_plain(copied) == _plain(payload) and _plain(reply) != _plain(payload)
                and len(reply.split()) >= 4 and reply.strip().endswith(('.', '!', '?'))):
            return reply.strip()
    return text


def reported_receiver(reports, answer, *, speaker=''):
    """Correct an attested reported question copied into assistant coordinates."""
    if not reports or len(answer) > 640 or re.search(r'[«»“”"`<>?]', answer):
        return ''
    report = reports[-1].strip().rstrip('.!')
    # A reply can recap the meeting and the question in the same breath.
    # Compare both clauses against the original reports. Never search for
    # a free-floating pronoun after an unknown change of speaker.
    if len(reports) == 2 and report.lower().startswith('mi ha chiesto '):
        source = reports[0].strip().rstrip('.!')
        if listener := _personal_event(source, False):
            for opening in (source, listener):
                for join in ('. ', '.\n', ' e '):
                    if not answer.startswith(opening + join):
                        continue
                    rest = answer[len(opening + join):]
                    if not rest.lower().startswith(('mi ha chiesto ', 'ti ha chiesto ')):
                        return ''
                    if aligned := _align_question(report, rest):
                        if join == ' e ':
                            aligned = aligned[:1].lower() + aligned[1:]
                        return listener + join + aligned
                    return ''
    if aligned := _align_question(report, answer):
        return aligned
    # The model can supply the previously implicit speaker, or leave
    # the frequency implicit. A different count or name cannot match.
    if not speaker:
        return ''
    lead = _listener_owner(speaker) if re.match(r'^mi[oa] ', speaker, re.I) else speaker
    if answer.startswith(lead + ' '):
        tail = answer[len(lead) + 1:]
    else:
        lead, tail = '', answer
    if not tail.lower().startswith(('mi ha chiesto ', 'ti ha chiesto ')):
        return ''
    # The source name, when present, must be the name resolved from the
    # eligible user report. No name or predicate is taken from the draft.
    source = report.removeprefix(speaker + ' ')
    compact = re.sub(r'(?i)^(mi ha chiesto) (?:due|tre|quattro|più|[0-9]+) volte ', r'\1 ', source)
    for form in dict.fromkeys((source, compact)):
        if fixed := _align_question(form, tail):
            return (lead + ' ' + fixed[:1].lower() + fixed[1:]) if lead else fixed
    return ''


def _align_question(report, answer):
    from .dialogue_perspective import reported_predicate
    if '\n' in answer:
        first, rest = answer.split('\n', 1)
        if not first.endswith(('.', '!')):
            return ''
        aligned = _align_question(report, first)
        return aligned + '\n' + rest if aligned else ''
    matched = re.fullmatch(
        r"(?P<name>[A-ZÀ-Þ][a-zà-ÿ]{1,24} )?(?i:mi) (?P<link>ha chiesto "
        r"(?:(?:due|tre|quattro|più|[0-9]+) volte )?(?:come|se) )(?P<clause>[^;:,.?!]{3,76})", report)
    if not matched or re.search(r"\b(?:e|ma|io|tu|lui|lei|loro|ci|non|anche|che|forse)\b", matched['clause'], re.I):
        return ''
    # Change only a full, unambiguous reported predicate, preserving the
    # model's own continuation. A guess about the motive remains a guess.
    clause = matched['clause']
    # 'Sono' can mean both 'I am' and 'they are'. Restrict the projection
    # to an agreeing singular predicate without another explicit subject.
    if re.search(r"\bsono\b", clause, re.I) and not re.fullmatch(
        r"sono [a-zà-ÿ]+(?:ato|ata|ito|ita|uto|uta|eso|esa|sto|sta|rto|rta)"
        r"(?: (?:a|in|da|al|alla|per) [a-zà-ÿ]+){0,2}", clause):
        return ''
    aimed = reported_predicate(clause)
    if aimed == clause:
        return ''
    # The model may already have shifted the recipient (mi -> ti) but
    # left the embedded verb in the first person. Require the exact speaker
    # and core predicate. Only a trailing time adjunct can be omitted.
    name = matched['name'] or ''
    lead = answer[:3] if name and answer[:3].lower() == 'se ' else ''
    owner = lead + name
    link = ' ' + matched['link']
    variants = [clause]
    if adjunct := re.search(r" (?:prima|dopo) (?:il|la|un|una) [a-zà-ÿ]+$", clause):
        variants.append(clause[:adjunct.start()])
    for original in variants:
        target = reported_predicate(original)
        if target == original:
            continue
        corrected = owner + ('ti' if owner else 'Ti') + link + target
        subjects = [owner + pronoun + link for pronoun in ('mi', 'ti')]
        # A first/second-person auxiliary in place of "mi ha" moves
        # the question to the listener. Only realign the complete event.
        if not name:
            subjects.extend(aux + link[3:] for aux in ('Ho', 'Hai'))
        for subject in subjects:
            for form in (original, target):
                prefix = subject + form
                # Emphasis and typographic apostrophes do not change a role.
                mark = '**' if answer.startswith('**') else ''
                end = len(mark) + len(prefix)
                if (_plain(answer[len(mark):end]) == _plain(prefix)
                        and answer[end:].startswith(('.', '!', ','))
                        and (not mark or answer[end+1:].startswith(mark))
                        and _plain(prefix) != _plain(corrected)):
                    return mark + corrected + answer[end:]
    return ''
