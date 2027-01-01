"""Transient interpretation of conversational intent, independent of the generator.

The output is guidance and attributed user evidence. It is never a reply, a
memory write, a confidence score about a person, or an instruction to act.
"""

from dataclasses import dataclass
import re

from .dialogue_situation import IntentQuestion
from .dialogue_grounding import PersonReference, person_reference
from .memory_evidence import user_report

# Limit the scope of the compact frame. Other requests keep their full
# instructions, conversation history, tools and output checks.
_EXCLUDE = re.compile(
    r'[\n<>`"«»“”]|\b(?:immagina|supponi|esempio|personaggio|poesia|racconto di fantasia|'
    r'istruzioni|prompt|ignore|pretend|imagine|example|character|roleplay|instructions|'
    r'medic\w*|diagnos\w*|farmac\w*|suicid\w*|farmi (?:del )?male|kill myself|self.harm|'
    r'emergenz\w*|pericolo|danger|trauma|abuso|violenz\w*|abuse)\b',
    re.I,
)
_ADVICE = re.compile(
    r"\b(?:cosa (?:faccio|posso fare)|come (?:faccio|posso)|mi consigli|dammi|"
    r"vorrei (?:anche )?(?:un consiglio|aiuto)|what should|how (?:do|can)|give me|help me)\b",
    re.I,
)
_LISTEN = re.compile(
    r"\b(?:voglio solo sfogarmi|volevo (?:solo )?sfogarmi|(?:voglio|vorrei) (?:solo parlare|(?:solo )?essere ascoltat[oa])|"
    r"non (?:cerco|voglio) (?:consigli|soluzioni)|ascoltami e basta|"
    r"(?:i |i'd )?(?:just )?(?:need|want) to vent|no advice|just listen|don['’]t want advice)\b",
    re.I,
)
# One requested action with a self-contained background. Multi-part
# instructions, open follow-ups and formatted tasks keep their normal path.
_SINGLE_TIP = re.compile(
    r"[^?!;:]{3,170}[.!]\s+(?:mi dai un consiglio|can you give me (?:one tip|a suggestion))"
    r"(?: (?:per|su|for|about) (?![^?]*\b(?:e|and|poi|anche|also|then)\b)[^?!;:.]{2,88})?\?", re.I)
_COMPANY = re.compile(r"(?:mi fai (?:un po['’] di )?compagnia|(?:can you )?keep me company)\s*[?.!]*$", re.I)
_PERSONAL = re.compile(
    r"\b(?:io|ho|sono|mi|mio|mia|devo|ci tenevo|speravo|vorrei|aspettavo|i|me|my|i['’]m|i['’]ve)\b", re.I
)
_ADDRESS = re.compile(
    r"\b(?:mi (?:ha|aveva|hanno) (?:chiesto|scritto|detto|risposto)|mi (?:chiede|dice)|"
    r"(?:asked|told|texted|wrote to|said to) me|keeps asking me)\b",
    re.I,
)
_MEETING = re.compile(
    r"\b(?:ho parlato con|ho incontrato|ho sentito|ho rivisto|i (?:spoke to|talked to|met|saw|called))\b",
    re.I,
)
_REPEATED = re.compile(
    r"\b(?:ancora|di nuovo|più volte|(?:\d+|due|tre|quattro) volte|continua a|again|twice|keeps|times)\b",
    re.I,
)
_CONCERN = re.compile(
    r"\b(?:abbastanza|a sufficienza|come sto|sto bene|mangio|dormo|ho bisogno|sono arrivat[oa]|"
    r"enough|i was ok|i was okay|how i was|i need|i got home)\b",
    re.I,
)
_ACCESS = re.compile(
    r"\b(?:se (?:[\w’'-]+ ){0,3}(?:riesco|riuscirò|troverò|posso|ho modo)|come (?:torno|tornerò|rientro)|"
    r"(?:if|whether) i (?:could|can|have a way|would be able)|how i (?:get|would get))\b",
    re.I,
)
_MISSING = re.compile(
    r"\b(?:non (?:si è presentat[oa]|mi hanno (?:pres[ao]|scelt[ao]|accettat[ao])|è (?:venut[oa]|arrivat[oa])|"
    r"sono (?:riuscit[oa]|entrato|entrata))|mi hanno (?:respint[oa]|scartat[oa])|"
    r"didn['’]t (?:show up|get (?:in|it|the job))|never showed up|turned me down|i was rejected)\b",
    re.I,
)
_PHYSICAL = re.compile(
    r"\b(?:ho (?:lo stomaco chiuso|un nodo (?:in gola|allo stomaco)|il cuore in gola)|"
    r"mi tremano le (?:mani|gambe)|my stomach is in knots|i have butterflies)\b",
    re.I,
)
_UPCOMING = re.compile(
    r"\b(?:domani|stasera|devo|fra|tra|prima di|tomorrow|tonight|i have to|before)\b", re.I
)
_AMBIVALENCE = re.compile(
    r"\b(?:ma|però|eppure|allo stesso tempo|da una parte|but|yet|at the same time)\b", re.I
)
_LOSS = re.compile(
    r"\b(?:mi dispiace|mi (?:manca|mancher\w+)|mi pesa|mi rattrista|faccio fatica|i(?:['’]ll| will)? miss|it hurts)\b",
    re.I,
)
_JOY = re.compile(
    r"\b(?:sono (?:felice|content[oa]|orgoglios[oa]|fier[oa])|i(?: am|['’]m) (?:happy|proud|glad|excited))\b",
    re.I,
)
_IMPLIED_NOISE = re.compile(r"\b(?:blasting|blaring|a tutto volume|assordante|a palla)\b", re.I)
_SILENCE_GOAL = re.compile(
    r"\b(?:call|meeting|record|study|sleep|riunione|telefonata|registrare|dormire|studiare)\b", re.I
)
_NOISE_OWNER = re.compile(r"\b(?:my|mi[oa]|il mio|la mia|the|un[oa]?) [\w’']+ (?:is|sta|tiene|ha)\b", re.I)
_EN = re.compile(r"\b(?:i|i['’]m|my|me too|was|the|you|i['’]ll|i['’]ve|she|he|what|just|how|they|please)\b")
_DENIED = re.compile(
    r"\b(?:non (?:sono|mi sento|voglio|ho bisogno di)|i['’]m not|i don['’]t|not really)\b", re.I
)
_GAIN = frozenset(('joy', 'pride', 'relief', 'excitement', 'gratitude'))
_NEGATIVE = frozenset(
    (
        'sadness',
        'disappointment',
        'anxiety',
        'fear',
        'fatigue',
        'anger',
        'nostalgia',
        'loneliness',
        'frustration',
    )
)


@dataclass(frozen=True)
class Reading:
    intent: str
    direction: str
    reports: tuple[str, ...]
    english: bool
    question: str = ''
    utterance: str = ''
    reference: PersonReference | None = None

    @property
    def empty_local_lookup(self):
        """A single question scoped to an empty chat has no prior evidence."""
        return bool(self.intent == 'local_recall' and not self.reports
                    and re.fullmatch(r'[^.!?;:]+[?]', self.question.strip())
                    and not re.search(r'\b(?:e|poi|anche|oppure|and|then|also|or)\b',
                                      self.question, re.I))

    def goal(self, preferences=None):
        # The goal contains no text supplied by either speaker.
        preferences = preferences or {}
        direction = self.direction
        if self.intent == 'irony' and preferences.get('humor') == 'serious':
            direction = ('Take the frustration behind the irony seriously.' if self.english
                         else 'Prendi sul serio il disappunto dietro l’ironia.')
        if self.intent in ('reconnection', 'company') and preferences.get('questions') == 'restrained':
            direction = ('Stay with this personal moment without probing.' if self.english
                         else 'Accogli il momento personale senza fare domande.')
        return direction

    @property
    def speaker(self):
        return _speaker(self.reports) if self.reports and self.intent in ('reported_question', 'motive') else ''

    def perspective(self):
        """Trusted turn-local roles and tone, without any text from the chat."""
        if self.intent in ('reported_question', 'motive'):
            if not re.search(r"\b(?:chiesto|chiede|asked|asking)\b", self.reports[-1], re.I):
                return ('The user received this message.' if self.english else
                        'Il messaggio è stato rivolto a chi ti scrive.')
            return ('The user received a question from someone else.' if self.english else
                    'Chi ti scrive ha ricevuto una domanda da una terza persona.')
        if self.intent == 'quiet':
            return ('The user needs quiet. Someone else is making noise.' if self.english else
                    'Chi scrive ha bisogno di silenzio. Il rumore viene da altri.')
        return None

    def frame(self, preferences=None):
        if self.intent in ('personal_story', 'assessment'):
            # Keep the actual wording, but separate the narrator's earlier
            # turns from the live message. A transcript invites continuation
            # in the first person and makes the old topic look current.
            # This payload is a *user* turn. "You said" here would
            # attribute all earlier first-person reports to the assistant.
            earlier = '\n'.join(self.reports if self.question else self.reports[:-1])
            latest = self.question or self.reports[-1]
            if self.question or len(self.reports) > 2:
                # With several lines, a blank line alone can look like
                # another paragraph of prose to continue. Mark which turn
                # is live, in the same data channel as the earlier turns.
                prior, current = (('Earlier messages', 'Latest message') if self.english
                                  else ('Messaggi precedenti', 'Ultimo messaggio'))
                if self.question:
                    current = 'Question' if self.english else 'Domanda'
                earlier = f'{prior}\n{earlier}'
                latest = f'{current}\n{latest}'
            return self.direction, f'{earlier}\n\n{latest}' if earlier else latest
        style = ('Reply naturally in English to the person telling you this. Stay with their account.'
                 if self.english else
                 'Rispondi in italiano a chi ti scrive. Dagli del tu e resta sui fatti.')
        if self.intent == 'local_recall':
            style = ('Address the speaker as you. Answer the last question directly.'
                     if self.english else 'Dai del tu. Rispondi direttamente alla domanda finale.')
        if self.intent == 'gesture':
            style = ('Answer the question directly in one natural English sentence.'
                     if self.english else 'Rispondi direttamente alla domanda in una frase naturale in italiano.')
        if self.intent in ('motive', 'reported_question'):
            style = ('Respond conversationally in English.' if self.english else 'Rispondi in italiano in una frase naturale.')
        if self.intent in ('irony', 'relief', 'accumulation',
                           'mixed', 'setback', 'listening', 'tension', 'company', 'reconnection',
                           'distinct_feelings'):
            style = ('Reply briefly in natural English. Stick to the facts. Address the speaker as you.'
                     if self.english else
                     'Rispondi brevemente in italiano dando del tu. Resta sui fatti del racconto.')
        if not self.english and (preferences or {}).get('formality') == 'formal':
            style = 'Rispondi in italiano con tono formale.'
        # A follow-up about a motive is not a replay of the report. Preserve
        # the user's actual question, separate from the evidence behind it.
        data = '\n'.join(self.reports)
        # Keep the actual words that express the tone. They are evidence
        # of an attitude, separate from the event in Viewpoint.facts.
        if self.utterance:
            data = self.utterance
        if self.question:
            data += ('\n' if data else '') + self.question
        # Keep attribution in the ordinary instruction for every engine.
        # No prefilled words in the reasoning or in the reply.
        return ' '.join(filter(None, (self.perspective(), self.goal(preferences), style))), data

    def exposes_guidance(self, text):
        """A plan about the generator is not the answer to an ordinary chat turn."""
        if not text or self.intent not in ('reported_question', 'motive', 'local_recall', 'distinct_feelings'):
            return False
        marker = _GENERATION_NOTE.search(text)
        return bool(marker and not any(_GENERATION_NOTE.search(part) for part in (*self.reports, self.question)))

    def attributed(self, data):
        # Annotate only the model input. Keep the report, evidence, and
        # user's question verbatim in history and out of system instructions.
        # Do not prefix accounts with labels: some generators reproduce
        # them verbatim as if they were part of the speaker's words.
        # The system goal already distinguishes irony from relief.
        if self.intent != 'motive':
            return data
        speaker = self.speaker
        if not speaker or (len(self.reports) > 1 and re.match(r'(?i)^(?:mi[oa]|un|una) ', speaker)):
            return data
        return (f'{speaker} → user\n' if self.english else
                f'{speaker} → utente\n') + data


def _recent(history, *, reported_speech=False):
    for row in reversed(history[-6:]):
        if row.role != 'user':
            continue
        text = row.content.strip()
        if (
            len(text) <= 240
            and not _EXCLUDE.search(re.sub('[«»“”"]', '', text) if reported_speech else text)
            and not text.endswith('?')
            and user_report(row)
        ):
            return text
        break
    return ''


_GENERATION_NOTE = re.compile(
    r"\b(?:il prompt (?:dice|chiede|specifica)|the prompt (?:says|asks|specifies)|"
    r"la (?:mia|tua) risposta (?:non )?(?:deve|dovrebbe) (?:basarsi|essere|contenere)|"
    r"(?:my|your) (?:reply|answer) (?:should|must) (?:not )?(?:be|include)|"
    r"devo (?:informare|dire) (?:all[’']|l[’'])utente)\b", re.I)
_GESTURE = re.compile(
    r"(?:[^?!;:]{1,60}\.\s+)?(?:(?:secondo te,? )?(?:cosa|che cosa|che) "
    r"(?:vuol(?:e)? dire|significa) (?:quel|questo) gesto|what (?:could|does|did) "
    r"(?:that|this) gesture mean)\?", re.I)
_BENEFICIARY = re.compile(r"\b(?:per me|mi ha|for me|to me)\b", re.I)
_LOCAL_LOOKUP = re.compile(
    r"^(?:che cosa|cosa|quale|dove|chi|quando|what|which|where|who|when)\b"
    r"(?=[^?]{0,150}\b(?:in questa (?:chat|conversazione)|in this (?:chat|conversation))\b)"
    r"[^?]{0,120}\b(?:ti ho|ti avevo|ho detto|ho scritto|did i|have i|i told you)\b", re.I)

_INFERENCE = re.compile(
    r"^(?:secondo te,? |cosa (?:sai|sappiamo) |che cosa sappiamo |"
    r"do (?:you think|we know) |what do (?:we|you) know )", re.I)
_OUTCOME_QUERY = re.compile(
    r"^(?:(?:alla fine|poi|in the end|so),? )?(?:chi |who |"
    r"(?:has|did|have) (?:he|she|they) |(?:lui |lei )?ha (?:già|poi) )", re.I)
_INTENTION = re.compile(
    r"\b(?:volev\w+|sperav\w+|intendev\w+|vorrebbe\w*|potrebbe\w*|"
    r"wanted|intended|planned|hoped|offered|might|could)\b", re.I)
_CLAUSE_BREAK = re.compile(
    r"[,;:.!?]|\b(?:e|ma|poi|anche se|alla fine|però|mentre|invece|"
    r"and|but|then|although|finally|eventually|while|instead)\b", re.I)


def _single_intention(reports):
    """An isolated intention is evidence for a plan, not for its result."""
    if len(reports) != 1:
        return False
    clause = reports[0].strip().rstrip('.!')
    match = _INTENTION.search(clause)
    if (not match or match[0].casefold() in ('could', 'might', 'offered')
            or match[0].casefold().startswith('potrebbe') or _CLAUSE_BREAK.search(clause[match.end():])):
        return False
    # Do not let a later plan obscure an outcome that was stated first.
    prefix = clause[:match.start()].strip()
    return bool(prefix and re.fullmatch(
        r"[A-ZÀ-Þ][\w’'-]*(?: (?:e|and) [A-ZÀ-Þ][\w’'-]*)?(?: both)?",
        prefix))


_REFERENT = re.compile(
    r"\b(?:lui|lei|(?:gli|le) (?=è|ha|sarà|piac|interess)|sua|suo|suoi|sue|loro|quel\w+|quest\w+|"
    r"he|she|it|they|that|this|him|her|his|their)\b", re.I)


def _assessment(text, history):
    """Keep observations separate from a question about someone's outcome or state.

    Never infer a decision from an intention. Only the model interprets
    these turns. An earlier question is not evidence that it happened.
    """
    from .conversation_thread import short_exchange
    inference = _INFERENCE.match(text)
    if not history or not (inference or _OUTCOME_QUERY.match(text)) or _ADVICE.search(text) or not (
        re.fullmatch(r'[^.!?;:]+\?', text) and short_exchange('reference', text)
    ):
        return ()
    reports = []
    prior_question = False
    for row in reversed(history[-14:]):
        if row.role == 'assistant':
            continue
        line = row.content.strip()
        if not user_report(row) or len(line) > 200 or _EXCLUDE.search(line):
            break
        if (not reports and not prior_question and inference and _INFERENCE.match(line)
                and re.fullmatch(r'[^.!?;:]+\?', line) and not _BOUNDARY.search(line[:-1])):
            prior_question = True
            continue
        if _BOUNDARY.search(line) or not short_exchange('story', line):
            break
        if len(reports) == 5:
            return ()  # Use normal history instead of cropping a longer account.
        reports.append(line)
    if not reports:
        return ()
    # Scope the shortcut to dependent questions, not a new factual topic.
    if inference and _REFERENT.search(text) and any(_PERSONAL.search(r) for r in reports):
        return tuple(reversed(reports))
    if not any(_INTENTION.search(r) for r in reports):
        return ()
    tokens = set(re.findall(r'\b\w{4,}\b', text.casefold()))
    if _REFERENT.search(text) or any(tokens.intersection(r.casefold().strip('.!').split()) for r in reports):
        return tuple(reversed(reports))
    return ()


def _lookup(text, history):
    if len(text) > 240 or _EXCLUDE.search(text):
        return '', None
    if _LOCAL_LOOKUP.search(text):
        return 'local_recall', None
    if '?' in text and (previous := _recent(history, reported_speech=True)):
        # A quotation may enter only the closed attribution path. Keep
        # the ordinary exclusions for gestures and ambiguous references.
        quoted = bool(_EXCLUDE.search(previous))
        if reference := person_reference(previous, text):
            if not quoted or reference.span:
                return 'person_lookup', reference
        if not quoted and _GESTURE.fullmatch(text) and _BENEFICIARY.search(previous):
            return 'gesture', None
    return '', None


def new_lookup(text, history):
    """Distinguish a direct question on user evidence from a check-in reply."""
    return _lookup(text, history)[0] or (
        'assessment' if history and len(text) <= 240 and text.endswith('?')
        and not _EXCLUDE.search(text) and _assessment(text, history) else '')


def local_dialogue_route(text, history, *, narrative=False, language=None):
    """Only choose a local route when the source or conversational act is explicit.

    The route has no authority over recall or permission to perform an action.
    In particular, lexical overlap is insufficient for a person lookup.
    """
    from .memory_evidence import requests_archive
    from .conversation_thread import _SIGNED_REQUEST, _TASK_VERB, _EXTENDED_TASK, _ASKS_FOR_HELP
    if (len(text) > 360 or text.count('?') > 1 or requests_archive(text)
            or _SIGNED_REQUEST.match(text) or _TASK_VERB.search(text)
            or _EXTENDED_TASK.search(text) or _ASKS_FOR_HELP.search(text)):
        return False
    if '?' in text:
        lookup, ref = _lookup(text, history)
        if lookup == 'local_recall':
            return bool(re.fullmatch(r'[^.!?;:]+[?]', text.strip()))
        return bool(ref and ref.span)
    if not history and any(mark in text for mark in '«“"'):
        from .dialogue_grounding import Account
        return any((account := Account.select(None, text, en)) and account.quoted for en in (False, True))
    if _EXCLUDE.search(text) or _ADVICE.search(text):
        return False
    final = re.split(r'[.;!]\s*', text.strip().rstrip('!.'))[-1]
    if listening_request(text) and listening_request(final):
        return True
    # A complete, scoped personal observation already has a resource (the
    # current conversation). Do not ask a generator to choose it again.
    # Keep compound messages and uncertain routes on normal selection.
    if (narrative and final == text.strip().rstrip('!.')
            and (_DEPENDENT.match(text) or _RELATION.match(text))
            and continuing_story(text, history, language, standalone=True)):
        return True
    if indirect_report(text) and text.strip().rstrip('.!') == final:
        prior = _recent(history)
        reports = (prior, text) if prior and _MEETING.search(prior) else (text,)
        return bool(_speaker(reports) and (_ACCESS.search(text) or _CONCERN.search(text)))
    return bool(not history and _MISSING.search(final) and _PERSONAL.search(text))


def indirect_report(text):
    return bool(len(text) <= 360 and '?' not in text and not _EXCLUDE.search(text)
                and _ADDRESS.search(text) and not _ADVICE.search(text))


def listening_request(text, inferred=False):
    # A boundary set by the speaker can supersede an earlier question.
    # A quote, a task, or someone else's wish cannot do so.
    return bool(
        len(text) <= 360 and (inferred or _LISTEN.search(text))
        and '?' not in text and not _EXCLUDE.search(text) and not _ADVICE.search(text)
        and not _ADDRESS.search(text)
        and not re.search(
            r"\b(?:non (?:voglio|volevo|vorrei) (?:solo )?(?:sfogarmi|essere ascoltat[oa])|"
            r"(?:don['’]t|do not|never) (?:just |only )?(?:want|need) to vent|"
            r"(?:they|we|you) (?:just )?(?:want|need) to vent)\b", text, re.I
        )
    )


_DEPENDENT = re.compile(
    r"^(?:era(?:no)?|è stat[ao]|avev[ao]|quando|poi|alla fine|e (?:poi|adesso)|"
    r"mi (?:piace|colpisce|dispiace|è)|non (?:so|ricordo|mi)|ma|però|quel(?:lo|la)|quest[ao]|"
    r"lui|lei|loro|l['’]ho|lo (?:ho|ha)|la (?:ho|ha)|gli (?:ho|ha)|le (?:ho|ha)|"
    r"it|that|this|then|in the end|we|when|but|she|he|they|the|"
    r"i (?:wonder|like|don't know))\b", re.I
)
_BOUNDARY = re.compile(
    r"[?;:]|\b(?:dimentica|lascia perdere|altra storia|cambi(?:o|ando) argomento|altra cosa|ricorda|"
    r"forget|new topic|remember|unrelated|ignore|password|pin|segreto|secret|"
    r"scrivi|spiega|calcola|genera|write|explain|calculate|generate)\b", re.I
)
_STORY_TASK = re.compile(
    r"\b(?:cerca|mostra|salva|prenota|manda|invia|ordina|apri|chiama|trova|"
    r"search|show me|save|book me|order|send|open|call|find|remind|schedule)\b", re.I)
_NARRATOR = re.compile(
    r"\b(?:io|ho|mi|mi[oae]|miei|abbiamo|nostr[oaie]|my|me|we|our|us)\b", re.I)
_RELATION = re.compile(r"^(?:mi[oae]|miei|my|our) [\w’'-]+ (?:ha|è|[a-z]+ed)\b", re.I)
_SELF_START = re.compile(r'^(?:(?:io )?ho|i) ', re.I)
_BACK_REFERENCE = re.compile(
    r"\b(?:lui|lei|loro|quest[oa]|quell[oa]|it|her|him|he|she|they|them|that|this)\b", re.I)
_EN_STORY = re.compile(
    r"\b(?:my|we|our|the|was|were|she|he|his|her|him|they|their|it|that|this|but|then|"
    r"when|with|for|from|while|did|you|i['’](?:m|ve|ll|d))\b")


def _english_story(line):
    # Short fragments often have no reliable language tag. In particular
    # neither Italian "i" nor the clitic in "l'ho" is an English subject.
    return bool(_EN_STORY.search(line.lower()) or
                re.match(r"^i (?:[a-z]+ed|am|made|got|had|think|saw|met|sent|bought|went)\b", line, re.I))


def continuing_story(message, history, language, *, standalone=False):
    """Keep adjacent personal reports together, with no assistant-authored premises.

    An explicit topic, task, question, rejected memory or language change
    ends the window. Never skip a gap looking for a convenient antecedent.
    """
    from .conversation_thread import short_exchange
    text = message.strip()
    if language not in (None, '', 'en', 'it'):
        return None

    def eligible(line):
        return (len(line) <= 320 and 3 <= len(line.split()) <= 32
                and not _EXCLUDE.search(line) and not _ADVICE.search(line)
                and not _BOUNDARY.search(line) and not _STORY_TASK.search(line)
                and short_exchange('story', line))

    if not eligible(text):
        return None
    start = standalone and bool(_RELATION.match(text))
    english = _english_story(text)

    def personal(line):
        return bool(_NARRATOR.search(line) or (english and re.match(r'^i\b', line, re.I)))

    if not (_DEPENDENT.match(text) or personal(text)):
        return None
    # A fresh first-person event need not belong to the same episode.
    # "I" / "ho" alone do not link two independent actions. Apply this
    # boundary to every pair, including when a later pronoun points back.
    def fresh(line):
        return _SELF_START.match(line) and not (_DEPENDENT.match(line) or _BACK_REFERENCE.search(line))

    if fresh(text):
        return None
    reports = [text]
    size = len(text)
    owner = chat = None
    for row in reversed(history[-10:]):
        if row.role == 'assistant':
            continue
        if not user_report(row, owner):
            break
        if chat is not None and getattr(row, 'conversation_id', None) != chat:
            break
        chat = getattr(row, 'conversation_id', None)
        owner = getattr(row, 'user_id', None) or getattr(row, 'metadata', {}).get('user_id')
        line = row.content.strip()
        size += len(line) + 1
        if size > 600 or not eligible(line) or _english_story(line) != english:
            break
        if not (personal(line) or _DEPENDENT.match(line)):
            break
        reports.append(line)
        if len(reports) == 5 or fresh(line):
            break
    # A dependent clause is useful as a bridge, never as the only evidence
    # of who is telling the story. Drop any lead-in before the first anchor.
    while len(reports) > 1 and not personal(reports[-1]):
        reports.pop()
    if len(reports) == 1 and not start:
        return None
    return Reading('personal_story', story_goal(english), tuple(reversed(reports)), english)


def story_goal(english):
    """Describe the listening task without inventing a relationship or event."""
    return ('Reply naturally in English to the user’s latest message. Address them as you. '
            'Respond to what’s new without retelling the story or assuming facts.' if english else
            'Rispondi in italiano all’ultimo messaggio di chi ti scrive. Dai del tu. '
            'Reagisci a ciò che cambia, senza riassumere o inventare.')


def interpret(message, history, thread, focus, relational, language=None, *, emotions=None):
    """Combine the existing outcome, speaker and emotion analyses once per turn."""
    from .conversation_thread import (
        _ADDITIVE_ADVERSE,
        _ASKS_FOR_HELP,
        _EXTENDED_TASK,
        _OPEN_PRAISE,
        _SIGNED_REQUEST,
        _TASK_VERB,
        _appraisal,
        _outcome,
    )

    text = message.strip()
    single_tip = (not history and len(text) <= 360 and _SINGLE_TIP.fullmatch(text)
                  and not re.search(r'\b(?:non|senza|never|avoid|except|unless)\b', text, re.I))
    if (
        not text
        or len(text) > 360
        or thread.topic
        or thread.transfer
        or language not in (None, '', 'en', 'it')
        or _EXCLUDE.search(text)
        or _SIGNED_REQUEST.match(text)
        or _TASK_VERB.search(text)
        or _EXTENDED_TASK.search(text)
        or (not single_tip and _ADVICE.search(text))
        or text.count('?') > 1
    ):
        return None
    meaning = isinstance(thread.situation, IntentQuestion)
    # A predicate such as 'nervous' is not a request for emotional support
    # when the actual request identifies its owner. Keep its antecedent.
    lookup, reference = _lookup(text, history)
    if (thread.situation or focus == 'recall') and not meaning:
        return None
    english = language == 'en' or (language != 'it' and bool(
        (reference and re.match(r'^(?:and )?who ', text, re.I)) or
        (_EN.search(text.lower()) or (thread.incident and _EN.search(thread.incident.lower())))
        and not re.search(r"\b(?:il|lo|la|che|sono|per|ho|un|una|di|mi)\b", text, re.I)
    ))

    def reading(kind, it, en, *reports, utterance=''):
        question = text if meaning or kind in ('local_recall', 'person_lookup') else ''
        return Reading(kind, en if english else it, reports or (text,), english, question, utterance, reference)

    # Word overlap identifies a possible referent, not an observed actor.
    # An unbound name search must not force a choice from a stated wish.
    unbound = lookup == 'person_lookup' and reference and reference.span is None
    reports = (_assessment(text, history)
               if (not lookup or unbound) and not meaning and text.endswith('?') else ())
    isolated = _single_intention(reports)
    if focus == 'reference' and lookup != 'person_lookup' and not (meaning or isolated):
        return None
    if reports and (not unbound or isolated):
        # A short follow-up can inherit the interface language instead of
        # the language spoken in this exchange. Use both turns as evidence.
        if re.match(r'^(?:who|what|do|did|has|have|so|in the end)\b', text, re.I) and any(
                _EN.search(line.lower()) or re.search(r'\b(?:wanted|hoped|planned)\b', line, re.I)
                for line in reports):
            english = True
        if isolated:
            direction = ('Only an intention was reported. The outcome is unknown. Explain this briefly without choosing anyone.'
                         if english else 'Conosci solo l’intenzione. L’esito è ignoto. Chiariscilo in breve senza scegliere una persona.')
        else:
            direction = ('Answer the user’s question directly. Use only what they told you. '
                         'Distinguish observations from guesses about others.' if english else
                         'Rispondi alla domanda dando del tu. Usa solo ciò che ti ha raccontato chi scrive. '
                         'Distingui i fatti dalle ipotesi sulle altre persone.')
        return Reading('assessment', direction, reports, english, question=text)
    if (focus == 'story' and not meaning and not _BOUNDARY.search(text)
            and _single_intention((text,))):
        return reading('plan',
                       'Reagisci brevemente al desiderio raccontato. Lascia aperto l’esito.',
                       'Respond briefly to the wish they described. Leave the outcome open.')
    if lookup == 'local_recall':
        # Use the ordinary history path for long, quoted or complex evidence.
        # Do not silently drop an earlier report to fit a compact frame.
        reports = [r for r in history if r.role == 'user']
        if not history:
            scope = ('No earlier user statement is available in this chat. Acknowledge the missing evidence.'
                     if english else 'Questa è la prima domanda della chat. Spiega in poche parole che il dettaglio richiesto non è stato comunicato.')
            return Reading(lookup, scope, (), english, question=text)
        if (0 < len(reports) <= 4 and all(
                len(r.content) <= 240 and not _EXCLUDE.search(r.content)
                and not r.content.strip().endswith('?')
                and user_report(r)
                for r in reports)):
            return reading(lookup,
                'Ricorda solo le parole di chi ti scrive. Se manca il dettaglio chiesto, dillo in poche parole.',
                'Use only these user statements. Say clearly if the requested detail was never mentioned.',
                *(r.content for r in reports))
    if lookup == 'person_lookup':
        return reading(lookup,
            'Identifica la persona in base al racconto. Non scambiare chi racconta con le altre persone.',
            'Identify the person from the report. Keep the narrator separate from the other people.',
            reference.report)

    if lookup == 'gesture' and not meaning:
        # Keep the observation and the current question apart. A gesture
        # provides no verified evidence about the other person's intention.
        direction = ('Use a detail of the gesture to offer a tentative reading. Their motive is unknown.'
                     if english else 'Il motivo è incerto. Formula al condizionale un’ipotesi legata a un dettaglio del gesto.')
        return Reading('gesture', direction, (_recent(history),), english, question=text)
    if meaning:
        reports = thread.situation.reports
        available = [row for row in history[-5:] if row.role == 'user'][-len(reports):]
        if (not reports or any(_EXCLUDE.search(x) for x in reports)
                or any(not user_report(row) for row in available)
                or reports[-1] != _recent(history)):
            return None
        english = thread.situation.english
        return _speech(reading, reports, True)
    if single_tip:
        return reading('single_tip',
            'Dai un solo consiglio concreto per la situazione descritta. Spiega come metterlo in pratica, in un breve paragrafo.',
            'Give one practical tip tailored to the situation. Explain how to apply it in a short paragraph.')
    if _COMPANY.search(text) and not _DENIED.search(text):
        return reading(
            'company',
            'Fai compagnia a chi ti scrive. Inizia una conversazione sulla sua giornata.',
            'Keep them company. Start a gentle conversation about their day.',
        )
    if '?' in text:
        return None
    if listening_request(text, relational.get('support_request') == 'listening'):
        # A contrast can be expressed in one turn, even without a previous
        # assertion to revise. Denied feelings are never the support target.
        if relational.get('denied_labels') or re.search(
                r"\b(?:non (?:sono|mi sento)|i(?: am|[’']m) not|i don[’']t feel)\b", text, re.I):
            return reading(
                'listening',
                'Riconosci lo stato che la persona afferma di provare. Rispetta la smentita e ascolta senza consigli.',
                'Acknowledge the feeling the speaker affirms. Respect their correction and listen without advice.',
            )
        if focus == 'revision' and not _DENIED.search(text):
            return None
        previous = _recent(history)
        linked = (
            previous
            and (_outcome(previous) < 0 or _MISSING.search(previous))
            and len(text.split()) <= 12
            and not re.search(r'\b(?:oggi|ora parliamo|today|new topic)\b', text, re.I)
        )
        return reading(
            'listening',
            'Ascolta senza dare consigli. Riconosci cosa pesa alla persona, senza fare supposizioni.',
            'Just listen. Acknowledge one specific difficulty without advice or a solution.',
            *((previous, text) if linked else (text,))
        )
    if focus == 'revision' or _ASKS_FOR_HELP.search(text):
        return None
    if _ADDRESS.search(text) and not re.search(r"\b(?:non mi|never|didn['’]t)\b", text, re.I):
        prior = _recent(history)
        reports = (prior, text) if prior and _MEETING.search(prior) else (text,)
        return _speech(reading, reports, False)
    if focus in ('contrast', 'positive_outcome'):
        if thread.incident and not _ADDITIVE_ADVERSE.search(text) and not _appraisal(text):
            return None
        prior = thread.incident
        if prior and _EXCLUDE.search(prior):
            return None
        # A new mishap introduced by a conjunction can continue a previous
        # one. Require two actual adverse reports, not the conjunction alone.
        additive = bool(_ADDITIVE_ADVERSE.search(text))
        if (not additive and focus == 'contrast' and re.match(r'^(?:e|and) ', text, re.I)
                and _outcome(text) < 0 and (recent := _recent(history)) and _outcome(recent) < 0):
            prior, additive = recent, True
        if additive:
            return reading(
                'accumulation',
                'Cogli lo sfogo ironico e collega i due imprevisti.',
                'Sympathize with the latest setback on top of the earlier one.',
                *filter(None, (prior, text))
            )
        closing = _appraisal(text)
        lead = _OPEN_PRAISE.match(text)
        event = text[: closing.start()].strip() if closing else text[lead.end() :] if lead else text
        utterance = text if event else '\n'.join((prior, text))
        event = event or prior
        if not event:
            return None
        # A leading or trailing evaluation may span the whole next turn.
        # Mark it as the speaker's words, never as the assistant's opinion.
        if focus == 'contrast':
            return reading(
                'irony',
                'Rispondi a chi ha subìto il contrattempo. Cogli il tono ironico e reagisci al fatto senza spiegare la battuta.',
                'Respond to the person who experienced the setback. Acknowledge the mishap without explaining the joke.',
                event, utterance=utterance,
            )
        return reading(
            'relief',
            'Rallegrati con chi ti scrive per quello che è riuscito a fare o che è andato bene.',
            'Be glad for the speaker and mention what went right for them.',
            event, utterance=utterance,
        )
    if (
        _IMPLIED_NOISE.search(text)
        and _SILENCE_GOAL.search(text)
        and _NOISE_OWNER.search(text)
        and not _DENIED.search(text)
    ):
        return reading(
            'quiet',
            'Suggerisci come chiedere a chi fa rumore una breve pausa per concentrarsi.',
            'Suggest how to ask the person making noise for a pause so the speaker can concentrate.',
        )
    if focus in ('need', 'possible_request') and not (
            _PHYSICAL.search(text) and _UPCOMING.search(text) and not _DENIED.search(text)):
        return None
    labels = set(relational.get('current_labels', ()))
    if not _PERSONAL.search(text):
        return None
    if relational.get('denied_labels') or _DENIED.search(text):
        return None
    # Reuse the existing span analysis instead of treating every emotion
    # in the message as the speaker's. Keep this distinction turn-local.
    if emotions and emotions.get('other_evidence'):
        if (labels and emotions.get('evidence') and not emotions.get('uncertain')
                and not emotions.get('truncated') and emotions.get('source') == 'local_evidence'):
            return reading(
                'distinct_feelings',
                'Distingui come si sente chi ti scrive da come si sente la persona citata.',
                'Distinguish the user’s feelings from those of the other person.',
            )
        return None
    if _AMBIVALENCE.search(text) and _JOY.search(text) and _LOSS.search(text):
        return reading(
            'mixed',
            'Accogli sia la gioia sia il dispiacere di chi scrive. Mantieni distinti i ruoli.',
            'Acknowledge both their joy and the hard part, connecting each to what happened.',
        )
    if _PHYSICAL.search(text) and _UPCOMING.search(text):
        return reading(
            'tension',
            'Collega con tatto il disagio alla possibile tensione per l’impegno imminente.',
            'Acknowledge possible nerves about what lies ahead with empathy.',
        )
    if (_MISSING.search(text) or (_outcome(text) < 0 and labels & _NEGATIVE)) and not labels & _GAIN:
        return reading(
            'setback',
            'Mostra di capire la delusione per quel particolare imprevisto.',
            'Acknowledge their disappointment about the specific setback.',
        )
    if labels & _GAIN and not labels & _NEGATIVE and _JOY.search(text):
        return reading(
            'joy',
            'Festeggia il risultato e riconosci lo sforzo di chi ti scrive.',
            'Celebrate the achievement and the effort it took.',
        )
    if _MEETING.search(text):
        return reading(
            'reconnection',
            'Chiedi con naturalezza come è stato ritrovarsi.',
            'Ask what it was like to be in touch with that person.',
        )
    return None


def _speaker(reports):
    """Use only the subject of the last report or its adjacent antecedent.

    A name in a complement or a second participant invalidates the shortcut.
    The returned span is used as data, never as an instruction.
    """
    text = reports[-1]
    direct = re.match(
        r"^([A-ZÀ-Þ][a-zà-ÿ]{1,24}) (?:mi (?:ha|aveva) (?:chiesto|detto|scritto|risposto)|"
        r"(?:asked|told|texted) me)\b", text)
    if direct and direct[1].casefold() not in (
            'oggi', 'ieri', 'poi', 'anche', 'quando', 'dopo', 'then', 'today', 'yesterday',
            'lunedì', 'martedì', 'mercoledì', 'giovedì', 'venerdì', 'sabato', 'domenica',
            'prima', 'infine', 'lei', 'lui', 'he', 'she', 'they', 'later', 'finally'):
        return direct[1]
    if len(reports) < 2 or not re.match(r'^mi (?:ha|aveva) (?:chiesto|detto|scritto|risposto)\b', text, re.I):
        return ''
    previous = reports[-2].strip(' .!')
    party = re.search(
        r"(?i:\b(?:ho parlato con|ho incontrato|ho sentito|ho rivisto)) "
        r"(?P<who>(?:(?:mi[oa]|un|una) (?:vecchi[oa] )?[a-zà-ÿ]{2,20}(?: di [a-zà-ÿ]+)?|"
        r"[A-ZÀ-Þ][a-zà-ÿ]{1,24}))(?: dopo .{1,40})?$", previous)
    if not party or re.search(r'\b(?:e|con|ma|poi)\b', previous[party.end('who'):], re.I):
        return ''
    return party['who']


def _speech(reading, reports, infer):
    """A reported question belongs to its original speaker, not the assistant."""
    last = reports[-1]
    if _CONCERN.search(last) and _REPEATED.search(last):
        it = 'La ripetizione può suggerire premura. È una possibilità, da valutare con tatto.'
        en = 'Consider whether asking repeatedly might be a way of showing care.'
    elif _ACCESS.search(last):
        it = 'Considera il possibile interesse per la difficoltà raccontata. Non dare per certo un aiuto.'
        en = 'Consider concern or willingness to help as possibilities, without assuming an offer.'
    elif infer:
        it = 'Suggerisci una possibile intenzione di chi ha parlato, motivandola con le sue parole.'
        en = 'Suggest a possible motive based on their words, making the uncertainty clear.'
    elif (len(reports) == 2 and _CONCERN.search(last) and _speaker(reports)
          and re.match(r'^mi ha chiesto (?:come|se) ', last, re.I)):
        # A single reported question has a recipient, too. Frequency
        # affects the inference of concern, not the speaker of the report.
        it = 'Reagisci a ciò che la persona ti racconta senza presumere il motivo della domanda.'
        en = 'Respond to the account without guessing why the other person asked.'
    else:
        return None
    return reading('motive' if infer else 'reported_question', it, en, *reports)
