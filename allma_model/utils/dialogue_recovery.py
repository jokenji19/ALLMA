"""Resume a withheld turn from scoped history, never from the rejected prose.

The history projection is disposable: notices remain in the actual transcript.
Only a content-free conversational opening can receive a local clarification;
substantive questions, emotions and output instructions still need the pipeline.
"""
import re
import unicodedata

EXPLANATION_SOURCE = 'runtime_recovery_explanation'
GUARD_FAILURES = frozenset({
    'subject_mismatch', 'dialogue_repetition', 'unsupported_personal_claim',
    'identity_conflict', 'format_mismatch', 'unbacked_source_claim',
    'instruction_echo', 'repetition', 'internal_commentary',
})


def _plain(text):
    return ' '.join(re.findall(r'\w+', unicodedata.normalize('NFKC', str(text or '')).casefold()))


_EXPLANATION_LANGUAGES = {
    'cosa intendi': 'it', 'che significa': 'it', 'cosa significa': 'it', 'cosa vuol dire': 'it',
    'cosa vuoi dire': 'it', 'in che senso': 'it',
    'what do you mean': 'en', 'what does that mean': 'en',
    'qué quieres decir': 'es', 'qué significa eso': 'es', 'a qué te refieres': 'es',
    'que quieres decir': 'es', 'que significa eso': 'es', 'a que te refieres': 'es',
}
_FAILURE_QUESTIONS = frozenset({
    'perché hai bloccato la risposta', 'perche hai bloccato la risposta', 'why was the answer blocked',
})
_MISSED_ANSWER = {
    'it': r'perch[eé] non (?:mi )?hai risposto(?: (?:alla (?:mia |ultima )?domanda|al (?:mio |precedente )?messaggio))?',
    'en': r'why (?:didn t|did not) you (?:reply|respond|answer)(?: (?:to )?(?:me|my (?:last )?(?:question|message)))?',
    'es': r'por qu[eé] no (?:me )?(?:respondiste|contestaste)(?: (?:a )?(?:mi |la )?(?:pregunta|mensaje))?',
}
_QUOTED_MISS = re.compile(
    r'\s*(?:prima )?ti ho (?:chiesto|fatto(?: questa| la)? domanda)\s*:?\s*'
    r'(?:"([^"\n]+)"|«([^»\n]+)»|“([^”\n]+)”)\s*[.!]?\s*(?:e |ma )?(?:tu )?'
    r'non (?:mi )?hai risposto[.!]?\s*perch[eé][?!\.]*\s*', re.I)


def missed_answer_request(message):
    if len(message) > 400:
        return None
    if found := _QUOTED_MISS.fullmatch(message):
        return 'it', next(part for part in found.groups() if part is not None).strip()
    text = _plain(message)
    for language, pattern in _MISSED_ANSWER.items():
        if re.fullmatch(pattern, text):
            return language, None
    return None


def explanation_request(message):
    return _EXPLANATION_LANGUAGES.get(_plain(message))


def clarification_question(message):
    text = _plain(message)
    return text in _EXPLANATION_LANGUAGES or text in _FAILURE_QUESTIONS or bool(missed_answer_request(message))


def technical_notice(record):
    metadata = record.get('metadata', {}) if isinstance(record, dict) else getattr(record, 'metadata', {})
    return (metadata or {}).get('source') == EXPLANATION_SOURCE


def opening_recovery(message):
    if (not isinstance(message, str) or len(message) > 220
            or re.search(r'[\n«»“”"`]', message) or message.strip().startswith("'")):
        return None
    query = _plain(message)
    prefix = r'(?:(?:bene|sto bene|tutto bene|grazie|ok|va bene)(?: grazie)? (?:ma |però |e )?)?'
    italian = re.fullmatch(prefix + r'(?:(?:io )?ho (?:un dubbio|una domanda|un problema)|'
        r'(?:vorrei|volevo|voglio|posso) (?:farti|porti) (?:una domanda|un quesito)|'
        r'(?:vorrei|volevo|voglio) (?:chiederti|dirti) (?:una cosa|qualcosa)|'
        r'posso (?:chiederti|dirti) (?:una cosa|qualcosa))', query)
    english = re.fullmatch(r'(?:(?:i m fine|i am fine|thanks|okay)(?: but| and)? )?'
        r'(?:i have a (?:question|doubt|concern)|(?:can|may) i ask you (?:a question|something)|'
        r'i (?:would like|want) to ask you (?:a question|something))', query)
    if not italian and not english:
        return None
    if english:
        answer = 'What would you like to ask?' if 'question' in query or 'ask' in query else 'What is on your mind?'
    else:
        answer = 'Dimmi pure: qual è il dubbio?' if 'dubbio' in query else 'Dimmi pure: di che cosa si tratta?'
    return {'content': answer, 'source': 'grounded_dialogue_recovery',
            'evidence': [{'kind': 'dialogue_opening', 'text': message}],
            'language': 'it' if italian else 'en'}


def unanswered_attempt(history, quoted=None):
    """Only the latest failure, across adjacent host explanations, is pending.

    Callers must scope history by user and conversation. A new substantive turn,
    a successful answer, or cancellation ends this chain; no archive is created.
    """
    index = len(history) - 1
    if quoted is not None:
        match = next((i for i in range(len(history) - 1, -1, -1)
                      if history[i].role == 'user' and _plain(history[i].content) == _plain(quoted)), None)
        if match is None or match + 1 >= len(history):
            return None
        index = match + 1
    while index >= 1:
        reply, request = history[index], history[index - 1]
        metadata = getattr(reply, 'metadata', {}) or {}
        if reply.role != 'assistant' or request.role != 'user':
            return None
        if (metadata.get('source') == EXPLANATION_SOURCE
                and clarification_question(request.content)):
            index -= 2
            continue
        reason = (metadata.get('generation') or {}).get('status')
        if metadata.get('is_valid') is False and reason in GUARD_FAILURES:
            return {'request': request, 'reason': reason, 'meta': metadata}
        return None
    return None


def dialogue_history(history):
    """Exclude host error explanations and their questions from model context.

    Keep the unanswered request, genuine answers, and every durable event.
    In particular a user asking to explain an actual answer is not removed.
    """
    projected = []
    for turn in history:
        if turn.role == 'assistant' and technical_notice(turn):
            if projected and projected[-1].role == 'user' and clarification_question(projected[-1].content):
                projected.pop()
            continue
        projected.append(turn)
    return projected
