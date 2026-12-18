"""Compare learning a conditional procedure with and without a learned prefix."""

from collections import Counter
from fractions import Fraction
from hashlib import sha256
from itertools import count
from pathlib import Path
from random import Random, SystemRandom
from statistics import median
from time import perf_counter_ns
from uuid import uuid4

from . import procedure_experiment as experiment, procedures
from .procedures import ComposedProcedure, Inputs, Observation, Procedure, THRESHOLDS


AMBIGUOUS_SCENARIOS = ('ambiguous_condition', 'ambiguous_partial', 'ambiguous_conflict')
ALTERNATIVE_SCENARIOS = ('changed_condition', 'conflicting_confirmation', *AMBIGUOUS_SCENARIOS)


def _learn(formation, validation, options=None):
    counts = {'hypotheses': 0, 'evaluations': 0}
    result = procedures.verify(formation, validation, options=options, counts=counts)
    return result, counts


def _benchmark(flat, composed, repeats):
    paths = (flat, composed)
    # Warm both paths before alternating the order of timed pairs.
    results = [run() for run in paths]
    timings = [[], []]
    for pair in range(repeats):
        for index in ((0, 1) if pair % 2 == 0 else (1, 0)):
            start = perf_counter_ns()
            paths[index]()
            timings[index].append(perf_counter_ns() - start)
    return tuple((result, {**counts, 'samples_ns': times, 'median_ns': median(times)})
                 for (result, counts), times in zip(results, timings))


def _evidence(name, teacher, rng):
    formation_inputs = (experiment._draw_values(rng, 200, amount=0, conditional_rate=0),
                        experiment._draw_values(rng, 400, rate=0, conditional_rate=0))
    validation_inputs = (experiment._draw_values(rng, 700, conditional_rate=11),
                         *(Inputs(value, 0, 0, 10) for value in (THRESHOLDS[0] - 1, *THRESHOLDS)))
    formation = tuple(experiment._observe(name, 'formation', index, teacher, values)
                      for index, values in enumerate(formation_inputs, 1))
    validation = tuple(experiment._observe(name, 'validation', index, teacher, values, checkpoint=index == 1)
                       for index, values in enumerate(validation_inputs, 1))
    return formation, validation


def _holdout(prefix, name, revision, teacher, flat, composed, rng):
    standalone = Procedure(**flat) if flat else None
    dependent = (ComposedProcedure(name, revision, prefix, composed['comparison'], composed['threshold'],
                                   composed['conditional']) if composed else None)
    values = (*experiment._conditional_inputs(teacher),
              *(experiment._draw_values(rng, 1100 + 200 * i, conditional_rate=rng.randrange(1, 101))
                for i in range(20)))
    rows = []
    for trial in values:
        middle, expected = experiment._oracle(teacher, trial)
        _, balance = experiment._unguarded(teacher, trial)
        takes_branch = (balance < teacher['threshold']) == (teacher['comparison'] == 'below')
        correct = (expected, middle, balance, takes_branch)
        outcomes = {}
        for label, method in (('flat', standalone), ('composed', dependent)):
            result = method.run(trial) if method else None
            measured = (Fraction(result['total']), Fraction(result['intermediate']),
                        Fraction(result['condition']['balance']), result['condition']['applied']) if result else None
            outcomes[label] = {'total': result['total'] if result else None, 'correct': measured == correct}
        rows.append({'values': trial.document(), 'expected': str(expected), 'balance': str(balance),
                     'condition_applied': takes_branch, **outcomes})
    return rows


def run_comparison(store, *, rng=None, repeats=21):
    rng = rng if rng is not None else SystemRandom()
    source_start = perf_counter_ns()
    source = experiment.verify(store, experiment.start(store, rng=rng, automatic=False))
    source_ns = perf_counter_ns() - source_start
    source_name, revision = source['name'], source['revision']
    prefix = store.verified_prefix(store.lookup(source_name), revision)
    if prefix is None:
        raise ValueError('Aster non ha superato la verifica')

    name = 'Orion-' + uuid4().hex[:8].upper()
    teacher = {**store.evaluator(source_name)['plan'], **dict(zip(
        ('comparison', 'threshold', 'conditional'), rng.choice(tuple(procedures.condition_options()))))}
    formation, validation = _evidence(name, teacher, rng)

    def learn_composed():
        options = (ComposedProcedure(source_name, revision, prefix, *guard) for guard in procedures.condition_options())
        return _learn(formation, validation, options)

    (flat, flat_metrics), (composed, composed_metrics) = _benchmark(
        lambda: _learn(formation, validation), learn_composed, repeats)
    plan = composed['selected']
    holdout = _holdout(prefix, source_name, revision, teacher, flat['selected'], plan, rng)
    verified = bool(plan and all(row['composed']['correct'] for row in holdout))
    comparison = {'flat': {**flat_metrics, 'verification': flat},
                  'composed': composed_metrics, 'holdout': holdout, 'source_training_ns': source_ns}
    digest = sha256(bytes.fromhex(experiment._learner_digest()) + Path(__file__).read_bytes()).hexdigest()
    snapshot = {'schema': 1, 'name': name, 'family': 'composition',
                'status': 'active' if verified else 'verification_failed',
                'revision': int(verified), 'plan': plan if verified else None, 'learner_sha256': digest,
                'source': {'name': source_name, 'revision': revision}, 'comparison': comparison,
                'formation': [row.document() for row in formation], 'validation': [row.document() for row in validation],
                'candidates': [trial['plan'] for trial in composed['trials']], 'verification': composed}
    return store.save(snapshot, evaluator={'plan': teacher})


def suspend_source(store, snapshot):
    if snapshot.get('family') != 'composition' or store.display(snapshot)['status'] != 'active':
        raise ValueError('Serve una composizione attiva')
    source = store.lookup(snapshot['plan']['dependency']['name'])
    experiment.simulate_counterexample(store, source)
    return store.display(snapshot)


def _correct_aster(store, source, rng):
    event = source['review']['confirmed']['evidence']
    counterexample = Observation.read(event)
    if source['status'] != 'suspended' or not counterexample.verified:
        raise ValueError('Serve un controesempio verificato su Aster')
    # The synthetic evaluator changes behaviour. The learner receives the
    # counterexample and fresh observations, just as it did in the first study.
    old_teacher = store.evaluator(source['name'])['plan']
    changed = {**old_teacher, 'percent': 'subtract' if old_teacher['percent'] == 'add' else 'add'}
    revision = source['revision'] + 1
    tag = f"{source['name']}:r{revision}"
    formation_values = (experiment._draw_values(rng, 7000 * revision, amount=0),
                        experiment._draw_values(rng, 7000 * revision + 300, rate=0))
    validation_values = (experiment._draw_values(rng, 7000 * revision + 600),
                         experiment._draw_values(rng, 7000 * revision + 900))
    formation = tuple(experiment._observe(tag, 'formation', i, changed, values)
                      for i, values in enumerate(formation_values, 1))
    validation = tuple(experiment._observe(tag, 'validation', i, changed, values, checkpoint=True)
                       for i, values in enumerate(validation_values, 1))
    checked = procedures.verify(formation, validation)
    selected = checked['selected']
    if not selected or not counterexample.matches(Procedure(**selected)):
        raise ValueError('Le nuove prove non confermano la correzione di Aster')
    correction = {'from_revision': source['revision'], 'plan': source['plan'], 'validation': source['validation'],
                  'counterexample': event}
    updated = {**source, 'status': 'active', 'revision': revision, 'plan': selected,
               'formation': [row.document() for row in formation], 'validation': [row.document() for row in validation],
               'verification': checked, 'corrections': [*source.get('corrections', []), correction]}
    return updated, {'seed': rng.getrandbits(64), 'plan': changed}


def _revalidation_cases(snapshot, teacher, rng, *, previous=()):
    seen = {Inputs(**row['values']) for row in [*snapshot['formation'], *snapshot['validation'],
                                              *snapshot['comparison']['holdout']]}
    seen.update(row.values for row in previous)
    for row in experiment._conditional_inputs(teacher):
        for rate in range(31, 101):
            variant = Inputs(row.initial, row.amount, row.rate, rate)
            if variant not in seen:
                seen.add(variant)
                yield variant
                break
    for index in range(4):
        lower = (9000 if previous else 6000) + 300 * index
        values = experiment._draw_values(rng, lower, conditional_rate=21 + index)
        if values not in seen:
            yield values


def _observed_case(tag, i, teacher, values):
    row = experiment._observe(tag, 'validation', i, teacher, values, checkpoint=True)
    _, balance = experiment._unguarded(teacher, values)
    applies = (balance < teacher['threshold']) == (teacher['comparison'] == 'below')
    return row, str(balance), applies


def _revalidation_evidence(snapshot, revision, teacher, rng, *, previous=(), ambiguous=False):
    stage = ':alternativa' if previous else ''
    tag = f"{snapshot['name']}:r{revision}{stage}"
    values = (Inputs(initial, 0, 0, 31) for initial in (40, 41, 42, 43, 180, 181, 182, 183)) if ambiguous else (
        _revalidation_cases(snapshot, teacher, rng, previous=previous))
    return tuple(_observed_case(tag, i, teacher, trial) for i, trial in enumerate(values, 1))


def _prediction(result):
    if result is None:
        return None
    return result['total'], result['intermediate'], result['condition']['balance'], result['condition']['applied']


def _measure(candidate, evidence):
    cases = []
    for row, balance, applies in evidence:
        predicted = candidate.run(row.values)
        correct = _prediction(predicted) == (row.total, row.intermediate, balance, applies)
        cases.append({'evidence': row.document(), 'expected_balance': balance, 'expected_branch': applies,
                      'predicted': predicted, 'correct': correct})
    return cases


def _passes(cases):
    values = {Inputs(**case['evidence']['values']) for case in cases}
    refs = {case['evidence']['reference'] for case in cases}
    return (len(cases) == len(values) == len(refs) == 8
            and {case['expected_branch'] for case in cases} == {False, True}
            and all(case['correct'] and case['evidence']['verified'] for case in cases))


def _distinguishing_case(candidates, used, *, rate=None):
    # Zero changes make the balance equal to the initial quantity for every
    # Aster. One case below all thresholds plus each exact threshold separates
    # strict and inclusive branches, and a nonzero rate separates their effects.
    best = None
    for balance in (THRESHOLDS[0] - 1, *THRESHOLDS):
        rates = range(1, 101) if rate is None else (rate,)
        values = next((trial for percent in rates if (trial := Inputs(balance, 0, 0, percent)) not in used), None)
        if values is None:
            continue
        predictions = [_prediction(candidate.run(values)) for candidate in candidates]
        sizes = Counter(predictions)
        if len(sizes) < 2:
            continue
        # Minimize the number that can survive the least informative outcome.
        rank = max(sizes.values()), -len(sizes)
        if best is None or rank < best[0]:
            best = rank, values, predictions
    return (best[1], best[2]) if best else None


def _alternative_search(original, discovery, confirmation, *, observe=None, known=(), holdout=()):
    # Candidate selection can request observations, but it never sees the
    # confirmation set, even when that set disproves the chosen alternative.
    old_condition = (original.comparison, original.threshold, original.conditional)
    hypotheses = [ComposedProcedure(original.source, original.revision, original.prefix, *guard)
                  for guard in procedures.condition_options() if guard != old_condition]
    compatible = [candidate for candidate in hypotheses if _passes(_measure(candidate, discovery))]
    survivors = compatible
    used = set(holdout) | {row.values for row in known} | {row.values for row, _, _ in discovery}
    references = {row.reference for row in known} | {row.reference for row, _, _ in discovery}
    observed = [row for row, _, _ in discovery]
    steps = []
    while observe is not None and len(survivors) > 1:
        proposal = _distinguishing_case(survivors, used)
        if proposal is None:
            break
        values, predictions = proposal
        evidence = observe(values)
        step = {'values': values.document(), 'before': len(survivors), 'after': len(survivors),
                'predictions': [{'total': result[0], 'branch': result[3], 'candidates': size}
                                for result, size in Counter(predictions).items() if result is not None],
                'evidence': None}
        steps.append(step)
        if evidence is None:
            break
        row, balance, applies = evidence
        if not row.verified or row.phase != 'validation' or row.reference in references or row.values != values:
            break
        used.add(row.values)
        references.add(row.reference)
        observed.append(row)
        actual = (row.total, row.intermediate, balance, applies)
        survivors = [candidate for candidate, prediction in zip(survivors, predictions) if prediction == actual]
        step.update(after=len(survivors), evidence=row.document())
    report = {'hypotheses': len(hypotheses), 'compatible': [method.document() for method in compatible],
              'remaining': [method.document() for method in survivors], 'distinguishing': steps}
    if len(survivors) != 1:
        return None, {**report, 'status': 'ambiguous' if survivors else 'no_match', 'cases': []}
    candidate, = survivors
    fresh = confirmation(tuple(observed))
    if (references & {row.reference for row, _, _ in fresh}
            or used & {row.values for row, _, _ in fresh}):
        return None, {**report, 'status': 'not_independent', 'cases': []}
    cases = _measure(candidate, fresh)
    passed = _passes(cases)
    return candidate if passed else None, {**report, 'status': 'verified' if passed else 'refuted', 'cases': cases}


def correct_and_revalidate(store, snapshot, *, changed_outcomes, alternative_scenario=None, rng=None):
    if alternative_scenario is not None and (not changed_outcomes or alternative_scenario not in ALTERNATIVE_SCENARIOS):
        raise ValueError('Scenario alternativo non disponibile')
    if snapshot.get('family') != 'composition' or store.display(snapshot)['status'] != 'blocked_dependency':
        raise ValueError('Serve una composizione bloccata dalla sospensione di Aster')
    rng = rng if rng is not None else SystemRandom()
    old_plan = snapshot['plan']
    source = store.lookup(old_plan['dependency']['name'])
    if not source or source['status'] != 'suspended':
        raise ValueError('Aster deve essere sospeso per poter simulare la sua correzione')
    aster, aster_evaluator = _correct_aster(store, source, rng)
    prefix = store.verified_prefix(aster, aster['revision'])
    candidate = ComposedProcedure(aster['name'], aster['revision'], prefix, old_plan['comparison'],
                                  old_plan['threshold'], old_plan['conditional'])
    revision = snapshot['revision'] + 1
    teacher = store.evaluator(snapshot['name'])['plan']
    if changed_outcomes:
        teacher = {**teacher, **aster_evaluator['plan']}
    if alternative_scenario in ALTERNATIVE_SCENARIOS:
        teacher = {**teacher, 'comparison': 'at_least' if teacher['comparison'] == 'below' else 'below'}
    discovery = _revalidation_evidence(snapshot, revision, teacher, rng, ambiguous=alternative_scenario in AMBIGUOUS_SCENARIOS)
    cases = _measure(candidate, discovery)
    passed = _passes(cases)
    selected, verified_cases = (candidate, cases) if passed else (None, ())
    alternative = None
    if not passed:
        confirmation_teacher = teacher
        if alternative_scenario in ('conflicting_confirmation', 'ambiguous_conflict'):
            confirmation_teacher = {**teacher, 'conditional': 'subtract' if teacher['conditional'] == 'add' else 'add'}
        sequence = count(1)

        def distinguish(values):
            index = next(sequence)
            if alternative_scenario == 'ambiguous_partial' and index > 1:
                return None
            return _observed_case(f"{snapshot['name']}:r{revision}:distinzione", index, teacher, values)

        def confirmation(observed):
            return _revalidation_evidence(snapshot, revision, confirmation_teacher, rng, previous=observed)

        known = [Observation.read(row) for row in [*snapshot['formation'], *snapshot['validation']]]
        holdout = (Inputs(**row['values']) for row in snapshot['comparison']['holdout'])
        selected, alternative = _alternative_search(candidate, discovery, confirmation, observe=distinguish,
                                                    known=known, holdout=holdout)
        verified_cases = alternative['cases']
    previous = {'revision': snapshot['revision'], 'dependency': old_plan['dependency'], 'validation': snapshot['validation']}
    report = {'status': 'verified' if passed else 'refuted', 'candidate': candidate.document(), 'cases': cases,
              'previous': previous, 'aster_revision': aster['revision'], 'aster_counterexample': aster['corrections'][-1]['counterexample']}
    if alternative is not None:
        report['alternative'] = alternative
    updated = {**snapshot, 'status': 'active' if selected else 'blocked_revalidation', 'revision': revision,
               'revalidation': report}
    if selected:
        document = selected.document()
        updated.update(plan=document, source=document['dependency'], validation=[case['evidence'] for case in verified_cases],
                       verification={'status': 'verified', 'selected': document,
                                     'trials': [{'plan': document, 'counterexamples': []}]})
    return store.save_revalidation(updated, snapshot, aster, source, aster_evaluator=aster_evaluator,
                                   orion_evaluator={'plan': teacher} if selected else None)
