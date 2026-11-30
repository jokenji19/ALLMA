"""Evaluate both a price ceiling and an arrival deadline on user-supplied options."""
from decimal import Decimal
import re

from .comparison_values import (
    AMOUNT, CLAUSES, MONEY, NAME, UNITS, UNCERTAIN_START, Limit, display_money, evaluate_limits, money_value,
)
from .output_contract import requested_contract
from .task_criteria import order_feasible, rank_field, split_rank

_CLOCK = r'(?:[01]?[0-9]|2[0-3])(?:[:.][0-5][0-9])?'
_STATE = 'arrival_comparison'


_CLARIFICATION = 'arrival_comparison_clarification'
_RANK_FIELDS = {'price', 'arrival'}


# Each locale defines the accepted clause forms. Any unmatched clause leaves the
# whole request to dialogue, rather than dropping a requirement on the floor.
_LOCALES = {
    'it': {
        'query': r'qual[ei] (?:dei )?(?:tren[oi]|opzion[ei])',
        'label': r'(?:(?:il )?(?:treno|opzione|l[’\']opzione) )?',
        'cost': r'costa(?:no)?',
        'arrive': r'arriva(?:no)? alle',
        'join': 'e',
        'cheaper': r'costa(?:no)? meno di',
        'price_ceiling': r'costa(?:no)? (?:al massimo|non pi[uù] di)',
        'earlier': r'(?:arriva(?:no)? )?prima (?:delle|dell[’\']ora)',
        'deadline': r'(?:arriva(?:no)? )?entro le',
        'budget': r'(?:e con|(?:(?:ora|anzi),? )?(?:il |il mio |mio )?budget(?: ora| aggiornato)? [èe])',
        'time_update': r'(?:e |anzi,? )?',
        'format': r'(?:rispondi|spiega|conferma) in (una|due|1|2) fras[ei]',
        'passed': 'Rispettano entrambi i vincoli',
        'ordered': 'in ordine di preferenza',
        'failed': 'Esclusi',
        'empty': 'nessuna opzione',
        'price': 'prezzo',
        'arrival': 'arrivo',
        'missing': 'Quali opzioni vuoi confrontare? Indicami prezzo e orario di arrivo per ciascuna.',
        'currency': 'Quali prezzi devo usare nella stessa valuta del budget?',
        'conflict': 'Quale valore devo usare per il prezzo o l’orario in conflitto?',
        'needs': ('Mi serve il prezzo per', 'Mi serve l’orario di arrivo per',
                  'Mi servono prezzo e orario di arrivo per'),
    },
    'en': {
        'query': r'which (?:of the )?(?:trains?|options?)',
        'label': r'(?:(?:the )?(?:train|option) )?',
        'cost': r'costs?',
        'arrive': r'arrives? at',
        'join': 'and',
        'cheaper': r'costs? less than',
        'price_ceiling': r'costs? (?:at most|no more than)',
        'earlier': r'(?:arrives? )?before',
        'deadline': r'(?:arrives? )?(?:by|no later than)',
        'budget': r'(?:what about|and with|(?:now )?(?:my |the )?(?:new |updated )?budget is)',
        'time_update': r'(?:and |actually,? )?',
        'format': r'(?:answer|explain|confirm) in (one|two|1|2) sentences?',
        'passed': 'Meet both limits',
        'ordered': 'in preference order',
        'failed': 'Excluded',
        'empty': 'no option',
        'price': 'price',
        'arrival': 'arrival',
        'missing': 'Which options should I compare? Give me a price and an arrival time for each.',
        'currency': 'Which prices should I use in the same currency as the budget?',
        'conflict': 'Which value should I use for the conflicting price or arrival time?',
        'needs': ('I need the price for', 'I need the arrival time for',
                  'I need the price and arrival time for'),
    },
    'es': {
        'query': r'qu[eé] (?:trenes?|tren|opci[oó]n|opciones)',
        'label': r'(?:(?:el |la )?(?:tren|opci[oó]n) )?',
        'cost': r'cuesta(?:n)?',
        'arrive': r'llega(?:n)? a las',
        'join': 'y',
        'cheaper': r'cuesta(?:n)? menos de',
        'price_ceiling': r'cuesta(?:n)? (?:como m[aá]ximo|no m[aá]s de)',
        'earlier': r'(?:llega(?:n)? )?antes de las',
        'deadline': r'(?:llega(?:n)? )?a m[aá]s tardar a las',
        'budget': r'(?:y con|(?:ahora )?(?:el |mi )?presupuesto(?: actualizado)? es)',
        'time_update': r'(?:y |en realidad,? )?',
        'format': r'(?:responde|explica|confirma) en (una|dos|1|2) frases?',
        'passed': 'Cumplen ambos límites',
        'ordered': 'en orden de preferencia',
        'failed': 'Excluidos',
        'empty': 'ninguna opción',
        'price': 'precio',
        'arrival': 'llegada',
        'missing': '¿Qué opciones quieres comparar? Indica su precio y hora de llegada.',
        'currency': '¿Qué precios debo usar en la misma moneda que el presupuesto?',
        'conflict': '¿Qué valor debo usar para el precio o la hora en conflicto?',
        'needs': ('Necesito el precio de', 'Necesito la hora de llegada de',
                  'Necesito el precio y la hora de llegada de'),
    },
}


def _minutes(clock):
    hour, _, minute = clock.replace('.', ':').partition(':')
    return int(hour) * 60 + int(minute or '0')


def _clock(minutes):
    hour, minute = divmod(minutes, 60)
    return f'{hour:02d}:{minute:02d}'


def _arrival_limit(text, grammar):
    for key in ('earlier', 'deadline'):
        if match := re.fullmatch(grammar[key] + rf' (?P<time>{_CLOCK})', text, re.I):
            return Limit(_minutes(match['time']), key == 'deadline')
    return None


def _query(text, grammar, language):
    match = re.fullmatch(grammar['query'] + r' (.+)', text, re.I)
    if not match:
        return None
    split = split_rank(re.split(r',\s+| ' + grammar['join'] + r' ', match[1], flags=re.I),
                       language, _RANK_FIELDS)
    if split is None:
        return None
    parts, preference = split
    if len(parts) != 2:
        return None
    for price_clause, time_clause in (parts, parts[::-1]):
        deadline = _arrival_limit(time_clause, grammar)
        if deadline is None:
            continue
        for key in ('cheaper', 'price_ceiling'):
            if price := re.fullmatch(grammar[key] + ' ' + MONEY, price_clause, re.I):
                amount, unit = money_value(price)
                return (Limit(amount, key == 'price_ceiling'), unit, deadline), preference
    return None


def _option(clause, grammar):
    price = grammar['cost'] + ' ' + MONEY
    arrival = grammar['arrive'] + rf' (?P<time>{_CLOCK})'
    join = r'(?:,? ' + grammar['join'] + r' |, )'
    row = grammar['label'] + rf'(?P<name>{NAME}) '
    for description in (price + join + arrival, arrival + join + price, price, arrival):
        match = re.fullmatch(row + description, clause, re.I)
        if not match:
            continue
        fields = match.groupdict()
        first = fields['name'].split()[0]
        if first.casefold() in UNCERTAIN_START or not (first[0].isupper() or first[0].isdigit()):
            return None
        money = money_value(match) if 'amount' in fields else None
        time = _minutes(fields['time']) if 'time' in fields else None
        return fields['name'], money, time
    return None


def _budget_revision(clause, grammar):
    match = re.fullmatch(grammar['budget'] + ' ' + MONEY +
                         r'(?: ' + grammar['join'] + r' (?P<deadline>.+))?', clause, re.I)
    if not match:
        return None
    deadline_clause = match['deadline']
    deadline = _arrival_limit(deadline_clause, grammar) if deadline_clause else None
    if deadline_clause and deadline is None:
        return None
    return money_value(match), deadline


def _parse(text, grammar, language):
    options = []
    query, new_budget, new_deadline, sentences, preference = None, None, None, None, None
    for clause in CLAUSES.split(text):
        clause = ' '.join(clause.strip().lstrip('¿').split())
        if not clause:
            continue
        if result := _query(clause, grammar, language):
            if query is not None:
                return None
            query, ranked_by = result
            if preference and ranked_by and preference != ranked_by:
                return None
            preference = ranked_by or preference
        elif ranked_by := rank_field(clause, language, _RANK_FIELDS):
            if preference and preference != ranked_by:
                return None
            preference = ranked_by
        elif option := _option(clause, grammar):
            options.append(option)
        elif revision := _budget_revision(clause, grammar):
            if new_budget is not None or (new_deadline is not None and revision[1] is not None):
                return None
            new_budget, deadline = revision
            new_deadline = deadline or new_deadline
        elif deadline := _arrival_limit(re.sub('^' + grammar['time_update'], '', clause, flags=re.I), grammar):
            if new_deadline is not None:
                return None
            new_deadline = deadline
        elif match := re.fullmatch(grammar['format'], clause, re.I):
            count = 1 if match[1].casefold() in {'una', 'one', '1'} else 2
            if sentences is not None and count != sentences:
                return None
            sentences = count
        else:
            return None
    if len(options) > 8 or (query and (new_budget or new_deadline)):
        return None
    return options, query, new_budget, new_deadline, sentences, preference


def _remembered(history):
    if not history or history[-1].role != 'assistant':
        return None
    metadata = history[-1].metadata or {}
    state = (metadata.get('decision') or {}).get(_STATE)
    source = metadata.get('source')
    if source not in ('verified_calculation', _CLARIFICATION) or not isinstance(state, dict):
        return None
    pending = source == _CLARIFICATION
    try:
        amount, currency, price_inclusive = state['budget']
        time, time_inclusive = state['deadline']
        rows = state['options']
        preference = state.get('preference')
        if preference is not None and preference not in _RANK_FIELDS:
            return None
        if (currency not in UNITS or not re.fullmatch(AMOUNT, amount)
                or type(time) is not int or not 0 <= time < 1440
                or type(price_inclusive) is not bool or type(time_inclusive) is not bool
                or len(rows) > 8 or (not pending and not rows)):
            return None
        options = []
        for name, money, arrival in rows:
            if not re.fullmatch(NAME, name):
                return None
            if arrival is not None and (type(arrival) is not int or not 0 <= arrival < 1440):
                return None
            if not pending and (money is None or arrival is None):
                return None
            if money is not None:
                value, unit = money
                if unit not in UNITS or not re.fullmatch(AMOUNT, value):
                    return None
                money = Decimal(value), unit
            options.append((name, money, arrival))
        policy = Limit(Decimal(amount), price_inclusive), currency, Limit(time, time_inclusive)
        return options, policy, pending, preference
    except (TypeError, KeyError, ValueError):
        return None


def _decision(options, policy, preference):
    budget, currency, deadline = policy
    return {'choice': 'reason', 'status': 'host_required', 'source': _STATE,
            _STATE: {'preference': preference, 'budget': [str(budget.value), currency, budget.inclusive],
                     'deadline': [deadline.value, deadline.inclusive],
                     'options': [[name, [str(money[0]), money[1]] if money else None, time]
                                 for name, money, time in options]}}

def _previous_options(history, grammar, language):
    row = next((entry for entry in reversed(history) if entry.role == 'user'), None)
    if row is not None and len(row.content) <= 3000:
        parsed = _parse(row.content, grammar, language)
        if parsed:
            return parsed[0]
    return []


def _answer(options, policy, grammar, language, sentences, preference):
    budget, currency, deadline = policy
    passed, failed = [], []
    limits = {'price': budget, 'arrival': deadline}
    for name, price, _, arrival in options:
        labels = {'price': f"{grammar['price']} {display_money(price, currency, language)}",
                  'arrival': f"{grammar['arrival']} {_clock(arrival)}"}
        measurements = {'price': (price, currency), 'arrival': (arrival, 'minute')}
        violations, _ = evaluate_limits(limits, {field: value for field, (value, _) in measurements.items()})
        details = ', '.join(labels[field] for field in violations or limits)
        label = f'{name} ({details})'
        if violations:
            failed.append(label)
        else:
            passed.append((label, measurements))
    ranked, did_rank = order_feasible(passed, preference)
    heading = grammar['passed']
    if did_rank:
        heading += f" ({grammar['ordered']} · {grammar[preference]})"
    ok = ', '.join(label for label, _ in ranked) or grammar['empty']
    rejected = ', '.join(failed) or grammar['empty']
    separator = '; ' if sentences == 1 else '. '
    return f"{heading}: {ok}{separator}{grammar['failed']}: {rejected}."


def arrival_comparison_reply(message, history=()):
    if len(message) > 3000 or requested_contract(message) is not None:
        return None
    previous = _remembered(history)
    for language, grammar in _LOCALES.items():
        parsed = _parse(message, grammar, language)
        if not parsed:
            continue
        options, policy, new_budget, new_deadline, sentences, preference = parsed
        if policy and not options:
            options = previous[0] if previous else _previous_options(history, grammar, language)
        elif policy is None and previous:
            previous_options, (budget, currency, deadline), pending, prior_preference = previous
            changing_limits = not options and (new_budget or new_deadline or preference)
            filling_missing = pending and options and not (new_budget or new_deadline)
            if changing_limits or filling_missing:
                options = previous_options + options
                preference = preference or prior_preference
                if new_budget:
                    budget = Limit(new_budget[0], budget.inclusive)
                    currency = new_budget[1]
                policy = budget, currency, new_deadline or deadline
        if policy is None:
            continue

        distinct = {}
        for name, money, time in options:
            key = name.casefold()
            if key in distinct:
                original, price_before, time_before = distinct[key]
                if ((money is not None and price_before is not None and money != price_before)
                        or (time is not None and time_before is not None and time != time_before)):
                    return (grammar['conflict'], _CLARIFICATION, []), None
                name = original
                money = price_before if money is None else money
                time = time_before if time is None else time
            distinct[key] = name, money, time
        if not distinct:
            return (grammar['missing'], _CLARIFICATION, []), _decision([], policy, preference)
        if len(distinct) > 8:
            return None
        missing = {(True, False): [], (False, True): [], (True, True): []}
        for name, money, time in distinct.values():
            if money is None or time is None:
                missing[money is None, time is None].append(name)
        if any(missing.values()):
            text = '. '.join(f"{request} {', '.join(names)}"
                             for request, names in zip(grammar['needs'], missing.values()) if names) + '.'
            return (text, _CLARIFICATION, []), _decision(distinct.values(), policy, preference)
        options = [(name, price, unit, time) for name, (price, unit), time in distinct.values()]
        budget, currency, deadline = policy
        if any(unit != currency for _, _, unit, _ in options):
            return (grammar['currency'], _CLARIFICATION, []), None
        answer = _answer(options, policy, grammar, language, sentences, preference)
        return (answer, 'verified_calculation', []), _decision(distinct.values(), policy, preference)
    return None
