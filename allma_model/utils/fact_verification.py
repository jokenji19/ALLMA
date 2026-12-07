"""Local receipts for narrowly identifiable facts and explicit contradictions."""
from dataclasses import dataclass
import re
import unicodedata

from .output_contract import (requested_contract, requested_sentence_count, requested_word_limit,
                              valid_contract, valid_sentence_count, word_count)


VERSION = 1


def _plain(text):
    text = unicodedata.normalize('NFKD', text.casefold().replace('’', "'"))
    return ' '.join(''.join(c for c in text if not unicodedata.combining(c)).split())


@dataclass(frozen=True)
class Fact:
    key: str
    title: str
    url: str
    questions: dict
    answers: dict
    statement: re.Pattern
    values: tuple

    def citation(self):
        return {'title': self.title, 'url': self.url}


@dataclass(frozen=True)
class Target:
    primary: Fact
    language: str
    standalone: bool
    comparison: Fact | None = None

    @property
    def facts(self):
        return (self.primary, self.comparison) if self.comparison else (self.primary,)


def _http_statement(code):
    return re.compile(r"^(?:(?:il |el |the )?(?:codice(?: di stato)?|status code|codigo|errore) )?"
                      rf"(?:http )?{code}(?: http)? (?:significa|indica|means|denotes|equivale a|e|=) [\"“«']?"
                      r"(?P<value>not found|(?:una )?risorsa non trovata|recurso no encontrado|forbidden|accesso negato|"
                      r"vietato|prohibido|unauthorized|non autorizzato|no autorizado|internal server error)\b")


def _http_questions(code):
    return {
        'it': rf"(?:cosa|che cosa|che) (?:significa|indica) (?:(?:il )?(?:codice(?: di stato)?|errore) )?(?:http {code}|{code} http)",
        'en': rf"what does (?:the status code )?http {code} (?:mean|indicate)",
        'es': rf"que (?:significa|indica) (?:el codigo )?http {code}",
    }


_HTTP_SUMMARY = {
    'http_404': {
        'it': 'HTTP 404 indica che il server non ha trovato una rappresentazione della risorsa o sceglie di non rivelarne l’esistenza.',
        'en': 'HTTP 404 indicates that the origin server found no current representation of the resource or chooses to withhold its existence.',
        'es': 'HTTP 404 indica que el servidor no encontró una representación del recurso o decide ocultar su existencia.',
    },
    'http_403': {
        'it': 'HTTP 403 indica che il server ha capito la richiesta e si rifiuta di soddisfarla.',
        'en': 'HTTP 403 indicates that the server understood the request and refuses to fulfill it.',
        'es': 'HTTP 403 indica que el servidor ha entendido la solicitud y se niega a atenderla.',
    },
}


_DAY = r'(?:l\x27alternanza (?:tra |di )?|il ciclo (?:di alternanza )?(?:tra |di |del )?)?(?:il )?giorno e (?:la )?notte'
_DAY_VALUE = (
    r"(?:la |il |dalla |dall'|from |the |por la |a la )?"
    r"(?P<value>rotazione (?:della terra|terrestre)|rotation of (?:the )?earth|earth'?s rotation|"
    r"rotacion (?:de la tierra|terrestre)|terra ruota su se stessa|earth rotates on its axis|"
    r"tierra gira sobre su eje|oscillazione dell'asse terrestre|wobble of earth'?s axis|"
    r"oscilacion del eje terrestre|ombra della luna|the moon'?s shadow|sombra de la luna|"
    r"(?:moto|movimento|orbita) del sole (?:attorno|intorno) alla terra|"
    r"sun orbiting (?:the )?earth|orbita del sol alrededor de la tierra|sole si sposta sulla terra|"
    r"rivoluzione (?:della terra|terrestre)|orbita della terra attorno al sole)\b"
)
_FACTS = (
    Fact('day_night', 'NASA · What Is Earth?',
         'https://www.nasa.gov/learning-resources/for-kids-and-students/what-is-earth/',
         {
             'it': r"(?:perche|come mai|come) (?:si alternano (?:il )?giorno e (?:la )?notte|si alternano (?:la )?notte e (?:il )?giorno|"
                   r"(?:il )?giorno e (?:la )?notte si alternano|"
                   r"avviene l'alternanza tra (?:il )?giorno e (?:la )?notte|abbiamo (?:il )?giorno e (?:la )?notte|"
                   r"la terra ha un lato illuminato e uno in ombra)|(?:qual e la causa|da cosa dipende) dell'alternanza tra giorno e notte",
             'en': r"(?:why do we have day and night|why do day and night alternate|what causes (?:the cycle of )?day and night)",
             'es': r"(?:por que se alternan el dia y la noche|por que hay dia y noche|que causa la alternancia entre el dia y la noche)",
         },
         {
             'it': ('Giorno e notte si alternano perché la Terra ruota su se stessa.',
                    'Dove la superficie è rivolta verso il Sole è giorno, mentre dalla parte opposta è notte.'),
             'en': ('Day and night alternate because Earth rotates on its axis.',
                    'The side that faces the Sun has daylight, while the other side has night.'),
             'es': ('El día y la noche se alternan porque la Tierra gira sobre su eje.',
                    'Es de día en la parte orientada hacia el Sol y de noche en el lado opuesto.'),
         },
         re.compile(rf"^(?:(?:{_DAY}|day and night|el dia y la noche)\s+(?:"
                    r"(?:deriva(?:no)?|dipende|dipendono)\s+d[ae]l[lao']*\s*|"
                    r"(?:sono dovuti|si alternano grazie)\s+(?:a|al|alla)\s+|"
                    r"(?:are caused by|depend on|se deben a)\s+|"
                    r"(?:si alternano (?:per|perche)|alternate because|se alternan porque)\s+)|"
                    r"(?:la causa (?:di|del ciclo di) giorno e notte e)\s+)"
                    + _DAY_VALUE),
         ('rotazione della terra', 'rotazione terrestre', 'rotation of earth', 'rotation of the earth',
          "earth's rotation", 'earths rotation', 'rotacion de la tierra', 'rotacion terrestre',
          'terra ruota su se stessa', 'earth rotates on its axis', 'tierra gira sobre su eje')),
    Fact('berlin_wall', 'Città di Berlino · Opening and fall of the Berlin Wall',
         'https://www.berlin.de/en/history/8482274-8619314-opening-and-fall-of-the-berlin-wall.en.html',
         {
             'it': r"(?:in che anno|in quale anno|quando|in che data) (?:e caduto|cadde) il muro di berlino|"
                   r"(?:qual e|sai) (?:l'anno|la data) della caduta del muro di berlino",
             'en': r"(?:in what year|when|in which year) did the berlin wall fall",
             'es': r"(?:en que ano|cuando) cayo el muro de berlin",
         },
         {
             'it': ('Il Muro di Berlino cadde il 9 novembre 1989.',),
             'en': ('The Berlin Wall fell on 9 November 1989.',),
             'es': ('El Muro de Berlín cayó el 9 de noviembre de 1989.',),
         },
         re.compile(r"^(?:il muro di berlino (?:e caduto|cadde)|the berlin wall fell|el muro de berlin cayo) "
                    r"(?:(?:nel|il|in|on|en|el) )?"
                    r"(?:(?P<day>[0-9]{1,2}) (?:de )?(?P<month>[a-z]+) (?:de )?)?(?P<value>[12][0-9]{3})\b"),
         ('1989',)),
    Fact('http_404', 'IETF · RFC 9110, HTTP Semantics',
         'https://www.rfc-editor.org/rfc/rfc9110.html',
         _http_questions(404),
         {
             'it': ('HTTP 404 significa «Not Found».',
                    'Il server di origine non ha trovato una rappresentazione della risorsa o sceglie di non rivelarne l’esistenza.'),
             'en': ('HTTP 404 means “Not Found”.',
                    'The origin server did not find a current representation of the resource or chooses not to disclose that it exists.'),
             'es': ('HTTP 404 significa «Not Found».',
                    'El servidor de origen no encontró una representación del recurso o decide no revelar su existencia.'),
         },
         _http_statement(404), ('not found', 'risorsa non trovata', 'una risorsa non trovata', 'recurso no encontrado')),
    Fact('http_403', 'IETF · RFC 9110, HTTP Semantics',
         'https://www.rfc-editor.org/rfc/rfc9110.html', _http_questions(403),
         {'it': ('HTTP 403 significa «Forbidden».', _HTTP_SUMMARY['http_403']['it']),
          'en': ('HTTP 403 means “Forbidden”.', _HTTP_SUMMARY['http_403']['en']),
          'es': ('HTTP 403 significa «Forbidden».', _HTTP_SUMMARY['http_403']['es'])},
         _http_statement(403), ('forbidden', 'accesso negato', 'vietato', 'prohibido')),
)

SOURCE_URLS = frozenset(fact.url for fact in _FACTS)
_LANGUAGES = ('it', 'en', 'es')
_PREFIX = re.compile(r'^(?:spiega|explain|explica) '
                     r'(?:(?:in|en) (?:(?:al )?massimo [0-9]+ parole|'
                     r'(?:una|due|tre|one|two|three|una|dos|tres|[0-9]+) (?:fras[ei]|sentences?|frases?)) )?')
_ONLY_NUMBER = re.compile(r'^(?:rispondi|scrivi) (?:solo|soltanto) (?:con )?un numero[.!]?$')


def target_for(request):
    """The leading question selects the fact. Additional tasks prevent a canned reply."""
    if not isinstance(request, str) or len(request) > 400:
        return None
    text = _PREFIX.sub('', _plain(request))
    text = text.lstrip('¿¡')
    first, separator, extra = text.partition('?')
    if not separator:
        first, _, extra = text.partition('. ')
    extra = extra.strip()
    if re.match(r'^\s*(?:immagina|inventa|traduci|scrivi una storia|imagine|translate|imagina|traduce)\b', extra):
        return None
    for fact in _FACTS:
        for language in _LANGUAGES:
            if re.fullmatch(fact.questions[language], first.rstrip(' .!?')):
                if fact.key.startswith('http_'):
                    other = '403' if fact.key == 'http_404' else '404'
                    comparison = re.match(rf'(?:confrontalo con|compare it (?:with|to)|comparalo con) http {other}\b', extra)
                    if comparison:
                        partner = next(item for item in _FACTS if item.key == 'http_' + other)
                        standalone = not extra[comparison.end():].strip(' .!')
                        return Target(fact, language, standalone, partner)
                return Target(fact, language, not extra or bool(_ONLY_NUMBER.fullmatch(extra)))
    return None


def bundled_fact_reply(target, request):
    fact, language = target.primary, target.language
    if not target.standalone:
        return None
    sentences = fact.answers[language]
    contract = requested_contract(request)
    count = requested_sentence_count(request)
    limit = requested_word_limit(request)
    if target.comparison:
        answer = ' '.join(_HTTP_SUMMARY[item.key][language] for item in target.facts)
    elif contract == 'number' and fact.key == 'berlin_wall':
        answer = fact.values[0]
    elif len(sentences) == 2 and count == 1:
        answer = sentences[0]
    else:
        answer = ' '.join(sentences)
    if (not valid_contract(answer, contract) or not valid_sentence_count(answer, count)
            or (limit is not None and word_count(answer) > limit)):
        return None
    return (answer, 'local_science_reference', []), {
        'basis': 'bundled_paraphrase', 'network_used': False, 'citation': fact.citation(), 'fact': fact.key,
    }


def _review_statements(fact, statements):
    state = 'unconfirmed'
    for statement in statements:
        if statement.endswith('?'):
            continue
        claim = fact.statement.match(statement)
        if not claim or re.match(r'\s*[,«»”\"]?\s*(?:o|or|oppure|forse|possibly|tal vez)\b', statement[claim.end():]):
            continue
        different = claim['value'] not in fact.values
        if fact.key == 'berlin_wall' and claim['day']:
            different |= int(claim['day']) != 9 or claim['month'] not in ('novembre', 'november', 'noviembre')
        if different:
            return 'conflict'
        state = 'supported'
    return state


def review_fact(target, candidate):
    """Classify explicit declarations of the selected relations only."""
    text = candidate[:6000]
    fragments = (re.split(r'(?<=[.!?;])\s+|\n+|,\s*(?:mentre|whereas|mientras que)\s+', text, flags=re.I)
                 if '```' not in text else ())
    statements = tuple(_plain(fragment.strip(' *_').replace('**', '')) for fragment in fragments)
    checks = {fact.key: _review_statements(fact, statements) for fact in target.facts}
    fact = target.primary
    if target.standalone and fact.key == 'berlin_wall' and re.fullmatch(r'[12][0-9]{3}', text.strip()):
        checks[fact.key] = 'supported' if text.strip() in fact.values else 'conflict'
    state = ('conflict' if 'conflict' in checks.values() else
             'supported' if 'supported' in checks.values() else 'unconfirmed')
    return {'version': VERSION, 'fact': fact.key, 'status': state, 'claims': checks, 'citation': fact.citation()}
