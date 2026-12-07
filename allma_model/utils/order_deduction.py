"""Derive strict orders from explicit, conversation-scoped premises."""

from collections import deque
from dataclasses import dataclass, replace
from graphlib import CycleError, TopologicalSorter
import re

from .reasoning_workspace import ReasoningWorkspace, Relation


_MAX_LENGTH = 8192
_MAX_STATEMENTS = 128
_ITEM = r"[^\W_][\w’-]{0,47}"
_SEPARATOR = re.compile(r'[.;\r\n]+')
_SPACES = re.compile(r'[^\S\r\n]+')
_EXAMPLE = re.compile(
    r'in un[ao]? (?:esempio|sequenza|gara|mostra|lista|fila|prova|storia|torneo) '
    r'(?:inventat[oa]|immaginari[oa]|fittizi[oa]|ipotetic[oa]),\s*', re.I,
)
_ENTAILMENT_QUESTION = {
    'it': r"(?:posso sapere|possiamo sapere|si può dedurre|si può concludere)"
          r"(?: da queste sole (?:relazioni|premesse))? (?:se|che) (.+)",
    'en': r"(?:can we (?:tell|infer|conclude)|can i tell)(?: from (?:these|the) premises alone)? (?:if|that) (.+)",
    'es': r"(?:se puede deducir|podemos saber)(?: solo con estas premisas)? (?:si|que) (.+)",
}


@dataclass(frozen=True)
class OrderLanguage:
    before: str
    after: str
    conjunction: str
    label: str
    ordering: str
    numerals: str
    yes: str
    no: str
    cycle: str
    unknown: str
    unique: str
    ambiguous: str
    missing: str


_LANGUAGES = {
    'it': OrderLanguage(
        r'precede|(?:viene |è )?prima di', r'segue|(?:viene |è )?dopo(?: di)?', 'e|ma',
        r'il quadro |il nome |la tappa |il passaggio |(?:il )?(?:vicolo|cancello) ',
        r"(?:(?:ordina|disponi|metti in ordine) (?:i|gli|le) (?:{count} )?"
        r"(?:elementi|nomi|quadri|tappe|passaggi|persone|oggetti)"
        r"(?: nell['’]ordine corretto| in base alle premesse)?"
        r"(?: e (?:spiega perché|indica il vincolo decisivo))?"
        r"|qual è l['’]ordine(?: corretto)?(?: (?:dei|degli|delle) (?:elementi|nomi|quadri|tappe|passaggi|persone|oggetti))?)",
        'due tre quattro cinque sei sette otto nove dieci', 'Sì', 'No',
        'Le premesse contengono un ciclo', 'Le premesse non stabiliscono questo ordine.',
        'L’ordine unico è {sequence}. Ogni freccia corrisponde a una premessa.',
        'Le premesse ammettono più ordini, per esempio {examples}.',
        'Hai chiesto di ordinare {expected} elementi, ma le premesse ne identificano {found}. '
        'Puoi precisare quali elementi devo ordinare?',
    ),
    'en': OrderLanguage(
        'precedes|comes before|is before', 'follows|comes after|is after', 'and|but',
        'the painting |the step ',
        r'(?:(?:order|arrange|put) the (?:{count} )?(?:items|names|paintings|steps|people|objects)'
        r'(?: in (?:the correct )?order| based on the premises)?(?: and explain why)?'
        r'|what is the (?:correct )?order(?: of the (?:items|names|paintings|steps|people|objects))?)',
        'two three four five six seven eight nine ten', 'Yes', 'No',
        'The premises contain a cycle', 'The premises do not establish this order.',
        'The only valid order is {sequence}. Each arrow corresponds to a premise.',
        'The premises allow multiple orders, such as {examples}.',
        'You asked to order {expected} items, but the premises identify {found}. '
        'Which items should I order?',
    ),
    'es': OrderLanguage(
        'precede a|(?:va |está )?antes de', 'sigue a|(?:va |está )?después de', 'y|pero',
        'el cuadro |el paso ',
        r'(?:(?:ordena|coloca) (?:los|las) (?:{count} )?(?:elementos|nombres|cuadros|pasos|personas|objetos)'
        r'(?: en el orden correcto| según las premisas)?(?: y explica por qué)?'
        r'|cuál es el orden(?: correcto)?(?: de (?:los|las) (?:elementos|nombres|cuadros|pasos|personas|objetos))?)',
        'dos tres cuatro cinco seis siete ocho nueve diez', 'Sí', 'No',
        'Las premisas contienen un ciclo', 'Las premisas no determinan este orden.',
        'El único orden válido es {sequence}. Cada flecha corresponde a una premisa.',
        'Las premisas permiten varios órdenes, por ejemplo {examples}.',
        'Has pedido ordenar {expected} elementos, pero las premisas identifican {found}. '
        '¿Qué elementos debo ordenar?',
    ),
}


@dataclass(frozen=True)
class OrderPremise:
    before: str
    after: str
    text: str
    labels: tuple[tuple[str, str], ...]
    statement: str

    @property
    def edge(self):
        return self.before.casefold(), self.after.casefold()

    def relation(self):
        return Relation('precedes', self.before, self.after, self.text, self.statement)


@dataclass(frozen=True)
class OrderProblem:
    language: str
    premises: tuple[OrderPremise, ...]
    question: str
    target: OrderPremise | None = None
    expected_count: int | None = None
    ask_entailment: bool = False


def _parse_premises(statement, language):
    subject = rf'(?P<left_label>{language.label})?(?P<left>{_ITEM})'
    predicate = rf'(?P<verb>{language.before}|{language.after}) (?P<right_label>{language.label})?(?P<right>{_ITEM})'
    full_clause = re.compile(rf'{subject} {predicate}', re.I)
    if marker := re.match(r'^(?:prima|first|primero)[,:]? ', statement, re.I):
        remainder = statement[marker.end():]
        if full_clause.match(remainder):
            statement = remainder
    continuation = re.compile(predicate, re.I)
    connector = re.compile(rf'(?:, ?| )(?:{language.conjunction}) ', re.I)
    relations = []
    left = left_label = ''
    position = 0
    while position < len(statement):
        match = full_clause.match(statement, position)
        if match:
            left = match['left']
            left_label = match['left_label'] or ''
            text = match[0]
        elif left and (match := continuation.match(statement, position)):
            text = f'{left_label}{left} {match[0]}'
        else:
            return ()
        right = match['right']
        a, b = (right, left) if re.fullmatch(language.after, match['verb'], re.I) else (left, right)
        labels = tuple((name.casefold(), label.casefold()) for name, label in
                       ((left, left_label), (right, match['right_label'])) if label)
        relations.append(OrderPremise(a, b, text, labels, statement))
        if match.end() == len(statement):
            return tuple(relations)
        separator = connector.match(statement, match.end())
        if not separator:
            return ()
        position = separator.end()
    return ()


def parse_order_clause(statement, code):
    return _parse_premises(_SPACES.sub(' ', statement), _LANGUAGES[code])


def distinct_order_names(premises):
    labels = {}
    for relation in premises:
        for name, label in relation.labels:
            if labels.setdefault(name, label) != label:
                return False
    return True


def _parse_problem(message):
    text = message.strip()
    if not text or len(text) > _MAX_LENGTH:
        return None
    statements = _SEPARATOR.split(text.rstrip('.!?'))
    if not 2 <= len(statements) <= _MAX_STATEMENTS:
        return None
    question = _SPACES.sub(' ', statements.pop().strip()).removeprefix('¿')
    binary = text.endswith('?')
    for code, language in _LANGUAGES.items():
        numbers = {word: i for i, word in enumerate(language.numerals.split(), 2)}
        order = re.fullmatch(language.ordering.format(count=rf"(?P<count>[0-9]{{1,3}}|{'|'.join(numbers)})"),
                             question, re.I)
        target = None
        count = None
        ask_entailment = False
        if order:
            value = (order['count'] or '').casefold()
            count = int(value) if value.isdigit() else numbers.get(value)
        elif binary:
            query = question
            if entailment := re.fullmatch(_ENTAILMENT_QUESTION[code], query, re.I):
                query = entailment[1]
                ask_entailment = True
            if code == 'en' and query.casefold().startswith('does '):
                verb = re.fullmatch(rf'does ({_ITEM}) (precede|follow|come) (.+)', query, re.I)
                if not verb:
                    continue
                query = f'{verb[1]} {verb[2]}s {verb[3]}'
            match = _parse_premises(query, language)
            if len(match) != 1:
                continue
            target = match[0]
        else:
            continue
        premises = []
        for i, statement in enumerate(statements):
            raw = statement.strip()
            clause = _SPACES.sub(' ', raw)
            if i == 0 and code == 'it':
                clause = _EXAMPLE.sub('', clause, count=1)
            relations = _parse_premises(clause, language)
            if not relations or len(premises) + len(relations) >= _MAX_STATEMENTS:
                break
            premises.extend(replace(relation, statement=raw) for relation in relations)
        else:
            if not distinct_order_names(premises + ([target] if target else [])):
                return None
            return OrderProblem(code, tuple(premises), question, target, count, ask_entailment)
    return None


def _updated_problem(message, history):
    if not history or history[-1].role != 'assistant' or message.rstrip().endswith('?'):
        return None
    decision = (history[-1].metadata or {}).get('decision') or {}
    if decision.get('source') != 'strict_order':
        return None
    request = decision.get('order_request')
    if not isinstance(request, str) or len(request) > _MAX_LENGTH:
        return None
    previous = _parse_problem(request)
    if previous is None:
        return None
    text = re.sub(r'^(?:in realtà|anzi|actually|en realidad)[,:]? ',
                  '', _SPACES.sub(' ', message.strip().rstrip('.')), flags=re.I)
    update = _parse_premises(text, _LANGUAGES[previous.language])
    if len(update) != 1 or not distinct_order_names(previous.premises + update):
        return None
    endpoints = set(update[0].edge)
    matches = [i for i, premise in enumerate(previous.premises) if set(premise.edge) == endpoints]
    if len(matches) != 1:
        return None
    changed = matches[0]
    premises = previous.premises[:changed] + update + previous.premises[changed + 1:]
    return replace(previous, premises=premises)


def order_path(edges, start, target):
    queue = deque([start])
    parent = {start: None}
    while queue:
        node = queue.popleft()
        if node == target:
            path = []
            while node is not None:
                path.append(node)
                node = parent[node]
            return path[::-1]
        for neighbor in edges.get(node, ()):
            if neighbor not in parent:
                parent[neighbor] = node
                queue.append(neighbor)
    return []


def _conclusion(problem, language, edges, names, order):
    if problem.target is not None:
        a, b = problem.target.edge
        if a == b:
            return language.no + '.', 'irreflexive', [], []
        forward = order_path(edges, a, b)
        reverse = order_path(edges, b, a) if not forward else []
        if forward or reverse:
            witness = forward or reverse
            answer = (language.yes if forward else language.no) + '. '
            return answer + ' → '.join(names[n] for n in witness) + '.', (
                'entailed' if forward else 'refuted'), witness, []
        answer = language.no + '. ' + language.unknown if problem.ask_entailment else language.unknown
        return answer, 'undetermined', [], []

    if problem.expected_count is not None and len(names) != problem.expected_count:
        return language.missing.format(expected=problem.expected_count, found=len(names)), 'entity_count_mismatch', [], []

    sequence = [names[n] for n in order]
    alternate = alternate_order(order, edges)
    if alternate:
        examples = [sequence, [names[n] for n in alternate]]
        answer = language.ambiguous.format(examples=' / '.join(' → '.join(example) for example in examples))
        return answer, 'ambiguous_order', [], examples
    return language.unique.format(sequence=' → '.join(sequence)), 'unique_order', order, []


def alternate_order(order, edges):
    # Swapping adjacent nodes preserves a valid order exactly when there is
    # no edge between them. A path through another node requires separation.
    for position, (a, b) in enumerate(zip(order, order[1:])):
        if b not in edges.get(a, ()):
            alternate = list(order)
            alternate[position:position + 2] = [b, a]
            return alternate
    return []


@dataclass
class OrderGraph:
    names: dict
    edges: dict
    evidence: dict
    order: list
    cycle: list


def solve_order(relations, participants=()):
    edges, evidence = {}, {}
    names = {name.casefold(): name for name in participants}
    predecessors = {key: [] for key in names}
    for relation in relations:
        a, b = relation.subject.casefold(), relation.value.casefold()
        names.setdefault(a, relation.subject)
        names.setdefault(b, relation.value)
        edges.setdefault(a, []).append(b)
        evidence.setdefault((a, b), relation)
        predecessors.setdefault(a, [])
        predecessors.setdefault(b, []).append(a)
    try:
        order = list(TopologicalSorter(predecessors).static_order())
    except CycleError as error:
        return OrderGraph(names, edges, evidence, [], error.args[1])
    return OrderGraph(names, edges, evidence, order, [])


def order_deduction_reply(message, history=()):
    if len(message) > _MAX_LENGTH:
        return None
    problem = _parse_problem(message)
    request = message.strip()
    if problem is None:
        problem = _updated_problem(message, history)
        if problem is None:
            return None
        # Keep the query and each revised premise available to the next turn.
        request = '. '.join([*(p.text for p in problem.premises), problem.question + '?'])
        if len(request) > _MAX_LENGTH:
            return None

    language = _LANGUAGES[problem.language]
    workspace = ReasoningWorkspace(tuple(premise.relation() for premise in problem.premises))
    graph = solve_order(workspace.relations)
    alternatives = []
    if graph.cycle:
        witness = graph.cycle
        answer = language.cycle + ': ' + ' → '.join(graph.names[n] for n in witness) + '.'
        outcome = 'inconsistent'
    else:
        answer, outcome, witness, alternatives = _conclusion(problem, language, graph.edges, graph.names, graph.order)
    used = [graph.evidence[a, b] for a, b in zip(witness, witness[1:])]
    proof = [{'before': graph.names[r.subject.casefold()], 'after': graph.names[r.value.casefold()], 'premise': r.text}
             for r in used]
    decision = {
        'choice': 'reason', 'status': 'host_required', 'source': 'strict_order',
        'scope': 'stated_premises', 'outcome': outcome,
        'premise_count': len(problem.premises), 'order_request': request,
        'proof': proof,
        'workspace': workspace.trace(used),
    }
    if alternatives:
        decision['valid_orders'] = alternatives
    return (answer, 'verified_deduction', [step['premise'] for step in proof]), decision
