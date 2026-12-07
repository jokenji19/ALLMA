"""Interprets complete quantity phrases without improving their precision."""

from dataclasses import dataclass
from fractions import Fraction
import re
import unicodedata

from .spoken_measurements import parse_spoken_number


_NUMERIC = re.compile(r'[+−-]?[0-9]{1,14}(?:[.,][0-9]{1,12}|/[1-9][0-9]{0,13})?')
_APPROXIMATION = {
    'it': r"(?:un valore )?(?:circa|all['’]incirca|approssimativamente|più o meno|intorno a|prossimo a|vicino a)",
    'en': r'(?:a value )?(?:about|around|roughly|approximately|close to|near)',
    'es': r'(?:un valor )?(?:aproximadamente|alrededor de|cerca de|cercano a|más o menos)',
}
_ROUND_COUNTS = {
    'it': {
        'una decina': 10, 'una ventina': 20, 'una trentina': 30, 'una quarantina': 40,
        'una cinquantina': 50, 'una sessantina': 60, 'una settantina': 70, 'una ottantina': 80,
        'un’ottantina': 80, "un'ottantina": 80, 'una novantina': 90, 'un centinaio': 100,
    },
    'en': {},
    'es': {'una decena': 10, 'una veintena': 20, 'una treintena': 30, 'un centenar': 100},
}
_INTERVAL = {'it': (r'(?:un valore )?(?:compres[oa] )?(?:tra|fra)', 'e'),
             'en': (r'(?:a value )?between', 'and'),
             'es': (r'(?:un valor )?(?:comprendid[oa] )?entre', 'y')}
_SIGNS = {'it': ('meno', 'più'), 'en': ('minus|negative', 'plus|positive'), 'es': ('menos', 'más')}


@dataclass(frozen=True)
class Quantity:
    value: Fraction | tuple[Fraction, Fraction]
    precision: str


def _text(phrase):
    return ' '.join(unicodedata.normalize('NFC', phrase).casefold().split())


def _exact(text, language):
    if _NUMERIC.fullmatch(text):
        return Fraction(text.replace(',', '.').replace('−', '-'))
    negative, positive = _SIGNS[language]
    sign = re.match(rf'({negative}|{positive}) (.+)', text)
    if sign:
        text = sign[2]
    # Bare articles alone are incomplete quantities.
    if text in ('un', 'una', 'a', 'an'):
        return None
    if _NUMERIC.fullmatch(text) and sign and text[0] not in '+−-':
        number = Fraction(text.replace(',', '.'))
    else:
        spoken = parse_spoken_number(text, language)
        number = Fraction(spoken) if spoken is not None else None
    if number is not None and sign and re.fullmatch(negative, sign[1]):
        return -number
    return number


def interpret_quantity(phrase, language):
    if len(phrase) > 160:
        return None
    text = _text(phrase)
    range_prefix, join = _INTERVAL[language]
    if interval := re.fullmatch(rf'{range_prefix} (.+)', text):
        body = interval[1]
        endpoints = set()
        for separator in re.finditer(rf'\s+{join}\s+', body):
            low = _exact(body[:separator.start()], language)
            high = _exact(body[separator.end():], language)
            if low is not None and high is not None:
                endpoints.add(tuple(sorted((low, high))))
        if len(endpoints) == 1:
            return Quantity(endpoints.pop(), 'interval')
        return None
    approximate = re.fullmatch(rf'{_APPROXIMATION[language]} (.+)', text)
    if approximate:
        text = approximate[1]
    if text in _ROUND_COUNTS[language]:
        return Quantity(Fraction(_ROUND_COUNTS[language][text]), 'approximate')
    value = _exact(text, language)
    if value is not None:
        return Quantity(value, 'approximate' if approximate else 'exact')
    return None
