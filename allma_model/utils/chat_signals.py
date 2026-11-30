"""Read conversational cues locally, without altering text or assigning emotions."""
from dataclasses import dataclass
import re

from .emoji_unicode import EMOJI_PRESENTATION, EMOJI_SKIN_TONE_BASE, EMOJI_TEXT_DEFAULT


QUESTION_MARKS = '?？؟⁇⁈⁉‽'
EXCLAMATION_MARKS = '!！‼⁈⁉‽'
NON_ASCII_STOPS = '。｡！？؟।॥⁇⁈⁉‼‽'
_PRESENTED_EMOJI = (
    rf'(?:[{EMOJI_SKIN_TONE_BASE}]\ufe0f?[\U0001f3fb-\U0001f3ff]'
    rf'|[{EMOJI_PRESENTATION}]\ufe0f?(?!\ufe0e)'
    rf'|[{EMOJI_TEXT_DEFAULT}]\ufe0f|[❤♥☺☹](?![\ufe0e\ufe0f]))'
)
_EMOJI = (rf'(?:[0-9#*]\ufe0f?\u20e3|[\U0001f1e6-\U0001f1ff]{{2}}'
          rf'|🏴[\U000e0020-\U000e007e]+\U000e007f'
          rf'|{_PRESENTED_EMOJI}(?:\u200d{_PRESENTED_EMOJI})*)')
_EMOTICON = r'(?<!\w)(?:[:;=8][-^]?[)(DPp/]|\^_\^|\^\^|T_T|¯\\_\(ツ\)_/¯|（笑）|\(笑\))(?!\w)'
_EMOJI_SEQUENCE = re.compile(_EMOJI)
_GRAPHIC_SIGNALS = re.compile(rf'{_EMOJI}|{_EMOTICON}')
_VISIBLE_LITERALS = re.compile(
    r'```[\s\S]*?(?:```|\Z)|`[^`\n]*`|^[^\S\n]*>[^\n]*|'
    r'"[^"\n]*"|«[^»\n]*»|“[^”\n]*”|「[^」\n]*」|『[^』\n]*』|'
    r"(?<!\w)'[^'\n]*'(?!\w)|https?://[^\s<>]+", re.M | re.I)
_ONLY_REACTION_PUNCTUATION = re.compile(rf'[¿¡{QUESTION_MARKS}{EXCLAMATION_MARKS}.…\s]+')
_EXPRESSIVE_PUNCTUATION = re.compile(rf'[{QUESTION_MARKS}{EXCLAMATION_MARKS}]{{2,}}|[⁇⁈⁉‼‽]|\.{{2,}}|…')
_EXCLAMATION_AT_END = re.compile(rf'[{EXCLAMATION_MARKS}]\s*$')
_EMOJI_REQUEST = re.compile(
    r"\b(?:con|with|avec|mit|com|using|usa|aggiungi|add|incluye|(?:frases?|oraciones?)\s+y)\s+"
    r"(?:(?:solo|soltanto|just|exactly|apenas)\s+)?(?:un[ao]?|one|eine[nms]?|uma|1)\s*['’]?\s*emojis?\b"
    r'|(?:加|添加|附上)(?:上)?(?:一|1)个(?:表情符号|表情|emoji)|(?:絵文字|emoji)を?(?:一つ|ひとつ|1つ)', re.I)
_NO_EMOJI_REQUEST = re.compile(
    r'\b(?:senza|without|sin|sem|sans|ohne)\s+emojis?\b|(?:不要|不用)加?(?:表情符号|emoji)|絵文字なし', re.I)
_STYLE_COMMAND = re.compile(
    r'\b(?:rispond\w*|scriv\w*|spieg\w*|us[ae]|aggiungi|write|respond|answer|explain|add|'
    r'escribe|responde|felicit\w*|explica|incluye|écris|réponds|antworte|schreib\w*|responda|escreva)\b', re.I)
_REACTION_COMMENTARY = re.compile(
    r"^(?:il tuo messaggio|your message|tu mensaje|ton message)\b[^.!?\n]{0,90}"
    r"\b(?:emoji|simbol[oi]|symbols?|signos?|signes?|punteggiatura|punctuation|ricevut[oa]|accettat[oa]|received|accepted)\b"
    r'|^(?:ho capito la tua richiesta|i understand your request)\b[^.!?\n]{0,90}'
    r'\b(?:mi chiedi di rispondere|you ask me to respond)\b', re.I)
_SELF_GRADING = re.compile(
    r'^(?:la (?:mia |tua )?risposta precedente|the previous answer|my previous reply|la respuesta anterior)\b'
    r'[^.!?\n]{0,80}\b(?:corrett[ao]|complet[ao]|correct|complete|correct[ao])\b', re.I)

CHAT_REGISTER = ('Usa la punteggiatura della lingua. In chat informale, un’emoji se aiuta il tono. '
                 'Rispetta lo stile richiesto e il registro dei testi tecnici o formali.')


def has_sentence_content(text):
    """Emoji and emoticons can accompany a sentence without adding one."""
    residue = _GRAPHIC_SIGNALS.sub('', text).strip()
    return bool(residue and not _ONLY_REACTION_PUNCTUATION.fullmatch(residue))


def emoji_count(text):
    return sum(1 for _ in _EMOJI_SEQUENCE.finditer(text))


def requested_emoji_count(text):
    counts = set()
    for clause in re.split(r'[.!?。！？؟\n]', _VISIBLE_LITERALS.sub(' ', text)):
        clause = clause.strip()
        for pattern, count in ((_EMOJI_REQUEST, 1), (_NO_EMOJI_REQUEST, 0)):
            match = pattern.search(clause)
            if not match or re.search(r"\b(?:non|no|not|never|don['’]t)\s+(?:\w+\s+){0,3}$", clause[:match.start()], re.I):
                continue
            if (not clause[:match.start()].strip() or _STYLE_COMMAND.search(clause[:match.end()])
                    or match[0].startswith(('frase', 'oración', 'oraciones', '加', '添加', '附', '絵文字', '不要', '不用'))):
                counts.add(count)
    return counts.pop() if len(counts) == 1 else None


@dataclass(frozen=True)
class ChatSignals:
    graphic: bool = False
    punctuation: bool = False
    reaction: str = ''

    def interpretation(self):
        if self.reaction == 'question_marks':
            return ('Chiarisci in una frase il punto precedente se è identificabile. '
                    'Se il dubbio resta ambiguo, chiedi direttamente quale passaggio chiarire.')
        if self.reaction:
            return ('Fai un commento breve e spontaneo sul tema della chat. '
                    'I simboli da soli non confermano fatti, scelte o stati d’animo.')
        if self.graphic or self.punctuation:
            return ('Leggi emoji e punteggiatura insieme alle parole e al contesto; '
                    'possono modulare il tono senza indicare con certezza un’emozione.')
        return ''

    def commentary(self, answer):
        plain = answer.lstrip()
        return bool(self.reaction and (_REACTION_COMMENTARY.match(plain)
            or (self.reaction == 'question_marks' and _SELF_GRADING.match(plain))))


def read_chat_signals(text):
    # Literal spans contribute no tone cues but still make a message substantive.
    # Sentinels also preserve word boundaries around quoted examples.
    visible = _VISIBLE_LITERALS.sub('\u0001', text)
    plain, matches = _GRAPHIC_SIGNALS.subn('', visible)
    punctuation = bool(_EXPRESSIVE_PUNCTUATION.search(plain) or _EXCLAMATION_AT_END.search(plain))
    residue = plain.strip()
    reaction = ''
    if not residue or _ONLY_REACTION_PUNCTUATION.fullmatch(residue):
        if any(mark in residue for mark in QUESTION_MARKS) and not matches:
            reaction = 'question_marks'
            punctuation = True
        elif matches or punctuation:
            reaction = 'expressive'
    return ChatSignals(bool(matches), punctuation, reaction)
