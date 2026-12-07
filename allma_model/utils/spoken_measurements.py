"""Normalize exact spoken quantities without guessing approximate values."""

from decimal import Decimal
import re
import unicodedata

from .comparison_values import AMOUNT, UNIT

_SMALL = {
    'it': 'zero uno due tre quattro cinque sei sette otto nove dieci undici dodici tredici quattordici quindici sedici diciassette diciotto diciannove',
    'en': 'zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen',
    'es': 'cero uno dos tres cuatro cinco seis siete ocho nueve diez once doce trece catorce quince dieciseis diecisiete dieciocho diecinueve',
}
_TENS = {
    'it': 'venti trenta quaranta cinquanta sessanta settanta ottanta novanta',
    'en': 'twenty thirty forty fifty sixty seventy eighty ninety',
    'es': 'veinte treinta cuarenta cincuenta sesenta setenta ochenta noventa',
}
_SPANISH_HUNDREDS = 'ciento doscientos trescientos cuatrocientos quinientos seiscientos setecientos ochocientos novecientos'
_ALIASES = {
    'it': {'un': 1, 'una': 1},
    'en': {'a': 1, 'an': 1},
    'es': {'un': 1, 'una': 1},
}
_HALF = {
    'it': (r'mezz[oa]', r'e mezz[oa]', ()),
    'en': (r'half(?: an?)?', r'and a half', ('and a half',)),
    'es': (r'medi[oa]', r'y medi[oa]', ('y medio', 'y media')),
}
_DECIMAL_WORD = {'it': 'virgola', 'en': 'point', 'es': 'coma|punto'}
_UNIT_WORDS = {
    'kg': r'kg|chil[oi]|chilogramm[oi]|kilos?|kilograms?|kilogramos?',
    'g': r'g|gramm[oi]|grams?|gramos?',
    'GB': r'GB|gigabytes?|giga',
    'GiB': r'GiB|gibibytes?',
}
_UNIT_PATTERN = re.compile(
    r'(?<![^\W\d_])(?P<unit>' + '|'.join(f'(?:{forms})' for forms in _UNIT_WORDS.values())
    + '|' + UNIT + r')(?!\w)', re.I)
_NUMERIC = re.compile(AMOUNT)
_LEFT_WORDS = re.compile(r'(?<![\w.,])[^\s]+')
_MAX_WINDOW = 120
_JOIN = {'it': 'e', 'en': 'and', 'es': 'y'}


def _compound_weight(text, language):
    pattern = rf'(?<![\w.,])(?P<kg>{AMOUNT}) kg {_JOIN[language]} (?P<grams>{AMOUNT}) g\b'

    def convert(match):
        kg, grams = Decimal(match['kg']), Decimal(match['grams'])
        if kg == kg.to_integral_value() and grams < 1000:
            return f"{format(kg * 1000 + grams, 'f')} g"
        return match[0]

    return re.sub(pattern, convert, text, flags=re.I)


def _fold(text):
    plain = unicodedata.normalize('NFD', text.casefold())
    plain = ''.join(char for char in plain if not unicodedata.combining(char))
    return re.sub(r'(?<=[^\W\d_])-(?=[^\W\d_])', ' ', plain)


def _small_numbers(language):
    words = _SMALL[language].split()
    numbers = dict(enumerate(words))
    for tens, base in enumerate(_TENS[language].split(), start=2):
        numbers[tens * 10] = base
        for ones in range(1, 10):
            suffix = words[ones]
            if language == 'it':
                spelling = (base[:-1] if ones in (1, 8) else base) + suffix
            elif language == 'es':
                spelling = 'veinti' + suffix if tens == 2 else base + ' y ' + suffix
            else:
                spelling = base + ' ' + suffix
            numbers[tens * 10 + ones] = spelling
    return numbers


def _cardinal_forms(language):
    """Small canonical dictionary plus scale prefixes, shared by all units."""
    small = _small_numbers(language)
    if language == 'it':
        hundreds = {n: ('cento' if n == 1 else small[n] + 'cento') for n in range(1, 10)}
        thousands = {n: ('mille' if n == 1 else small[n] + 'mila') for n in range(1, 10)}
    elif language == 'es':
        hundreds = dict(enumerate(_SPANISH_HUNDREDS.split(), 1))
        thousands = {n: ('mil' if n == 1 else small[n] + ' mil') for n in range(1, 10)}
    else:
        hundreds = {n: small[n] + ' hundred' for n in range(1, 10)}
        thousands = {n: small[n] + ' thousand' for n in range(1, 10)}
    hundred_prefixes = [(text, value) for value, text in hundreds.items()]
    thousand_prefixes = [(text, value) for value, text in thousands.items()]
    if language == 'en':
        hundred_prefixes.append(('a hundred', 1))
        thousand_prefixes.append(('a thousand', 1))
    return {text: value for value, text in small.items()}, hundred_prefixes, thousand_prefixes


_FORMS = {language: _cardinal_forms(language) for language in _SMALL}


def _scale_prefix(text, forms, language, scale):
    spacer = '' if language == 'it' else ' '
    for prefix, count in forms:
        if text == prefix:
            # Spanish uses ciento inside a compound, cien for an exact hundred.
            if language == 'es' and prefix == 'ciento':
                break
            return count * scale, ''
        if language == 'it' and scale == 100 and text.startswith(prefix[:-1] + 'ott'):
            return count * scale, text[len(prefix) - 1:]
        expanded = prefix + spacer
        if text.startswith(expanded):
            return count * scale, text[len(expanded):]
    return 0, text


def _cardinal(text, language):
    if _NUMERIC.fullmatch(text) and text.isascii() and text.isdigit():
        return int(text)
    small, hundreds, thousands = _FORMS[language]
    if text in _ALIASES[language]:
        return _ALIASES[language][text]
    thousand, rest = _scale_prefix(text, thousands, language, 1000)
    if language == 'es' and rest == 'cien':
        return thousand + 100
    # English can join a scale to its remainder with an explicit "and".
    if language == 'en' and thousand and rest.startswith('and '):
        rest = rest[4:]
    hundred, rest = _scale_prefix(rest, hundreds, language, 100)
    if language == 'en' and hundred and rest.startswith('and '):
        rest = rest[4:]
        if not rest:
            return None
    if not rest:
        return (thousand + hundred) or None
    tail = small.get(rest)
    if tail is None or (not tail and (thousand or hundred)):
        return None
    return thousand + hundred + tail


def parse_spoken_number(text, language):
    """Consume one complete cardinal expression in the specified language."""
    text = ' '.join(_fold(text).split())
    if _NUMERIC.fullmatch(text):
        return Decimal(text.replace(',', '.'))
    if re.fullmatch(_HALF[language][0], text):
        return Decimal('0.5')
    for suffix in _HALF[language][2]:
        if text.endswith(' ' + suffix):
            whole = _cardinal(text[:-len(suffix)].strip(), language)
            return None if whole is None else Decimal(whole) + Decimal('0.5')
    pieces = re.split(r'\s+(?:' + _DECIMAL_WORD[language] + r')\s+', text)
    whole = _cardinal(pieces[0], language)
    if whole is None or len(pieces) > 2:
        return None
    if len(pieces) == 1:
        return Decimal(whole)
    fraction = _cardinal(pieces[1], language)
    if fraction is not None and fraction < 100:
        digits = pieces[1] if pieces[1].isdigit() else str(fraction)
    else:
        digits_as_values = [_cardinal(word, language) for word in pieces[1].split()]
        if len(digits_as_values) != 2 or any(value not in range(10) for value in digits_as_values):
            return None
        digits = ''.join(map(str, digits_as_values))
    return Decimal(f'{whole}.{digits}') if len(digits) <= 2 else None


def normalize_measurements(text, language):
    """Convert complete quantity expressions before splitting conjunctions."""
    output = []
    start = 0
    for unit_match in _UNIT_PATTERN.finditer(text):
        if unit_match.start() < start:
            continue
        raw_unit = unit_match['unit']
        unit = next((key for key, forms in _UNIT_WORDS.items() if re.fullmatch(forms, raw_unit, re.I)), raw_unit)
        end = unit_match.end()
        suffix = (re.match(r'\s+(?:' + _HALF[language][1] + r')\b', text[end:], re.I)
                  if unit == 'kg' else None)
        window = max(start, unit_match.start() - _MAX_WINDOW)
        for word in _LEFT_WORDS.finditer(text, window, unit_match.start()):
            if word.start() > start and not text[word.start() - 1].isspace():
                continue
            phrase = text[word.start():unit_match.start()].strip()
            value = parse_spoken_number(phrase, language)
            if value is None or (suffix and value != value.to_integral_value()):
                continue
            if suffix:
                value += Decimal('0.5')
                end += suffix.end()
            output.extend((text[start:word.start()], f"{format(value, 'f')} {unit}"))
            start = end
            break
    return _compound_weight(''.join(output) + text[start:], language)
