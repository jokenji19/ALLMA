"""Local receipts for narrowly identifiable facts and explicit contradictions."""
from dataclasses import dataclass
import re
import unicodedata

from .output_contract import (requested_contract, requested_sentence_count, requested_word_limit,
                              valid_contract, valid_sentence_count, word_count)


VERSION = 3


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
    contradictions: tuple[re.Pattern, ...] = ()
    local_first: bool = False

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
_SALT = r"(?:il )?(?:sale(?: da cucina)?|cloruro di sodio|nacl)"
_IN_WATER = r"(?:in acqua|nell'acqua)"
_DISSOLVES = r"(?:si (?:scioglie|dissolve)|viene sciolto)"
_ALEXANDER = r"(?:alessandro (?:magno|il grande|iii di macedonia)|alexander (?:the great|iii of macedon)|alejandro (?:magno|el grande))"
_CALENDAR = {
    'it': ('Nel calendario gregoriano un anno comune ha 365 giorni e un anno bisestile ne ha 366.',
           'Il ciclo delle stagioni dura circa 365,2422 giorni, perciò si aggiunge il 29 febbraio negli anni divisibili per 4, esclusi i secoli indivisibili per 400.'),
    'en': ('In the Gregorian calendar, a common year has 365 days and a leap year has 366.',
           'The seasonal cycle lasts about 365.2422 days, so February gets an extra day in years divisible by 4, except century years indivisible by 400.'),
    'es': ('En el calendario gregoriano, un año común tiene 365 días y un año bisiesto tiene 366.',
           'El ciclo de las estaciones dura unos 365,2422 días, por lo que se añade el 29 de febrero a los años divisibles por 4, salvo los siglos indivisibles por 400.'),
}
_CALENDAR_DETAIL = {
    'it': ('Se contassimo sempre 365 giorni, le circa 5 ore e 49 minuti in più di ogni anno tropico sposterebbero le stagioni di circa 24 giorni in un secolo.',
           'Con 97 giorni bisestili ogni 400 anni, il calendario gregoriano dura in media 365,2425 giorni all’anno e segue molto più da vicino il ciclo delle stagioni.'),
    'en': ('Using 365 days every year would leave about 5 hours and 49 minutes uncounted per tropical year, shifting the seasons by about 24 days per century.',
           'The Gregorian calendar adds 97 leap days per 400 years, for an average of 365.2425 days that tracks the seasons much more closely.'),
    'es': ('Contar siempre 365 días dejaría unas 5 horas y 49 minutos sin contar cada año trópico, desplazando las estaciones unos 24 días por siglo.',
           'Con 97 días bisiestos cada 400 años, el calendario gregoriano dura en promedio 365,2425 días por año y sigue más de cerca el ciclo estacional.'),
}
_FACTS = (
    Fact('alexander_macedon', 'Encyclopædia Iranica · Alexander the Great',
         'https://www.iranicaonline.org/articles/alexander-the-great/',
         {
             'it': r"(?:chi (?:e|era|fu)|parlami di) " + _ALEXANDER,
             'en': r"who (?:is|was) " + _ALEXANDER,
             'es': r"quien (?:es|era|fue) " + _ALEXANDER,
         },
         {
             'it': ('Alessandro Magno (356–323 avanti Cristo) fu re di Macedonia.',
                    'Succedette a Filippo II e conquistò l’Impero persiano achemenide, spingendosi fino al subcontinente indiano.'),
             'en': ('Alexander the Great (356–323 BCE) was king of Macedonia.',
                    'He succeeded Philip II, conquered the Achaemenid Persian Empire and led campaigns as far as the Indian subcontinent.'),
             'es': ('Alejandro Magno (356–323 antes de Cristo) fue rey de Macedonia.',
                    'Sucedió a Filipo II, conquistó el Imperio persa aqueménida y llevó sus campañas hasta el subcontinente indio.'),
         },
         re.compile(rf"^{_ALEXANDER}(?: \([^)]*\))?"
                    rf"(?:, (?:conosciuto come|known as|conocido como) {_ALEXANDER}(?: \([^)]*\))?)?"
                    r" (?:e stato|era|fu|was|fue) (?:un |el |the )?"
                    r"(?P<value>re di macedonia|condottiero macedone|king of macedonia|rey de macedonia)\b"),
         ('re di macedonia', 'condottiero macedone', 'king of macedonia', 'rey de macedonia'),
         (
             re.compile(r"(?<!non )(?<!no )\b(?:fu|era|e stato|was|fue) (?:un |an? |el |the )?"
                        r"(?:imperatore (?:romano|egiziano)|roman emperor|emperor of egypt|emperador romano)\b"),
             re.compile(r"(?<!non )(?<!mai )(?<!ha )(?<!aveva )(?<!no )\b(?:ha |aveva )?(?:conquisto|conquistato|conquered) "
                        r"(?:l'impero romano|roma|the roman empire|rome)\b"),
             re.compile(r"(?<!non )(?<!mai )(?<!ha )(?<!aveva )(?<!no )\b(?:ha |aveva )?(?:uni|unito|unifico|unificato|united) "
                        r"(?:l'impero (?:romano|di roma)|roma|rome)\b"),
         )),
    Fact('calendar_year', 'U.S. Naval Observatory · Leap Years',
         'https://aa.usno.navy.mil/faq/leap_years',
         {
             'it': r"quanti giorni (?:ci sono|abbiamo|ha) (?:in )?(?:un|1) anno",
             'en': r"how many days (?:are (?:there )?in|does) (?:a|one|1) year(?: have)?",
             'es': r"cuantos dias (?:tiene|hay en) un ano",
         },
         {lang: sentences[:1] for lang, sentences in _CALENDAR.items()},
         re.compile(r"^(?:(?:nel calendario gregoriano )?un anno comune ha|"
                    r"(?:a common|an ordinary) year has|un ano comun tiene) (?P<value>\d+) (?:giorni|days|dias)\b"),
         ('365',), local_first=True),
    Fact('calendar_explanation', 'U.S. Naval Observatory · Leap Years',
         'https://aa.usno.navy.mil/faq/leap_years',
         {
             'it': r"(?:perche|come mai) (?:(?:un anno (?:ha|dura)|l'anno (?:ha|dura)) 365 giorni|"
                   r"(?:esistono|ci sono|servono) gli anni bisestili)",
             'en': r"why (?:does (?:a|the) year have 365 days|do we have leap years|do leap years exist)",
             'es': r"por que (?:un ano tiene 365 dias|existen los anos bisiestos)",
         },
         _CALENDAR,
         re.compile(r"^(?:il ciclo delle stagioni dura circa|the seasonal cycle lasts about|"
                    r"el ciclo de las estaciones dura unos) (?P<value>365[,.]\d+)\b"),
         ('365,2422', '365.2422'), local_first=True),
    Fact('calendar_drift', 'U.S. Naval Observatory · Leap Years',
         'https://aa.usno.navy.mil/faq/leap_years',
         {
             'it': r"(?:cosa|che cosa) succederebbe senza (?:gli )?anni bisestili",
             'en': r"what would happen without leap years",
             'es': r"que pasaria sin (?:los )?anos bisiestos",
         },
         _CALENDAR_DETAIL,
         re.compile(r"^(?:il calendario gregoriano dura in media|the gregorian calendar averages|"
                    r"el calendario gregoriano dura en promedio) (?P<value>365[,.]\d+)\b"),
         ('365,2425', '365.2425'), local_first=True),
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
    Fact('salt_dissolution', 'OpenStax · Chemistry 2e, Electrolytes',
         'https://openstax.org/books/chemistry-2e/pages/11-2-electrolytes',
         {
             'it': rf"(?:perche|come mai) {_SALT}(?: (?:sciolto|disciolto) {_IN_WATER})? "
                   rf"(?:non (?:e sparito|scompare|sparisce)|{_DISSOLVES} {_IN_WATER})"
                   rf"(?: quando {_DISSOLVES} {_IN_WATER})?(?: (?:davvero|in parole semplici))?|"
                   rf"(?:come|cosa succede quando|che cosa succede quando|cosa accade quando) "
                   rf"{_SALT} {_DISSOLVES} {_IN_WATER}|"
                   rf"{_SALT} (?:sparisce|scompare)(?: davvero)? quando {_DISSOLVES} {_IN_WATER}",
             'en': r"(?:what happens when|how) (?:table |sodium chloride |the )?salt dissolves in water|"
                   r"why (?:does (?:table )?salt dissolve in water|does(?:n't| not) (?:table )?salt disappear when it dissolves in water)",
             'es': r"(?:que (?:sucede|pasa) cuando|como|por que) la sal se disuelve en (?:el )?agua|"
                   r"por que la sal no desaparece (?:cuando se disuelve|al disolverse) en (?:el )?agua",
         },
         {
             'it': ('Quando il sale da cucina si scioglie, gli ioni sodio (Na⁺) e cloruro (Cl⁻) si separano dal cristallo e si disperdono nell’acqua.',
                    'Le molecole d’acqua circondano gli ioni, che rimangono nella soluzione anche quando il cristallo non è più visibile.'),
             'en': ('When table salt dissolves, sodium ions (Na⁺) and chloride ions (Cl⁻) separate from the crystal and disperse in water.',
                    'Water molecules surround the ions, which remain in the solution after the solid crystal is no longer visible.'),
             'es': ('Cuando se disuelve la sal de mesa, los iones sodio (Na⁺) y cloruro (Cl⁻) se separan del cristal y se dispersan en el agua.',
                    'Las moléculas de agua rodean los iones, que siguen en la solución cuando el cristal deja de verse.'),
         },
         re.compile(r"^(?:(?:quando|when|cuando) [^,.!?]+,\s*)?"
                    r"(?:gli |the |los )?(?P<value>ioni sodio(?: \(na[+＋]\))? e cloruro|"
                    r"sodium ions(?: \(na[+＋]\))? and chloride ions|iones sodio(?: \(na[+＋]\))? y cloruro)"
                    r"(?: \(cl[−-]\))? (?:si separano|separate|se separan)\b"),
         ('ioni sodio e cloruro', 'ioni sodio (na+) e cloruro', 'sodium ions and chloride ions',
          'sodium ions (na+) and chloride ions', 'iones sodio y cloruro', 'iones sodio (na+) y cloruro'),
         (
             re.compile(rf"^(?:(?:quando|appena) {_SALT}\b[^,.!?]{{0,100}},\s*)?"
                        r"le (?:sue molecole|molecole (?:del sale|di sale|di nacl)) "
                        r"(?:si (?:rompono|spezzano)|vengono (?:rotte|spezzate))(?:\s*[,.;]| e |$)"),
             re.compile(rf"^{_SALT} (?:sparisce|scompare|viene distrutto) (?:davvero )?"
                        rf"(?:quando {_DISSOLVES}|durante la dissoluzione)"),
             re.compile(r"^(?:when (?:table )?salt [^,.!?]{1,100}, )?(?:its|the salt) molecules "
                        r"(?:break apart|break up|are broken)\b|^(?:table )?salt disappears when it dissolves\b"),
             re.compile(r"^(?:cuando la sal [^,.!?]{1,100}, )?(?:sus|las) moleculas(?: de sal)? se rompen\b"
                        r"|^la sal desaparece cuando se disuelve\b"),
         ), local_first=True),
)

SOURCE_URLS = frozenset(fact.url for fact in _FACTS)
_LANGUAGES = ('it', 'en', 'es')
_PREFIX = re.compile(r'^(?:spiega(?:mi)?|explain|explica(?:me)?) '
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


_CALENDAR_FOLLOWUP = {
    'it': r"(?:voglio |vorrei |dammi )?(?:una )?spiegazione scientifica|spiega(?:mi)? meglio|perche|come mai|"
          r"(?:perche|come mai) (?:sono|proprio) 365(?: giorni)?",
    'en': r"why(?: 365(?: days)?)?|(?:give me )?a scientific explanation|explain further",
    'es': r"por que(?: 365 dias)?|(?:quiero |dame )?(?:una )?explicacion cientifica",
}


def contextual_fact_target(request, history):
    """Resolve a short calendar follow-up from the immediately preceding exchange."""
    if len(history) < 2:
        return None
    question, answer = history[-2:]
    if question.role != 'user' or answer.role != 'assistant':
        return None
    text = _plain(request).strip(' ¿?!¡.')
    language = next((lang for lang, pattern in _CALENDAR_FOLLOWUP.items() if re.fullmatch(pattern, text)), None)
    if language is None:
        return None
    audit = answer.metadata.get('reference_review') or {}
    prior = target_for(question.content)
    prior_key = (audit.get('fact') if audit.get('basis') == 'bundled_paraphrase'
                 else prior.primary.key if prior else None)
    if prior_key in ('calendar_year', 'calendar_explanation'):
        next_key = 'calendar_drift' if prior_key == 'calendar_explanation' else 'calendar_explanation'
        fact = next(fact for fact in _FACTS if fact.key == next_key)
        return Target(fact, language, True)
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
    elif contract == 'number' and fact.key in ('berlin_wall', 'calendar_year'):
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
        if any(pattern.search(statement) for pattern in fact.contradictions):
            return 'conflict'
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
    if target.primary.key == 'alexander_macedon':
        from .contribution_review import statements as reference_sentences
        fragments = reference_sentences(text)
    else:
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
