"""Remove standalone execution commentary, never rewrite factual sentences.

This is deliberately narrower than a relevance or truth classifier. Requested
analysis of a user/draft/system, quotations, code and structured data are kept.
Every edit is auditable and disqualifies the candidate from automatic learning.
"""
from dataclasses import dataclass
import hashlib
import re

from .output_contract import requested_contract, requested_sentence_count, sentence_count
from .conversation_opening import greeting_prefix

VERSION = 9

# A model may render a memory record as a Markdown row or as a JSON object.
# Stop at the label, before any value (including the first sentence) is shown.
_MEMORY_FIELD = re.compile(
    r"""(?im)^[ \t]*(?:\||\[?\{)[ \t]*["'*]*(data_dichiarazione|stato_emozionale)["'*]*[ \t]*:"""
)


def memory_record_offset(text, request):
    for match in _MEMORY_FIELD.finditer(text):
        if match[1].casefold() not in request.casefold():
            return match.start()
    return None


_DRAFT_REQUEST = re.compile(
    r"\b(?:scrivi(?:mi)?|prepara(?:mi)?|componi|write|draft|écris|rédige|escribe|redacta|escreva)\b"
    r"[^.!?。！？؟;\n]{0,80}\b(?:messaggio|email|mail|sms|nota|avviso|message|note|mensaje|correo|mensagem)\b"
    r"|\b(?:scrivi(?:mi)?|scrivere|rispondi|dillo)\s+a\s+|\b(?:dile a|say to|tell your|tell my)\s+"
    r"|(?:친구한테[^.!?。！？\n]{0,100}말해|友だちに[^。！？\n]{0,100}伝えて|给朋友发[^。！？\n]{0,50}消息|اكتب رسالة)", re.I)
_DRAFT_PLANNING = re.compile(
    r"(?m)^[ \t]*(?:\*{1,2})?(?:ragionamento|reasoning|raisonnement|razonamiento|"
    r"fatto verificato|verified fact|analisi del compito)(?:\*{1,2})?[ \t]*(?::|$)", re.I)
_DRAFT_DELIVERY = re.compile(
    r"(?m)^[ \t]*(?:\*{1,2})?(?:risposta(?: finale)?|messaggio|answer|draft|message|réponse|respuesta)"
    r"(?:\*{1,2})?[ \t]*:\*{0,2}[ \t]*", re.I)
_CONVERSATIONAL_PLAN = re.compile(
    r"(?m)^[ \t]*(?:\*{1,2})?(?:analysis|analisi|ragionamento|razonamiento|reasoning|analyse|raisonnement)"
    r"(?:\*{1,2})?[ \t]*:", re.I)
_CONVERSATIONAL_DELIVERY = re.compile(
    r"(?m)^[ \t]*(?:\*{1,2})?(?:risposta(?: finale)?|answer|response|respuesta|réponse)"
    r"(?:\*{1,2})?[ \t]*:\*{0,2}[ \t]*", re.I)

_REPORTED_DIRECTIVE = re.compile(
    r"^(?:the prompt (?:asks|instructs) me to (?:reply|respond|answer)|"
    r"il prompt mi (?:chiede|dice) di rispondere)\b[^.!?\n]{0,240}[.!](?=\s|$)", re.I)
_DIRECTIVE_STARTS = ('the prompt ', 'il prompt ')


_PRIVATE_INSTRUCTION_NOTE = re.compile(
    r"(?im)^[ \t]*(?:wait[,!]?\s+)?(?:i (?:need|have) to (?:follow|apply|obey) (?:the |my )?"
    r"(?:system )?instructions?|devo (?:seguire|applicare) (?:le )?istruzioni)\s*:")


def chat_scaffold_offset(text, request, continuity):
    """Stop only a labelled planning section in an ordinary conversational turn."""
    if not (getattr(continuity, 'chat_focus', '') or getattr(getattr(continuity, 'thread', None), 'cue', '')):
        return None
    if ('\n' not in text or ':' not in text or _REQUESTS_ANALYSIS.search(request)
            or requested_contract(request) is not None or '```' in text or '~~~' in text):
        return None
    marker = _CONVERSATIONAL_PLAN.search(text)
    if not marker and getattr(continuity, 'generation_frame', None):
        marker = _PRIVATE_INSTRUCTION_NOTE.search(text)
    if not marker:
        return None
    lead = text[:marker.start()].strip()
    if not lead or lead == request.strip():
        # A quoted request followed by a plan and a labelled answer
        # is handled by the introductory projection below.
        return None
    return marker.start()


def hold_conversational_opening(text, request):
    head = text.lstrip()
    original = request.strip()
    if not original:
        return False
    if original.startswith(head) or head.startswith(original) or _CONVERSATIONAL_PLAN.match(head):
        return True
    prefix = head[:12].casefold()
    return (any(prefix.startswith(p) or p.startswith(prefix) for p in _DIRECTIVE_STARTS)
            and not _REQUESTS_ANALYSIS.search(request))


def _conversational_projection(text, request):
    head = text.lstrip()
    original = request.strip()
    echo = bool(original and (head.rstrip() == original or head.startswith(original + '\n')))
    tail = head[len(original):].lstrip() if echo else head
    if directive := _REPORTED_DIRECTIVE.match(tail):
        tail = tail[directive.end():].lstrip()
        if label := _CONVERSATIONAL_DELIVERY.match(tail):
            tail = tail[label.end():].lstrip()
        return tail, True
    plan = _CONVERSATIONAL_PLAN.match(tail)
    if plan:
        final = _CONVERSATIONAL_DELIVERY.search(tail, plan.end())
        return (tail[final.end():].strip() if final else '', True)
    if echo:
        return tail, True
    return text, False


_REQUESTS_ANALYSIS = re.compile(
    r'\b(?:prompt|istruzioni|controll[oi]|validazion\w*|verifiche|ragionamento|'
    r'come ragioni|come rispondi|perché hai|perche hai|why did you|how do you|'
    r'utente|user|paziente|personaggio|traduci|translate|riscrivi|riformula|'
    r'cita|citazione|quote|frase|testo|dialogo|racconto|poesia)\b', re.I)
_COMMENTARY = re.compile(
    r'^(?:(?:non\s+)?ho\s+(?:verificato|accertato|confermato)\s+se\s+l[’\']utente\b'
    r'|(?:devo|dovrei)\s+(?:rispondere|rispettare|distinguere|evitare)\b.*'
    r'\b(?:utente|formato|istruzioni|esperienz\w*)\b'
    r'|i (?:have not verified whether the user|(?:need|should|must) (?:respond|answer) to the user)\b)', re.I)
_CONTINUATION_SCAFFOLD = re.compile(
    r'^\s*\[(?:Risposta precedente incompleta\b[^\]\n]*|Nuovo evento\s*:[^\]\n]*)\]\s*', re.I)


@dataclass(frozen=True)
class Projection:
    text: str
    removed: tuple = ()
    reasons: tuple = ()

    @property
    def reason(self):
        return self.reasons[0] if self.reasons else 'internal_commentary'

    def audit(self):
        return {'version': VERSION, 'removed_sentences': len(self.removed),
                'removed_sha256': list(self.removed), 'reasons':list(self.reasons),
                'factual_verification': False}


_EDITORS_NOTE = re.compile(
    r"(?im)^[ \t]*\*{0,2}(?:nota|note|notes|commento|commentary)\*{0,2}:\*{0,2}[ \t]*"
    r"(?:ho (?:interpretato|formulato|scelto)|i (?:interpreted|chose|phrased)|"
    r"la (?:mia )?risposta (?:è stata|mantiene|rispetta)|this (?:answer|response) (?:uses|follows))\b"
)
_CHAT_CAPTION = re.compile(r"^\s*\*{2}(?:commento|comment|risposta|reply|response)(?:\*\*:|:\*\*)\s*", re.I)


def story_projection(projection, request):
    """Keep the original reaction, excluding a labelled explanation of its composition.

    Called on complete conversational turns only. Never turn a plan without
    a reply into a delivered message, or alter quoted text and examples.
    """
    text = projection.text
    if (not text or _REQUESTS_ANALYSIS.search(request) or requested_contract(request) is not None
            or re.search(r'[\x60«»“”"]|\b(?:nota|note|notes|commento|comment)\b', request, re.I)
            or '\x60' in text):
        return projection
    removed = []
    if match := _EDITORS_NOTE.search(text):
        prefix = text[:match.start()].rstrip()
        if prefix and prefix[-1] in '.!?»”"' and prefix.count('"') % 2 == 0:
            removed.append(text[match.start():])
            text = prefix
    if (caption := _CHAT_CAPTION.match(text)) and text[caption.end():].strip():
        removed.append(caption[0])
        text = text[caption.end():]
    if text.startswith(request + '\n') and (reply := text[len(request):].strip()):
        removed.append(request)
        text = reply
    if not removed:
        return projection
    fingerprints = tuple(hashlib.sha256(part.encode()).hexdigest() for part in removed)
    return Projection(text, projection.removed + fingerprints, projection.reasons + ('conversation_scaffold',))


def message_draft(request):
    from .conversation_language import conversation_text
    return bool(_DRAFT_REQUEST.search(conversation_text(request)))


def draft_commentary(text):
    plain = re.sub(r'^\s*(?:\*{1,2})?(?:conclusione|conclusion|obiettivo|objective)(?:\*{1,2})?'
                   r'\s*:\*{0,2}\s*', '', text, count=1, flags=re.I)
    return bool(_DRAFT_PLANNING.match(plain) or re.match(
        r"\s*(?:hai detto che|il tuo messaggio è|l[’']utente (?:chiede|vuole)|"
        r"the user (?:asks|wants)|you said that|l[’']utilisateur (?:demande|veut))\b", plain, re.I))


# A second-person role reminder can escape from a small chat model as a
# separate first paragraph. Exclude roleplay, translation and identity requests.
_ROLE_NOTE = re.compile(
    r'^\s*(?:(?:il tuo nome è|ti chiami|sei|your name is|you are) allma\b[^.!?\n]{0,135}[.!]|'
    r'(?:(?:il tuo (?:compito|ruolo|obiettivo) è (?:di )?(?:rispondere|aiutare|fornire|assistere)|'
    r'your (?:task|role|goal) is to (?:answer|help|provide|assist))\b[^.!?\n]{0,125}[.!]))(?=\s|$)', re.I)
_ROLE_TOPIC = re.compile(
    r'\b(?:allma|chatbot|assistente|assistant|identit[àa]|identity|nome|name|ruolo|role|modello|'
    r'compito|personaggio|linguaggio|model|simula|recita|cita|quote|repeat|ripeti|imitate)\b', re.I)


def frame_echo(text, continuity, *, partial=False):
    """Match only this turn's framing. A normal sentence may share its first tokens."""
    frame = getattr(continuity, 'generation_frame', None)
    if not frame:
        return 0
    instruction, payload = frame
    candidate = text.lstrip()
    first, separator, rest = instruction.partition('. ')
    for head in (instruction.strip(), rest.strip(), first + '.' if separator else ''):
        if len(head) < 20:
            continue
        emphasized = '**' + head + '**'
        if candidate.startswith(emphasized):
            head = emphasized
        if partial and (head.startswith(candidate) or emphasized.startswith(candidate)):
            return len(text)
        if candidate.startswith(head):
            # Wait for the verified answer if the generator has copied its
            # instructions. Never stream a fragment while the data is arriving.
            if partial:
                return len(text)
            tail = candidate[len(head):].lstrip()
            tail = tail.removeprefix('CONTEXT:').lstrip()
            if tail.startswith(payload):
                tail = tail[len(payload):].lstrip()
            return len(text) - len(tail)
    return 0


def project_answer(text, request, continuity=None, *, opening=True, draft=False):
    if (offset := memory_record_offset(text, request)) is not None:
        digest = hashlib.sha256(text[offset:].encode()).hexdigest()
        return Projection(text[:offset].rstrip(), (digest,), ('memory_record',))
    if (opening and not draft and (view := getattr(continuity, 'viewpoint', None))
            and not _REQUESTS_ANALYSIS.search(request) and requested_contract(request) is None):
        text = view.orient(text)
    frame = []
    if opening and not draft and (end := frame_echo(text, continuity)):
        frame.append(hashlib.sha256(text[:end].encode()).hexdigest())
        text = text[end:]
    role_prefix = []
    while (opening and not draft and len(role_prefix) < 2 and (role := _ROLE_NOTE.match(text))
            and not (_ROLE_TOPIC.search(request) or _REQUESTS_ANALYSIS.search(request))
            and requested_contract(request) is None):
        role_prefix.append(hashlib.sha256(role[0].strip().encode()).hexdigest())
        text = text[role.end():].lstrip()
    conversational = []
    thread = getattr(continuity, 'thread', None)
    if (offset := chat_scaffold_offset(text, request, continuity)) is not None:
        conversational.append(hashlib.sha256(text[offset:].encode()).hexdigest())
        text = text[:offset].rstrip()
    if thread and thread.cue and not _REQUESTS_ANALYSIS.search(request) and requested_contract(request) is None:
        projected, removed = _conversational_projection(text, request)
        if removed:
            conversational.append(hashlib.sha256(text.encode()).hexdigest())
            text = projected
    drafting = []
    if draft and requested_contract(request) is None and (plan := _DRAFT_PLANNING.search(text)):
        delivered = _DRAFT_DELIVERY.search(text, plan.end())
        if delivered is not None and text[delivered.end():].strip():
            drafting.append(hashlib.sha256(text[:delivered.end()].encode()).hexdigest())
            text = text[delivered.end():].strip()
    greetings = []
    while opening and not draft and text and (intro := greeting_prefix(text, request)):
        greetings.append(hashlib.sha256(intro[0].strip().encode()).hexdigest())
        text = text[intro.end():].lstrip()
    greetings = conversational + drafting + greetings
    reasons = (('draft_planning',) if drafting else ()) + (
        ('unsolicited_greeting',) if len(greetings) > len(drafting) + len(conversational) else ())
    reasons += ('conversation_scaffold',) if conversational else ()
    if frame:
        greetings = frame + greetings
        reasons = ('generation_frame',) + reasons
    if role_prefix:
        greetings = role_prefix + greetings
        reasons = ('unrequested_role_note',) + reasons
    if not text or _REQUESTS_ANALYSIS.search(request) or requested_contract(request) == 'json':
        return Projection(text, tuple(greetings), reasons)
    scaffold = []
    if opening and not draft and '[risposta precedente incompleta' not in request.casefold():
        while match := _CONTINUATION_SCAFFOLD.match(text):
            if (not match[0].lstrip().casefold().startswith('[risposta precedente incompleta')
                    and not getattr(continuity, 'continuation', False)):
                break
            scaffold.append(hashlib.sha256(match[0].strip().encode()).hexdigest())
            text = text[match.end():]
    if not text or sentence_count(text) is None:
        return Projection(text, tuple(greetings + scaffold), reasons + (('continuation_scaffold',) if scaffold else ()))
    # Only complete sentences with conventional boundaries are eligible. Mixed
    # factual/technical clauses remain intact for normal output validation.
    removed, spans = [], []
    for match in re.finditer(r'(?:^\s*|(?<=[.!?])\s+)(?P<sentence>[^.!?\n]+[.!?]?)(?=\s|$)', text):
        sentence = match['sentence'].strip()
        if (not _COMMENTARY.search(sentence)
                or re.search(r'[,;:]|\b(?:ma|però|tuttavia|quindi|perciò|perché|poiché|but|however|because|therefore)\b', sentence, re.I)
                or re.search(r'[«»“”"`]', sentence)):
            continue
        spans.append(match.span())
        removed.append(hashlib.sha256(sentence.encode('utf-8')).hexdigest())
    result, start = [], 0
    for begin, end in spans:
        result.append(text[start:begin]); start = end
    result.append(text[start:])
    reasons += (('continuation_scaffold',) if scaffold else ()) + (('internal_commentary',) if removed else ())
    projection = Projection(''.join(result).strip(), tuple(greetings + scaffold + removed), reasons)
    return _remove_reasked_checkin(projection,request,continuity)


def _remove_reasked_checkin(projection, request, continuity):
    # An arbitrary response being received does not prove it answered the
    # question. Only the closed, explicit check-in task authorizes deletion.
    if (continuity is None or continuity.checkin_task is None or continuity.allow_repeat
            or continuity.factual_correction or continuity.correction or requested_contract(request) is not None
            or requested_sentence_count(request) is not None
            or re.search(r'[«»“”"`]',projection.text)):
        return projection
    # Only a complete, standalone equivalent of the satisfied question can go.
    # Mixed/substantive questions are preserved for normal validation.
    from .conversation_reply import reasked
    spans=[];hashes=[]
    for match in re.finditer(r'(?:^\s*|(?<=[.!?])\s+)(?P<sentence>[^.!?\n]+[.!?]?)(?=\s|$)',projection.text):
        sentence=match['sentence'].strip()
        if reasked(sentence,continuity.preceding_questions):
            spans.append(match.span());hashes.append(hashlib.sha256(sentence.encode()).hexdigest())
    if not spans:
        return projection
    parts=[];start=0
    for begin,end in spans:
        parts.append(projection.text[start:begin]);start=end
    parts.append(projection.text[start:]);remaining=''.join(parts).strip()
    # No canned replacement, empty answer or cosmetic "Certo!" is promoted.
    if len(re.findall(r'\w+',remaining))<3:
        return projection
    from .dialogue_continuity import normalized
    if (continuity.duplicate(remaining) or (len(normalized(remaining).split())>=6
            and normalized(remaining) in normalized(continuity.previous_answer))):
        return projection
    return Projection(remaining,projection.removed+tuple(hashes),
        projection.reasons+(('repeated_checkin' if continuity.checkin_task is not None else 'repeated_question'),))
