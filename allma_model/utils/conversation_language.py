"""Separate the language of a conversation from language names mentioned in it."""
import re
import unicodedata

from .chat_signals import _VISIBLE_LITERALS


LANGUAGE_NAMES = {
    'it': 'italiano', 'en': 'inglese', 'es': 'spagnolo', 'fr': 'francese',
    'de': 'tedesco', 'ja': 'giapponese (日本語)', 'zh': 'cinese (中文)',
    'ar': 'arabo (العربية)', 'ru': 'russo (русский)', 'pt': 'portoghese',
    'ko': 'coreano (한국어)', 'hi': 'hindi (हिन्दी)', 'uk': 'ucraino (українська)',
    'el': 'greco (ελληνικά)', 'tr': 'turco', 'pl': 'polacco', 'nl': 'olandese',
    'vi': 'vietnamita', 'he': 'ebraico (עברית)', 'th': 'thailandese (ไทย)',
}
_ALIASES = {
    'it': 'italiano|italian', 'en': 'inglese|english|inglés|anglais|englisch',
    'es': 'spagnolo|spanish|español|espanol|espagnol',
    'fr': 'francese|french|français|francais', 'de': 'tedesco|german|deutsch',
    'ja': 'giapponese|japanese|日本語', 'zh': 'cinese|chinese|中文|汉语|漢語',
    'ar': 'arabo|arabic|العربية', 'ru': 'russo|russian|русски',
    'pt': 'portoghese|portuguese|português|portugues', 'ko': 'coreano|korean|한국어',
    'hi': 'hindi|हिन्दी|हिंदी', 'uk': 'ucraino|ukrainian|українською',
    'el': 'greco|greek|ελληνικά', 'tr': 'turco|turkish|türkçe',
    'pl': 'polacco|polish|polsku', 'nl': 'olandese|dutch|nederlands',
    'vi': 'vietnamita|vietnamese|tiếng việt', 'he': 'ebraico|hebrew|עברית',
    'th': 'thailandese|thai|ไทย',
}
_LOOKUP = {alias: code for code, aliases in _ALIASES.items() for alias in aliases.split('|')}
_NAMES = '|'.join(sorted(_LOOKUP, key=len, reverse=True))
_LANGUAGE = rf'(?P<language>{_NAMES})(?!\w)'
_DIRECTION = r'(?:in|en|em|auf|по-?)\s*'
_PERSIST = re.compile(r"\b(?:da ora in poi|d['’]ora in poi|da adesso in poi|from now on|a partir de ahora|"
                      r"de ahora en adelante|désormais|ab jetzt|daqui em diante|sempre|always)\b", re.I)
_ACTION = (r'rispondi|rispondere|rispondimi|spiega(?:mi|melo|mela)?|spiegare|scrivi(?:mi|lo|la)?|parla(?:mi)?|traduci|'
           r'answer|reply|respond|explain|write|speak|translate|responde|responder|explica|escribe|dile|traduce|'
           r'réponds|répondre|explique|écris|traduis|antworte|erkläre|schreib|übersetze|responda|explique|escreva|traduza')
_DIRECTED = re.compile(rf'\b(?P<action>{_ACTION})\b[^.!?。！？؟;\n]{{0,100}}?\b{_DIRECTION}{_LANGUAGE}', re.I)
_STANDALONE = re.compile(rf'^\s*(?:{_DIRECTION})?{_LANGUAGE}(?:\s*[,،]?\s*(?:please|per favore|por favor|s[’\']il vous plaît|bitte))?[.?!。！？؟\s]*$', re.I)
_NATIVE_DIRECTED = re.compile(r'(?P<ja>日本語で(?:答えて|回答|説明|お願いします))|'
                              r'(?P<zh>用(?:中文|汉语|漢語)(?:回答|解释|說明))|'
                              r'(?P<ar>(?:أجب|اشرح|اكتب)\s+بالعربية)|(?P<ko>한국어로\s*(?:답변|대답|설명))')
_NEGATED = re.compile(r"(?:non|no|do not|don['’]t|without|ne)\s+$", re.I)
_BILINGUAL = re.compile(r'\b(?:bilingue|bilingual|zweisprachig)\b', re.I)


def conversation_text(message):
    return _VISIBLE_LITERALS.sub(' ', unicodedata.normalize('NFKC', message or ''))


def bilingual_reply(message):
    plain = conversation_text(message)
    return bool(_BILINGUAL.search(plain) and (_DIRECTED.search(plain) or re.search(
        r'\b(?:versione|version|risposta|answer|reply|testo|text|messaggio|message)\b', plain, re.I)))


def language_request(message):
    """Return a requested language and whether the user made it a preference."""
    plain = conversation_text(message)
    if bilingual_reply(plain):
        return None, False
    matches = [match for match in _DIRECTED.finditer(plain) if not _NEGATED.search(plain[:match.start()])]
    if match := (matches[-1] if matches else _STANDALONE.fullmatch(plain)):
        action = match.groupdict().get('action') or ''
        if action.casefold().startswith(('traduc', 'translat', 'traduis', 'traduza', 'übersetz')):
            return _LOOKUP[match['language'].casefold()], False
        nearby = re.split(r'[.!?。！？؟;\n]', plain[:match.start()])[-1] + match[0]
        after = re.split(r'[.!?。！？؟;\n]', plain[match.end():], maxsplit=1)[0].strip(' ,')
        return _LOOKUP[match['language'].casefold()], bool(_PERSIST.search(nearby) or _PERSIST.fullmatch(after))
    if match := _NATIVE_DIRECTED.search(plain):
        return match.lastgroup, False
    return None, False


def character_language(text):
    """Return a distinctive script or a conservative distinction within it."""
    if re.search(r'[\u3040-\u30ff\u31f0-\u31ff]', text):
        return 'ja'
    if re.search(r'[\uac00-\ud7af\u1100-\u11ff]', text):
        return 'ko'
    if re.search(r'[\u4e00-\u9fff]', text):
        return 'zh'
    if re.search(r'[\u0620-\u063f\u0641-\u064a]', text):
        return 'ar' if not re.search(r'[پچژگ]', text) else None
    if re.search(r'[\u0400-\u04ff]', text):
        return 'uk' if re.search(r'[іїєґ]', text, re.I) else (None if re.search(r'[ўјљњђћџ]', text, re.I) else 'ru')
    for code, pattern in (('el', r'[Α-Ωα-ω]'), ('he', r'[א-ת]'), ('th', r'[ก-ฮ]')):
        if re.search(pattern, text):
            return code
    # Devanagari is shared. Strong Hindi function words are enough for a hint.
    if re.search(r'[\u0900-\u097f]', text) and re.search(r'(?:है|हैं|क्या|क्यों|कैसे|मुझे)', text):
        return 'hi'
    return None
