"""Use a verified laboratory procedure by name in ordinary chat."""

from fractions import Fraction
import re
import sqlite3

from allma_model.utils.exact_calculation import terminating_decimal

from .procedure_experiment import ProcedureStore
from .procedure_match import match_plan
from .procedures import Inputs


_NAME = r'(?:Aster|Orion)-[0-9a-f]{8}'
_REQUEST = re.compile(rf'(?:applica|usa|esegui)\s+(?:(?:il metodo|la procedura)\s+)?'
                      rf'[«"\x27]?(?P<name>{_NAME})[»"\x27]?(?![\w-])(?P<body>.*)', re.I)
_FIELDS = {
    'initial': r'(?:quantità iniziale|totale iniziale|partenza)(?:\s+di)?',
    'amount': r'(?:(?:una|la)\s+)?(?:quota fissa|variazione fissa|quantità fissa)(?:\s+di)?',
    'conditional_rate': r'(?:(?:una|la)\s+)?(?:percentuale condizionale|tasso condizionale)(?:\s+del)?',
    'rate': r'(?:(?:un|il|una|la)\s+)?(?:tasso|percentuale)(?:\s+del)?',
}
_LABELS = {'initial': 'quantità iniziale', 'amount': 'quota fissa', 'rate': 'percentuale',
           'conditional_rate': 'percentuale condizionale'}
_LEADING = re.compile(r'a\s+([0-9]{1,7})(?:\s+unità)?(?=\W|$)', re.I)
_BALANCE = re.compile(r'(?:al|con)\s+saldo\s+(?:di\s+)?([0-9]{1,7})[.?!]?', re.I)
_SEPARATORS = re.compile(r'(?:\s+|[,;]|\b(?:con|e)\b)*', re.I)
_RATE = r'([0-9]{1,7})(?:\s*(?:%|per cento))?'
_INTEGER = r'([0-9]{1,7})(?:\s+unità)?'
_PATTERNS = [
    (key, re.compile(rf'{label}\s*[:=]?\s*(?:{_RATE if key.endswith("rate") else _INTEGER})(?![\w.%])', re.I))
    for key, label in _FIELDS.items()
]


def _arguments(text):
    remaining = text.strip().rstrip('?!').removesuffix('.')
    fields = {}
    if start := _LEADING.match(remaining):
        fields['initial'] = int(start[1])
        remaining = remaining[start.end():]
    while remaining.strip():
        position = _SEPARATORS.match(remaining).end()
        if position == len(remaining):
            return None
        remaining = remaining[position:]
        for key, pattern in _PATTERNS:
            if found := pattern.match(remaining):
                if key in fields:
                    return None
                fields[key] = int(found[1])
                remaining = remaining[found.end():]
                break
        else:
            return None
    return fields


_WORDING = {
    'it': ('{name} dà {value}.', 'Il {operand}% di {basis} è {delta}.',
           'Il saldo dopo due passaggi è {balance}. Il terzo passaggio {status}. '
           'La condizione richiede un saldo {comparison} {threshold}.',
           'minore di', 'almeno', 'si applica', 'resta saltato'),
    'en': ('{name} gives {value}.', '{operand}% of {basis} is {delta}.',
           'The balance after two steps is {balance}. The third step {status}. '
           'The condition requires a balance of {comparison} {threshold}.',
           'less than', 'at least', 'applies', 'is skipped'),
    'es': ('{name} da {value}.', 'El {operand}% de {basis} es {delta}.',
           'El saldo después de dos pasos es {balance}. El tercer paso {status}. '
           'La condición exige un saldo {comparison} {threshold}.',
           'menor que', 'de al menos', 'se aplica', 'se omite'),
}


def _answer(name, result, language='it'):
    final, percentage, guard, below, at_least, applied, skipped = _WORDING[language]

    def fmt(number):
        display = terminating_decimal(Fraction(number)) or str(number)
        return display if language == 'en' else display.replace('.', ',')

    lines = []
    for step in result['steps']:
        if 'executed' in step:
            condition = result['condition']
            lines.append(guard.format(balance=fmt(condition['balance']),
                                      comparison=below if condition['comparison'] == 'below' else at_least,
                                      status=applied if condition['applied'] else skipped,
                                      threshold=condition['threshold']))
        if step.get('executed') is False:
            continue
        before, delta, after = (fmt(step[field][0]) for field in ('input', 'change', 'output'))
        sign = '+' if step['operation'] == 'add' else '−'
        if 'reference' in step:
            lines.append(percentage.format(operand=fmt(step['operand']), basis=fmt(step['reference'][0]),
                                           delta=delta))
        lines.append(f'{before} {sign} {delta} = {after}.')
    return final.format(name=name, value=fmt(result['total'])) + ' ' + ' '.join(lines)


def _complete(name, measured, values, evidence, *, shape=None):
    result = measured['result']
    if shape and shape.number_only:
        answer = terminating_decimal(Fraction(result['total'])) or result['total']
    else:
        answer = _answer(name, result, shape.language if shape else 'it')
    return (answer, 'verified_calculation', evidence), {
        'source': 'learned_procedure', 'name': name, 'inputs': evidence, 'outcome': 'applied',
        'activation': 'matched' if shape else 'named', 'revision': measured['revision'],
        'values': values.document(), 'verification': measured['proof'], 'result': result,
        **({'verified_alternative': True} if measured.get('verified_alternative') else {}),
        **({'user_observations': True} if measured.get('user_observations') else {}),
        **({'dependency': measured['dependency']} if 'dependency' in measured else {}),
    }


def automatic_procedure_reply(message, directory, *, owner=None):
    matched = match_plan(message)
    if not matched:
        return None
    plan, values, shape = matched
    store = ProcedureStore(directory)
    try:
        name = store.match_verified(plan, owner=owner)
        if name:
            measured = store.predict(name, values, expected_plan=plan, owner=owner)
            if measured['status'] == 'applied':
                return _complete(name, measured, values, [message], shape=shape)
    except (OSError, sqlite3.Error, ValueError):
        # A failed archive lookup leaves the ordinary chat routes available.
        return None
    return None


def procedure_reply(message, history, directory, *, owner=None):
    if len(message) > 400:
        return None
    previous = (history[-1].metadata or {}).get('decision') if history and history[-1].role == 'assistant' else None
    match = _REQUEST.fullmatch(message.strip())
    if match:
        prefix, code = match['name'].split('-', 1)
        name = prefix.capitalize() + '-' + code.upper()
        values = _arguments(match['body'])
        evidence = [message]
    elif previous and previous.get('source') == 'learned_procedure' and previous.get('outcome') == 'missing':
        missing = previous['missing']
        new_values = _arguments(message)
        if len(missing) == 1:
            pattern = _RATE if missing[0].endswith('rate') else _INTEGER
            if bare := re.fullmatch(pattern, message.strip().removesuffix('.'), re.I):
                new_values = {missing[0]: int(bare[1])}
        if not new_values or not new_values.keys() <= set(missing):
            return None
        name = previous['name']
        values = {**previous['values'], **new_values}
        evidence = [*previous['inputs'], message]
    else:
        return None

    decision = {'source': 'learned_procedure', 'name': name, 'inputs': evidence}

    def finish(answer, status, **details):
        grounded = 'verified_calculation' if status == 'applied' else 'deduction_clarification'
        return (answer, grounded, evidence), {**decision, 'outcome': status, **details}

    store = ProcedureStore(directory)
    try:
        snapshot = store.display(store.lookup(name, owner=owner))
        if not snapshot or snapshot['status'] != 'active':
            status = snapshot['status'] if snapshot else 'unknown'
            descriptions = {'suspended': 'è sospesa dopo un controesempio verificato',
                            'unknown': 'non risulta nell’archivio del Laboratorio'}
            if status == 'blocked_dependency':
                dependency = snapshot['plan']['dependency']['name']
                descriptions[status] = f'è bloccata perché la revisione verificata di {dependency} non è disponibile'
            if status == 'blocked_revalidation':
                dependency = snapshot['revalidation']['candidate']['dependency']
                descriptions[status] = (f"resta bloccata perché la revisione {dependency['revision']} di "
                                        f"{dependency['name']} non ha superato la verifica di Orion")
                option = snapshot['revalidation'].get('alternative') or {}
                if option:
                    descriptions[status] += ' e nessuna alternativa è stata confermata'
                if option.get('status') == 'ambiguous':
                    descriptions[status] += f'. Per fornire il dato mancante, scrivi «Riprendi la verifica di {name}»'
            return finish(f"La procedura {name} {descriptions.get(status, 'è ancora da verificare')}.", status)
        if snapshot.get('family') == 'balance_condition':
            balance = _BALANCE.fullmatch(match['body'].strip()) if match else None
            if not balance:
                return finish(f'Per questa procedura, scrivi «Applica {name} al saldo di 100» indicando il tuo saldo.',
                              'unsupported_input')
            try:
                inputs = Inputs(int(balance[1]), 0, 0, snapshot['observed_rate'])
            except ValueError:
                return finish('Usa un saldo intero tra 0 e 1.000.000.', 'invalid')
            measured = store.predict(name, inputs, owner=owner)
            if measured['status'] != 'applied':
                return finish(f'La procedura {name} non è disponibile per questo saldo.', measured['status'])
            _, details = _complete(name, measured, inputs, evidence)
            total = terminating_decimal(Fraction(measured['result']['total'])) or measured['result']['total']
            output = f"{name} dà {total.replace('.', ',')} con il tasso dell’esperimento del {inputs.conditional_rate}%."
            return (output, 'verified_calculation', evidence), details
        required = ('initial', 'amount', 'rate')
        if snapshot.get('family') in ('conditional', 'composition'):
            required += ('conditional_rate',)
        if values is None or not values.keys() <= set(required):
            labels = ', '.join(_LABELS[field] for field in required)
            return finish(f'Per applicare {name}, indica questi valori. {labels.capitalize()}.', 'unsupported_input')
        missing = [field for field in required if field not in values]
        if missing:
            labels = ' e '.join(_LABELS[field] for field in missing)
            return finish(f'Per applicare {name} mi serve ancora questo dato. {labels.capitalize()}.',
                          'missing', missing=missing, values=values)
        try:
            inputs = Inputs(**values)
        except ValueError:
            return finish('Controlla i valori. Le quantità devono essere intere e le percentuali tra 0 e 100.', 'invalid')
        measured = store.predict(name, inputs, owner=owner)
        if measured['status'] != 'applied':
            note = {'suspended': 'è sospesa.', 'blocked_dependency': 'dipende da una revisione di Aster non disponibile.',
                    'blocked_revalidation': 'resta bloccata dopo la verifica della nuova revisione di Aster.'}
            note = note.get(measured['status'], 'dà una quantità non valida con questi valori.')
            return finish(f'La procedura {name} {note}', measured['status'])
        return _complete(name, measured, inputs, evidence)
    except (OSError, ValueError, sqlite3.Error):
        return finish('L’archivio delle procedure non è disponibile.', 'unavailable')
