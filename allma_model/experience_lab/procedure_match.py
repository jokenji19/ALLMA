"""Identify fully stated quantitative requests compatible with a learned method."""

import re

from allma_model.utils.quantity_semantics import _question
from allma_model.utils.quantity_sequence import _ACTIONS, _step, compile_sequence

from .procedures import Inputs, Procedure


_RATE = re.compile(r'%|\b(?:per cento|percent|per cent|por ciento)\b', re.I)
_GUARD_START = re.compile(
    r'(?:[.,;]\s*|\s+(?:(?:e|and|y)\s+)?)(?:(?:poi|infine|then|luego)\s+)?(?=(?:se|if|si)\s+)', re.I)
_GUARD = {
    'it': (
        r"se (?:dopo (?:i )?(?:due|2) passaggi,? )?"
        r"(?:il saldo|il residuo|il totale rimasto|la quantità rimasta|il risultato)"
        r"(?: dopo (?:i )?(?:due|2) passaggi)? (?:è |risulta |resta )?",
        r'inferiore a|minore di|meno di|sotto|<',
        r'almeno|pari o superiore a|maggiore o uguale a|>=|≥',
        r"(?:del|su quel) (?:saldo|residuo|risultato)(?: rimasto| attuale)?",
    ),
    'en': (
        r'if (?:after (?:the )?(?:two|2) steps,? )?'
        r'(?:the balance|the remainder|the remaining amount|the result)'
        r'(?: after (?:the )?(?:two|2) steps)? (?:is |stays )?',
        r'less than|below|under|<',
        r'at least|greater than or equal to|>=|≥',
        r'of (?:the|that) (?:balance|remainder|result)',
    ),
    'es': (
        r'si (?:después de (?:los )?(?:dos|2) pasos,? )?'
        r'(?:el saldo|el total restante|la cantidad restante|el resultado)'
        r'(?: después de (?:los )?(?:dos|2) pasos)? (?:es |queda )?',
        r'menor que|inferior a|menos de|por debajo de|<',
        r'al menos|mayor o igual que|igual o superior a|>=|≥',
        r'(?:de|sobre) (?:ese|el) (?:saldo|resto|resultado)',
    ),
}
_CURRENT = {'it': 'del saldo attuale', 'en': 'of the current balance', 'es': 'del saldo actual'}


def _conditional(clause, language, unit):
    head, below, at_least, equivalent = _GUARD[language]
    condition = re.fullmatch(
        rf'{head}(?:(?P<below>{below})|(?P<at_least>{at_least}))\s*(?P<threshold>[0-9]{{1,3}})'
        r'(?:,\s*|\s+(?:allora|then|entonces)\s+)(?P<operation>.+)', clause, re.I)
    if not condition:
        return None
    change = re.sub(rf'\b(?:{equivalent})$', _CURRENT[language], condition['operation'], flags=re.I)
    step = _step(change, language, unit, 3)
    if len(step) != 2 or step[1].value != 'current':
        return None
    return ('below' if condition['below'] else 'at_least', int(condition['threshold']),
            step[0].kind.removeprefix('percent_'), step[0].value)


def match_plan(message):
    """Return a plan and inputs only when every operation and reference is explicit."""
    if len(message) > 1600 or not _RATE.search(message) or not (parsed := _question(message)):
        return None
    body, shape = parsed
    boundary = _GUARD_START.search(body)
    prefix = body[:boundary.start()] if boundary else body
    problem = compile_sequence(prefix, shape, message)
    if not problem:
        return None
    initial, = problem.workspace.select('quantity_total')
    if initial.precision != 'exact':
        return None
    changes = problem.workspace.select(*_ACTIONS)
    if len(changes) != 2 or any(step.value is None for step in changes):
        return None
    bases = problem.workspace.select('percentage_base')
    if len(bases) != 1 or bases[0].value == 'unspecified':
        return None
    base, = bases
    first, second = changes
    if first.kind.startswith('percent_'):
        rate, fixed, order = first, second, 'rate_first'
    else:
        rate, fixed, order = second, first, 'fixed_then_' + base.value
    guard = _conditional(body[boundary.end():], shape.language, problem.unit) if boundary else None
    if boundary and guard is None:
        return None

    operands = [initial.value, fixed.value, rate.value]
    if guard:
        operands.append(guard[-1])
    if any(value.denominator != 1 for value in operands):
        return None
    try:
        values = Inputs(*(int(value) for value in operands))
        plan = Procedure(fixed.kind, rate.kind.removeprefix('percent_'), order, *(guard[:-1] if guard else ()))
    except ValueError:
        return None
    return plan, values, shape
