"""Learn rules over observable attributes and measurements in ordinary chat."""

from fractions import Fraction
from hashlib import sha256
from itertools import combinations, product
import re
import sqlite3
from uuid import uuid4

from . import rules
from .competences import _rule
from .procedure_experiment import ProcedureStore
from .procedure_learning_chat import _CANCEL, _NUMBER, _RESUME, _display, _number


_WORD = r'[a-zàèéìòóù]{1,28}'
_START = re.compile(rf'impara quando (un|una) ({_WORD}) è ({_WORD})'
                    r'(?: con soglie da (-?[0-9]{1,6}) a (-?[0-9]{1,6}))?\s*[.:]\s*(.+)', re.I | re.S)
_CASE = re.compile(rf'(?:un|una) ({_WORD}) (.+?) (non )?è ({_WORD})([?])?', re.I)
_ATTRIBUTE = re.compile(rf'(non )?({_WORD})', re.I)
_MEASUREMENT = re.compile(rf'({_WORD}) (-?{_NUMBER})', re.I)
_YES_NO = re.compile(r'(sì|si|no)[.!]?', re.I)
_UNKNOWN = re.compile(r'(?:non (?:lo )?so|solo esempi)[.!]?', re.I)
_DEFAULT_BOUNDS = (0, 200)
_COMPOSITION_WIDTH = 20


def _name(owner, subject, target):
    scope = '\0'.join((owner, subject, target)).encode()
    return 'Regola-' + sha256(scope).hexdigest()[:24]


def _values(text):
    text, _, measurements = text.casefold().partition(' con ')
    values = {}
    for label in re.split(r'\s*,\s*|\s+e\s+', text.casefold()):
        part = _ATTRIBUTE.fullmatch(label)
        if part is None or part[2] in values:
            return None
        values[part[2]] = part[1] is None
    fields = []
    if measurements:
        for expression in re.split(r'\s*,\s+(?=[a-z])|\s+e\s+(?:con\s+)?', measurements):
            match = _MEASUREMENT.fullmatch(expression)
            if not match or match[1] in values:
                return None
            field, raw = match.groups()
            fields.append(field)
            value = _number(raw)
            values[field] = int(value) if value.denominator == 1 else str(value)
        if len(fields) > 2:
            return None
    return values, tuple(sorted(fields))


def _measurements(state):
    return tuple(state.get('measurements') or ([state['measure']] if state.get('measure') else ()))


def _fields(state):
    return [*state['attributes'], *_measurements(state)]


def _message(text, state=None):
    decision = {'source': 'qualitative_learning'}
    if state is not None:
        decision.update(session=state['id'], question=state.get('question'), phase=state['phase'])
    return (text, 'deduction_clarification', []), decision


def _observation(state, attributes, outcome):
    index = len(state['observed']) + len(state['confirmation']) + 1
    return {'attributes': attributes, 'outcome': outcome, 'source': 'user_report',
            'reference': f"chat:{state['id']}:qualitativa:{index}"}


def _examples(start, owner, conversation):
    article, subject, target, lower, upper, text = start.groups()
    article, subject, target = article.lower(), subject.lower(), target.lower()
    scope = _name(owner, subject, target)
    state = {'kind': 'qualitative', 'id': uuid4().hex, 'name': scope, 'conversation': conversation,
             'article': article, 'subject': subject, 'target': target, 'observed': [], 'confirmation': [],
             'queue': [], 'phase': 'distinguish', 'question': None}
    samples = [part.strip() for part in re.split(r';|\.(?![0-9])', text) if part.strip()]
    if len(samples) != 2:
        return None
    for sentence in samples:
        case = _CASE.fullmatch(sentence)
        if not case or case[5] or (case[1].lower(), case[4].lower()) != (subject, target):
            return None
        parsed = _values(case[2])
        if parsed is None:
            return None
        values, measurements = parsed
        attributes = sorted(values.keys() - set(measurements))
        if (not (1 <= len(attributes) <= 3 if measurements else 4 <= len(attributes) <= 5)
                or {subject, target} & values.keys() or (lower is not None and not measurements)):
            return None
        if state['observed'] and (_measurements(state), state['attributes']) != (measurements, attributes):
            return None
        state['attributes'] = attributes
        if measurements:
            bounds = (int(lower), int(upper)) if lower is not None else _DEFAULT_BOUNDS
            limit = _COMPOSITION_WIDTH if len(measurements) == 2 else _DEFAULT_BOUNDS[1]
            if not 0 <= bounds[1] - bounds[0] <= limit:
                return None
            state.update(measurements=list(measurements), bounds=list(bounds))
        state['observed'].append(_observation(state, values, case[3] is None))
    first, second = state['observed']
    if first['outcome'] is second['outcome'] or first['attributes'] == second['attributes']:
        return None
    boundaries = range(state['bounds'][0], state['bounds'][1] + 1) if measurements else ()
    state['candidates'] = [rule.document() for rule in rules._rules(
                               state['attributes'], measurements=measurements, boundaries=boundaries,
                               intervals=bool(measurements and len(boundaries) <= _COMPOSITION_WIDTH + 1),
                               compose=True)
                           if all(rule.matches(row['attributes']) is row['outcome'] for row in state['observed'])]
    return state


def _threshold_checks(state, candidate, seen):
    all_terms = candidate.operator == 'all'
    baseline = dict.fromkeys(state['attributes'], False)
    for name, required in candidate.conditions:
        baseline[name] = required if all_terms else not required
    guards = {name: [guard for guard in candidate.thresholds if guard.field == name] for name in _measurements(state)}
    names = _fields(state)
    # Change one predicate at a time from a case that proves their joint effect.
    # Each offset uses fresh measurements on both sides of any relevant cut.
    for step in range(1, len(seen) + 2):
        offset = Fraction(49 + step, 100) if len(seen) < 49 else Fraction(step, 1000)
        changes = [(name, not baseline[name]) for name, _ in candidate.conditions]
        for field, local in guards.items():
            if len(local) == 2:
                low, high = sorted(guard.boundary for guard in local)
                baseline[field] = str(low + offset)
                changes.extend(((field, str(low - offset)), (field, str(high + offset))))
            elif local:
                guard, = local
                delta = offset if guard.at_least == all_terms else -offset
                baseline[field] = str(guard.boundary + delta)
                changes.append((field, str(guard.boundary - delta)))
            else:
                baseline[field] = str(state['bounds'][0] + offset)
        checks = [dict(baseline), *({**baseline, name: value} for name, value in changes)]
        if all(tuple(values[name] for name in names) not in seen for values in checks):
            return checks
    return []


def _group_checks(state, candidate, seen, preferred=()):
    names = _fields(state)
    predicates = dict(candidate.predicates)
    measurements = _measurements(state)
    if measurements:
        # Use the same exact measurements in a witness pair except for the
        # predicate under test. Choose an offset absent from the formation rows.
        for step in range(1, len(seen) + 2):
            offset = Fraction(49 + step, 100) if len(seen) < 49 else Fraction(step, 10000)
            domains = {field: (False, True) if field in predicates else (False,) for field in state['attributes']}
            for field in measurements:
                guard = predicates.get(field)
                domains[field] = ((str(guard.boundary - offset), str(guard.boundary + offset)) if guard is not None
                                  else (str(state['bounds'][0] + offset),))
            vectors = list(product(*(domains[field] for field in names)))
            if not seen.intersection(vectors):
                break
    else:
        vectors = list(product((False, True), repeat=len(names)))
    outcomes = {vector: candidate.matches(dict(zip(names, vector))) for vector in vectors}
    checks = {}
    for field in predicates:
        index = names.index(field)
        pairs = [(left, right) for left, right in combinations(vectors, 2)
                 if left[index] != right[index] and left[:index] == right[:index]
                 and left[index + 1:] == right[index + 1:] and outcomes[left] != outcomes[right]]
        selected = min(pairs, key=lambda pair: (sum(vector in seen for vector in pair),
                                                 sum(vector not in preferred for vector in pair),
                                                 sum(vector not in checks for vector in pair)))
        checks.update((vector, dict(zip(names, vector))) for vector in selected if vector not in seen)
    return list(checks.values())


def _challenge_report(state, candidate, names, seen, groups, count):
    """Test the user's relevance hint against rules that still fit the examples."""
    rivals = [rule for rule in rules._rules(names, compose=True)
              if rule != candidate and all(rule.matches(row['attributes']) is row['outcome']
                                           for row in state['observed'])]
    alternatives = list(rivals)
    for outcome, checks in groups.items():
        rivals = [rule for rule in rivals if all(rule.matches(v) is outcome for v in checks)]
    # Keep any mandatory group checks. Within the remaining quota favour
    # fresh cases on which the discarded hypotheses would disagree.
    while rivals:
        best, gain = None, 0
        for vector in product((False, True), repeat=len(names)):
            if vector in seen:
                continue
            values = dict(zip(names, vector))
            predicted = candidate.matches(values)
            if len(groups[predicted]) >= count:
                continue
            difference = sum(rule.matches(values) != predicted for rule in rivals)
            if difference > gain:
                best, gain = (vector, values, predicted), difference
        if not best:
            break
        vector, values, predicted = best
        groups[predicted].append(values)
        seen.add(vector)
        rivals = [rule for rule in rivals if rule.matches(values) == predicted]
    if not rivals:
        return True

    # A group witness can fill the last slot for one outcome. Try a different
    # witness set with the same quota and the same preference for fresh pairs.
    observed = {rules._vector(row, names) for row in state['observed']}
    fresh = {v: dict(zip(names, v)) for v in product((False, True), repeat=len(names)) if v not in observed}
    positive = [v for v in fresh if candidate.matches(fresh[v])]
    negative = [v for v in fresh if v not in positive]
    for yes, no in product(combinations(positive, count), combinations(negative, count)):
        if any(all(rule.matches(fresh[v]) for v in yes) and not any(rule.matches(fresh[v]) for v in no)
               for rule in alternatives):
            continue
        selected = set(yes + no)
        if candidate.groups:
            required = _group_checks(state, candidate, observed, selected)
            if any(tuple(row[k] for k in names) not in selected for row in required):
                continue
        groups[True] = [fresh[v] for v in yes]
        groups[False] = [fresh[v] for v in no]
        seen.clear()
        seen.update(observed | selected)
        return True
    return False


def _confirmation_cases(state, candidate):
    names = _fields(state)
    seen = {rules._vector(row, names) for row in state['observed']}
    groups = {False: [], True: []}
    measurements = _measurements(state)
    if candidate.groups:
        checks = _group_checks(state, candidate, seen)
    elif candidate.thresholds:
        checks = _threshold_checks(state, candidate, seen)
        if not checks:
            return []
    else:
        checks = []
    for values in checks:
        groups[candidate.matches(values)].append(values)
        seen.add(tuple(values[name] for name in names))
    domains = [(False, True)] * len(state['attributes'])
    if measurements:
        lower, upper = state['bounds']
        anchors = {lower - 2, lower - 1, upper, upper + 1, upper + 2}
        anchors.update(guard.boundary for _, guard in candidate.predicates if isinstance(guard, rules.Threshold))
        domains.extend([sorted(anchors)] * len(measurements))
    count = rules.MIN_PER_OUTCOME
    if state.get('relevance') and not measurements and len(names) == 4:
        if not _challenge_report(state, candidate, names, seen, groups, count):
            return []
    for vector in product(*domains):
        if vector in seen:
            continue
        values = dict(zip(names, vector))
        group = groups[candidate.matches(values)]
        if len(group) < count:
            group.append(values)
        if min(map(len, groups.values())) >= count:
            break
    if measurements and min(map(len, groups.values())) < count:
        # A narrow interval can have no unused integer example inside it.
        # Obtain the remaining confirmations at distinct exact decimal values.
        extra = _group_checks(state, candidate, seen) if candidate.groups else (
            _threshold_checks(state, candidate, seen) if candidate.thresholds else [])
        for values in extra:
            group = groups[candidate.matches(values)]
            if len(group) < count:
                group.append(values)
    if min(map(len, groups.values())) < count:
        return []
    return groups[True] + groups[False]


def _prompt(state):
    if state['phase'] == 'relevance':
        return (f"Restano {len(state['candidates'])} ipotesi. A parità degli altri dati, "
                f"cambiare solo «{state['field']}» può mai cambiare l’esito «{state['target']}»? "
                "Rispondi sì, no o «non so» per continuare con esempi.")
    values = state['values']
    attributes = ', '.join(name if values[name] else 'non ' + name for name in state['attributes'])
    if measurements := _measurements(state):
        attributes += ' con ' + ' e '.join(f'{name} {_display(values[name])}' for name in measurements)
    question = f"{state['article'].capitalize()} {state['subject']} {attributes} è {state['target']}? Rispondi sì o no."
    if state['phase'] == 'distinguish':
        return f"Restano {len(state['candidates'])} ipotesi. {question}"
    return f"Conferma {len(state['confirmation']) + 1}/{len(state['queue'])}. {question}"


def _next(state):
    candidates = [_rule(document) for document in state['candidates']]
    if not candidates:
        state.update(phase='refuted', question=None)
        return 'I riscontri escludono tutte le ipotesi considerate. La regola resta inattiva.'
    if len(candidates) > 1:
        domains = None
        if measurements := _measurements(state):
            lower, upper = state['bounds']
            domains = [(False, True)] * len(state['attributes']) + [range(lower - 1, upper + 1)] * len(measurements)
        # Qualitative cases have a finite set of distinct vectors. Numerical
        # confirmation can sample new exact decimals outside the query grid.
        reserve = rules.MIN_PER_OUTCOME if not measurements else 0
        cases = rules._discriminating_cases(candidates, state['observed'], _fields(state), domains,
                                            reserve_per_outcome=reserve,
                                            allow_relevance=not state.get('examples_only'))
        if not cases:
            state.update(phase='incomplete', question=None)
            return 'Restano più ipotesi compatibili. La regola resta inattiva.'
        if isinstance(cases[0], str):
            state.pop('values', None)
            state.update(phase='relevance', question=uuid4().hex, field=cases[0])
        else:
            state.update(phase='distinguish', question=uuid4().hex, values=cases[0])
        return _prompt(state)
    lead = ''
    if not state['queue']:
        state['queue'] = _confirmation_cases(state, candidates[0])
        if not state['queue']:
            state.update(phase='incomplete', question=None)
            return 'Resta un’ipotesi. Servono ancora casi nuovi con entrambi gli esiti per confermarla.'
        lead = 'Resta una sola ipotesi. La verifico su casi nuovi prima di usarla. '
    state.update(phase='confirm', question=uuid4().hex, values=state['queue'][len(state['confirmation'])])
    return lead + _prompt(state)


def _apply(store, case, owner, message, conversation):
    subject, target = case[1].lower(), case[4].lower()
    name = _name(owner, subject, target)
    entry = store.lookup(name, owner=owner)
    if not entry or entry['status'] != 'active':
        state = store.dialogue(owner) if not entry else None
        if (state and state.get('kind') == 'qualitative' and state.get('name') == name
                and state.get('conversation') == conversation):
            if state['phase'] == 'confirm':
                remaining = len(state['queue']) - len(state['confirmation'])
                missing = 'manca una conferma' if remaining == 1 else f'mancano {remaining} conferme'
                return _message(f'Per applicare la regola {missing}. Scrivi «Riprendi la verifica» per continuare.')
            if state['phase'] == 'refuted':
                return _message('Un esempio ha smentito la regola. Per ora non posso usarla.')
            if state['phase'] == 'incomplete':
                return _message('I dati raccolti non bastano per confermare la regola. Per ora resta inattiva.')
        return None
    parsed = _values(case[2])
    if not parsed or parsed[1] != _measurements(entry) or parsed[0].keys() != set(_fields(entry)):
        details = ', '.join(entry['attributes'])
        if measurements := _measurements(entry):
            details += ' e il valore esatto di ' + ' e '.join(f'«{name}»' for name in measurements)
        return _message('Per applicare la regola indica questi dati: ' + details + '.')
    values, _ = parsed
    rule = _rule(entry['plan'])
    outcome = rule.matches(values)
    answer = f"{'Sì' if outcome else 'No'}, in questo caso {entry['article']} {subject} {'è' if outcome else 'non è'} {target}."
    decision = {'source': 'qualitative_rule', 'rule': entry['plan'], 'expression': rule.expression(), 'outcome': outcome,
                'premises': [message, *(row['reference'] for row in entry['validation'])]}
    return (answer, 'verified_deduction', [message]), decision


def _respond(text, history, store, owner, conversation):
    start = _START.fullmatch(text)
    case = _CASE.fullmatch(text) if text.endswith('?') else None
    if case and case[5] and not case[3]:
        return _apply(store, case, owner, text, conversation)
    resume = _RESUME.fullmatch(text)
    cancel = _CANCEL.fullmatch(text)
    answer = _YES_NO.fullmatch(text)
    metadata = history[-1].metadata if history and history[-1].role == 'assistant' else None
    recent = (metadata or {}).get('decision') or {}
    skip = recent.get('phase') == 'relevance' and _UNKNOWN.fullmatch(text)
    if not (start or (resume and not resume[1]) or cancel
            or ((answer or skip) and recent.get('source') == 'qualitative_learning')):
        return None
    previous = store.dialogue(owner)
    pending = previous and previous.get('question') is not None
    if start:
        if pending:
            return _message('Hai già una verifica in corso. Scrivi «Riprendi la verifica» per continuarla.')
        state = _examples(start, owner, conversation)
        if state is None:
            return _message('Dammi un esempio positivo e uno negativo con gli stessi dati espliciti. '
                            'Usa quattro o cinque attributi, oppure da uno a tre attributi con una o due misure esatte. '
                            'Con due misure, indica «con soglie da … a …» con estremi distanti al massimo 20.')
        if store.lookup(state['name'], owner=owner):
            return _message(f"Hai già una regola confermata per il caso «{state['subject']}» e l’esito «{state['target']}».")
        reply = _next(state)
    elif not pending or previous.get('kind') != 'qualitative':
        return None
    elif resume:
        state = {**previous, 'conversation': conversation}
        reply = 'Riprendo la verifica salvata. ' + _prompt(state)
    elif cancel and previous['conversation'] == conversation:
        state = {**previous, 'phase': 'cancelled', 'question': None}
        reply = 'Ho interrotto la verifica. La regola resta inattiva.'
    elif ((answer or skip) and previous['conversation'] == conversation and recent.get('session') == previous['id']
          and recent.get('question') == previous['question']):
        if previous['phase'] != 'relevance':
            if not answer:
                return None
            return _accept(answer[1].casefold() != 'no', store, owner, previous)
        state = dict(previous)
        field = state.pop('field')
        if skip:
            state['examples_only'] = True
        else:
            relevant = answer[1].casefold() != 'no'
            evidence = {'field': field, 'relevant': relevant, 'source': 'user_report',
                        'reference': f"chat:{state['id']}:relevance:{field}"}
            state['relevance'] = [*state.get('relevance', []), evidence]
            state['candidates'] = [doc for doc in state['candidates']
                                   if any(key == field for key, _ in _rule(doc).predicates) is relevant]
        reply = _next(state)
    else:
        return None
    store.save_dialogue(owner, state, previous)
    return _message(reply, state)


def _accept(outcome, store, owner, previous):
    state = dict(previous)
    row = _observation(state, state['values'], outcome)
    study = None
    if state['phase'] == 'distinguish':
        state['observed'] = [*state['observed'], row]
        state['candidates'] = [document for document in state['candidates']
                               if _rule(document).matches(row['attributes']) is outcome]
        reply = _next(state)
    else:
        state['confirmation'] = [*state['confirmation'], row]
        document, = state['candidates']
        if _rule(document).matches(row['attributes']) is not outcome:
            state.update(phase='refuted', question=None)
            reply = 'Questo caso contraddice l’ipotesi. La regola resta inattiva.'
        elif len(state['confirmation']) < len(state['queue']):
            reply = _next(state)
        elif not _independent_confirmation(state, _rule(document)):
            state.update(phase='incomplete', question=None)
            reply = 'Servono almeno due nuovi riscontri positivi e due negativi. La regola resta inattiva.'
        else:
            state.update(phase='verified', question=None)
            study = {key: state[key] for key in ('name', 'article', 'subject', 'target', 'attributes')}
            if state.get('relevance'):
                study['relevance'] = state['relevance']
            if measurements := _measurements(state):
                study.update(measurements=list(measurements), bounds=state['bounds'])
            study.update(schema=1, revision=1, family='qualitative_chat', automatic=False, owner=owner,
                         status='active', plan=document, validation=state['confirmation'], formation=state['observed'],
                         verification={'status': 'verified', 'selected': document})
            reply = 'Tutti i nuovi riscontri coincidono. Ho attivato la regola per i prossimi casi.'
    store.save_dialogue(owner, state, previous, study=study)
    return _message(reply, state)


def _independent_confirmation(state, rule):
    fields = _fields(state)
    seen = {rules._vector(row, fields) for row in state['observed']}
    for row in state['confirmation']:
        vector = rules._vector(row, fields)
        if vector in seen or rule.matches(row['attributes']) is not row['outcome']:
            return False
        seen.add(vector)
    return rules._enough(state['confirmation'])


def qualitative_reply(message, history, directory, owner, conversation):
    if len(message) > 800:
        return None
    try:
        return _respond(message.strip(), history, ProcedureStore(directory), owner, conversation)
    except (OSError, sqlite3.Error, ValueError):
        return _message('Non riesco ad aggiornare la verifica. Puoi riaprirla con «Riprendi la verifica».')
