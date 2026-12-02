"""Read conversational cues locally, without altering text or assigning emotions."""
from dataclasses import dataclass
import re

from .emoji_unicode import EMOJI_PATTERN


QUESTION_MARKS = '?？؟⁇⁈⁉‽'
EXCLAMATION_MARKS = '!！‼⁈⁉‽'
NON_ASCII_STOPS = '。｡！？؟।॥⁇⁈⁉‼‽'
_EMOJI = rf'(?:{EMOJI_PATTERN}|[❤♥☺☹])\ufe0f?(?!\ufe0e)'
_REGIONAL_PAIR = r'[\U0001f1e6-\U0001f1ff]{2}'
_EMOTICON = (r'(?<!\w)(?:[:;=8][-^]?(?:\)+|\(+|[DPp/])|xD|Xd|XD|'
             r':(?:smile|joy|sob|skull|heart|thumbsup|thumbs_up|thinking_face|tada):|'
             r'\^_\^|\^\^|T_T|¯\\_\(ツ\)_/¯|（笑）|\(笑\)|\(\^_\^\)|[ㅋㅎᄏᄒ]{2,}|哈{2,})(?!\w)')
_EMOJI_SEQUENCE = re.compile(rf'(?P<graphic>{_EMOJI})|{_REGIONAL_PAIR}')
_GRAPHIC_SIGNALS = re.compile(rf'(?P<graphic>{_EMOJI}|{_EMOTICON})|{_REGIONAL_PAIR}')
_SPACE = re.compile(r'\s*')
_FORMATTED_GRAPHICS = re.compile(r'(\*\*\*|___|\*\*|__|~~|\*|_)(\S[^\n]*?)\1')
_DISPLAY_MARKS = str.maketrans('', '', '\u061c\u200b\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069\ufeff')
_CYRILLIC = re.compile('[\u0400-\u052f]')
_THAI = re.compile('[\u0e01-\u0e2e]')
_KANA = re.compile('[\u3040-\u30ff]')
_RUSSIAN_SMILE = re.compile(r'(?<=\w)[()]{2,}\s*$')
_THAI_LAUGH = re.compile(r'(?<![\w/])5{3,}\s*$')
_JAPANESE_LAUGH = re.compile(r'(?:w{3,}|ｗ{3,}|草{2,})\s*$', re.I)
_VISIBLE_LITERALS = re.compile(
    r'```[\s\S]*?(?:```|\Z)|^[^\S\n]*~~~[\s\S]*?(?:~~~|\Z)|`[^`\n]*`|^[^\S\n]*>[^\n]*|'
    r'"[^"\n]*"|«[^»\n]*»|“[^”\n]*”|‘[^’\n]*’|「[^」\n]*」|『[^』\n]*』|《[^》\n]*》|'
    r"(?<!\w)'[^'\n]*'(?!\w)|https?://[^\s<>]+", re.M | re.I)
_ONLY_REACTION_PUNCTUATION = re.compile(rf'[¿¡{QUESTION_MARKS}{EXCLAMATION_MARKS}.…\s]+')
_EXPRESSIVE_PUNCTUATION = re.compile(rf'[{QUESTION_MARKS}{EXCLAMATION_MARKS}]{{2,}}|[⁇⁈⁉‼‽]|\.{{2,}}|…')
_EXCLAMATION_AT_END = re.compile(rf'[{EXCLAMATION_MARKS}]\s*$')
_PICTOGRAPHIC_QUESTION = re.compile('[⁇⁈⁉‽❓❔]')
_COUNTS = {
    **dict.fromkeys(('un', 'una', 'one', 'ein', 'eine', 'einen', 'uma', '一', 'ひと'), 1),
    **dict.fromkeys(('due', 'two', 'dos', 'deux', 'zwei', 'dois', 'duas', '两', '兩', '二'), 2),
    **dict.fromkeys(('tre', 'three', 'tres', 'trois', 'drei', 'três', '三'), 3),
    **dict.fromkeys(('quattro', 'four', 'cuatro', 'quatre', 'vier', 'quatro', '四'), 4),
    **dict.fromkeys(('cinque', 'five', 'cinco', 'cinq', 'fünf', '五'), 5),
}
_COUNT_WORD = '|'.join(sorted((word for word in _COUNTS if word.isascii() or word in ('três', 'fünf')),
                              key=lambda word: (-len(word), word)))
_EMOJI_REQUEST = re.compile(
    r"\b(?:con|with|avec|mit|com|using|usa|aggiungi|add|incluye|(?:frases?|oraciones?)\s+y)\s+"
    rf"(?:(?:solo|soltanto|just|exactly|apenas|esattamente)\s+)?(?P<latin>10|[1-9]|{_COUNT_WORD})\s*['’]?\s*emojis?\b"
    r'|(?:加|添加|附上)(?:上)?(?P<cjk>[1-9一两兩二三四五])[个個](?:表情符号|表情符號|表情|emoji)'
    r'|(?:絵文字|emoji)を?(?P<japanese>[一二三四五1-9]|ひと)つ', re.I)
_NO_EMOJI_REQUEST = re.compile(
    r'\b(?:senza|without|sin|sem|sans|ohne|non\s+usare|do\s+not\s+use)\s+emojis?\b'
    r'|(?:不要|不用)加?(?:表情符号|表情符號|emoji)|絵文字なし', re.I)
_STYLE_COMMAND = re.compile(
    r'\b(?:rispondi(?:mi)?|scrivi(?:mi)?|spiega(?:mi)?|usa|aggiungi|write|respond|answer|explain|add|'
    r'escribe|responde|felicit\w*|explica|incluye|écris|réponds|antworte|schreib\w*|responda|escreva)\b', re.I)
_CORRECTION = re.compile(r'(?:^|[,，])\s*(?:anzi|rettifico|actually|mejor|finalement)\s*[,，:]?\s*', re.I)
_OPTIONAL_COUNT = re.compile(
    r'^\s*(?:[,，–—-]?\s*(?:o|or|oppure|ou|oder)\s+(?:\d|\w)'
    r'|[,，]?\s*(?:almeno|al massimo|o più|at least|at most|or more|or less|como máximo|como mínimo)\b'
    r'|以内|以上|以下|左右|くらい)', re.I)
_LIMIT_OR_NEGATION = re.compile(
    r"\b(?:non|no|not|never|don['’]t|não|nicht|pas|al massimo|almeno|fino a|at most|at least|up to|"
    r'como máximo|como mínimo|au plus|au moins)\b(?:\s+\w+){0,3}\s*$', re.I)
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
    residue, _ = _strip_graphics(text.translate(_DISPLAY_MARKS))
    residue = residue.strip()
    return bool(residue and not _ONLY_REACTION_PUNCTUATION.fullmatch(residue))


def emoji_count(text):
    return sum(match['graphic'] is not None for match in _EMOJI_SEQUENCE.finditer(text))


def _strip_graphics(text):
    # Consume unknown pairs as regional indicators so they cannot combine with
    # the next flag, but keep them as literal text.
    count = 0

    def remove(match):
        nonlocal count
        if match['graphic'] is None:
            return match[0]
        count += 1
        return ''

    text = _FORMATTED_GRAPHICS.sub(
        lambda match: match[2] if skip_graphic_prefix(match[2], 0) == len(match[2]) else match[0], text)
    return _GRAPHIC_SIGNALS.sub(remove, text), count


def skip_graphic_prefix(text, start):
    while start < len(text):
        position = _SPACE.match(text, start).end()
        match = _GRAPHIC_SIGNALS.match(text, position)
        if not match or match['graphic'] is None:
            break
        start = match.end()
    return start


def requested_emoji_count(text):
    counts = set()
    for sentence in re.split(r'[.!?。！？؟\n]', _VISIBLE_LITERALS.sub('\u0001', text)):
        for index, clause in enumerate(_CORRECTION.split(sentence.strip())):
            found = set()
            for pattern in (_EMOJI_REQUEST, _NO_EMOJI_REQUEST):
                for match in pattern.finditer(clause):
                    before, after = clause[:match.start()].strip(), clause[match.end():]
                    name = match[0]
                    if _LIMIT_OR_NEGATION.search(before) or _OPTIONAL_COUNT.match(after):
                        continue
                    if before and not (_STYLE_COMMAND.search(before) or name.startswith((
                            'frase', 'oración', 'oraciones', '加', '添加', '附', '絵文字', '不要', '不用'))):
                        continue
                    if pattern is _NO_EMOJI_REQUEST:
                        found.add(0)
                        continue
                    quantity = next(group for group in match.groups() if group)
                    found.add(int(quantity) if quantity.isascii() and quantity.isdigit()
                              else _COUNTS[quantity.casefold()])
            if not found:
                continue
            if index:
                counts.clear()
            counts.update(found)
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
    visible = _VISIBLE_LITERALS.sub('\u0001', text).translate(_DISPLAY_MARKS)
    plain, matches = _strip_graphics(visible)
    russian_smile = _RUSSIAN_SMILE.search(plain) if _CYRILLIC.search(plain) else None
    local_style = bool(
        (russian_smile and not re.search(r'[()]', plain[:russian_smile.start()]))
        or (_THAI.search(plain) and _THAI_LAUGH.search(plain))
        or (_KANA.search(plain) and _JAPANESE_LAUGH.search(plain)))
    punctuation = bool(_EXPRESSIVE_PUNCTUATION.search(plain) or _EXCLAMATION_AT_END.search(plain))
    residue = plain.strip()
    reaction = ''
    if not residue or _ONLY_REACTION_PUNCTUATION.fullmatch(residue):
        if any(mark in residue for mark in QUESTION_MARKS) or _PICTOGRAPHIC_QUESTION.search(visible):
            reaction = 'question_marks'
            punctuation = True
        elif matches or punctuation:
            reaction = 'expressive'
    return ChatSignals(bool(matches or local_style), punctuation, reaction)
