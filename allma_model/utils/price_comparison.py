"""Compare attributed prices against a stated budget with exact decimal arithmetic."""
from decimal import Decimal
import re

from .comparison_values import (
    AMOUNT, CLAUSES, MONEY, NAME, UNCERTAIN_START, UNITS, Limit, display_money, money_value,
)
from .output_contract import requested_contract, requested_word_limit, word_count

_OPTIONS = re.compile(r'\s+(?:e|and|y)\s+|,\s+', re.I)

# This grammar accepts complete clauses. Extra conditions, recommendations,
# searches and requests to compare qualities belong to the normal dialogue.
_PATTERNS = {
    'it': {
        'price': r'(?:(?P<label>il modello|modello|l[’\']opzione|opzione)\s+)?(?P<name>' + NAME + r')\s+costa',
        'budget': r'(?:(?:il|mio|il mio)\s+)?(?:budget|limite)(?:\s+(?:iniziale|attuale|aggiornato|nuovo))?\s+(?:è|e|di)',
        'change': r'(?:correggo|aggiorno|cambio)\s+(?:(?:il|il mio|mio)\s+)?(?:budget|limite)\s+da\s+(' + AMOUNT + r')\s+a',
        'compare': r'confronta\s+(?:(?:le|i)\s+(?:due |tre |quattro )?)?(?:opzioni|modelli|telefoni|prezzi|costi)(?:\s+di prima)?',
        'lead': r'(?:(?:indic(?:a|ami)|dimmi|spiega)(?:\s+in\s+(?:una|due|1|2)\s+fras[ei])?\s+)?',
        'question': r'qual[ei]\s+(?:opzion[ei]|modell[oi]|telefon[oi])\s+rientra(?:no)?\s+(?:nel limite|nel (?:(?:nuovo|mio)\s+)?budget)(?:\s+e\s+(?:perché|di quanto))?',
        'price_limit': r'qual[ei]\s+(?:opzion[ei]|modell[oi]|telefon[oi])\s+costa(?:no)?\s+meno\s+di',
        'strict': r'qual[ei]\s+(?:opzion[ei]|modell[oi]|telefon[oi])\s+costa(?:no)?\s+meno\s+del\s+(?:limite|budget)',
        'format': r'(?:rispondi|spiega|conferma)\s+in\s+(una|due|1|2)\s+fras[ei]',
        'revision': r'e con',
        'prefix': r'(?:prezzi|per (?:questa|una) prova di confronto)\s*:\s*',
    },
    'en': {
        'price': r'(?:(?P<label>the model|model|option)\s+)?(?P<name>' + NAME + r')\s+costs',
        'budget': r'(?:(?:my|the)\s+)?(?:(?:initial|updated|new|current)\s+)?(?:budget|limit)\s+is',
        'change': r'(?:change|update|correct)\s+(?:(?:the|my)\s+)?(?:budget|limit)\s+from\s+(' + AMOUNT + r')\s+to',
        'compare': r'compare\s+(?:the\s+)?(?:two |three |four )?(?:options|models|phones|prices|costs)(?:\s+from earlier)?',
        'lead': r'(?:(?:tell me|explain|indicate)(?:\s+in\s+(?:one|two|1|2)\s+sentences?)?\s+)?',
        'question': r'which\s+(?:options?|models?|phones?)\s+fit(?:s)?\s+(?:(?:in|within)\s+)?(?:the|my)\s+(?:new\s+)?budget(?:\s+and\s+(?:why|by how much))?',
        'price_limit': r'which\s+(?:options?|models?|phones?)\s+costs?\s+less than',
        'strict': r'which\s+(?:options?|models?|phones?)\s+costs?\s+less than\s+(?:the|my)\s+(?:budget|limit)',
        'format': r'(?:answer|respond|explain|confirm)\s+in\s+(one|two|1|2)\s+sentences?',
        'revision': r'what about|and with',
        'prefix': r'prices\s*:\s*',
    },
    'es': {
        'price': r'(?:(?P<label>el modelo|modelo|la opci[oó]n|opci[oó]n)\s+)?(?P<name>' + NAME + r')\s+cuesta',
        'budget': r'(?:(?:el|mi)\s+)?(?:presupuesto|l[ií]mite)(?:\s+(?:inicial|actual|nuevo|actualizado))?\s+es',
        'change': r'(?:corrijo|actualizo|cambio)\s+(?:(?:el|mi)\s+)?(?:presupuesto|l[ií]mite)\s+de\s+(' + AMOUNT + r')\s+a',
        'compare': r'compara\s+(?:las\s+|los\s+)?(?:dos |tres |cuatro )?(?:opciones|modelos|tel[eé]fonos|precios|costes)(?:\s+de antes)?',
        'lead': r'(?:(?:dime|explica|indica)(?:\s+en\s+(?:una|dos|1|2)\s+frases?)?\s+)?',
        'question': r'qu[eé]\s+(?:opci[oó]n|opciones|modelos?|tel[eé]fonos?)\s+(?:entra|entran)\s+en\s+(?:el|mi)\s+(?:nuevo\s+)?presupuesto(?:\s+y\s+(?:por qu[eé]|por cu[aá]nto))?',
        'price_limit': r'qu[eé]\s+(?:opci[oó]n|opciones|modelos?|tel[eé]fonos?)\s+cuesta(?:n)?\s+menos de',
        'strict': r'qu[eé]\s+(?:opci[oó]n|opciones|modelos?|tel[eé]fonos?)\s+cuesta(?:n)?\s+menos que\s+(?:el|mi)\s+(?:presupuesto|l[ií]mite)',
        'format': r'(?:responde|explica|confirma)\s+en\s+(una|dos|1|2)\s+frases?',
        'revision': r'y con',
        'prefix': r'precios\s*:\s*',
    },
}
_ONE = {'una', 'one', '1'}
_EXPECTED_OPTIONS = {'due': 2, 'two': 2, 'dos': 2, 'tre': 3, 'three': 3, 'tres': 3,
                     'quattro': 4, 'four': 4, 'cuatro': 4}
_EXPLICIT_COUNT = re.compile(r'\b(due|two|dos|tre|three|tres|quattro|four|cuatro)\b', re.I)
_INLINE_FORMAT = re.compile(r'\b(?:in|en) (una|due|dos|one|two|1|2) (?:fras[ei]|frases?|sentences?)\b', re.I)


def _parse(text, patterns):
    prices, budgets = [], []
    formats = set()
    comparisons = set()
    expected = None
    for clause in CLAUSES.split(text):
        clause = clause.strip().lstrip('¿').strip()
        if not clause:
            continue
        clause = re.sub(r'^(?:anzi|ora|in realtà|actually|now|en realidad|ahora)[,:]?\s+', '', clause, flags=re.I)
        if match := re.fullmatch(patterns['budget'] + r'\s+' + MONEY, clause, re.I):
            budgets.append((*money_value(match), None))
        elif match := re.fullmatch(r'(?:' + patterns['revision'] + r')\s+' + MONEY, clause, re.I):
            budgets.append((*money_value(match), None))
        elif match := re.fullmatch(patterns['change'] + r'\s+' + MONEY, clause, re.I):
            budgets.append((*money_value(match), Decimal(match[1].replace(',', '.'))))
        elif match := re.fullmatch(patterns['format'], clause, re.I):
            formats.add(1 if match[1].casefold() in _ONE else 2)
        elif match := re.fullmatch(patterns['price_limit'] + r'\s+' + MONEY, clause, re.I):
            comparisons.add('strict')
            budgets.append((*money_value(match), None))
        elif re.fullmatch(patterns['compare'], clause, re.I):
            comparisons.add('compare')
            if match := _EXPLICIT_COUNT.search(clause):
                expected = _EXPECTED_OPTIONS[match[1].casefold()]
        elif re.fullmatch(patterns['lead'] + r'(?:' + patterns['question'] + '|' + patterns['strict'] + ')', clause, re.I):
            comparisons.add('strict' if re.search(r'\b(?:meno|less|menos)\b', clause, re.I) else 'inclusive')
            if match := _INLINE_FORMAT.search(clause):
                formats.add(1 if match[1].casefold() in _ONE else 2)
        else:
            clause = re.sub('^' + patterns['prefix'], '', clause, flags=re.I)
            for option in _OPTIONS.split(clause):
                match = re.fullmatch(patterns['price'] + r'\s+' + MONEY, option, re.I)
                if not match:
                    return None
                name = match['name']
                first = name.split()[0]
                if (first.casefold() in UNCERTAIN_START
                        or (not match['label'] and not any(char.isupper() or char.isdigit() for char in first))):
                    return None
                prices.append((name, *money_value(match)))
    if len(comparisons) > 1:
        comparisons.discard('compare')
    if len(formats) > 1 or len(comparisons) > 1 or len(prices) > 6:
        return None
    action = next(iter(comparisons), None)
    return prices, budgets, 'inclusive' if action == 'compare' else action, next(iter(formats), None), expected


def _remembered(history, language, patterns):
    if not history:
        return [], [], None
    last = history[-1]
    if last.role == 'assistant':
        metadata = last.metadata or {}
        state = (metadata.get('decision') or {}).get('price_comparison')
        if (metadata.get('source') == 'verified_calculation' and isinstance(state, dict)
                and state.get('language') == language):
            try:
                raw = state['prices']
                amount, unit = state['budget']
                if (1 <= len(raw) <= 6 and all(re.fullmatch(NAME, name) and re.fullmatch(AMOUNT, value)
                            and currency in UNITS for name, value, currency in raw)
                        and unit in UNITS and re.fullmatch(AMOUNT, amount)
                        and state['action'] in ('strict', 'inclusive')):
                    prices = [(name, Decimal(value), currency) for name, value, currency in raw]
                    return prices, [(Decimal(amount), unit, None)], state['action']
            except (ArithmeticError, KeyError, TypeError, ValueError):
                pass
    # A previous model response cannot supply a price. Re-read only the latest
    # user statement, within the original conversation.
    user = next((row for row in reversed(history) if row.role == 'user'), None)
    if user and len(user.content) <= 3000:
        parsed = _parse(user.content, patterns)
        if parsed is not None:
            prices, budgets, _, _, _ = parsed
            return prices, budgets, None
    return [], [], None


def _render(prices, budget, language, action, sentences):
    groups = {True: [], False: []}
    limit = Limit(budget, inclusive=action != 'strict')
    for name, price, unit in prices:
        delta = budget - price
        fits = limit.allows(price)
        amount = display_money(price, unit, language)
        difference = display_money(abs(delta), unit, language)
        if delta:
            direction = {'it': ('sotto', 'sopra'), 'en': ('under', 'over'), 'es': ('por debajo', 'por encima')}[language]
            detail = f'{difference} {direction[0 if delta > 0 else 1]}'
        else:
            detail = {'it': 'esattamente al limite', 'en': 'exactly at the limit', 'es': 'justo en el límite'}[language]
        groups[fits].append(f'{name} ({amount}, {detail})')
    fit, over = ', '.join(groups[True]), ', '.join(groups[False])
    headings = {
        'it': ('Rientrano', 'Non rientrano', 'Sotto il limite', 'Al limite o sopra', 'nessuna opzione'),
        'en': ('Within budget', 'Over budget', 'Below the limit', 'At or above the limit', 'no option'),
        'es': ('Dentro del presupuesto', 'Sobre el presupuesto', 'Por debajo del límite', 'En el límite o por encima', 'ninguna opción'),
    }[language]
    yes, no = headings[2:4] if action == 'strict' else headings[:2]
    parts = [f'{yes}: {fit or headings[4]}', f'{no}: {over or headings[4]}']
    return ('; '.join(parts) if sentences == 1 else '. '.join(parts)) + '.'


def price_comparison_reply(message, history=()):
    if len(message) > 3000 or requested_contract(message) is not None:
        return None
    for language, patterns in _PATTERNS.items():
        parsed = _parse(message, patterns)
        if not parsed:
            continue
        prices, budgets, action, sentences, expected = parsed
        if action is None and (not budgets or prices):
            continue
        previous_prices, previous_budgets, previous_action = _remembered(history, language, patterns)
        if action is None and previous_action is None:
            continue
        action = action or previous_action
        # An explicit new set of prices stands on its own.
        prices = prices or previous_prices
        if not prices:
            continue
        if not budgets:
            budgets = previous_budgets
        if not budgets:
            continue
        conflicts = {}
        for name, value, unit in prices:
            conflicts.setdefault(name.casefold(), set()).add((value, unit))
        previous_budget = previous_budgets[-1][:2] if previous_budgets else None
        budget = None
        inconsistent = any(len(values) > 1 for values in conflicts.values())
        for value, currency, old in budgets:
            base = budget or previous_budget
            if ((old is not None and base is not None and base != (old, currency))
                    or (old is None and budget is not None and budget != (value, currency))):
                inconsistent = True
            budget = value, currency
        amount, currency = budget
        if inconsistent or (expected is not None and len(conflicts) != expected) or any(unit != currency for _, _, unit in prices):
            text = {
                'it': 'Quali prezzi e quale budget devo usare nella stessa valuta?',
                'en': 'Which prices and budget should I use in the same currency?',
                'es': '¿Qué precios y qué presupuesto debo usar en la misma moneda?',
            }[language]
            return (text, 'price_comparison_clarification', []), None
        prices = list({name.casefold(): (name, price, unit) for name, price, unit in prices}.values())
        answer = _render(prices, amount, language, action, sentences)
        limit = requested_word_limit(message)
        if limit is not None and word_count(answer) > limit:
            return None
        decision = {'choice': 'reason', 'status': 'host_required', 'source': 'price_comparison',
                    'price_comparison': {'language': language, 'action': action,
                                         'budget': [str(amount), currency],
                                         'prices': [[name, str(price), unit] for name, price, unit in prices]}}
        return (answer, 'verified_calculation', []), decision
    return None
