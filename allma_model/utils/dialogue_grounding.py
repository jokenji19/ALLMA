"""Speaker and event evidence shared by dialogue planning and answer review.

No model dependencies. Evidence comes only from eligible user reports, never
from an earlier assistant prediction or a proposed response.
"""
from dataclasses import dataclass, replace
import re

from .dialogue_perspective import BoundSpan, addressed, direct_report, event_conflict, grounded_view, reorient_account


# Resolve only a closed question on the same predicate. Negations, changes
# of tense, quotations, coordination and additional possible owners abstain.
_QUERY = re.compile(
    r"^(?:(?:e|and) )?(?P<who>chi|who) (?P<verb>è|era|ha|aveva|sta|is|was|has|had|did) "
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
    if not any(re.search(r'\b' + re.escape(word) + r'\b', report, re.I)
               for word in re.findall(r'[^\W\d_]{5,}', q['body'])):
        return None
    return PersonReference(report, query, _bind(report, query, q))


def person_span(report, query):
    """Return one attested subject, expressed from the listener's perspective."""
    q = _QUERY.fullmatch(query.strip())
    return _bind(report, query, q) if q else None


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
    if reading and reading.intent in ('irony', 'relief', 'setback', 'joy', 'mixed', 'listening', 'tension'):
        return reading.reports[0] if len(reading.reports) == 1 else ''
    return request if not reading else ''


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


def _reorient_possessive(source, answer):
    """Align the owner of an exactly repeated subject, even across a join."""
    if len(source) > 360 or len(answer) > 480 or _UNSAFE.search(source) or _UNSAFE.search(answer):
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


def reported_receiver(reports, answer):
    """Correct an attested reported question copied into assistant coordinates."""
    if not reports or len(answer) > 640 or re.search(r'[«»“”"`<>?\n]', answer):
        return ''
    report = reports[-1].strip().rstrip('.!')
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
    aimed = addressed(clause)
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
        target = addressed(original)
        if target == original:
            continue
        corrected = owner + ('ti' if owner else 'Ti') + link + target
        for pronoun in ('mi', 'ti'):
            for form in (original, target):
                prefix = owner + pronoun + link + form
                if (answer[:len(prefix)].casefold() == prefix.casefold()
                        and answer[len(prefix):].startswith(('.', '!', ','))
                        and prefix.casefold() != corrected.casefold()):
                    return corrected + answer[len(prefix):]
    return ''
