"""Verify same/different relations between explicitly two-state entities."""

from collections import defaultdict, deque
from dataclasses import dataclass, replace
import re

from .reasoning_workspace import ReasoningWorkspace, Relation


_MAX_LENGTH = 8192
_MAX_PREMISES = 127
_NAME = r"[^\W_][\w’-]{0,47}"


@dataclass(frozen=True)
class Language:
    scope: str
    switch: str
    paired: str
    relation: str
    state: str
    which: str
    status: str
    letter: str
    different: tuple[str, ...]
    states: tuple[str, str]
    state_forms: tuple[str, str]
    unknown: str
    conflict: str
    evidence: str
    matches: str
    no_match: str


_LANGUAGES = (
    Language(
        scope=r'(?:gli )?interruttori(?: logici)? possono essere (?:soltanto |solo )?accesi o spenti',
        switch=r'(?:due |gli )?interruttori(?: logici)? ',
        paired=r'{a} e {b} sono (?:divers[ei]|uguali)',
        relation=r'{a} è (?P<op>divers[oa] da|uguale a) {b}',
        state=r'{a} è {state}',
        which=r'quale (?:tra|fra) {a} e {b} è {state}',
        status=r'qual è lo stato di {a}',
        letter=r'(?:scrivi|rispondi con) (?:solo |soltanto )?la lettera',
        different=('diversi', 'diverse', 'diverso da', 'diversa da'),
        states=('spento', 'acceso'),
        state_forms=('spent[oa]', 'acces[oa]'),
        unknown='Con queste premesse lo stato di {names} resta indeterminato. Sono possibili {examples}.',
        conflict='Queste premesse sono incompatibili. {premises}.',
        evidence='Le premesse determinano questa catena. {chain}.',
        matches='Lo stato richiesto vale per {names}.',
        no_match='Nessuno dei due ha lo stato richiesto.',
    ),
    Language(
        scope=r'(?:the )?(?:logic )?switches can (?:only )?be on or off',
        switch=r'(?:two |the )?(?:logic )?switches ',
        paired=r'{a} and {b} are (?:different|the same|equal)',
        relation=r'{a} is (?P<op>different from|equal to|the same as) {b}',
        state=r'{a} is {state}',
        which=r'which of {a} and {b} is {state}',
        status=r'what is the state of {a}',
        letter=r'(?:write|give|answer with) (?:only )?the letter',
        different=('different', 'different from'),
        states=('off', 'on'),
        state_forms=('off', 'on'),
        unknown='The premises leave the states of {names} undetermined. Possible states include {examples}.',
        conflict='These premises are incompatible. {premises}.',
        evidence='The premises determine this chain. {chain}.',
        matches='The requested state applies to {names}.',
        no_match='Neither switch has the requested state.',
    ),
    Language(
        scope=r'(?:los )?interruptores(?: lógicos)? (?:solo |sólo )?pueden estar encendidos o apagados',
        switch=r'(?:dos |los )?interruptores(?: lógicos)? ',
        paired=r'{a} y {b} son (?:distint[oa]s|diferentes|iguales)',
        relation=r'{a} es (?P<op>distint[oa] de|diferente de|igual a) {b}',
        state=r'{a} está {state}',
        which=r'cuál de {a} y {b} está {state}',
        status=r'cuál es el estado de {a}',
        letter=r'(?:escribe|responde con) (?:solo |sólo )?la letra',
        different=('distintos', 'distintas', 'diferentes', 'distinto de', 'distinta de', 'diferente de'),
        states=('apagado', 'encendido'),
        state_forms=('apagad[oa]', 'encendid[oa]'),
        unknown='Las premisas dejan indeterminado el estado de {names}. Son posibles {examples}.',
        conflict='Estas premisas son incompatibles. {premises}.',
        evidence='Las premisas determinan esta cadena. {chain}.',
        matches='El estado solicitado corresponde a {names}.',
        no_match='Ninguno de los dos tiene el estado solicitado.',
    ),
)


@dataclass(frozen=True)
class Problem:
    language: Language
    scope: str
    premises: tuple[Relation, ...]
    names: tuple[str, ...]
    requested_state: bool | None
    query: str
    letter_only: bool


def _match(pattern, text, language):
    return re.fullmatch(pattern.format(a=rf'(?P<a>{_NAME})', b=rf'(?P<b>{_NAME})',
                                       state=rf"(?P<state>{'|'.join(language.state_forms)})"), text, re.I)


def _premise(text, language):
    if match := _match(language.state, text, language):
        return Relation('state', match['a'], bool(re.fullmatch(language.state_forms[1], match['state'], re.I)), text)
    if match := _match(language.relation, text, language):
        return Relation('different_state' if match['op'].casefold() in language.different else 'same_state',
                        match['a'], match['b'], text)
    if match := _match(language.paired, text, language):
        return Relation('different_state' if text.casefold().endswith(language.different) else 'same_state',
                        match['a'], match['b'], text)
    return None


def _parse(message):
    parts = message.strip().split('?')
    if len(parts) != 2:
        return None
    request, suffix = parts
    clauses = [piece.strip() for piece in re.split(r'[.;\r\n]+', request) if piece.strip()]
    if not 2 <= len(clauses) <= _MAX_PREMISES + 2:
        return None
    query = clauses.pop().removeprefix('¿')
    suffix = suffix.strip().rstrip('.!')
    for language in _LANGUAGES:
        if suffix and not re.fullmatch(language.letter, suffix, re.I):
            continue
        if match := _match(language.which, query, language):
            names = (match['a'], match['b'])
            if names[0].casefold() == names[1].casefold():
                return None
            requested = bool(re.fullmatch(language.state_forms[1], match['state'], re.I))
        elif not suffix and (match := _match(language.status, query, language)):
            names, requested = (match['a'],), None
        else:
            continue
        if suffix and any(len(name) != 1 or not name.isalpha() for name in names):
            return None

        # The binary domain comes either from a declaration or from an explicit
        # switch label on the first premise. Bare comparisons can be open-domain.
        scope = clauses[0]
        if re.fullmatch(language.scope, scope, re.I):
            texts = clauses[1:]
        elif switch := re.match(language.switch, scope, re.I):
            scope = switch[0]
            texts = [clauses[0][len(scope):], *clauses[1:]]
        else:
            continue
        premises = tuple(_premise(text, language) for text in texts)
        if premises and all(premises) and len(premises) <= _MAX_PREMISES:
            return Problem(language, scope, premises, names, requested, query + '?' + (' ' + suffix if suffix else ''), bool(suffix))
    return None


def _correction(message, history):
    match = re.fullmatch(r'(?:in realtà|anzi|actually|en realidad)[,:]?\s+(.+?)\.?', message.strip(), re.I)
    if not match or not history or history[-1].role != 'assistant':
        return None
    decision = (history[-1].metadata or {}).get('decision') or {}
    request = decision.get('binary_request')
    if decision.get('source') != 'binary_relations' or not isinstance(request, str) or len(request) > _MAX_LENGTH:
        return None
    previous = _parse(request)
    if previous is None or not (revised := _premise(match[1], previous.language)):
        return None
    indices = [i for i, premise in enumerate(previous.premises) if set(state_nodes(premise)) == set(state_nodes(revised))]
    if len(indices) != 1:
        return None
    index = indices[0]
    return replace(previous, premises=previous.premises[:index] + (revised,) + previous.premises[index + 1:])


def state_nodes(relation):
    return relation.subject.casefold(), relation.value.casefold() if isinstance(relation.value, str) else None


# A state equality is safe even for an open domain. Its negation can only
# select the other state when the task declares the two-state domain.
_EXPLICIT_EQUALITY = {
    'it': ('{a} (?:ha lo stesso stato di|ha il medesimo stato di|si trova nello stesso stato di) {b}',
           '{a} e {b} condividono lo stesso stato', '{a} condivide lo stesso stato con {b}'),
    'en': ('{a} (?:has the same state as|is in the same state as|shares the same state as|shares the same state with) {b}',
           '{a} and {b} share the same state'),
    'es': ('{a} (?:tiene el mismo estado que|está en el mismo estado que) {b}',
           '{a} y {b} comparten el mismo estado'),
}
STATE_LANGUAGES = dict(zip(_EXPLICIT_EQUALITY, _LANGUAGES))
_EXPLICIT_DIFFERENCE = {
    'it': ('{a} ha uno stato diverso da {b}', '{a} e {b} hanno stati diversi'),
    'en': ('{a} has a different state from {b}', '{a} and {b} have different states'),
    'es': ('{a} tiene un estado distinto del de {b}', '{a} y {b} tienen estados distintos'),
}
_STATE_DOMAINS = {
    'it': r'gli (?:unici )?stati possibili sono acceso e spento',
    'en': r'the (?:only )?possible states are on and off',
    'es': r'los (?:únicos )?estados posibles son encendido y apagado',
}


def declares_binary_states(text, code):
    return bool(re.fullmatch(STATE_LANGUAGES[code].scope, text, re.I)
                or re.fullmatch(_STATE_DOMAINS[code], text, re.I))


def parse_state_clause(text, code, binary_domain=False, preserve_unspecified=False):
    language = STATE_LANGUAGES[code]
    for pattern in _EXPLICIT_EQUALITY[code]:
        if match := _match(pattern, text, language):
            return Relation('same_state', match['a'], match['b'], text)
    if binary_domain or preserve_unspecified:
        for pattern in _EXPLICIT_DIFFERENCE[code]:
            if match := _match(pattern, text, language):
                return Relation('different_state', match['a'], match['b'], text)
    relation = _premise(text, language)
    if relation and preserve_unspecified and relation.kind in ('same_state', 'different_state'):
        # A domain for a property does not establish that a bare comparison
        # between entities refers to that property.
        return replace(relation, kind='different' if relation.kind == 'different_state' else 'same')
    return relation if relation and (binary_domain or relation.kind == 'state') else None


def _graph(premises):
    # None is a fixed off-state node. An anchored component has absolute
    # states; every unanchored, consistent component can be flipped.
    edges = defaultdict(list, {None: []})
    for premise in premises:
        a, b = state_nodes(premise)
        edges[a].append((b, premise))
        edges[b].append((a, premise))
    return edges


def state_path(node, parents):
    path = []
    while parents[node]:
        parent, premise = parents[node]
        path.append((node, premise))
        node = parent
    return path[::-1]


def solve_states(premises):
    edges = _graph(premises)
    values, parents = {}, {}
    grounded = set()
    for root in edges:
        if root in values:
            continue
        queue = deque([root])
        values[root], parents[root] = False, None
        while queue:
            node = queue.popleft()
            if root is None:
                grounded.add(node)
            for neighbor, premise in edges[node]:
                value = values[node] ^ (premise.kind == 'different_state'
                                        or premise.kind == 'state' and premise.value is True)
                if neighbor not in values:
                    values[neighbor], parents[neighbor] = value, (node, premise)
                    queue.append(neighbor)
                elif values[neighbor] != value:
                    a, b = state_path(node, parents), state_path(neighbor, parents)
                    common = 0
                    while common < min(len(a), len(b)) and a[common] == b[common]:
                        common += 1
                    return values, grounded, parents, [*(p for _, p in a[common:] + b[common:]), premise]
    return values, grounded, parents, []


def binary_deduction_reply(message, history=()):
    if len(message) > _MAX_LENGTH:
        return None
    problem = _parse(message)
    request = message.strip()
    if problem is None:
        problem = _correction(message, history)
        if problem is None:
            return None
        body = '. '.join(p.text for p in problem.premises)
        request = (problem.scope + body if problem.scope.endswith(' ') else problem.scope + '. ' + body)
        request += '. ' + problem.query
        if len(request) > _MAX_LENGTH:
            return None
    language = problem.language
    values, grounded, parents, conflict = solve_states(problem.premises)
    names = {name.casefold(): name for name in problem.names}
    for premise in problem.premises:
        for name in (premise.subject, premise.value):
            if isinstance(name, str):
                names.setdefault(name.casefold(), name)
    targets = tuple(name.casefold() for name in problem.names)
    unknown = [names[node] for node in targets if node not in grounded]
    result = {}
    proof = []
    alternatives = []
    if conflict:
        outcome, proof = 'inconsistent', conflict
        answer = language.conflict.format(premises='. '.join(p.text for p in proof))
    elif unknown:
        outcome = 'undetermined'
        # Flipping all unanchored components preserves every premise.
        alternatives = [{names[node]: language.states[values.get(node, False) ^ (flip and node not in grounded)]
                         for node in targets} for flip in (False, True)]
        examples = ' / '.join(', '.join(f'{name} {state}' for name, state in option.items())
                              for option in alternatives)
        answer = language.unknown.format(names=', '.join(unknown), examples=examples)
    else:
        outcome = 'entailed'
        selected = [node for node in targets if problem.requested_state is None or values[node] == problem.requested_state]
        for node in targets:
            path = state_path(node, parents)
            proof.extend(p for _, p in path)
            result[names[node]] = language.states[values[node]]
        if problem.letter_only and len(selected) == 1:
            answer = names[selected[0]]
        elif not selected:
            answer = language.no_match
        else:
            chains = [' → '.join(f'{names[n]} {language.states[values[n]]}'
                                  for n, _ in state_path(node, parents)) for node in selected]
            answer = language.evidence.format(chain=' / '.join(chains))
            if len(selected) > 1:
                answer = language.matches.format(names=', '.join(names[node] for node in selected)) + ' ' + answer
    proof = list(dict.fromkeys(proof))
    decision = {
        'choice': 'reason', 'status': 'host_required', 'source': 'binary_relations',
        'scope': 'stated_premises', 'outcome': outcome, 'binary_request': request,
        'premise_count': len(problem.premises), 'states': result,
        'proof': [p.text for p in proof],
        'workspace': ReasoningWorkspace(problem.premises).trace(proof),
    }
    if alternatives:
        decision['valid_states'] = alternatives
    return (answer, 'verified_deduction', decision['proof']), decision
