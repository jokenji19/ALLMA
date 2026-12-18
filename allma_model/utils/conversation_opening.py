"""Handle greetings and simple clock requests directly in chat."""
from datetime import datetime
import re

from .output_contract import requested_contract


_GREETING = r'ciao|salve|buongiorno|buonasera|hey|hello|hi|hola|bonjour|hallo|olá|ola'
_INTRO = re.compile(rf'^\s*(?:\*\*)?(?:{_GREETING})(?:\*\*)?(?:[.!！。]+(?:\s+|$)|[,:，]\s+|\s*\n\s*)', re.I)
_USER_GREETING = re.compile(rf'^\s*(?:{_GREETING})(?:[,.!！?？\s]|$)', re.I)
_GREETING_TASK = re.compile(
    r'\b(?:scrivi(?:mi)?|scriver(?:mi|e)|prepara(?:mi)?|traduci|riscrivi|dì|dimmi|inizia|comincia|saluta|write|translate|start|say|'
    r'escribe|traduce|saluda|commence|écris|sag)\b[^.!?]{0,80}\b'
    rf'(?:{_GREETING}|salut\w*|greetings?|salud[oa]s?)\b', re.I)
_PREFERENCE = re.compile(
    r'\b(?:non\s+(?:devi\s+)?(?:(?:sempre|più)\s+)?(?:scriver(?:mi|e)|dir(?:mi|e)|'
    r'(?:iniziare|cominciare)\s+con)|(?:smetti|evita)\s+di\s+(?:scriver(?:mi|e)|dir(?:mi|e)))'
    r'\s+(?:(?:sempre|più)\s+)?[«“"\']?(?:ciao|salve|buongiorno|buonasera)\b', re.I)
_CLOCK = {
    'it': r'(?:(?:molto bene|bene(?: grazie)?|tutto bene)[,.!]?\s+)?(?:che ora [èe]|che ore sono|sai dirmi che ore sono)',
    'en': r'what time is it(?: now)?',
    'es': r'¿?qu[eé] hora es(?: ahora)?',
}
_REPEATED_GREETING = re.compile(
    r'\b(?:mi hai (?:scritto|detto) ancora|ripeti sempre|continui a scrivermi)\s+[«“"\']?ciao\b'
    r'.{0,55}\bperch[ée]\b', re.I)


def greeting_preference(request, history=()):
    plain = re.sub(rf'[«“"\x60]({_GREETING})[»”"\x60]', r'\1', request, flags=re.I)
    plain = re.sub(r'\x60[^\x60]*\x60|«[^»]*»|“[^”]*”|"[^"]*"', '', plain)
    if _PREFERENCE.search(plain) and not re.search(
            r'\b(?:traduci|inventa|riscrivi|scrivi un|spiegami|raccontami|cerca)\b', plain, re.I):
        return 'D’accordo. Ti saluterò quando ci salutiamo.'
    if (history and history[-1].role == 'assistant' and _INTRO.match(history[-1].content)
            and _REPEATED_GREETING.search(plain)):
        return 'Ho ripetuto il saluto fuori luogo. Uso il saluto quando ci salutiamo.'
    return None


def greeting_prefix(text, request):
    if (_USER_GREETING.match(request) or _GREETING_TASK.search(request)
            or requested_contract(request) == 'json'):
        return None
    return _INTRO.match(text)


def clock_reply(request, read_clock):
    language = next((language for language, pattern in _CLOCK.items()
                     if re.fullmatch(pattern, request.strip().rstrip('?!.'), re.I)), None)
    if language is None:
        return None
    try:
        value = datetime.fromisoformat(read_clock()).strftime('%H:%M')
    except (ValueError, TypeError, OSError):
        answer = dict(it='Non riesco a leggere l’ora del dispositivo.', en='I can’t read the device clock.',
                      es='No puedo leer la hora del dispositivo.')[language]
        return answer, 'device_time_unavailable', []
    answer = dict(it=f'Sono le {value}.', en=f'It’s {value}.', es=f'Son las {value}.')[language]
    return answer, 'device_time', [{'kind': 'local_clock', 'time': value}]
