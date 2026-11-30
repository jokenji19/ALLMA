"""Select devices by explicit numerical limits over attributed specifications."""

from decimal import Decimal
import re

from .comparison_values import (
    AMOUNT, CLAUSES, MONEY, NAME, UNIT, UNCERTAIN_START, UNITS,
    Limit, LimitRange, display_decimal, display_money, evaluate_limits, money_value,
)
from .output_contract import requested_contract
from .spoken_measurements import normalize_measurements
from .task_criteria import order_feasible, rank_field, split_rank

_STATE = 'spec_comparison'
_CLARIFICATION = 'spec_comparison_clarification'
_DIMENSIONS = {'price': set(UNITS), 'ram': {'GB RAM', 'GiB RAM'}, 'weight': {'g'}}
_QUANTITY = re.compile(rf'(?P<amount>{AMOUNT})\s*(?P<unit>g|kg|GB|GiB)(?P<ram>\s+(?:(?:di|de)\s+)?RAM)?', re.I)
_STATE_NUMBER = re.compile(r'[0-9]{1,15}(?:\.[0-9]{1,3})?')
_MODES = ((False, False), (False, True), (True, False), (True, True))
_LOCALES = {
    'it': {
        'code': 'it',
        'product': r'portatil[ei]|laptops?|notebooks?|opzion[ei]',
        'question': r'qual[ei](?: dei)?',
        'find': r'(?:trovami|trova|vorrei|mi serve) (?:un|una)',
        'join': 'e',
        'verbs': (r'costa(?:no)?', r'ha(?:nno)?|abbia', r'pes[aei](?:no)?', 'con'),
        'bounds': (
            r'meno di|sotto|al di sotto di|(?:non voglio che |che non )arrivi a|non deve arrivare a|senza arrivare a',
            r'al massimo|non pi[uù] di|entro|fino a|(?:che )?non superi|non superare|senza superare|non oltre',
            r'pi[uù] di|oltre|al di sopra di',
            r'almeno|minimo|non meno di|senza scendere sotto',
        ),
        'floor_suffix': r'o pi[uù]|in su',
        'between': r'(?:compres[oaie] )?(?:tra|fra)',
        'closed': r'(?:estremi )?inclus[ioe]',
        'closed_words': ('almeno', 'al massimo'),
        'revision': r'(?:e con|ora|anzi,?|ma)\s+',
        'budget': r'(?:(?:il |mio |il mio )?budget(?: aggiornato| ora)? [èe]|con un budget di)',
        'format': r'(?:rispondi|spiega|conferma) in (una|due|1|2) fras[ei]',
        'labels': {'price': 'prezzo', 'ram': 'RAM', 'weight': 'peso'},
        'passed': 'Rispettano i vincoli',
        'ordered': 'in ordine di preferenza',
        'unknown_order': 'preferenza da confrontare',
        'excluded': 'Esclusi',
        'empty': 'nessuna opzione',
        'missing_options': 'Quali portatili vuoi confrontare? Indicami le specifiche per ciascuno.',
        'missing': 'Dati mancanti',
        'conflict': 'Quale valore devo usare per la specifica in conflitto?',
        'units': 'Quali valori devo confrontare nella stessa valuta o unità di RAM indicata?',
        'impossible': 'I vincoli sono incompatibili per',
        'impossible_result': 'Nessuna opzione può rispettarli insieme',
    },
    'en': {
        'code': 'en',
        'product': r'laptops?|notebooks?|options?',
        'question': r'which(?: of the)?',
        'find': r'(?:find|find me|i need|i want) (?:a|an)',
        'join': 'and',
        'verbs': (r'costs?', r'has|have', r'weighs?', 'with'),
        'bounds': (
            r'less than|under|below|without reaching|(?:i don[’\']t want it to |that does not )reach',
            r'at most|no more than|up to|not exceeding|without exceeding|does not exceed',
            r'more than|over|above',
            r'at least|no less than|not below|a minimum of',
        ),
        'floor_suffix': r'or more|and up',
        'between': r'between',
        'closed': r'inclusive|both included',
        'closed_words': ('at least', 'at most'),
        'revision': r'(?:what about|and with|now|actually,?)\s+',
        'budget': r'(?:(?:my |the )?(?:new |updated )?budget is|with a budget of)',
        'format': r'(?:answer|explain|confirm) in (one|two|1|2) sentences?',
        'labels': {'price': 'price', 'ram': 'RAM', 'weight': 'weight'},
        'passed': 'Meet the requirements',
        'ordered': 'in preference order',
        'unknown_order': 'preference needs comparable values',
        'excluded': 'Excluded',
        'empty': 'no option',
        'missing_options': 'Which laptops should I compare? Give me the specifications for each.',
        'missing': 'Missing details',
        'conflict': 'Which value should I use for the conflicting specification?',
        'units': 'Which values should I compare in the same currency or RAM unit as the limit?',
        'impossible': 'The limits are incompatible for',
        'impossible_result': 'No option can meet both',
    },
    'es': {
        'code': 'es',
        'product': r'port[aá]til(?:es)?|laptops?|opci[oó]n|opciones',
        'question': r'qu[eé]',
        'find': r'(?:busca|b[uú]scame|encuentra|quiero|quisiera|necesito) (?:un|una)',
        'join': 'y',
        'verbs': (r'cuesta(?:n)?', r'tiene(?:n)?|tenga', r'pes[ae](?:n)?', 'con'),
        'bounds': (
            r'menos de|por debajo de|sin llegar a|(?:no quiero que |que no )llegue a',
            r'como m[aá]ximo|no m[aá]s de|hasta|(?:que )?no supere|sin superar',
            r'm[aá]s de|por encima de',
            r'al menos|como m[ií]nimo|no menos de',
        ),
        'floor_suffix': r'o m[aá]s|en adelante',
        'between': r'entre',
        'closed': r'ambos incluidos|inclusive|incluidos',
        'closed_words': ('al menos', 'como máximo'),
        'revision': r'(?:y con|ahora|en realidad,?)\s+',
        'budget': r'(?:(?:el |mi )?presupuesto(?: actualizado)? es|con un presupuesto de)',
        'format': r'(?:responde|explica|confirma) en (una|dos|1|2) frases?',
        'labels': {'price': 'precio', 'ram': 'RAM', 'weight': 'peso'},
        'passed': 'Cumplen los requisitos',
        'ordered': 'en orden de preferencia',
        'unknown_order': 'preferencia pendiente de comparar',
        'excluded': 'Excluidos',
        'empty': 'ninguna opción',
        'missing_options': '¿Qué portátiles quieres comparar? Indica las especificaciones de cada uno.',
        'missing': 'Datos que faltan',
        'conflict': '¿Qué valor debo usar para la especificación en conflicto?',
        'units': '¿Qué valores debo comparar en la misma moneda o unidad de RAM indicada?',
        'impossible': 'Los límites son incompatibles para',
        'impossible_result': 'Ninguna opción puede cumplirlos a la vez',
    },
}


def _measurement(text, *, ram_implied=False):
    if match := re.fullmatch(MONEY, text, re.I):
        return 'price', money_value(match)
    match = _QUANTITY.fullmatch(text)
    if not match:
        return None
    amount = Decimal(match['amount'].replace(',', '.'))
    unit = match['unit'].casefold()
    if unit in ('gb', 'gib') and (match['ram'] or ram_implied):
        return 'ram', (amount, 'GB RAM' if unit == 'gb' else 'GiB RAM')
    if unit in ('g', 'kg') and not match['ram']:
        return 'weight', (amount * (1000 if unit == 'kg' else 1), 'g')
    return None


def _parts(text, language):
    text = normalize_measurements(text, language['code'])
    join = language['join']
    first, last = language['closed_words']
    unit = rf'(?:{UNIT}|g|kg|(?:GB|GiB) (?:di |de )?RAM)'
    interval = (r'(?<!\w)' + language['between'] + fr' (?P<low>{AMOUNT}) {join} (?P<high>{AMOUNT})\s*'
                + rf'(?P<unit>{unit})[ ,]+(?:' + language['closed'] + r')\b')
    text = re.sub(interval, lambda m: f"{first} {m['low']} {m['unit']} {join} {last} {m['high']} {m['unit']}",
                  text, flags=re.I)
    return re.split(r',\s+(?:' + join + r' )?|\s+' + join + r'\s+', text, flags=re.I)


def _field_prefix(text, language):
    for field, verbs in zip((*_DIMENSIONS, None), language['verbs']):
        match = re.match(r'^(?:che |that |que )?(?:' + verbs + r')\s+', text, re.I)
        if match:
            return field, text[match.end():]
    return None, text


def _sides(rule):
    if isinstance(rule, LimitRange):
        return {True: rule.lower, False: rule.upper}
    return {rule.minimum: rule}


def _combine(existing, incoming, *, revision=False):
    """Intersect same-turn clauses, or replace only the revised sides."""
    if existing is None:
        return incoming
    old, old_unit = existing
    new, unit = incoming
    sides = _sides(old)
    added = _sides(new)
    if old_unit != unit:
        # A full replacement can change units; intersecting unlike units
        # would leave a criterion with an incomparable side.
        return incoming if revision and sides.keys() <= added.keys() else None
    for minimum, bound in added.items():
        prior = sides.get(minimum)
        if (prior is None or revision or (bound.value > prior.value if minimum else bound.value < prior.value)
                or (bound.value == prior.value and not bound.inclusive)):
            sides[minimum] = bound
    rule = LimitRange(sides[True], sides[False]) if len(sides) == 2 else next(iter(sides.values()))
    return rule, unit


def _single_task_supported(criteria, preference):
    return len(criteria) > 1 or bool(preference) or any(isinstance(rule, LimitRange) for rule, _ in criteria.values())


def _bounds(parts, language):
    limits = {}
    for part in parts:
        expected, part = _field_prefix(part, language)
        ram_implied = part.casefold().startswith('ram ')
        if ram_implied:
            if expected is not None and expected != 'ram':
                return None
            expected, part = 'ram', part[4:]
        if match := re.fullmatch(r'(.+) (?:' + language['floor_suffix'] + r')', part, re.I):
            minimum, inclusive = True, True
        else:
            for comparator, (minimum, inclusive) in zip(language['bounds'], _MODES):
                match = re.fullmatch(r'(?:' + comparator + r')\s+(.+)', part, re.I)
                if match:
                    break
            else:
                return None
        measurement = _measurement(match[1], ram_implied=ram_implied)
        if measurement is None:
            return None
        field, (value, unit) = measurement
        if expected and field != expected:
            return None
        combined = _combine(limits.get(field), (Limit(value, inclusive, minimum), unit))
        if combined is None:
            return None
        limits[field] = combined
    return limits


def _option(clause, language):
    verbs = '|'.join(language['verbs'])
    match = re.fullmatch(
        r'(?P<label>(?:(?:il|la|el|the) )?(?:' + language['product'] + rf') )?(?P<name>{NAME}?) '
        rf'(?P<data>(?:{verbs}) .+)', clause, re.I)
    if not match:
        return None
    name = match['name']
    words = name.split()
    if (words[0].casefold() in UNCERTAIN_START
            or not (words[0][0].isupper() or words[0][0].isdigit())
            or (not match['label'] and any(word.islower() and not any(char.isdigit() for char in word)
                                          for word in words[1:]))):
        return None
    values = {}
    for part in _parts(match['data'], language):
        expected, content = _field_prefix(part, language)
        ram_implied = content.casefold().startswith('ram ')
        measurement = _measurement(content[4:] if ram_implied else content, ram_implied=ram_implied)
        if not measurement or measurement[0] in values or (expected and measurement[0] != expected):
            return None
        field, value = measurement
        values[field] = value
    return name, values


def _revision(clause, language, prefix):
    parts = _parts(clause[prefix.end():] if prefix else clause, language)
    budget = re.fullmatch(language['budget'] + ' ' + MONEY, parts[0], re.I)
    if not budget and prefix:
        budget = re.fullmatch(MONEY, parts[0], re.I)
    if not budget:
        return _bounds(parts, language)
    others = _bounds(parts[1:], language)
    if others is None or 'price' in others:
        return None
    return {'price': money_value(budget), **others}


def _parse(text, language):
    options, revisions = [], {}
    criteria, sentences, preference = None, None, None
    searching = False
    for clause in CLAUSES.split(text):
        clause = ' '.join(clause.strip().lstrip('¿').split())
        if not clause:
            continue
        question = re.fullmatch(r'(?P<verb>' + language['question'] + '|' + language['find']
                                + r') (?:' + language['product'] + r') (?P<limits>.+)', clause, re.I)
        if question:
            if criteria is not None:
                return None
            split = split_rank(_parts(question['limits'], language), language['code'], _DIMENSIONS)
            if split is None:
                return None
            parts, ranked_by = split
            criteria = _bounds(parts, language)
            if not criteria or (preference and ranked_by and preference != ranked_by):
                return None
            preference = ranked_by or preference
            searching = bool(re.fullmatch(language['find'], question['verb'], re.I))
        elif ranked_by := rank_field(clause, language['code'], _DIMENSIONS):
            if preference and preference != ranked_by:
                return None
            preference = ranked_by
        elif not re.match(language['revision'], clause, re.I) and (option := _option(clause, language)):
            options.append(option)
        elif match := re.fullmatch(language['format'], clause, re.I):
            count = 1 if match[1].casefold() in {'una', 'one', '1'} else 2
            if sentences is not None and count != sentences:
                return None
            sentences = count
        else:
            prefix = re.match(language['revision'], clause, re.I)
            updated = _revision(clause, language, prefix)
            if not updated or revisions.keys() & updated.keys():
                return None
            revisions.update(updated)
    if len(options) > 8 or (criteria and (revisions or not _single_task_supported(criteria, preference))):
        return None
    return options, criteria, searching, revisions, sentences, preference


def _read_limit(field, row):
    number, unit, inclusive, minimum = row
    if (unit not in _DIMENSIONS.get(field, ()) or not _STATE_NUMBER.fullmatch(number)
            or type(inclusive) is not bool or type(minimum) is not bool):
        raise ValueError('Invalid saved criterion')
    return Limit(Decimal(number), inclusive, minimum), unit


def _read_criterion(field, row):
    if len(row) == 2:
        lower, unit = _read_limit(field, row[0])
        upper, upper_unit = _read_limit(field, row[1])
        if not lower.minimum or upper.minimum or unit != upper_unit:
            raise ValueError('Invalid saved interval')
        return LimitRange(lower, upper), unit
    return _read_limit(field, row)


def _write_criterion(rule, unit):
    def write(bound):
        return [str(bound.value), unit, bound.inclusive, bound.minimum]
    if isinstance(rule, LimitRange):
        return [write(rule.lower), write(rule.upper)]
    return write(rule)


def _remembered(history):
    if not history or history[-1].role != 'assistant':
        return None
    meta = history[-1].metadata or {}
    source = meta.get('source')
    state = (meta.get('decision') or {}).get(_STATE)
    if source not in ('verified_calculation', _CLARIFICATION) or not isinstance(state, dict):
        return None
    try:
        rows, serialized_limits = state['options'], state['criteria']
        preference = state.get('preference')
        if preference is not None and preference not in _DIMENSIONS:
            return None
        if len(rows) > 8 or not 1 <= len(serialized_limits) <= 3:
            return None
        criteria = {field: _read_criterion(field, row) for field, row in serialized_limits.items()}
        if not _single_task_supported(criteria, preference):
            return None
        options = []
        for name, fields in rows:
            if not re.fullmatch(NAME, name):
                return None
            values = {}
            for field, (number, unit) in fields.items():
                if unit not in _DIMENSIONS.get(field, ()) or not _STATE_NUMBER.fullmatch(number):
                    return None
                values[field] = Decimal(number), unit
            options.append((name, values))
        return options, criteria, source == _CLARIFICATION, preference
    except (TypeError, KeyError, AttributeError, ValueError):
        return None


def _decision(options, criteria, preference):
    return {'choice': 'reason', 'status': 'host_required', 'source': _STATE,
            _STATE: {
                'preference': preference,
                'options': [[name, {key: [str(value), unit] for key, (value, unit) in values.items()}]
                            for name, values in options],
                'criteria': {key: _write_criterion(limit, unit) for key, (limit, unit) in criteria.items()},
            }}


def _display(field, measurement, language):
    value, unit = measurement
    if field == 'price':
        return display_money(value, unit, language)
    if field == 'weight':
        return display_decimal(value / 1000, language) + ' kg'
    return display_decimal(value, language) + (' GiB' if unit == 'GiB RAM' else ' GB')


def _evaluate(options, criteria, language, code, sentences, preference):
    accepted, rejected, unknown, unit_conflicts = [], [], [], []
    ordered = [field for field in _DIMENSIONS if field in criteria]
    limits = {field: criteria[field][0] for field in ordered}
    for name, values in options:
        mismatched = [field for field in ordered if field in values and values[field][1] != criteria[field][1]]
        comparable = {key: value for key, (value, _) in values.items() if key not in mismatched}
        failures, missing = evaluate_limits(limits, comparable)
        if missing and not failures:
            if mismatched:
                unit_conflicts.append(f"{name} ({', '.join(language['labels'][field] for field in mismatched)})")
            else:
                unknown.append(f"{name} ({', '.join(language['labels'][field] for field in missing)})")
            continue
        fields = failures or ordered
        if not failures and preference in values and preference not in fields:
            fields = fields + [preference]
        details = ', '.join(language['labels'][field] + ' ' + _display(field, values[field], code)
                            for field in fields)
        label = f'{name} ({details})'
        if failures:
            rejected.append(label)
        else:
            accepted.append((label, values))
    if unit_conflicts:
        return language['units'] + ' ' + ', '.join(unit_conflicts) + '.', _CLARIFICATION
    if unknown:
        return f"{language['missing']}: {', '.join(unknown)}.", _CLARIFICATION
    ranked, did_rank = order_feasible(accepted, preference)
    heading = language['passed']
    if preference and len(accepted) > 1:
        label = language['labels'][preference]
        explanation = language['ordered'] if did_rank else language['unknown_order']
        heading += f' ({explanation} · {label})'
    yes = ', '.join(label for label, _ in ranked) or language['empty']
    no = ', '.join(rejected) or language['empty']
    separator = '; ' if sentences == 1 else '. '
    return f"{heading}: {yes}{separator}{language['excluded']}: {no}.", 'verified_calculation'


def spec_comparison_reply(message, history=()):
    if len(message) > 3000 or requested_contract(message) is not None:
        return None
    previous = _remembered(history)
    for code, language in _LOCALES.items():
        parsed = _parse(message, language)
        if parsed is None:
            continue
        options, criteria, searching, revisions, sentences, preference = parsed
        if criteria and not options:
            if previous:
                options = previous[0]
            else:
                latest_user = next((entry for entry in reversed(history) if entry.role == 'user'), None)
                if latest_user and len(latest_user.content) <= 3000:
                    prior = _parse(latest_user.content, language)
                    if prior:
                        options = prior[0]
            if searching and not options:
                return None
        elif criteria is None and previous:
            prior_options, prior_criteria, pending, prior_preference = previous
            if pending and options and not revisions:
                options, criteria = prior_options + options, prior_criteria
                preference = preference or prior_preference
            elif (revisions or preference) and not options:
                options, criteria = prior_options, dict(prior_criteria)
                preference = preference or prior_preference
                for key, update in revisions.items():
                    old = criteria.get(key)
                    if isinstance(update[0], Decimal):
                        # An amount given as the budget is a ceiling. Preserve
                        # the floor and the previous ceiling's inclusivity.
                        upper = _sides(old[0]).get(False) if old else None
                        update = Limit(update[0], upper.inclusive if upper else True), update[1]
                    combined = _combine(old, update, revision=True)
                    if combined is None:
                        return (language['units'], _CLARIFICATION, []), _decision(prior_options, prior_criteria, preference)
                    criteria[key] = combined
        if criteria is None:
            continue
        distinct = {}
        for name, values in options:
            original, old = distinct.setdefault(name.casefold(), (name, {}))
            if any(key in old and old[key] != value for key, value in values.items()):
                return (language['conflict'], _CLARIFICATION, []), None
            distinct[name.casefold()] = original, {**old, **values}
        options = list(distinct.values())
        if len(options) > 8:
            return None
        incompatible = [language['labels'][field] for field, (rule, _) in criteria.items()
                        if isinstance(rule, LimitRange) and rule.empty]
        if incompatible:
            separator = '; ' if sentences == 1 else '. '
            answer = f"{language['impossible']} {', '.join(incompatible)}{separator}{language['impossible_result']}."
            source = 'verified_calculation'
        else:
            answer, source = (_evaluate(options, criteria, language, code, sentences, preference) if options
                              else (language['missing_options'], _CLARIFICATION))
        return (answer, source, []), _decision(options, criteria, preference)
    return None
