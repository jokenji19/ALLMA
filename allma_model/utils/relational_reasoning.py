"""Combine precedence and state facts in one conversation-scoped problem."""

from dataclasses import dataclass, replace
import re

from .binary_deduction import (STATE_LANGUAGES, binary_deduction_reply, declares_binary_states, parse_state_clause,
                               solve_states, state_nodes, state_path)
from .conditional_order import condition_literal, order_question, parse_condition_clause, possible_orders
from .order_deduction import (alternate_order, distinct_order_names, order_deduction_reply,
                              order_path, parse_order_clause, solve_order)
from .reasoning_workspace import ReasoningWorkspace, Relation


_NAME = r"[^\W_][\w’-]{0,47}"
_STATES = ('same_state', 'different_state', 'state')
_RULES = ('conditional_precedes', 'conditional_fact')
_MAX_REQUEST = 8192
_REVISION = re.compile(r'(?:in realtà|anzi|actually|en realidad)[,:]?\s+(.+?)\.?', re.I)

_QUERIES = {
    'it': {
        'last': r"(?:qual è lo stato dell['’]ultimo|che stato ha l['’]ultimo)(?: elemento)?(?: della sequenza)?",
        'overview': r'(?:che cosa|cosa) si può dedurre',
        'order': r"qual è l['’]ordine(?: corretto)?",
        'both': rf"qual è l['’]ordine e qual è lo stato di (?P<name>{_NAME})",
        'format': ('L’ordine dedotto è {order}.', 'Sono possibili questi ordini. {order}.',
                   'Le premesse di ordine sono incompatibili. {cycle}.',
                   'Le premesse sugli stati sono incompatibili. {premises}.',
                   '{name} è {state}.', 'Lo stato dell’ultimo è {state}.',
                   'Con questi dati non posso stabilire lo stato che chiedi.'),
    },
    'en': {
        'last': r'what is the state of the last (?:item|element)',
        'overview': r'what can be deduced',
        'order': r'what is the (?:correct )?order',
        'both': rf'what is the order and what is the state of (?P<name>{_NAME})',
        'format': ('The deduced order is {order}.', 'These orders are possible. {order}.',
                   'The ordering premises are incompatible. {cycle}.',
                   'The state premises are incompatible. {premises}.',
                   '{name} is {state}.', 'The state of the last item is {state}.',
                   'I can’t tell what state you’re asking about from these details alone.'),
    },
    'es': {
        'last': r'cuál es el estado del último (?:elemento|objeto)',
        'overview': r'qué se puede deducir',
        'order': r'cuál es el orden(?: correcto)?',
        'both': rf'cuál es el orden y cuál es el estado de (?P<name>{_NAME})',
        'format': ('El orden deducido es {order}.', 'Estos órdenes son posibles. {order}.',
                   'Las premisas de orden son incompatibles. {cycle}.',
                   'Las premisas de estado son incompatibles. {premises}.',
                   '{name} está {state}.', 'El estado del último elemento es {state}.',
                   'Con estos datos no puedo determinar el estado que preguntas.'),
    },
}
_LAST = {'it': 'L’ultimo elemento è {name}.', 'en': 'The last item is {name}.', 'es': 'El último elemento es {name}.'}
_CONDITION = {
    'it': ('Sì. È una conseguenza delle premesse.', 'No. Le premesse lo escludono.',
           'Le premesse lasciano aperte entrambe le possibilità.', 'Le premesse condizionali sono incompatibili.',
           'Ci sono più condizioni indipendenti di quante ne possa verificare in questo passaggio.'),
    'en': ('Yes. It follows from the premises.', 'No. The premises rule it out.',
           'The premises leave both possibilities open.', 'The conditional premises are incompatible.',
           'There are more independent conditions than I can verify in this step.'),
    'es': ('Sí. Se deduce de las premisas.', 'No. Las premisas lo excluyen.',
           'Las premisas dejan abiertas ambas posibilidades.', 'Las premisas condicionales son incompatibles.',
           'Hay más condiciones independientes de las que puedo verificar en este paso.'),
}
_GAPS = {
    'it': ('In quale proprietà differiscono {a} e {b}?', 'Quali stati sono possibili per {a} e {b}?'),
    'en': ('In which property do {a} and {b} differ?', 'What values can the state of {a} and {b} take?'),
    'es': ('¿En qué propiedad son distintos {a} y {b}?', '¿Qué valores puede tomar el estado de {a} y {b}?'),
}
_POSSIBLE_LAST = {
    'it': 'In base a quello che mi hai detto, l’ultimo potrebbe essere {names}.',
    'en': 'From what you’ve given me, the last item could be {names}.',
    'es': 'Con los datos que me das, el último podría ser {names}.',
}
_OR = {'it': ' oppure ', 'en': ' or ', 'es': ' o '}
_OPTIONAL_STATE = {
    'it': rf'se possibile[,]? indica anche lo stato di ({_NAME})',
    'en': rf'if possible[,]? also (?:give|include) the state of ({_NAME})',
    'es': rf'si es posible[,]? indica también el estado de ({_NAME})',
}
_LAST_STATE = {
    'it': 'L’ultimo elemento è {name} e il suo stato è {state}.',
    'en': 'The last item is {name}, and it’s {state}.',
    'es': 'El último elemento es {name} y su estado es {state}.',
}
_MISSING_STATE = {
    'it': 'Qual è lo stato di {name}, o quale elemento gli è collegato?',
    'en': 'What state is {name} in, or which item is linked to it?',
    'es': '¿Cuál es el estado de {name} o con qué elemento está relacionado?',
}


def _state_component(node, parents):
    while parents.get(node):
        node = parents[node][0]
    return node


@dataclass(frozen=True)
class MixedProblem:
    code: str
    question: str
    names: tuple[str, ...]
    workspace: ReasoningWorkspace
    binary_domain: bool
    conditional_value: bool | None = None
    optional_state: str | None = None


def _parse_mixed(message, unparsed=None):
    text = message.strip()
    if not text.endswith('?'):
        return None
    clauses = [part.strip() for part in re.split(r'[.;\r\n]+', text[:-1]) if part.strip()]
    if not 2 <= len(clauses) <= 128:
        return None
    question = clauses.pop().removeprefix('¿')
    for code, syntax in _QUERIES.items():
        match = next(((mode, m) for mode in ('last', 'both', 'overview', 'order')
                      if (m := re.fullmatch(syntax[mode], question, re.I))), None)
        value = None
        if match:
            mode, query = match
            names = (query['name'],) if mode == 'both' else ()
        elif names := order_question(question, code):
            mode = 'precedence'
        elif condition := condition_literal(question, code):
            mode, names, value = 'condition', (condition[0],), condition[1]
        else:
            continue
        domain = any(declares_binary_states(clause, code) for clause in clauses)
        relations = []
        orders = []
        states = []
        conditional = False
        optional_state = None
        for raw in clauses:
            if declares_binary_states(raw, code):
                relations.append(Relation('state_domain', 'switch', 'off/on', raw))
            elif parsed := parse_order_clause(raw, code):
                orders.extend(parsed)
                relations.extend(replace(premise.relation(), source=raw) for premise in parsed)
            elif relation := parse_condition_clause(raw, code):
                conditional |= relation.kind in _RULES
                relations.append(relation)
            elif relation := parse_state_clause(' '.join(raw.split()), code, domain, preserve_unspecified=True):
                relation = replace(relation, source=raw)
                states.append(relation)
                relations.append(relation)
            elif mode == 'last' and optional_state is None and (
                    optional := re.fullmatch(_OPTIONAL_STATE[code], raw, re.I)):
                optional_state = optional[1]
            else:
                if unparsed is not None:
                    unparsed.append(raw)
                break  # The request is never solved with a skipped premise.
        else:
            target_supported = conditional if mode in ('condition', 'precedence', 'order') else bool(states)
            has_order = orders or any(relation.kind == 'conditional_precedes' for relation in relations)
            if (has_order or mode == 'condition') and target_supported and len(relations) <= 127 and distinct_order_names(orders):
                return MixedProblem(code, mode, names, ReasoningWorkspace(tuple(relations)), domain, value, optional_state)
    return None


def _revise_mixed(problem, text, revision):
    match = _REVISION.fullmatch(text.strip())
    clause = ' '.join((match[1] if match else text.strip().rstrip('.')).split())
    workspace = problem.workspace
    if declares_binary_states(clause, problem.code) and not problem.binary_domain and workspace.select('different_state'):
        scoped = Relation('state_domain', 'switch', 'off/on', clause, source=text.strip(), revision=revision)
        return replace(problem, binary_domain=True, workspace=ReasoningWorkspace((*workspace.relations, scoped)))
    if condition := parse_condition_clause(clause, problem.code):
        if condition.kind != 'condition_assertion' or not any(
                rule.condition[0] == condition.subject or
                rule.kind == 'conditional_fact' and rule.subject == condition.subject for rule in workspace.select(*_RULES)):
            return None
        facts = [fact for fact in workspace.select('condition_assertion') if fact.subject == condition.subject]
        if not facts:
            new = replace(condition, source=text.strip(), revision=revision)
            return replace(problem, workspace=ReasoningWorkspace((*workspace.relations, new)))
        return replace(problem, workspace=workspace.revise(facts[0], condition, text.strip(), revision)) if match and len(facts) == 1 else None
    revised = parse_state_clause(clause, problem.code, problem.binary_domain, preserve_unspecified=True)
    if not match and (revised is None or revised.kind != 'different_state' or not workspace.select('different')):
        return None
    if revised is None:
        order = parse_order_clause(clause, problem.code)
        if len(order) != 1 or order[0].labels:
            return None
        revised = order[0].relation()
    family = (revised.kind,) if revised.kind in ('precedes', 'state') else ('same_state', 'different_state', 'different')
    existing = [fact for fact in problem.workspace.select(*family)
                if set(state_nodes(fact)) == set(state_nodes(revised))]
    if len(existing) != 1:
        return None
    return replace(problem, workspace=problem.workspace.revise(existing[0], revised, text.strip(), revision))


def _solve_mixed(problem):
    workspace = problem.workspace
    orders = workspace.select('precedes')
    rules = workspace.select(*_RULES)
    assertions = workspace.select('condition_assertion')
    facts = workspace.select(*_STATES)
    state_facts = facts if problem.binary_domain else workspace.select('same_state', 'state')
    values, grounded, parents, conflict = solve_states(state_facts)
    unique, multiple, order_conflict, state_conflict, state_text, last_text, unknown = _QUERIES[problem.code]['format']
    labels = STATE_LANGUAGES[problem.code].states
    conditional_answer = _CONDITION[problem.code]
    proof = [*orders, *rules, *assertions]
    if rules:
        worlds = possible_orders(orders, rules, assertions)
        if worlds is None:
            return conditional_answer[4], 'limit', [], {}
        if not worlds:
            return conditional_answer[3], 'inconsistent', proof, {'possible_worlds': 0}
        graph = worlds[0][0]
    else:
        graph = solve_order(orders)
        worlds = [(graph, {})]
    names = dict(graph.names)
    for relation in facts:
        names.setdefault(relation.subject.casefold(), relation.subject)
        if isinstance(relation.value, str):
            names.setdefault(relation.value.casefold(), relation.value)
    def order_text(items):
        return ' → '.join(names[node] for node in items)

    if graph.cycle:
        proof = [graph.evidence[a, b] for a, b in zip(graph.cycle, graph.cycle[1:])]
        return order_conflict.format(cycle=order_text(graph.cycle)), 'inconsistent', proof, {}
    if not problem.binary_domain and not conflict:
        for relation in workspace.select('different_state'):
            a, b = state_nodes(relation)
            if _state_component(a, parents) == _state_component(b, parents) and values.get(a) == values.get(b):
                conflict = [relation, *(r for node in (a, b) if node in parents for _, r in state_path(node, parents))]
                break
    if conflict:
        domain = workspace.select('state_domain') if any(r.kind == 'different_state' for r in conflict) else ()
        proof = list(dict.fromkeys((*domain, *conflict)))
        return state_conflict.format(premises='. '.join(r.source or r.text for r in proof)), 'inconsistent', proof, {}

    if problem.question in ('precedence', 'condition'):
        allowed = set()
        if problem.question == 'precedence':
            a, b = (name.casefold() for name in problem.names)
            for world, _ in worlds:
                if a != b and not order_path(world.edges, b, a):
                    allowed.add(True)
                if a == b or not order_path(world.edges, a, b):
                    allowed.add(False)
        else:
            atom, = problem.names
            for _, observations in worlds:
                value = observations.get(atom)
                allowed.update((False, True) if value is None else (problem.conditional_value == value,))
        index = 0 if allowed == {True} else 1 if allowed == {False} else 2
        outcome = ('entailed', 'refuted', 'undetermined')[index]
        return conditional_answer[index], outcome, proof, {'possible_worlds': len(worlds)}

    answer = []
    alternate = next((candidate for world, _ in worlds
                      if (candidate := (world.order if world.order != graph.order else
                                        alternate_order(world.order, world.edges)))), [])
    if problem.question != 'last':
        order = order_text(graph.order)
        answer.append(multiple.format(order=order + ' / ' + order_text(alternate)) if alternate else unique.format(order=order))
    if problem.question == 'order':
        examples = [[names[node] for node in candidate] for candidate in (graph.order, alternate) if candidate]
        outcome = 'ambiguous_order' if alternate else 'unique_order'
        return answer[0], outcome, proof, {'valid_orders': examples}
    if problem.question == 'last':
        # Any sink can be last in some ordering. Even when the order is
        # ambiguous, a common known state across the sinks is sufficient.
        targets = tuple(dict.fromkeys(node for world, _ in worlds for node in world.order if not world.edges.get(node)))
    elif problem.names:
        targets = tuple(name.casefold() for name in problem.names)
    else:
        targets = tuple(node for node in names if node in grounded)
    known = {node: values[node] for node in targets if node in grounded}
    for node in known:
        proof.extend(relation for _, relation in state_path(node, parents))
    if any(relation.kind == 'different_state' for relation in proof):
        proof.extend(workspace.select('state_domain'))
    states = {names[node]: labels[value] for node, value in known.items()}
    last_values = set(known.values())
    if not targets or len(known) < len(targets) or problem.question == 'last' and len(last_values) != 1:
        missing = set(targets) - known.keys()
        if len(targets) == 1 and problem.question == 'last':
            answer.append(_LAST[problem.code].format(name=names[targets[0]]))
        pending = ('different',) if problem.binary_domain else ('different', 'different_state')
        for relation in workspace.select(*pending):
            if missing.intersection(state_nodes(relation)):
                gap = 0 if relation.kind == 'different' else 1
                answer.append(_GAPS[problem.code][gap].format(a=relation.subject, b=relation.value))
                outcome = 'missing_property' if gap == 0 else 'missing_domain'
                return ' '.join(answer), outcome, [*proof, relation], {'states': states}
        if rules and problem.question == 'last' and len(targets) > 1:
            answer.append(_POSSIBLE_LAST[problem.code].format(names=_OR[problem.code].join(names[node] for node in targets)))
        answer.append(unknown)
        if len(targets) == 1 and missing:
            answer.append(_MISSING_STATE[problem.code].format(name=names[targets[0]]))
        return ' '.join(answer), 'undetermined', proof, {'states': states, 'candidates': [names.get(node, node) for node in targets]}
    if problem.question == 'last':
        if len(targets) == 1:
            node = targets[0]
            answer.append(_LAST_STATE[problem.code].format(name=names[node], state=labels[known[node]]))
            path = state_path(node, parents)
            if len(path) > 1 and path[0][1].kind == 'state' and all(r.kind == 'same_state' for _, r in path[1:]):
                root = names[path[0][0]]
                wording = {'it':'Condivide lo stato di {root}.', 'en':'It shares its state with {root}.',
                           'es':'Comparte el estado de {root}.'}
                answer.append(wording[problem.code].format(root=root))
        else:
            answer.append(last_text.format(state=labels[next(iter(last_values))]))
        if problem.optional_state and (requested := problem.optional_state.casefold()) not in targets:
            if requested in grounded:
                answer.append(state_text.format(name=problem.optional_state, state=labels[values[requested]]))
                proof.extend(relation for _, relation in state_path(requested, parents))
                states[problem.optional_state] = labels[values[requested]]
            else:
                wording = {'it':'Per {name} manca un dato sullo stato.', 'en':'There’s no state information for {name}.',
                           'es':'Falta información sobre el estado de {name}.'}
                answer.append(wording[problem.code].format(name=problem.optional_state))
    else:
        answer.extend(state_text.format(name=name, state=state) for name, state in states.items())
    outcome = 'ambiguous_order' if alternate and problem.question != 'last' else 'entailed'
    return ' '.join(answer), outcome, proof, {'states': states}


def _continue_request(message, history, engines):
    if not history or history[-1].role != 'assistant':
        return None
    decision = (history[-1].metadata or {}).get('decision') or {}
    engine = engines.get(decision.get('source'))
    pending = decision.get('source') == 'mixed_relations' and decision.get('outcome') in (
        'missing_property', 'missing_domain', 'undetermined')
    if not pending and decision.get('source') != 'quantity_sequence' and not _REVISION.fullmatch(message.strip()):
        return None
    request = decision.get('reasoning_request')
    revisions = decision.get('reasoning_revisions')
    if not engine or not isinstance(request, str) or len(request) > _MAX_REQUEST:
        return None
    if not isinstance(revisions, list) or len(revisions) >= 16:
        return None
    parse, revise, render = engine
    problem = parse(request)
    for index, text in enumerate([*revisions, message], 1):
        if problem is None or not isinstance(text, str) or len(text) > 160:
            return None
        problem = revise(problem, text, index)
    return (decision['source'], problem, render, request, [*revisions, message]) if problem else None


def _integrated_reply(message, history):
    if len(message) > _MAX_REQUEST:
        return None
    from .quantitative_reasoning import parse_equation, revise_equation, solve_equation
    from .quantity_sequence import parse_sequence, revise_sequence, solve_sequence

    engines = {
        'mixed_relations': (_parse_mixed, _revise_mixed, _solve_mixed),
        'linear_equation': (parse_equation, revise_equation, solve_equation),
        'quantity_sequence': (parse_sequence, revise_sequence, solve_sequence),
    }
    for source, (parse, _, render) in engines.items():
        if problem := parse(message):
            request, revisions = message, []
            break
    else:
        replay = _continue_request(message, history, engines)
        if replay is None:
            return None
        source, problem, render, request, revisions = replay
    result = render(problem)
    if result is None:
        return None
    answer, outcome, proof, details = result
    decision = {
        'source': source, 'choice': 'reason', 'status': 'host_required', 'scope': 'stated_premises',
        'outcome': outcome, 'reasoning_request': request, 'reasoning_revisions': revisions,
        'workspace': problem.workspace.trace(proof), **details,
        'premise_coverage': 'complete_for_this_interpretation',
    }
    grounded_source = ('deduction_clarification' if outcome in (
                           'missing_property', 'missing_domain', 'missing_amount', 'missing_base',
                           'ambiguous_revision', 'uncertain_range') else
                       'deduction_limit' if outcome == 'limit' else 'verified_deduction')
    if source == 'quantity_sequence' and outcome == 'entailed':
        grounded_source = 'verified_calculation'
    return (answer, grounded_source, list(dict.fromkeys(r.source or r.text for r in proof))), decision


def relational_reasoning_reply(message, history=()):
    from .quantity_problem import quantity_problem_reply
    from .revisable_tasks import task_reply
    from .quantity_composition import quantity_composition_reply
    from .quantity_semantics import quantity_semantic_reply

    return (task_reply(message, history) or _integrated_reply(message, history) or order_deduction_reply(message, history)
            or binary_deduction_reply(message, history) or quantity_problem_reply(message)
            or quantity_composition_reply(message)
            or quantity_semantic_reply(message))
