"""One-variable linear reasoning with exact arithmetic and substitution."""

import ast
from dataclasses import dataclass, replace
from fractions import Fraction
import re

from .exact_calculation import terminating_decimal
from .exact_request import split_exact_request
from .reasoning_workspace import ReasoningWorkspace, Relation
from .quantity_language import interpret_quantity


_SPLIT = re.compile(r'[;\n]+|[.,](?![0-9])|(?<![0-9])[.,]|'
                    r'\s+(?:(?:e )?poi|(?:and )?then|(?:y )?(?:luego|después))\s+', re.I)
_MARKER = r'(?:in realtà|anzi|actually|en realidad)[,:]?\s+'
_QUESTION = {
    'it': r'qual (?:era|è) il numero (?:iniziale|di partenza)',
    'en': r'what (?:was|is) the (?:initial|starting) (?:number|value)',
    'es': r'cuál (?:era|es) el número (?:inicial|de partida)',
}
_INPUT = {'it': r'(?:parto|partiamo) da un numero', 'en': r'(?:i|we) start with a number',
          'es': r'(?:parto|partimos) de un número'}
_UNSPECIFIED = {'it': 'un numero', 'en': 'a number', 'es': 'un número'}
_MACHINE = {'it': r'una (?:seconda )?macchina', 'en': r'a (?:second )?machine', 'es': r'una (?:segunda )?máquina'}
_RESULT = {
    'it': r'il risultato(?: finale)? (?:è|vale)|si ottiene(?: come risultato)?|si arriva a',
    'en': r'the (?:final )?result is|the output is|(?:i|we) get',
    'es': r'el resultado(?: final)? es|se obtiene|se llega a',
}
_RESULT_OPERAND = {'it': 'il risultato', 'en': 'the result', 'es': 'el resultado'}
_VERBS = {
    'it': (r'(?:lo )?moltiplic(?:a|o)(?: il risultato| un numero)? per',
           r'(?:lo )?divid(?:e|o)(?: il risultato| un numero)? per',
           r'(?:somma|sommo|aggiunge|aggiungo)(?: al risultato)?',
           r'(?:sottrae|sottraggo|toglie|tolgo)(?: dal risultato)?'),
    'en': (r'multipl(?:y|ies)(?: it| the result| a number)? by',
           r'divide(?:s)?(?: it| the result| a number)? by', r'adds?(?: to the result)?',
           r'subtracts?(?: from the result)?'),
    'es': (r'(?:lo )?multiplic(?:o|a)(?: el resultado| un número)? por',
           r'(?:lo )?divid(?:o|e)(?: el resultado| un número)? por',
           r'(?:sumo|suma|añado|añade)(?: al resultado)?', r'(?:resto|resta)(?: del resultado)?'),
}
_OPERATIONS = {'multiply':'×', 'divide':'÷', 'add':'+', 'subtract':'−'}
_SHORT_OPS = {
    'it': {'multiply': (r'raddoppia|raddoppio', r'triplica|triplico'), 'divide': (r'dimezza|dimezzo',)},
    'en': {'multiply': (r'doubles?', r'triples?'), 'divide': (r'halve(?:s)?',)},
    'es': {'multiply': (r'duplic(?:o|a)', r'triplic(?:o|a)'), 'divide': (r'part(?:o|e) por la mitad',)},
}


@dataclass(frozen=True)
class EquationProblem:
    workspace: ReasoningWorkspace
    variable: str
    number_only: bool
    language: str = 'it'


def _checked(value):
    if max(value.numerator.bit_length(), value.denominator.bit_length()) > 256:
        raise ValueError('Number too large')
    return value


def _affine(text, variable, substitute=None):
    if len(text) > 160 or not re.fullmatch(r'[A-Za-z0-9.+−*/×÷()\s-]+', text):
        raise ValueError('Unsupported expression')
    source = text.replace('×', '*').replace('÷', '/').replace('−', '-')
    tree = ast.parse(source, mode='eval')
    if len(list(ast.walk(tree))) > 64:
        raise ValueError('Expression too large')

    def visit(node):
        if isinstance(node, ast.Name) and node.id == variable:
            return (Fraction(1), Fraction(0)) if substitute is None else (Fraction(0), substitute)
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            literal = ast.get_source_segment(source, node)
            if not re.fullmatch(r'[0-9]+(?:\.[0-9]+)?', literal):
                raise ValueError('Unsupported number')
            return Fraction(0), _checked(Fraction(literal))
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
            a, b = visit(node.operand)
            return (-a, -b) if isinstance(node.op, ast.USub) else (a, b)
        if isinstance(node, ast.BinOp):
            a, b = visit(node.left)
            c, d = visit(node.right)
            if isinstance(node.op, ast.Add):
                return _checked(a + c), _checked(b + d)
            if isinstance(node.op, ast.Sub):
                return _checked(a - c), _checked(b - d)
            if isinstance(node.op, ast.Mult) and not (a and c):
                return _checked(a * d + b * c), _checked(b * d)
            if isinstance(node.op, ast.Div) and not c:
                return _checked(a / d), _checked(b / d)
        raise ValueError('Not a linear expression')

    return visit(tree.body)


def _operation(clause, language):
    subject = {'it': 'poi', 'en': 'i|we', 'es': 'yo'}[language]
    text = re.sub(rf'^(?:{_MACHINE[language]}|{subject}) ', '', clause, flags=re.I)
    operands = rf'(?: it| lo| {_UNSPECIFIED[language]}| {_RESULT_OPERAND[language]})?'
    for op, patterns in _SHORT_OPS[language].items():
        for number, pattern in enumerate(patterns, 2):
            if re.fullmatch(rf'(?:{pattern}){operands}', text, re.I):
                return op, Fraction(number)
    for op, pattern in zip(_OPERATIONS, _VERBS[language]):
        if match := re.fullmatch(rf'{pattern} (.+)', text, re.I):
            value = interpret_quantity(match[1], language)
            if value and value.precision == 'exact':
                return op, value.value
    return None


def parse_equation(message):
    envelope = split_exact_request(message)
    if envelope is None:
        return None
    body, contract = envelope
    if suffix := re.search(r'[?.]\s*(?:answer with only a number|answer only with a number|write only the number|'
                           r'responde solo con un número|escribe solo el número)[.!]?$', body, re.I):
        body, contract = body[:suffix.start()], 'number'
    if contract not in ('number', 'prose'):
        return None
    if match := re.fullmatch(r'(risolvi(?: l[\x27’]equazione)? per|solve for|resuelve para)'
                             r' ([A-Za-z])\s*:\s*([^=]+)=([^=]+)', body.rstrip('?.! '), re.I):
        language = {'solve for': 'en', 'resuelve para': 'es'}.get(match[1].casefold(), 'it')
        name, left, right = match[2], match[3].strip(), match[4].strip()
        fact = Relation('linear_equation', name, (left, right), body, message.strip(), precision='exact')
        return EquationProblem(ReasoningWorkspace((fact,)), name, contract == 'number', language)

    clauses = [piece.strip() for piece in _SPLIT.split(body.rstrip(' ?.!')) if piece.strip()]
    if not 3 <= len(clauses) <= 23:
        return None
    language = next((code for code, pattern in _QUESTION.items()
                     if re.fullmatch(pattern, clauses[-1].removeprefix('¿'), re.I)), None)
    if language is None:
        return None
    operation_texts = clauses[:-2]
    explicit_input = re.fullmatch(_INPUT[language], operation_texts[0], re.I)
    if explicit_input:
        operation_texts = operation_texts[1:]
    elif not re.match(_MACHINE[language] + r'\b', operation_texts[0], re.I) or not re.search(
            rf'\b{_UNSPECIFIED[language]}\b', operation_texts[0], re.I):
        return None
    if not operation_texts or not (observed := _observed_result(clauses[-2], language)):
        return None
    facts = []
    value_name = 'x'
    for index, clause in enumerate(operation_texts, 1):
        try:
            op = _operation(clause, language)
        except (ValueError, ZeroDivisionError):
            return None
        if not op or (explicit_input or index > 1) and re.search(rf'\b{_UNSPECIFIED[language]}\b', clause, re.I):
            return None
        if (explicit_input or index > 1) and re.match(_MACHINE[language] + r'\b', clause, re.I) and not re.search(
                rf'\b{_RESULT_OPERAND[language]}\b', clause, re.I):
            return None
        target = f'passaggio_{index}'
        facts.append(Relation(op[0], value_name, op[1], clause,
                              source=clause if clause in message else message.strip(), target=target, precision='exact'))
        value_name = target
    facts.append(Relation('observed_result', value_name, observed.value, clauses[-2],
                          clauses[-2] if clauses[-2] in message else message.strip(), precision=observed.precision))
    return EquationProblem(ReasoningWorkspace(tuple(facts)), 'x', contract == 'number', language)


def _observed_result(text, language):
    if match := re.fullmatch(rf'(?:{_RESULT[language]}) (.+)', text, re.I):
        return interpret_quantity(match[1], language)
    return None


def revise_equation(problem, message, revision):
    facts = problem.workspace.select('observed_result')
    text = re.sub('^' + _MARKER, '', message.strip().rstrip('.'), flags=re.I)
    if len(facts) != 1 or text == message.strip().rstrip('.') or not (result := _observed_result(text, problem.language)):
        return None
    revised = replace(facts[0], value=result.value, precision=result.precision, text=text)
    return replace(problem, workspace=problem.workspace.revise(facts[0], revised, message.strip(), revision))


def _calculate(operation, left, right):
    if operation == 'add':
        return _checked(left + right)
    if operation == 'subtract':
        return _checked(left - right)
    if operation == 'multiply':
        return _checked(left * right)
    return _checked(left / right)


def _chain_affine(operations):
    a, b = Fraction(1), Fraction(0)
    for relation in operations:
        if relation.kind in ('multiply', 'divide'):
            a = _calculate(relation.kind, a, relation.value)
        b = _calculate(relation.kind, b, relation.value)
    return a, b


def _verify_input(root, operations):
    value = root
    steps = []
    for index, relation in enumerate(operations, 1):
        previous = value
        value = _calculate(relation.kind, value, relation.value)
        steps.append({'premise': index, 'input': str(previous), 'output': str(value)})
    return value, steps


def _solve_inexact(facts, factor, offset, number_only, language):
    observation = facts[-1]
    if observation.precision == 'interval':
        low, high = observation.value
        if not factor:
            if low <= offset <= high:
                answer = {'it': 'Qualunque numero di partenza dà un risultato nell’intervallo.',
                          'en': 'Any starting number gives a result within that range.',
                          'es': 'Cualquier número inicial da un resultado dentro de ese intervalo.'}
                return answer[language], 'undetermined', facts, {}
            answer = {'it': 'Il risultato è sempre lo stesso e cade fuori dall’intervallo.',
                      'en': 'The result is always the same and falls outside that range.',
                      'es': 'El resultado es siempre el mismo y queda fuera de ese intervalo.'}
            return answer[language], 'inconsistent', facts, {}
        ends = sorted((_checked((low - offset) / factor), _checked((high - offset) / factor)))
        returned = sorted(_verify_input(end, facts[:-1])[0] for end in ends)
        if returned != [low, high]:
            return None
        lo, hi = [terminating_decimal(end) or str(end) for end in ends]
        template = {'it': 'Il numero di partenza è tra {lo} e {hi}.',
                    'en': 'The starting number is between {lo} and {hi}.',
                    'es': 'El número inicial está entre {lo} y {hi}.'}
        return template[language].format(lo=lo, hi=hi), 'interval', facts, {
            'precision': 'interval', 'interval': [str(end) for end in ends],
            'verification': {'endpoints': [str(value) for value in returned]},
        }
    if not factor:
        answer = {'it': 'Il risultato è sempre lo stesso. La stima che mi dai non basta a risalire al numero di partenza.',
                  'en': 'The result is always the same, so the estimate can’t tell us the starting number.',
                  'es': 'El resultado es siempre el mismo, así que la estimación no permite saber el número inicial.'}
        return answer[language], 'undetermined', facts, {}
    center = _checked((observation.value - offset) / factor)
    checked, steps = _verify_input(center, facts[:-1])
    if checked != observation.value:
        return None
    estimate = terminating_decimal(center) or str(center)
    template = {'it': ('Circa {value}.', 'Il numero di partenza è circa {value}, perché anche il risultato è una stima.'),
                'en': ('About {value}.', 'The starting number is about {value}, since the result is an estimate too.'),
                'es': ('Aproximadamente {value}.', 'El número inicial es aproximadamente {value}, porque el resultado también es una estimación.')}
    answer = template[language][0 if number_only else 1].format(value=estimate)
    return answer, 'approximate', facts, {
        'precision': 'approximate', 'estimate': str(center),
        'verification': {'center': str(checked), 'steps': steps},
    }


def solve_equation(problem):
    facts = problem.workspace.relations
    symbolic = facts[0].kind == 'linear_equation'
    try:
        if symbolic:
            left, right = facts[0].value
            a, b = _affine(left, problem.variable)
            c, d = _affine(right, problem.variable)
        else:
            a, b = _chain_affine(facts[:-1])
            if facts[-1].precision != 'exact':
                return _solve_inexact(facts, a, b, problem.number_only, problem.language)
            c, d = Fraction(0), facts[-1].value
        if a == c:
            if b == d:
                return {'it': 'Le premesse ammettono più di una soluzione.',
                        'en': 'The equation has more than one solution.',
                        'es': 'La ecuación admite más de una solución.'}[problem.language], 'undetermined', facts, {}
            return {'it': 'Le premesse sono incompatibili. L’equazione non ha soluzioni.',
                    'en': 'The premises are incompatible. The equation has no solution.',
                    'es': 'Las premisas son incompatibles. La ecuación no tiene solución.'}[problem.language], 'inconsistent', facts, {}
        root = _checked((d - b) / (a - c))
        steps = []
        if symbolic:
            lvalue = _affine(left, problem.variable, root)[1]
            rvalue = _affine(right, problem.variable, root)[1]
            template = {'it': 'La soluzione è {name} = {root}. Per sostituzione entrambi i membri valgono {value}.',
                        'en': 'The solution is {name} = {root}. Substitution gives {value} on both sides.',
                        'es': 'La solución es {name} = {root}. Al sustituir, ambos miembros valen {value}.'}
            answer = template[problem.language].format(name=problem.variable, root=root, value=lvalue)
        else:
            lvalue, steps = _verify_input(root, facts[:-1])
            rvalue = d
            checks = [f"{step['input']} {_OPERATIONS[relation.kind]} {relation.value} = {step['output']}"
                      for step, relation in zip(steps, facts[:-1])]
            template = {'it': 'Il numero di partenza è {value}. Applicando le operazioni ottieni',
                        'en': 'The starting number is {value}. Applying the operations gives',
                        'es': 'El número inicial es {value}. Al aplicar las operaciones resulta'}
            answer = template[problem.language].format(value=root) + ' ' + ', '.join(checks) + '.'
        if lvalue == rvalue:
            # Keep repeating values exact. A fraction is preferable to a rounded
            # decimal when the caller requests the number alone.
            number = terminating_decimal(root) or str(root)
            return (number if problem.number_only else answer), 'entailed', facts, {
                'precision': 'exact', 'solution': str(root),
                'verification': {'left': str(lvalue), 'right': str(rvalue), 'steps': steps},
            }
    except (SyntaxError, ValueError, ZeroDivisionError):
        pass
    return None
