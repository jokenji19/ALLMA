"""Supply bounded, attributed conversation evidence to the ordinary model turn."""
from dataclasses import dataclass
import hashlib
import json
import re
import unicodedata


_RESUME = re.compile(
    r"^(?:(?P<it>riprendiamo|ritorniamo|torniamo (?:a|al|alla|alle|sul|sulla))|"
    r"(?P<en>let['’]s (?:get back to|come back to|pick up)|back to)|"
    r"(?P<es>volvamos (?:a|al)|retomemos)|(?P<fr>revenons (?:à|au)|reprenons))\s+"
    r"(?P<topic>[^.!?;:\n]{2,100})(?=$|[.!?;:\n])",
    re.I,
)
_TOPIC_FRAME = re.compile(
    r'^(?:(?P<it>sul|sulla|sui|riguardo (?:a|al|alla)|per (?:il|la|i|le))|'
    r'(?P<en>about|regarding)|(?P<es>acerca de|sobre)|(?P<fr>au sujet de|à propos de))\s+'
    r'(?P<topic>[^,;:.!?\n]{2,90})[,;:]', re.I,
)
_LOOKUP = re.compile(
    r'(?:^|[.!?:]\s*)[¿]?(?:qual[ei]|dove|quando|chi|what|which|where|when|who|'
    r'qué|cu[aá]l|dónde|cuándo|qui[eé]n|quel(?:le)?|où|quand|qui)\b', re.I,
)
_CASE = re.compile(r'\b(?:in caso (?:di|che)|(?:e|and|et|y) (?:se|if|si)|en caso de|si llueve)\b', re.I)
_CONDITION = re.compile(r'(?:^|[,.]\s*)(?:se|if|si|in caso di|en caso de|en cas de)\s+', re.I)
_UPDATE = re.compile(
    r'\b(?:aggiornament[oi]|correzione|rettifica|rettifico|update|correction|instead|'
    r'actualizaci[oó]n|rectificaci[oó]n|mise à jour|rectification)\b|'
    r",\s*(?:non|not|no|pas)\s+(?:al|all[’']|in|a\b|at|the|en|au|à)", re.I,
)
_ELLIPSIS = re.compile(
    r'^(?:(?:e|and|y|et)\s+(?:se|in caso|per|invece|how|what|if|for|si|en caso|pour)|'
    r'(?:in caso (?:di|che)|what (?:about|if)|qu[eé] (?:pasa si|tal)|et si|si invece))\b',
    re.I,
)
_WORDS = re.compile(r"[^\W\d_]+")
_STOP = frozenset(
    'allora anche ancora and are about alla alle allo al che cosa come con cosa dai dal dalla dagli '
    'del della delle dello di dove due gli hai ho il in l la le lo loro me mi nel nella non per '
    'poi prima qua quale quello questa questo qui riprendiamo reso sarà sono sul sulla sua suo the '
    'that what which where when would should with can could were this there your un una uno '
    'volta vamos para por una uno los las del que qua une des dans par pour aux chez avec sur'
    .split()
)
_POSITIVE = re.compile(
    r"(?:^|[.!?;,—…]\s*|\n)(?:che fortuna|che meraviglia|fantastico|proprio perfetto|perfetto|"
    r"ottimo|magnifico|bellissimo|sì,? certo|just perfect|how lucky|that's great|how wonderful|"
    r"great|wonderful|brilliant|qué suerte|qué maravilla|genial|fantástico|quelle chance|super|génial)"
    r"\s*[.!…]*$",
    re.I,
)
_NEGATIVE_EVENT = re.compile(
    r"\b(?:soppress[oaie]|annullat[oaie]|(?:ho|abbiamo) perso|in ritardo|si è rott[oa]|"
    r"guast[oaie]|blocc[oa]|si è inceppat[oa]|piove|pioggia|non funziona|"
    r"cancell?ed|missed|broke|broken|jammed|crashed|failed|stuck|late again|"
    r"cancelad[oa]s?|perdí|avería|roto|no funciona|annul[ée]e?s?|en panne|raté|"
    r"not working|on m'a refusé)\b",
    re.I,
)
_RELIEF = re.compile(
    r"\b(?:per fortuna|meno male|finalmente risolt[oa]|at last|fortunately|saved|for once|"
    r"por suerte|por fin|heureusement|enfin résolu|multa|ammenda|fine (?:was )?cancelled)\b", re.I,
)
_ADDITIVE_ADVERSE = re.compile(
    r"\b(?:mi mancava solo|ci mancava solo|just what i needed|lo que me faltaba|"
    r"il ne manquait plus que)\b", re.I,
)
_EXPOSURE = re.compile(r"\b(?:vento|freddo|gel[oa]|cold|draught|draft|wind|viento|frío|froid|vent)\b", re.I)
_AIR_OBJECT = r'\b(?:(?P<window>finestr[ae]|windows?|ventanas?|fenêtres?)|(?P<door>port[ae]|doors?|puertas?|portes?))\b'
_AIR_TARGET = re.compile(_AIR_OBJECT, re.I)
_OPENING = re.compile(
    _AIR_OBJECT + r'.{0,70}\b(?:spalancat[oaie]|apert[oaie]|open|abiert[oa]|ouvert[e]?)\b', re.I)
_AIR_PRONOUN = re.compile(r'\b(?:(?:soc)?chiud(?:er|i)l[ae]|'
                          r'(?:shut|close) it|cerrarl[ao]|ciérral[ao]|l[ae] fermer|fermez?-l[ae])\b', re.I)
_DISTRACTION = re.compile(
    r"\b(?:music|musica|música|musique|volume|rumore|noise|bruit|ruido)\b.{0,90}"
    r"\b(?:loud|alto|forte|fort)\b.{0,75}\b(?:concentr\w*|focus|dormi\w*|sleep\w*)\b", re.I,
)
_SIGNED_REQUEST = re.compile(
    r"^[¿¡]?(?:scrivi|spiega|calcola|dammi|crea|write|explain|calculate|generate|"
    r"escribe|explica|calcula|écris|explique|calcule)\b", re.I,
)
_OWN_EVENT = re.compile(
    r"\b(?:sono (?:uscit[oa]|andat[oa]|tornat[oa]|arrivat[oa]|salit[oa]|cadut[oa])|"
    r"ho (?:perso|trovato|dimenticato|lasciato|preso|fatto|scoperto|notato|visto|finito)|"
    r"i(?:'ve|’ve)? (?:just|finally|went|got|came|left|forgot|realized|missed|finished)|"
    r"je suis (?:sorti|rentré|parti|tombé)\w*|j['’]ai (?:oublié|vu|trouvé|perdu)|"
    r"he (?:salido|llegado|vuelto|perdido)|me (?:olvidé|di cuenta|pasó))\b",
    re.I,
)
_ACKNOWLEDGEMENT = re.compile(
    r"^(?:ah|eh|uff|accidenti|mannaggia|che (?:seccatura|sfortuna|tempismo)|"
    r"oh|oof|ouch|that's rough|that[’']s rough|what (?:a pain|rotten timing)|of course|"
    r"vaya|uf|menudo|qué faena|ah mince|mince|zut|pas de chance)\b", re.I,
)
_REMEDY = {
    'air': re.compile(r'\b(?:chiud\w*|socchiud\w*|shut|clos\w+|cerr\w+|ferm\w+)\b', re.I),
    'noise': re.compile(r'\b(?:abbass\w*|riduc\w*|cuffi\w*|headphones|earplugs|'
                        r'lower|less loud|turn\w* (?:it |the volume )?down|quieter|'
                        r'baj\w+|auriculares|baiss\w+|casque)\b', re.I),
}
_NEGATED_REMEDY = re.compile(
    r"\b(?:non|senza|never|not|don['’]t|without|nunca|sin|ne|pas|sans)\b"
    r"(?:\s+[^\W_]+){0,3}\s*$", re.I,
)
_REASK_IRONY = re.compile(
    r"\b(?:hai detto che|sei davvero|cosa intendi per|did you say|are you really|what do you mean by|"
    r"has dicho que|qué quieres decir con|tu as dit que|que veux-tu dire par)\b[^.!?]*[?？]", re.I,
)
_REACTION_META = re.compile(
    r"\b(?:il mio (?:compito|ruolo) (?:è|consiste)|la mia funzione (?:è|principale)|"
    r"sono un modello linguistico|(?:as|i am) a language model|my (?:job|role|purpose) is|"
    r"soy un modelo de lenguaje|mi (?:función|tarea) es|"
    r"je suis un modèle de langage|mon (?:rôle|but) (?:est|consiste)|"
    r"ho (?:verificato|controllato) che|i (?:verified|checked) that|"
    r"he (?:verificado|comprobado) que|j['’]ai vérifié que)\b", re.I)
_REACTION_HEADING = re.compile(r'^\s*(?:#{1,6}\s+|\*{1,2}[^\n*]+:\*{1,2}\s*$)', re.M)
_REACTION_PAUSE = re.compile(r'(?<=[.!?。！？])\s+|\n\s*\n')
_REACTIONS = {
    'air_door': {
        'it': 'Con quel vento, forse conviene accostare un po’ la porta.',
        'en': 'You could close the door a little if the wind is getting in.',
        'es': 'Si entra viento, podrías entornar la puerta.',
        'fr': 'Tu peux refermer un peu la porte si le vent entre.',
    },
    'positive_outcome': {
        'it': 'Meno male, è andata bene!',
        'en': 'Glad that worked out!',
        'es': '¡Me alegro de que saliera bien!',
        'fr': 'Tant mieux, ça s’est bien passé !',
    },
    'contrast': {
        'it': 'Eh, ci mancava anche questa.',
        'en': 'Of course it picked the worst possible moment.',
        'es': 'Uf, justo lo que faltaba.',
        'fr': 'Ah mince, ça tombe vraiment mal.',
    },
    'more_trouble': {
        'it': 'Un imprevisto dietro l’altro.',
        'en': 'One thing after another.',
        'es': 'Una cosa detrás de otra.',
        'fr': 'Les ennuis s’enchaînent.',
    },
    'air': {
        'it': 'Con quel vento, forse conviene accostare un po’ la finestra.',
        'en': 'With that wind, you might want to close the window a little.',
        'es': 'Con ese viento, quizá convenga entornar un poco la ventana.',
        'fr': 'Avec ce vent, ça vaut peut-être le coup de tirer un peu la fenêtre.',
    },
    'noise': {
        'it': 'Se puoi, chiedi di abbassare un po’ la musica così riesci a concentrarti.',
        'en': 'Could you ask them to turn the music down a bit so you can focus?',
        'es': '¿Puedes pedir que bajen un poco la música para poder concentrarte?',
        'fr': 'Tu peux peut-être demander de baisser un peu la musique pour te concentrer.',
    },
}
_LITERAL = re.compile(r'```[\s\S]*?(?:```|$)|`[^`\n]*`|"[^"\n]*"|«[^»\n]*»|“[^”\n]*”|「[^」\n]*」')
_QUESTION = re.compile(r'[?？¿؟]')
_MAX_FACTS = 3
_MAX_SPAN = 230
_MAX_THREAD_TEXT = 480
_MAX_HISTORY_FOR_CARRY = 8


def _words(text):
    folded = unicodedata.normalize('NFKD', text.casefold())
    plain = ''.join(char for char in folded if not unicodedata.combining(char))
    return frozenset(word for word in _WORDS.findall(plain) if len(word) >= 3 and word not in _STOP)


def _topic(text):
    match = _RESUME.match(text) or _TOPIC_FRAME.match(text)
    topic = match['topic'].strip() if match else ''
    if not _words(topic):
        return '', ''
    return topic, next(key for key in ('it','en','es','fr') if match[key])


def _span(text, wanted):
    # Return the original statement when small. For a long report use adjacent
    # whole sentences so a reason, exception or correction can stay attached.
    sentences = re.split(r'(?<=[.!?])\s+|\n+', text.strip())
    if not sentences or len(text.strip()) <= _MAX_SPAN:
        return text.strip()[:_MAX_SPAN]
    best = max(range(len(sentences)), key=lambda index: len(wanted & _words(sentences[index])))
    result = sentences[best].strip()
    if len(result) > _MAX_SPAN:
        return ''
    for other in (best+1, best-1):
        if 0 <= other < len(sentences) and len(result) + len(sentences[other]) + 1 <= _MAX_SPAN:
            side = sentences[other].strip()
            result = f'{side} {result}' if other < best else f'{result} {side}'
    return result


def reported_event(text):
    visible = _LITERAL.sub(' ', text[:1200]).strip()
    return bool(not _QUESTION.search(visible) and not _SIGNED_REQUEST.match(visible)
                and _OWN_EVENT.search(visible))


@dataclass(frozen=True)
class ConversationThread:
    topic: str = ''
    cue: str = ''
    incident: str = ''
    prior_question: str = ''
    owns_event: bool = False
    language: str = ''
    practical_subject: str = ''
    previous_reaction: str = ''
    practical_object: str = ''

    @classmethod
    def read(cls, message, history):
        text = _LITERAL.sub(' ', message[:1200]).strip()
        previous_reply = history[-1].content if history and history[-1].role == 'assistant' else ''
        topic, language = _topic(text)
        newest_users = [row.content.strip() for row in reversed(history[-_MAX_HISTORY_FOR_CARRY:])
                        if row.role == 'user']
        prior_question = ''
        if not topic and _ELLIPSIS.match(text):
            for previous in newest_users:
                earlier, earlier_language = _topic(_LITERAL.sub(' ', previous))
                if earlier:
                    topic, language, prior_question = earlier, earlier_language, previous
                    break
                if not _ELLIPSIS.match(previous):
                    break
        if _SIGNED_REQUEST.match(text) or topic:
            return cls(topic=topic, prior_question=prior_question, language=language)
        additive = bool(_ADDITIVE_ADVERSE.search(text))
        if _POSITIVE.search(text) or additive:
            adverse = bool(_NEGATIVE_EVENT.search(text) and not _RELIEF.search(text))
            if not additive and adverse:
                return cls(cue='contrast')
            if (len(text.split()) <= 5 or additive) and not _QUESTION.search(text):
                prior = newest_users[0] if newest_users else ''
                prior_visible = _LITERAL.sub(' ', prior)
                if _NEGATIVE_EVENT.search(prior_visible) and not _RELIEF.search(prior_visible):
                    return cls(cue='contrast', incident=_span(prior, _words(prior)), previous_reaction=previous_reply)
            if not adverse and not additive and reported_event(text) and not _QUESTION.search(previous_reply):
                return cls(cue='positive_outcome', owns_event=True)
        if not _QUESTION.search(text):
            if _DISTRACTION.search(text):
                return cls(cue='possible_request', practical_subject='noise')
            if _EXPOSURE.search(text) and (opening := _OPENING.search(text)):
                return cls(cue='possible_request', practical_subject='air', practical_object=opening.lastgroup)
        return cls(owns_event=reported_event(text))

    @property
    def breaks_pending_question(self):
        # An explicit restart or supported conversational cue should not be
        # coerced into an answer to an unrelated assistant question.
        return bool(self.topic or self.cue)

    @property
    def prefers_local_context(self):
        return self.breaks_pending_question or self.owns_event

    def reports(self, message, candidates):
        if not self.topic:
            return ()
        scope = _words(self.topic)
        query = _words(message) - scope
        minimum = min(2, len(scope))
        relevant = []
        seen = set()
        for order, text in enumerate(candidates):
            text = text.strip()
            normalized_text = ' '.join(text.casefold().split())
            if (not text or text == message or normalized_text in seen
                    or _QUESTION.search(_LITERAL.sub(' ', text))):
                continue
            terms = _words(text)
            if len(terms & scope) < minimum or not (terms & (scope - {'gita', 'progetto', 'tema', 'project', 'trip'})):
                continue
            span = _span(text, scope | query)
            if not span:
                continue
            seen.add(normalized_text)
            relevant.append((len(terms & scope) == len(scope), bool(terms & query), order, span))
        # Prefer passages matching the topic and requested aspect. Present
        # the selected user statements in chronological order.
        chosen = []
        length = 0
        for _, _, index, span in sorted(relevant, reverse=True):
            if length + len(span) > _MAX_THREAD_TEXT:
                continue
            chosen.append((index, span))
            length += len(span)
            if len(chosen) == _MAX_FACTS:
                break
        return tuple(span for _, span in sorted(chosen))

    def project_history(self, history, *, request='', reports=()):
        """Keep the latest exchange on this subject if there is one."""
        if self.prior_question and self._condition_report(request, reports):
            # The prior question and the user's evidence enter the instruction.
            # Replaying the assistant's answer to a different case adds no evidence.
            return []
        scope = _words(self.topic)
        for index in range(len(history) - 1, max(-1, len(history) - 13), -1):
            row = history[index]
            if row.role != 'user':
                continue
            if (self.prior_question and row.content == self.prior_question
                    or scope <= _words(row.content)):
                pair = history[index:index+2]
                return pair if len(pair) == 1 or pair[1].role == 'assistant' else pair[:1]
        return []

    def _condition_report(self, request, reports):
        if not _CASE.search(request):
            return ()
        alternatives = tuple(text for text in reports if _CONDITION.search(text))
        return alternatives if len(alternatives) == 1 else ()

    def _active_reports(self, request, reports):
        if alternative := self._condition_report(request, reports):
            return alternative
        if not _CASE.search(request) and _LOOKUP.search(request):
            aspect = _words(request) - _words(self.topic)
            current = tuple(text for text in reports if not _CONDITION.search(text))
            # An explicit correction may resolve a specific detail. Keep
            # competing evidence when its field or order remains ambiguous.
            updates = tuple(text for text in current if _UPDATE.search(text) and _words(text) & aspect)
            if updates and current[-1] == updates[-1]:
                return (current[-1],)
        return reports

    def instruction(self, reports=(), *, request=''):
        if self.topic:
            active = self._active_reports(request, reports)
            quote = '\n'.join('• ' + json.dumps(text, ensure_ascii=False) for text in active)
            previous = ('\nDomanda di riferimento: ' + json.dumps(self.prior_question[:_MAX_SPAN], ensure_ascii=False)
                        if self.prior_question else '')
            focused = ('\nRispondi soltanto per la condizione chiesta.'
                       if self.prior_question and self._condition_report(request, reports) else '')
            return ('Argomento della conversazione: ' + json.dumps(self.topic, ensure_ascii=False)
                    + previous + '\nParole della persona, utilizzabili come dati:\n' + quote
                    + '\nDai direttamente il dato pertinente in base a queste parole. '
                      'Mantieni il significato delle correzioni e delle condizioni. Se serve un dato assente, chiedilo.'
                    + focused)
        if self.cue == 'contrast':
            context = (' Episodio precedente riferito dall’utente: ' + json.dumps(self.incident, ensure_ascii=False) + '.'
                       if self.incident else '')
            return ('La persona sta raccontando un imprevisto con un tono probabilmente ironico. '
                    'Reagisci all’imprevisto come in una conversazione, in una o due frasi.'
                    + context)
        if self.cue == 'possible_request':
            return ('La persona lascia intendere un disagio. Comincia con un gesto pratico e facoltativo '
                    'per risolverlo, rivolgendoti a chi può compierlo.')
        if self.cue == 'positive_outcome':
            return 'Riconosci in modo spontaneo il buon esito che la persona ti ha raccontato.'
        return ''

    def usable_reaction(self, answer):
        if not self.cue:
            return True
        text = _LITERAL.sub(' ', answer).strip()
        if not text or _REACTION_META.search(text) or _REACTION_HEADING.search(text):
            return False
        if self.cue == 'positive_outcome':
            return not _OWN_EVENT.search(text)
        if self.cue == 'contrast':
            # Acknowledging a setback cannot start by impersonating its narrator.
            # Preserve natural recognisable openings with a reply in the user's direction.
            repeated = (self.previous_reaction and _WORDS.findall(text.casefold())
                        == _WORDS.findall(self.previous_reaction.casefold()))
            return bool(_ACKNOWLEDGEMENT.match(text) and not _OWN_EVENT.search(text)
                        and not _REASK_IRONY.search(text) and not repeated)
        if self.practical_subject == 'noise' and re.search(
            r'\b(?:turn (?:it|the volume) up|alza il volume|sube el volumen|monte le volume)\b', text, re.I):
            return False
        # An action buried in an unrelated monologue does not address the cue.
        for sentence in _REACTION_PAUSE.split(text, maxsplit=2)[:2]:
            remedies = _REMEDY[self.practical_subject].finditer(sentence)
            if not any(not _NEGATED_REMEDY.search(sentence[max(0, remedy.start()-55):remedy.start()])
                       for remedy in remedies):
                continue
            if self.practical_subject != 'air':
                return True
            targets = {match.lastgroup for match in _AIR_TARGET.finditer(sentence)}
            if targets == {self.practical_object} or (not targets and _AIR_PRONOUN.search(sentence)):
                return True
        return False

    def local_reaction(self, language):
        function = self.cue
        if self.cue == 'contrast' and self.incident:
            function = 'more_trouble'
        elif self.cue == 'possible_request':
            function = 'air_door' if self.practical_object == 'door' else self.practical_subject
        return _REACTIONS.get(function, {}).get(language, '')

    def audit(self, reports, recovered):
        return {'resumed': bool(self.topic), 'cue': self.cue or None, 'own_event': self.owns_event,
                'archive_lookup': recovered,
                'evidence': [hashlib.sha256(text.encode()).hexdigest() for text in reports]}
