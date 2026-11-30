"""Answer fully specified strict-order questions from the user's premises."""
from collections import deque
from graphlib import CycleError, TopologicalSorter
import re


# The entire message must fit the grammar. Dropping an unparsed premise
# could turn a conditional or hypothetical statement into an asserted fact.
_ITEM = r"[^\W_][\w’-]{0,47}"
_LANGUAGES = (
    ('it', 'precede|viene prima di', 'segue|viene dopo', '', 'Sì', 'No',
     'Le premesse contengono un ciclo', 'Le premesse non stabiliscono questo ordine.'),
    ('en', 'precedes|comes before', 'follows|comes after', 'does', 'Yes', 'No',
     'The premises contain a cycle', 'The premises do not establish this order.'),
    ('es', 'precede a|va antes de', 'sigue a|va después de', '', 'Sí', 'No',
     'Las premisas contienen un ciclo', 'Las premisas no determinan este orden.'),
)


def _path(edges, start, target):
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


def _updated_problem(message, history):
    """A single revised premise can update the immediately preceding order task."""
    if not history or history[-1].role != 'assistant':
        return None
    decision = (history[-1].metadata or {}).get('decision') or {}
    if decision.get('source') != 'strict_order':
        return None
    request = decision.get('order_request')
    if not isinstance(request, str) or len(request) > 8192:
        return None
    parts = re.split(r'[.;\n]+', request)
    new = re.sub(r'^(?:in realtà|anzi|actually|en realidad)[,:]?\s+', '',
                 message.strip().rstrip('.'), flags=re.I)
    for _, before, after, *_ in _LANGUAGES:
        pattern = rf'({_ITEM})\s+({before}|{after})\s+({_ITEM})'
        update = re.fullmatch(pattern, new, re.I)
        if not update:
            continue
        left, _, right = update.groups()
        # Replace only a premise concerning exactly these two entities.
        found = [i for i, text in enumerate(parts[:-1])
                 if (m := re.fullmatch(pattern, text.strip(), re.I))
                 and {m[1].casefold(), m[3].casefold()} == {left.casefold(), right.casefold()}]
        if len(found) == 1:
            parts[found[0]] = new
            return '. '.join(part.strip() for part in parts)
    return None


def order_deduction_reply(message, history=()):
    if len(message) > 8192:
        return None
    if not message.rstrip().endswith('?'):
        message = _updated_problem(message, history)
    if not message or len(message) > 8192:
        return None
    statements = re.split(r'[.;\n]+', message.strip()[:-1])
    if not 2 <= len(statements) <= 128:
        return None
    question = statements.pop().strip().removeprefix('¿')
    for _, before, after, auxiliary, yes, no, cycle, unknown in _LANGUAGES:
        pattern = rf'({_ITEM})\s+({before}|{after})\s+({_ITEM})'
        query = question
        if auxiliary and query.casefold().startswith(auxiliary + ' '):
            verb = re.fullmatch(rf'does\s+({_ITEM})\s+(precede|follow|come)(\s+.+)', query, re.I)
            if not verb:
                continue
            query = f'{verb[1]} {verb[2]}s{verb[3]}'
        target = re.fullmatch(pattern, query, re.I)
        if not target:
            continue
        edges, names = {}, {}
        def endpoints(match):
            left, relation, right = match.groups()
            for name in (left, right):
                names.setdefault(name.casefold(), name)
            a, b = left.casefold(), right.casefold()
            return (b, a) if re.fullmatch(after, relation, re.I) else (a, b)
        for statement in statements:
            premise = re.fullmatch(pattern, statement.strip(), re.I)
            if not premise:
                return None
            a, b = endpoints(premise)
            edges.setdefault(a, []).append(b)
        a, b = endpoints(target)
        # TopologicalSorter takes predecessors. Reversing all edges preserves
        # cycles; reverse its witness to show the user's original direction.
        try:
            TopologicalSorter(edges).prepare()
        except CycleError as error:
            witness = list(reversed(error.args[1]))
            answer = cycle + ': ' + ' → '.join(names[n] for n in witness) + '.'
            outcome = 'inconsistent'
        else:
            forward = _path(edges, a, b)
            reverse = _path(edges, b, a) if not forward else []
            if a == b:
                answer, outcome = no + '.', 'irreflexive'
            elif forward or reverse:
                answer = (yes if forward else no) + '. ' + ' → '.join(names[n] for n in forward or reverse) + '.'
                outcome = 'entailed' if forward else 'refuted'
            else:
                answer, outcome = unknown, 'undetermined'
        decision = {
            'choice': 'reason', 'status': 'host_required', 'source': 'strict_order',
            'scope': 'stated_premises', 'outcome': outcome,
            'premise_count': len(statements), 'order_request': message.strip(),
        }
        return (answer, 'verified_deduction', []), decision
    return None
