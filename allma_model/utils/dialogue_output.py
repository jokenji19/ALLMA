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

VERSION = 6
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
    r"(?m)^[ \t]*(?:\*{1,2})?(?:analysis|analisi|razonamiento|reasoning|analyse)"
    r"(?:\*{1,2})?[ \t]*:", re.I)
_CONVERSATIONAL_DELIVERY = re.compile(
    r"(?m)^[ \t]*(?:\*{1,2})?(?:risposta(?: finale)?|answer|response|respuesta|réponse)"
    r"(?:\*{1,2})?[ \t]*:\*{0,2}[ \t]*", re.I)


def hold_conversational_opening(text, request):
    head = text.lstrip()
    original = request.strip()
    if not original:
        return False
    return original.startswith(head) or head.startswith(original) or _CONVERSATIONAL_PLAN.match(head) is not None


def _conversational_projection(text, request):
    head = text.lstrip()
    original = request.strip()
    echo = bool(original and (head.rstrip() == original or head.startswith(original + '\n')))
    tail = head[len(original):].lstrip() if echo else head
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


def message_draft(request):
    from .conversation_language import conversation_text
    return bool(_DRAFT_REQUEST.search(conversation_text(request)))


def draft_commentary(text):
    plain = re.sub(r'^\s*(?:\*{1,2})?(?:conclusione|conclusion|obiettivo|objective)(?:\*{1,2})?'
                   r'\s*:\*{0,2}\s*', '', text, count=1, flags=re.I)
    return bool(_DRAFT_PLANNING.match(plain) or re.match(
        r"\s*(?:hai detto che|il tuo messaggio è|l[’']utente (?:chiede|vuole)|"
        r"the user (?:asks|wants)|you said that|l[’']utilisateur (?:demande|veut))\b", plain, re.I))


def project_answer(text, request, continuity=None, *, opening=True, draft=False):
    conversational = []
    thread = getattr(continuity, 'thread', None)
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
    if not text or _REQUESTS_ANALYSIS.search(request) or requested_contract(request) == 'json':
        return Projection(text, tuple(greetings), reasons)
    scaffold = []
    if continuity is not None and continuity.continuation:
        while match := _CONTINUATION_SCAFFOLD.match(text):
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
