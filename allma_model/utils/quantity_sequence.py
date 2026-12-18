"""Compile relative changes into a checked sequence of quantity relations."""

from dataclasses import dataclass, replace
from fractions import Fraction
import re

from .exact_calculation import terminating_decimal
from .quantitative_reasoning import _calculate
from .quantity_semantics import (
    _LANG, _LABELS, _clauses, _initial, _move_prefix, _quantity_prefix, _question, _same_item,
    verbatim_quantity_clause,
)
from .reasoning_workspace import ReasoningWorkspace, Relation


_SYNTAX = {
    'it': replace(_LANG['it'], join=r'(?:e )?poi |quindi |infine |e ',
                  negative=rf'(?:{_LANG["it"].negative}|(?:ne )?(?:sottraggo|ho (?:tolto|sottratto)|avevo tolt[oiae]))'),
    'en': replace(_LANG['en'], negative=rf'(?:{_LANG["en"].negative}|(?:i |we )?removed)'),
    'es': replace(_LANG['es'], negative=rf'(?:{_LANG["es"].negative}|quité|retiré)'),
}
_PERCENT = {'it': r'%|per cento', 'en': r'%|percent|per cent', 'es': r'%|por ciento'}
_MISSING = {'it': r'alcun[ei]|qualcun[oa]', 'en': r'some', 'es': r'algun[oa]s'}
_CORRECTION = {
    'it': r'(?:in realtà|anzi|mi correggo|correzione)[,:]?\s+',
    'en': r'(?:actually|correction|i meant)[,:]?\s+',
    'es': r'(?:en realidad|me corrijo|corrección)[,:]?\s+',
}
_REVISED_INITIAL = {
    'it': r"all['’]inizio (?:avevo|c['’]erano|erano) ",
    'en': r'(?:at first |initially )?(?:i had|there were) ',
    'es': r'(?:al principio )?(?:tenía|había) ',
}
_REVISED_BASIS = {
    'it': r'(?:il )?(.+?) (?:si calcola|va calcolato) ',
    'en': r'(.+?) (?:is calculated|applies) ',
    'es': r'(?:el )?(.+?) (?:se calcula|se aplica) ',
}
_BASES = {
    'it': (r"(?:del totale iniziale|della quantità iniziale|del saldo iniziale|(?:dei|delle|degli|del) {unit} inizial[ei])",
           r"(?:di quanto resta|di ciò che resta|del saldo attuale|del totale rimanente|"
           r"(?:dei|delle|degli|del) {unit} (?:rimast[ei]|rimanenti))"),
    'en': (r'of (?:the initial (?:total|quantity|balance|{unit})|the original (?:total|balance|{unit}))',
           r'of (?:what remains|what is left|the (?:current|remaining) (?:balance|total|{unit}))'),
    'es': (r'del (?:total|saldo) inicial|de la cantidad inicial|de (?:las|los) {unit} iniciales',
           r'de lo que queda|del saldo actual|de (?:las|los) {unit} restantes'),
}
_WORDS = {
    'it': ('Il risultato è {value} {unit}.', 'Il {rate}% di {base} è {change}.',
           'Calcolo il {rate}% sul totale iniziale o sulla quantità rimasta?',
           'Quale quantità devo usare per «{clause}»?', 'Quale passaggio vuoi correggere? Indicami anche il nuovo valore.',
           'Con questi valori il passaggio «{clause}» porta sotto zero. Puoi controllare i dati?'),
    'en': ('The result is {value} {unit}.', '{rate}% of {base} is {change}.',
           'Should I take {rate}% of the initial total or the amount remaining?',
           'What amount should I use for “{clause}”?', 'Which step should I correct? Please include the new value.',
           'With these values, “{clause}” can go below zero. Could you check the inputs?'),
    'es': ('El resultado es {value} {unit}.', 'El {rate}% de {base} es {change}.',
           '¿Calculo el {rate}% sobre el total inicial o sobre la cantidad restante?',
           '¿Qué cantidad uso en «{clause}»?', '¿Qué paso quieres corregir? Incluye el nuevo valor.',
           'Con estos valores, «{clause}» puede dar un saldo negativo. ¿Puedes revisar los datos?'),
}
_ACTIONS = ('add', 'subtract', 'percent_add', 'percent_subtract')


@dataclass(frozen=True)
class QuantitySequence:
    workspace: ReasoningWorkspace
    language: str
    unit: str
    number_only: bool
    ambiguous_revision: str | None = None


def _basis(text, language, unit):
    normalized = re.sub(r'^sul ', 'del ', text, flags=re.I) if language == 'it' else text
    if not normalized:
        return 'unspecified'
    for basis, pattern in zip(('initial', 'current'), _BASES[language]):
        if re.fullmatch(pattern.format(unit=re.escape(unit)), normalized, re.I):
            return basis
    return None


def _rate(text, language):
    amount, remainder = _quantity_prefix(text, language)
    if (marker := re.match(rf'(?:{_PERCENT[language]})(?=\s|$)', remainder, re.I)) and (
        amount and amount.precision == 'exact' and amount.value >= 0
    ):
        return amount.value, remainder[marker.end():].strip()
    return None


def _step(clause, language, unit, index):
    syntax = _SYNTAX[language]
    text = re.sub(rf'^(?:{syntax.join})', '', clause, count=1, flags=re.I)
    match = re.match(rf'(?:{_move_prefix(syntax)}) ', text, re.I)
    if not match or match['negated']:
        return ()
    direction = 'add' if match['positive'] else 'subtract'
    body = re.sub(r'^(?:altri |altre |other |otros |otras |il |el )', '', text[match.end():], flags=re.I)
    prior = f'balance_{index - 1}'
    following = f'balance_{index}'
    if rate := _rate(body, language):
        percentage, reference = rate
        if (basis := _basis(reference, language, unit)) is not None:
            return (Relation(f'percent_{direction}', prior, percentage, clause,
                             target=following, precision='exact'),
                    Relation('percentage_base', following, basis, clause))
        return ()
    if re.fullmatch(rf'(?:{_MISSING[language]})(?: {re.escape(unit)})?', body, re.I):
        return (Relation(direction, prior, None, clause, target=following),)
    amount, named = _quantity_prefix(body, language)
    if amount and amount.precision == 'exact' and amount.value >= 0 and (
        not named or _same_item(named, unit, language)
    ):
        return (Relation(direction, prior, amount.value, clause, target=following, precision='exact'),)
    return ()


def parse_sequence(message):
    parsed = _question(message)
    if parsed is None:
        return None
    return compile_sequence(*parsed, message)


def compile_sequence(body, shape, message):
    language = shape.language
    if shape.unlisted or shape.category not in ('', 'mi', 'ci'):
        return None
    clauses = list(_clauses(body, _SYNTAX[language]))
    if not 2 <= len(clauses) <= 13:
        return None
    first, *changes = clauses
    facts = _initial(first, language, _SYNTAX[language])
    if not facts or len(facts) != 1:
        return None
    fact, = facts
    unit = fact.item
    if (shape.noun and not _same_item(shape.noun, unit, language)) or _bounds(fact.amount.value)[0] < 0:
        return None
    relations = [Relation('quantity_total', 'balance_0', fact.amount.value, first,
                          target=unit, precision=fact.amount.precision)]
    for index, clause in enumerate(changes, 1):
        if not (parts := _step(clause, language, unit, index)):
            return None
        relations.extend(parts)
    if not any(r.kind == 'percentage_base' for r in relations):
        return None
    relations.append(Relation('quantity_goal', f'balance_{len(changes)}', unit, shape.request,
                              basis='user_request'))
    workspace = ReasoningWorkspace(tuple(
        replace(r, source=verbatim_quantity_clause(r.text, message)) for r in relations
    ))
    return QuantitySequence(workspace, language, unit, shape.number_only)


def revise_sequence(problem, message, revision):
    language, unit = problem.language, problem.unit
    text = ' '.join(message.strip().rstrip('.').split())
    marker = re.match(_CORRECTION[language], text, re.I)
    body = text[marker.end():] if marker else text
    workspace = problem.workspace
    bases = workspace.select('percentage_base')
    if marker:
        current = workspace.select('quantity_total')[0]
        initial = re.sub(rf'^(?:{_REVISED_INITIAL[language]})', '', body, count=1, flags=re.I)
        if initial != body:
            amount, name = _quantity_prefix(initial, language)
            if amount and _bounds(amount.value)[0] >= 0 and (not name or _same_item(name, unit, language)):
                updated = replace(current, value=amount.value, precision=amount.precision)
                return replace(problem, workspace=workspace.revise(current, updated, message, revision),
                               ambiguous_revision=None)
            return None
        if match := re.fullmatch(_REVISED_BASIS[language] + '(.+)', body, re.I):
            rate = _rate(match[1], language)
            basis = _basis(match[2], language, unit)
            if rate and not rate[1] and basis:
                options = {r.target for r in workspace.select('percent_add', 'percent_subtract')
                           if r.value == rate[0]}
                return _revise_basis(problem, [r for r in bases if r.subject in options], basis, message, revision)
    if not marker:
        _, outcome, _, details = solve_sequence(problem)
        if outcome == 'missing_base' and (basis := _basis(body, language, unit)) in ('current', 'initial'):
            pending = [r for r in bases if r.subject == details['pending_step']]
            return _revise_basis(problem, pending, basis, message, revision)
        if outcome != 'missing_amount':
            return None

    first_step = language == 'it' and re.search(r" (?:all['’]inizio|nel primo passaggio)$", body, re.I)
    update = _step(body[:first_step.start()] if first_step else body, language, unit, 1)
    if not update or update[0].value is None:
        return None
    changed = update[0]
    if first_step:
        target = 'balance_1'
    else:
        target = details['pending_step'] if not marker else None
    options = [r for r in workspace.select(changed.kind) if target is None or r.target == target]
    if not options:
        return None
    if len(options) > 1:
        return replace(problem, ambiguous_revision=message)
    old, = options
    workspace = workspace.revise(old, replace(old, value=changed.value, precision='exact'), message, revision)
    if len(update) == 2 and update[1].value != 'unspecified':
        old_base = next(r for r in bases if r.subject == old.target)
        workspace = workspace.revise(old_base, replace(old_base, value=update[1].value), message, revision)
    return replace(problem, workspace=workspace, ambiguous_revision=None)


def _revise_basis(problem, options, basis, message, revision):
    if not options:
        return None
    if len(options) > 1:
        return replace(problem, ambiguous_revision=message)
    old, = options
    return replace(problem, workspace=problem.workspace.revise(old, replace(old, value=basis), message, revision),
                   ambiguous_revision=None)


def _bounds(value):
    return value if isinstance(value, tuple) else (value, value)


def _display(value, language):
    result = terminating_decimal(value) or str(value)
    return result if language == 'en' else result.replace('.', ',')


def _apply_step(step, current, reference):
    if reference is None:
        change = (step.value, step.value)
    else:
        rate = _calculate('divide', step.value, Fraction(100))
        change = tuple(_calculate('multiply', value, rate) for value in reference)
    operation = 'subtract' if step.kind.endswith('subtract') else 'add'
    return change, tuple(_calculate(operation, value, delta) for value, delta in zip(current, change))


def solve_sequence(problem):
    workspace = problem.workspace
    proof = workspace.relations
    language, unit = problem.language, problem.unit
    final, percentage, ask_base, ask_amount, ask_step, ask_range = _WORDS[language]
    if problem.ambiguous_revision:
        return ask_step, 'ambiguous_revision', proof, {'unresolved_revision': problem.ambiguous_revision}
    initial = workspace.select('quantity_total')[0]
    bases = {r.subject: r for r in workspace.select('percentage_base')}
    original = current = _bounds(initial.value)
    steps = []
    details = {'unit': unit, 'precision': initial.precision, 'steps': steps}
    for step in workspace.select(*_ACTIONS):
        basis = bases.get(step.target)
        if step.value is None:
            return ask_amount.format(clause=step.text), 'missing_amount', proof, {**details, 'pending_step': step.target}
        if basis and basis.value == 'unspecified' and (
            current != original or initial.precision == 'approximate' and steps
        ):
            return ask_base.format(rate=_display(step.value, language)), 'missing_base', proof, {
                **details, 'pending_step': step.target}
        reference = (original if basis.value == 'initial' else current) if basis else None
        try:
            change, result = _apply_step(step, current, reference)
        except ValueError:
            return _LABELS[language][4].format(clause=step.text), 'limit', proof, details
        if min(result) < 0:
            return ask_range.format(clause=step.source or step.text), (
                'inconsistent' if initial.precision == 'exact' or initial.precision == 'interval' and max(result) < 0
                else 'uncertain_range'
            ), proof, details
        steps.append({'operation': step.kind.removeprefix('percent_'), 'operand': str(step.value),
                      'basis': basis.value if basis else 'fixed',
                      'input': list(map(str, current)), 'change': list(map(str, change)),
                      'output': list(map(str, result)),
                      **({'reference': list(map(str, reference))} if basis else {})})
        current = result
    def fmt(value):
        return _display(value, language)

    if initial.precision == 'interval':
        lo, hi = sorted(current)
        return _LABELS[language][2].format(lo=fmt(lo), hi=fmt(hi)), 'interval', proof, {
            **details, 'interval': [str(lo), str(hi)]}
    if initial.precision == 'approximate':
        return _LABELS[language][1].format(value=fmt(current[0])), 'approximate', proof, {
            **details, 'estimate': str(current[0])}
    value = current[0]
    details['solution'] = str(value)
    if problem.number_only:
        return terminating_decimal(value) or str(value), 'entailed', proof, details
    sentences = [final.format(value=fmt(value), unit=unit)]
    for step in steps:
        before, change, after = (fmt(Fraction(step[key][0])) for key in ('input', 'change', 'output'))
        if 'reference' in step:
            sentences.append(percentage.format(rate=fmt(Fraction(step['operand'])),
                                               base=fmt(Fraction(step['reference'][0])), change=change))
        sign = '−' if step['operation'] == 'subtract' else '+'
        sentences.append(f"{before} {sign} {change} = {after}.")
    return ' '.join(sentences), 'entailed', proof, details
