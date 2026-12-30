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

    def perspective(self):
        """Trusted turn-local roles and tone, without any text from the chat."""
        if self.intent in ('reported_question', 'motive'):
            if not re.search(r"\b(?:chiesto|chiede|asked|asking)\b", self.reports[-1], re.I):
                return ('The user received this message.' if self.english else
                        'Il messaggio è stato rivolto a chi ti scrive.')
            return ('Someone else asked the user this question. Address the user as you.' if self.english else
                    'La domanda è di una terza persona ed è rivolta a chi scrive.')
        if self.intent == 'quiet':
            return ('The user needs quiet. Someone else is making noise.' if self.english else
                    'Chi scrive ha bisogno di silenzio. Il rumore viene da altri.')
        return None

    def frame(self, preferences=None):
        style = ('Chat directly with the user in natural English. Only your reply.' if self.english else
                 'Rispondimi in italiano come in una chat tra amici, restando sui fatti.')
        if self.intent == 'local_recall':
            style = ('All statements are from the user. Distinguish what they told you from what they are asking.'
                     if self.english else 'Il racconto è della persona che ti parla. Distingui quello che ti ha detto da quello che ti chiede.')
        if self.intent == 'gesture':
            style = ('Answer the question directly in one natural English sentence.'
                     if self.english else 'Rispondi direttamente alla domanda in una frase naturale in italiano.')
        if self.intent in ('irony', 'relief', 'accumulation', 'motive', 'reported_question',
                           'mixed', 'setback', 'listening', 'tension', 'company'):
            style = ('Reply briefly in natural English. Stick to the facts. Address the speaker as you.'
                     if self.english else
                     'Rispondi brevemente in italiano dando del tu. Attieniti ai dettagli del racconto.')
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

    def attributed(self, data):
        # Annotate only the model input. Keep the report, evidence, and
        # user's question verbatim in history and out of system instructions.
        # Do not prefix accounts with labels: some generators reproduce
        # them verbatim as if they were part of the speaker's words.
        # The system goal already distinguishes irony from relief.
        if self.intent not in ('reported_question', 'motive'):
            return data
        speaker = _speaker(self.reports)
        if not speaker:
            return data
        return (f'{speaker} → user\n' if self.english else
                f'{speaker} → utente\n') + data


def _recent(history):
    for row in reversed(history[-6:]):
        if row.role != 'user':
            continue
        text = row.content.strip()
        if (
            len(text) <= 240
            and not _EXCLUDE.search(text)
            and not text.endswith('?')
            and user_report(row)
        ):
            return text
        break
    return ''


_GESTURE = re.compile(
    r"(?:[^?!;:]{1,60}\.\s+)?(?:(?:secondo te,? )?(?:cosa|che cosa|che) "
    r"(?:vuol(?:e)? dire|significa) (?:quel|questo) gesto|what (?:could|does|did) "
    r"(?:that|this) gesture mean)\?", re.I)
_BENEFICIARY = re.compile(r"\b(?:per me|mi ha|for me|to me)\b", re.I)
_LOCAL_LOOKUP = re.compile(
    r"^(?:che cosa|cosa|quale|dove|chi|quando|what|which|where|who|when)\b"
    r"(?=[^?]{0,150}\b(?:in questa (?:chat|conversazione)|in this (?:chat|conversation))\b)"
    r"[^?]{0,120}\b(?:ti ho|ti avevo|ho detto|ho scritto|did i|have i|i told you)\b", re.I)


def _lookup(text, history):
    if len(text) > 240 or _EXCLUDE.search(text):
        return '', None
    if _LOCAL_LOOKUP.search(text):
        return 'local_recall', None
    if '?' in text and (previous := _recent(history)):
        if reference := person_reference(previous, text):
            return 'person_lookup', reference
        if _GESTURE.fullmatch(text) and _BENEFICIARY.search(previous):
            return 'gesture', None
    return '', None


def new_lookup(text, history):
    """Distinguish a direct question on user evidence from a check-in reply."""
    return _lookup(text, history)[0]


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
    if (thread.situation or focus == 'recall' or (focus == 'reference' and lookup != 'person_lookup')) and not meaning:
        return None
    english = language == 'en' or (language != 'it' and bool(
        (_EN.search(text.lower()) or (thread.incident and _EN.search(thread.incident.lower())))
        and not re.search(r"\b(?:il|lo|la|che|sono|per|ho|un|una|di|mi)\b", text, re.I)
    ))

    def reading(kind, it, en, *reports, utterance=''):
        question = text if meaning or kind in ('local_recall', 'person_lookup') else ''
        return Reading(kind, en if english else it, reports or (text,), english, question, utterance, reference)

    if lookup == 'local_recall':
        # Use the ordinary history path for long, quoted or complex evidence.
        # Do not silently drop an earlier report to fit a compact frame.
        reports = [r for r in history if r.role == 'user']
        if not history:
            scope = ('No earlier user statement is available in this chat. Acknowledge the missing evidence.'
                     if english else 'Qui non risultano dichiarazioni precedenti dell’utente. Segnala il limite senza inventare.')
            return Reading(lookup, scope, (), english, question=text)
        if (0 < len(reports) <= 4 and all(
                len(r.content) <= 240 and not _EXCLUDE.search(r.content)
                and not r.content.strip().endswith('?')
                and user_report(r)
                for r in reports)):
            return reading(lookup,
                'Rispondi alla domanda usando solo i dati che seguono. Se manca il dettaglio, segnalalo senza aggiungere ipotesi.',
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
        direction = ('Suggest one possible meaning of the gesture, expressing uncertainty.'
                     if english else 'Proponi una lettura possibile del gesto. Esprimi il dubbio, senza dare per certa l’intenzione.')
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
            'Ascoltami senza darmi consigli. Riconosci cosa mi pesa, senza fare supposizioni.',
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
                'Il commento è ironico. Stai dalla parte di chi scrive. Reagisci al contrattempo senza prendere in giro la persona.',
                'The irony targets the mishap. Sympathize with the speaker about the specific setback.',
                event, utterance=utterance,
            )
        return reading(
            'relief',
            'Condividi il sollievo citando il fatto positivo.',
            'Share the relief and mention what went right.',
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
                'Distingui come si sente l’utente da come si sente l’altra persona.',
                'Distinguish the user’s feelings from those of the other person.',
            )
        return None
    if _AMBIVALENCE.search(text) and _JOY.search(text) and _LOSS.search(text):
        return reading(
            'mixed',
            'Condividi la gioia e riconosci anche cosa mancherà a chi ti scrive.',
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
        it = 'Considera se la domanda ripetuta mostra premura verso chi ti scrive. È solo un’ipotesi.'
        en = 'Consider whether asking repeatedly might be a way of showing care.'
    elif _ACCESS.search(last):
        it = 'Quale difficoltà di chi scrive potrebbe aver intuito? Interpreta senza presumere offerte di aiuto.'
        en = 'Consider concern or willingness to help as possibilities, without assuming an offer.'
    elif infer:
        it = 'Suggerisci una possibile intenzione di chi ha parlato, motivandola con le sue parole.'
        en = 'Suggest a possible motive based on their words, making the uncertainty clear.'
    else:
        return None
    return reading('motive' if infer else 'reported_question', it, en, *reports)
