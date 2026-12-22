"""Plan from user-supplied calendars and optimize capacity at exact prices."""

from decimal import Decimal
from fractions import Fraction
import re

from .arrival_comparison import _CLOCK, _clock, _minutes
from .comparison_values import AMOUNT, MONEY, display_money, money_value
from .exact_calculation import terminating_decimal
from .reasoning_workspace import ReasoningWorkspace
from .revisable_tasks import CHANGE_PREFIX, clauses, fact, integer, update


_NAME = r"[^\W\d_]+(?:[-'][^\W\d_]+)*"
_NAMES = rf"(?P<name>{_NAME})"
_N = r'(?:[0-9]{1,6}|[^\W\d_]+)'
_DAYS = {
    'it': 'lunedì martedì mercoledì giovedì venerdì sabato domenica',
    'en': 'monday tuesday wednesday thursday friday saturday sunday',
    'es': 'lunes martes miércoles jueves viernes sábado domingo',
    'fr': 'lundi mardi mercredi jeudi vendredi samedi dimanche',
}
_CLOCK_LIST = rf'{_CLOCK}(?:(?:,\s*(?:{{join}}\s+)?|\s+{{join}}\s+){_CLOCK})*'
_CALENDAR = {
    'it': (
        'e', r"(?:confronta (?:i|tre|due|questi) calendari(?: e verifica tutti i vincoli)?|"
        r"trova un orario comune(?: per la riunione)?)",
        r'(?:è liber[oa] |è disponibile )?', r'ma deve finire alle|e deve finire entro le',
        rf'(?:una|la) riunione dura (?P<duration>{_N}) minut[oi]',
        r'(?:sono disponibili le fasce|si può iniziare alle|gli orari disponibili sono)',
        r'(?:spiega quale scegliere|quale fascia (?:scegliere|va bene)|quale orario (?:scegliere|va bene))',
        rf'(?:che cosa|cosa) cambierebbe se il limite di {_NAMES} fosse alle (?P<end>{_CLOCK})',
        r'è liber[oa] solo alle|è disponibile solo alle',
        rf'il limite delle (?P<end>{_CLOCK}) per {_NAMES} resta valido',
        r'(?:che cosa|cosa) possiamo concludere(?:, senza spostare i vincoli)?|quale fascia resta',
        (
            'Va bene {slot}.', 'Vanno bene {slots}. Sceglierei {slot}.', 'Non c’è un orario comune.',
            'Alle {start} la riunione finirebbe alle {end}, oltre il limite di {name} delle {limit}.',
            'Con il limite di {name} alle {limit} andrebbe bene anche {slots}.',
            'Con il limite di {name} alle {limit}, le fasce valide restano le stesse.',
            'Con il limite di {name} alle {limit} andrebbe bene {slots}.',
            'Con il limite di {name} alle {limit} andrebbero bene {slots}.',
            'Con il limite di {name} alle {limit} non resterebbe alcuna fascia valida.',
        ),
    ),
    'en': (
        'and', r'(?:compare (?:the(?: (?:three|two))?|these|three|two) calendars(?: and check all the constraints)?|find a time for the meeting)',
        r'(?:is free (?:on )?|is available (?:on )?)?', r'but (?:must|has to) finish by',
        rf'(?:the|a) meeting lasts (?P<duration>{_N}) minutes?',
        r'(?:the available start times are|the options are|we can start at)',
        r'(?:which (?:slot|time) (?:works|should we pick)|explain which (?:slot|time) to choose)',
        rf"what (?:would change|if) (?:if )?{_NAMES}'s deadline (?:were|was) (?P<end>{_CLOCK})",
        r'is only (?:free|available) at', rf"{_NAMES}'s (?P<end>{_CLOCK}) deadline still applies",
        r'what can we conclude(?: without changing the constraints)?|which slot still works',
        (
            '{slot} works.', '{slots} work. I’d pick {slot}.', 'There’s no time that works for everyone.',
            'Starting at {start} means finishing at {end}, past {name}’s {limit} deadline.',
            'If {name} could stay until {limit}, {slots} would work too.',
            'If {name} could stay until {limit}, the same slots would work.',
            'If {name} could stay until {limit}, {slots} would work.',
            'If {name} could stay until {limit}, {slots} would work.',
            'With {name}’s deadline at {limit}, no slot would work.',
        ),
    ),
    'es': (
        'y', r'compara (?:los|estos|tres|dos) calendarios(?: y comprueba todas las restricciones)?',
        r'(?:está libre (?:el |los )?|está disponible (?:el |los )?)?', r'pero debe terminar (?:a|como máximo a) las',
        rf'la reunión dura (?P<duration>{_N}) minutos?',
        r'(?:las horas de inicio son|se puede empezar a las|las opciones son)',
        r'(?:qué (?:hora|franja) (?:sirve|elegimos)|explica qué hora elegir)',
        rf'qué cambiaría si el límite de {_NAMES} (?:fuera|fuese) a las (?P<end>{_CLOCK})',
        r'solo está (?:libre|disponible) a las', rf'el límite de las (?P<end>{_CLOCK}) para {_NAMES} sigue vigente',
        r'qué podemos concluir(?: sin cambiar las restricciones)?|qué franja queda',
        (
            'Sirve {slot}.', 'Sirven {slots}. Elegiría {slot}.', 'No hay un horario que le venga bien a todo el mundo.',
            'Si empezamos a las {start}, terminamos a las {end}, después del límite de {name} de las {limit}.',
            'Con el límite de {name} a las {limit}, también serviría {slots}.',
            'Con el límite de {name} a las {limit}, sirven las mismas franjas.',
            'Con el límite de {name} a las {limit}, serviría {slots}.',
            'Con el límite de {name} a las {limit}, servirían {slots}.',
            'Con el límite de {name} a las {limit}, no serviría ninguna franja.',
        ),
    ),
    'fr': (
        'et', r'compare (?:les|ces|trois|deux) calendriers(?: et vérifie toutes les contraintes)?',
        r'(?:est libre (?:le )?|est disponible (?:le )?)?', r'mais doit (?:finir|partir) (?:au plus tard )?à',
        rf'la réunion dure (?P<duration>{_N}) minutes?',
        r'(?:les heures de début possibles sont|on peut commencer à|les créneaux sont)',
        r'(?:quel créneau (?:convient|choisir)|explique quel créneau choisir)',
        rf'que changerait une limite à (?P<end>{_CLOCK}) pour {_NAMES}',
        r"(?:n'est libre qu'à|est seulement disponible à)",
        rf'la limite de (?P<end>{_CLOCK}) pour {_NAMES} reste valable',
        r'que peut-on conclure(?: sans changer les contraintes)?|quel créneau reste possible',
        (
            '{slot} convient.', '{slots} conviennent. Je choisirais {slot}.', 'Aucun créneau ne convient à tout le monde.',
            'En commençant à {start}, on finirait à {end}, après la limite fixée à {limit} pour {name}.',
            'Avec une limite à {limit} pour {name}, {slots} conviendrait aussi.',
            'Avec une limite à {limit} pour {name}, les mêmes créneaux conviennent.',
            'Avec une limite à {limit} pour {name}, {slots} conviendrait.',
            'Avec une limite à {limit} pour {name}, {slots} conviendraient.',
            'Avec une limite à {limit} pour {name}, aucun créneau ne conviendrait.',
        ),
    ),
}


def _day_pattern(language):
    return '|'.join(_DAYS[language].split())


def _clock_values(text):
    return tuple(Fraction(_minutes(match[0])) for match in re.finditer(_CLOCK, text))


def _participant_facts(text, language):
    join, _, available, deadline, *_ = _CALENDAR[language]
    day = rf'(?:{_day_pattern(language)})'
    days = rf'{day}(?:(?:,\s*|(?:,)? {join} ){day})*'
    person = re.compile(rf'{_NAMES} {available}(?:on |el |le )?(?P<days>{days})(?:,? (?:{deadline}) (?P<end>{_CLOCK}))?', re.I)
    remaining = text
    relations = []
    while match := person.match(remaining):
        name = match['name']
        values = tuple(m[0].casefold() for m in re.finditer(day, match['days'], re.I))
        relations.append(fact('available_days', name, values, match[0]))
        if match['end']:
            relations.append(fact('deadline', name, _minutes(match['end']), match[0], target='minute'))
        remaining = remaining[match.end():]
        if not remaining:
            return relations
        separator = re.match(rf'(?:, ?(?:{join} )?| {join} )', remaining, re.I)
        if not separator:
            break
        remaining = remaining[separator.end():]
    return []


def _person(workspace, name):
    return next((r.subject for r in workspace.select('available_days')
                 if r.subject.casefold() == name.casefold()), None)


def calendar(message):
    parts = clauses(message)
    if not 3 <= len(parts) <= 16:
        return None
    for language, grammar in _CALENDAR.items():
        join, intro, _, _, duration, starts, question, scenario, *_ = grammar
        if not any(re.match(duration, part, re.I) for part in parts):
            continue
        day = _day_pattern(language)
        day_starts = rf'(?:on |el |le )?(?P<day>{day}),? (?:{starts}) (?P<starts>{_CLOCK_LIST.format(join=join)})'
        relations = []
        requested = False
        for part in parts:
            if re.fullmatch(intro, part, re.I):
                continue
            if match := re.fullmatch(duration, part, re.I):
                length = integer(match['duration'], language)
                if length is None or not 1 <= length <= 1440:
                    break
                relations.append(fact('duration', 'meeting', length, part, target='minute'))
            elif match := re.fullmatch(day_starts, part, re.I):
                relations.append(fact('offered_starts', match['day'].casefold(), _clock_values(match['starts']), part))
            elif match := re.fullmatch(rf'(?:{question} {join} )?{scenario}', part, re.I):
                relations.append(fact('alternate_deadline', match['name'], _minutes(match['end']),
                                      part, hypothetical=True))
                requested = True
            elif re.fullmatch(question, part, re.I):
                requested = True
            elif people := _participant_facts(part, language):
                relations.extend(people)
            else:
                break
        else:
            workspace = ReasoningWorkspace(tuple(relations))
            people = workspace.select('available_days')
            alternatives = workspace.select('alternate_deadline')
            keys = {(r.kind, r.subject.casefold()) for r in relations}
            if (requested and len(people) >= 2 and len(keys) == len(relations)
                    and len(workspace.select('duration')) == 1 and workspace.select('offered_starts')
                    and len(alternatives) <= 1 and all(_person(workspace, r.subject) for r in alternatives)):
                return language, workspace
    return None


def _without(workspace, kind):
    return ReasoningWorkspace(tuple(r for r in workspace.relations if r.kind != kind))

_DEADLINE_UPDATE = {
    'it': rf'il limite di {_NAMES} (?:ora )?è alle (?P<end>{_CLOCK})',
    'en': rf"{_NAMES}'s deadline is (?:now )?(?P<end>{_CLOCK})",
    'es': rf'el límite de {_NAMES} (?:ahora )?es a las (?P<end>{_CLOCK})',
    'fr': rf'la limite pour {_NAMES} est (?:désormais )?à (?P<end>{_CLOCK})',
}


def revise_calendar(language, workspace, message, revision):
    join, _, _, _, duration, _, _, scenario, only, unchanged, question, _ = _CALENDAR[language]
    parts = clauses(message)
    if not parts or len(parts) > 2:
        return None
    body = CHANGE_PREFIX.sub('', parts[0], count=1)
    if match := re.fullmatch(scenario, body, re.I):
        if len(parts) != 1 or not (person := _person(workspace, match['name'])):
            return None
        return update(_without(workspace, 'alternate_deadline'),
                      fact('alternate_deadline', person, _minutes(match['end']), message, hypothetical=True), revision)
    if parts[1:] and not re.fullmatch(question, parts[1], re.I):
        return None
    if match := re.fullmatch(_DEADLINE_UPDATE[language], body, re.I):
        if not (person := _person(workspace, match['name'])):
            return None
        return update(_without(workspace, 'alternate_deadline'),
                      fact('deadline', person, _minutes(match['end']), message, target='minute'), revision)
    if body != parts[0] and (match := re.fullmatch(duration, body, re.I)):
        length = integer(match['duration'], language)
        if length is not None and 1 <= length <= 1440:
            return update(_without(workspace, 'alternate_deadline'),
                          fact('duration', 'meeting', length, message, target='minute'), revision)
        return None
    day_spec = rf'(?:on |el |le )?(?P<day>{_day_pattern(language)})'
    start_spec = rf'(?:{only}) (?P<start>{_CLOCK})'
    assertion = unchanged.replace('?P<name>', '?P<keep_name>').replace('?P<end>', '?P<keep_end>')
    tail = rf'(?: {join} {assertion})?'
    match = next((found for order in (f'{day_spec} {start_spec}', f'{start_spec} {day_spec}')
                  if (found := re.fullmatch(rf'{_NAMES} {order}{tail}', body, re.I))), None)
    if not match or not (person := _person(workspace, match['name'])):
        return None
    day = match['day'].casefold()
    if not any(r.subject == day for r in workspace.select('offered_starts')):
        return None
    if match['keep_name'] and not any(
        r.subject.casefold() == match['keep_name'].casefold() and r.value == _minutes(match['keep_end'])
        for r in workspace.select('deadline')
    ):
        return None
    participant = next(r for r in workspace.select('available_days') if r.subject == person)
    if day not in participant.value:
        workspace = update(workspace, fact('available_days', person, (*participant.value, day), message), revision)
    return update(_without(workspace, 'alternate_deadline'),
                  fact('restricted_start', person, _minutes(match['start']), message, target=day), revision)


def _calendar_candidates(workspace, hypothetical=None):
    duration = int(workspace.select('duration')[0].value)
    deadlines = {r.subject.casefold(): (r.subject, int(r.value)) for r in workspace.select('deadline')}
    if hypothetical:
        deadlines[hypothetical.subject.casefold()] = (hypothetical.subject, int(hypothetical.value))
    participants = workspace.select('available_days')
    restrictions = {(r.subject, r.target): r.value for r in workspace.select('restricted_start')}
    options = []
    for offered in workspace.select('offered_starts'):
        day = offered.subject
        for start in sorted(set(offered.value)):
            end = int(start) + duration
            unavailable = [r.subject for r in participants if day not in r.value
                           or restrictions.get((r.subject, day), start) != start]
            late = sorted(((name, bound) for name, bound in deadlines.values() if end > bound),
                          key=lambda item: item[1])
            options.append({'day': day, 'start': int(start), 'end': end, 'unavailable': unavailable, 'late': late})
    return options


def _slot(option, language):
    day = option['day'].capitalize() if language == 'en' else option['day']
    return f"{day} {_clock(option['start'])}–{_clock(option['end'])}"

_NEXT_DAY = {'it': ' del giorno dopo', 'en': ' the next day', 'es': ' del día siguiente', 'fr': ' le lendemain'}

_UNAVAILABLE = {
    'it': 'Alle {start} manca {name}.',
    'en': '{name} isn’t available at {start}.',
    'es': '{name} no puede a las {start}.',
    'fr': '{name} n’est pas disponible à {start}.',
}


def render_calendar(language, workspace):
    join, *_, wording = _CALENDAR[language]
    single, multiple, none, late, added, unchanged, switched_one, switched_many, switched_none = wording
    options = _calendar_candidates(workspace)
    valid = [o for o in options if not o['unavailable'] and not o['late'] and o['end'] <= 1440]
    slots = [o['day'] + ' ' + _clock(o['start']) for o in valid]
    shown = [_slot(o, language) for o in valid]
    text = single.format(slot=shown[0]) if len(shown) == 1 else (
        multiple.format(slots=f' {join} '.join(shown), slot=shown[0]) if shown else none)
    if not valid:
        unavailable = next((o for o in options if len(o['unavailable']) == 1 and not o['late']), None)
        if unavailable:
            text += ' ' + _UNAVAILABLE[language].format(start=_clock(unavailable['start']),
                                                       name=unavailable['unavailable'][0])
    rejected = next((o for o in options if not o['unavailable'] and o['late']), None)
    if rejected:
        name, limit = rejected['late'][0]
        if rejected['end'] > 1440:
            # Show the elapsed local time without inventing a clock such as 25:00.
            end = _clock(rejected['end'] % 1440) + _NEXT_DAY[language]
        else:
            end = _clock(rejected['end'])
        text += ' ' + late.format(start=_clock(rejected['start']), end=end,
                                  name=name, limit=_clock(limit))
    details = {'candidates': options, 'valid_starts': slots}
    if alternatives := workspace.select('alternate_deadline'):
        alternative, = alternatives
        scenario = _calendar_candidates(workspace, alternative)
        what_if = [o for o in scenario if not o['unavailable'] and not o['late'] and o['end'] <= 1440]
        new = [o for o in what_if if (o['day'], o['start']) not in {(v['day'], v['start']) for v in valid}]
        wording = (unchanged if what_if == valid else switched_none if not what_if else
                   added if new and len(new) == 1 and len(what_if) == len(valid) + 1 else
                   switched_one if len(what_if) == 1 else switched_many)
        text += ' ' + wording.format(name=alternative.subject, limit=_clock(alternative.value.numerator),
                                     slots=f' {join} '.join(_slot(o, language) for o in (new if wording == added else what_if)))
        details['scenario_valid_starts'] = [o['day'] + ' ' + _clock(o['start']) for o in what_if]
    return text, 'entailed' if valid else 'infeasible', details


_CAP = r'[1-9][0-9]{0,5}'
_CAPACITY = {
    'it': (
        'e', r'(?:confronta le alternative e verifica questi vincoli|trova la combinazione più economica)',
        rf'(?P<demand>{_CAP}) persone',
        rf'sale da (?P<small>{_CAP}) (?:o|e) (?P<large>{_CAP}) posti',
        rf'massimo (?P<maximum>{_N}) sale(?: e almeno una da (?P<required>{_CAP}))?',
        rf'(?:una sala|una) da (?P<capacity>{_CAP}) (?:costa {MONEY}|ne costa (?P<shared_amount>{AMOUNT}))',
        r'quale combinazione costa meno',
        rf'(?:cosa|che cosa) cambierebbe con (?P<demand>{_CAP}) persone',
        rf'(?:il massimo è|massimo) (?P<maximum>{_N}) sale',
        'Per {people} persone, {rooms}. Sono {seats} posti per {cost}.',
        'Con {people} persone, {rooms}. Sono {seats} posti per {cost}.',
        'Con {people} persone, nessuna combinazione rispetta tutti i vincoli.',
        '{count} {room} da {size} posti', ('sala', 'sale'),
    ),
    'en': (
        'and', r'(?:compare the (?:options|alternatives) and check (?:these|the) constraints|find the cheapest combination)',
        rf'(?P<demand>{_CAP}) people',
        rf'rooms (?:with|of) (?P<small>{_CAP}) (?:or|and) (?P<large>{_CAP}) seats',
        rf'(?:at most|up to) (?P<maximum>{_N}) rooms?(?: and at least one (?:with|of) (?P<required>{_CAP}) seats)?',
        rf'(?:a room with|a room of|one with|one of) (?P<capacity>{_CAP})(?: seats)? costs {MONEY}',
        r'which combination (?:costs the least|is cheapest)',
        rf'(?:what (?:would change|changes) with|what about) (?P<demand>{_CAP}) people',
        rf'(?:the maximum is|at most) (?P<maximum>{_N}) rooms?',
        'For {people} people, use {rooms}. That gives you {seats} seats for {cost}.',
        'For {people} people, use {rooms}. That gives you {seats} seats for {cost}.',
        'For {people} people, no combination meets all the constraints.',
        '{count} {room} with {size} seats', ('room', 'rooms'),
    ),
    'es': (
        'y', r'(?:compara las alternativas y comprueba estas restricciones|encuentra la combinación más barata)',
        rf'(?P<demand>{_CAP}) personas',
        rf'salas (?:de|con) (?P<small>{_CAP}) (?:o|y) (?P<large>{_CAP}) plazas',
        rf'(?:como )?máximo (?P<maximum>{_N}) salas(?: y al menos una (?:de|con) (?P<required>{_CAP}))?',
        rf'(?:una sala|una) (?:de|con) (?P<capacity>{_CAP})(?: plazas)? cuesta {MONEY}',
        r'qué combinación (?:cuesta menos|es la más barata)',
        rf'qué cambiaría con (?P<demand>{_CAP}) personas',
        rf'(?:el máximo es|máximo) (?P<maximum>{_N}) salas',
        'Para {people} personas, elige {rooms}. Son {seats} plazas por {cost}.',
        'Con {people} personas, elige {rooms}. Son {seats} plazas por {cost}.',
        'Con {people} personas, ninguna combinación cumple todas las restricciones.',
        '{count} {room} de {size} plazas', ('sala', 'salas'),
    ),
    'fr': (
        'et', r'(?:compare les options et vérifie ces contraintes|trouve la combinaison la moins chère)',
        rf'(?P<demand>{_CAP}) personnes',
        rf'salles de (?P<small>{_CAP}) (?:ou|et) (?P<large>{_CAP}) places',
        rf'(?:au plus|maximum) (?P<maximum>{_N}) salles(?: et au moins une de (?P<required>{_CAP}))?',
        rf'(?:une salle|une) de (?P<capacity>{_CAP})(?: places)? coûte {MONEY}',
        r'quelle combinaison (?:coûte le moins cher|est la moins chère)',
        rf'que changerait un groupe de (?P<demand>{_CAP}) personnes',
        rf'(?:le maximum est de|maximum) (?P<maximum>{_N}) salles',
        'Pour {people} personnes, prends {rooms}. Ça fait {seats} places pour {cost}.',
        'Pour {people} personnes, prends {rooms}. Ça fait {seats} places pour {cost}.',
        'Pour {people} personnes, aucune combinaison ne respecte toutes les contraintes.',
        '{count} {room} de {size} places', ('salle', 'salles'),
    ),
}


def capacity(message):
    parts = clauses(message)
    if not 4 <= len(parts) <= 14:
        return None
    for language, grammar in _CAPACITY.items():
        join, intro, demand, sizes, bounds, price, objective, scenario, *_ = grammar
        if not any(re.fullmatch(objective, part, re.I) for part in parts):
            continue
        relations = []
        # Commas between facts are separators. A comma in the price is data.
        for part in parts:
            raw = re.sub(rf'^{intro}\s*:\s*', '', part, flags=re.I)
            last_currency = None
            for item in re.split(rf',\s+| {join} (?=(?:una|one|une) )', raw):
                if re.fullmatch(intro, item, re.I):
                    continue
                if match := re.fullmatch(demand, item, re.I):
                    relations.append(fact('demand', 'people', int(match['demand']), item))
                elif match := re.fullmatch(sizes, item, re.I):
                    relations.extend(fact('capacity', size, int(size), item, target='seat')
                                     for size in (match['small'], match['large']))
                elif match := re.fullmatch(bounds, item, re.I):
                    maximum = integer(match['maximum'], language)
                    if maximum is None or not 1 <= maximum <= 4096:
                        return None
                    relations.append(fact('maximum', 'rooms', maximum, item))
                    if match['required']:
                        relations.append(fact('minimum', match['required'], 1, item))
                elif match := re.fullmatch(price, item, re.I):
                    if match['unit']:
                        value, last_currency = money_value(match)
                    elif last_currency:
                        value = Decimal(match['shared_amount'].replace(',', '.'))
                    else:
                        return None
                    relations.append(fact('price', match['capacity'], Fraction(value), item, target=last_currency))
                elif match := re.fullmatch(scenario, item, re.I):
                    relations.append(fact('alternate_demand', 'people', int(match['demand']), item, hypothetical=True))
                elif not re.fullmatch(objective, item, re.I):
                    return None
        workspace = ReasoningWorkspace(tuple(relations))
        kinds = {r.subject for r in workspace.select('capacity')}
        prices = workspace.select('price')
        if (len({(r.kind, r.subject) for r in relations}) == len(relations)
                and len(kinds) == 2 and len(workspace.select('demand')) == len(workspace.select('maximum')) == 1
                and all(r.subject in kinds for r in workspace.select('minimum'))
                and {r.subject for r in prices} == kinds and len({r.target for r in prices}) == 1):
            return language, workspace
    return None


def revise_capacity(language, workspace, message, revision):
    parts = clauses(message)
    if len(parts) != 1:
        return None
    _, _, demand, _, _, _, _, scenario, maximum, *_ = _CAPACITY[language]
    body = CHANGE_PREFIX.sub('', parts[0], count=1)
    if match := re.fullmatch(scenario, body, re.I):
        alternate = fact('alternate_demand', 'people', int(match['demand']), message, hypothetical=True)
        return update(workspace, alternate, revision)
    if match := re.fullmatch(maximum, body, re.I):
        count = integer(match['maximum'], language)
        if count is not None and 0 <= count <= 4096:
            return update(_without(workspace, 'alternate_demand'), fact('maximum', 'rooms', count, message), revision)
    if body != parts[0] and (match := re.fullmatch(demand, body, re.I)):
        return update(_without(workspace, 'alternate_demand'), fact('demand', 'people', int(match['demand']), message), revision)
    return None


def _cheapest(workspace, demand):
    maximum = int(workspace.select('maximum')[0].value)
    minimums = {r.subject: int(r.value) for r in workspace.select('minimum')}
    left, right = sorted(workspace.select('price'), key=lambda r: int(r.subject))
    a, b = int(left.subject), int(right.subject)
    best = None
    for count_a in range(minimums.get(left.subject, 0), maximum + 1):
        # All prices are nonnegative. For each count of A, the smallest
        # feasible count of B minimizes its expense, even at zero price.
        count_b = max(minimums.get(right.subject, 0), -(-(demand - count_a * a) // b))
        if count_a + count_b > maximum:
            continue
        cost = count_a * left.value + count_b * right.value
        seats = count_a * a + count_b * b
        score = (cost, count_a + count_b, seats)
        if best is None or score < best[0]:
            best = (score, [(a, count_a), (b, count_b)])
    if best is None:
        return None
    (cost, _, seats), counts = best
    return {'rooms': dict(counts), 'seats': seats, 'cost': terminating_decimal(cost), 'currency': left.target}

_AT_MOST_SEATS = {
    'it': 'Con le sale consentite si arriva al massimo a {seats} posti.',
    'en': 'The allowed rooms give you at most {seats} seats.',
    'es': 'Con las salas permitidas solo se llega a {seats} plazas.',
    'fr': 'Avec les salles autorisées, on atteint au maximum {seats} places.',
}


def _most_seats(workspace):
    maximum = int(workspace.select('maximum')[0].value)
    required = workspace.select('minimum')
    if maximum == 0 and required:
        return None
    largest = max(int(r.value) for r in workspace.select('capacity'))
    return sum(int(r.subject) * int(r.value) for r in required) + (
        maximum - sum(int(r.value) for r in required)) * largest


def render_capacity(language, workspace):
    join, *_, main, alternative, impossible, room, names = _CAPACITY[language]

    def render(demand, solution, template):
        if solution is None:
            result = impossible.format(people=demand)
            seats = _most_seats(workspace)
            return result if seats is None else result + ' ' + _AT_MOST_SEATS[language].format(seats=seats)
        rooms = [room.format(count=count, room=names[count != 1], size=size)
                 for size, count in solution['rooms'].items() if count]
        formatted = display_money(Decimal(solution['cost']), solution['currency'], language)
        return template.format(people=demand, rooms=f' {join} '.join(rooms), seats=solution['seats'], cost=formatted)

    people = int(workspace.select('demand')[0].value)
    current = _cheapest(workspace, people)
    text = render(people, current, main)
    details = {'demand': people, 'solution': current}
    if alternatives := workspace.select('alternate_demand'):
        demand = int(alternatives[0].value)
        scenario = _cheapest(workspace, demand)
        text += ' ' + render(demand, scenario, alternative)
        details.update(scenario_demand=demand, scenario_solution=scenario)
    return text, 'entailed' if current else 'infeasible', details
