"""Fit two-step quantity procedures from verified observations."""

from dataclasses import asdict, dataclass, replace
from fractions import Fraction
from itertools import product

from allma_model.utils.quantity_sequence import QuantitySequence, _apply_step, solve_sequence
from allma_model.utils.reasoning_workspace import ReasoningWorkspace, Relation


_OPERATIONS = ('add', 'subtract')
_ORDERS = ('rate_first', 'fixed_then_initial', 'fixed_then_current')
THRESHOLDS = (60, 80, 100, 120)
_COMPARISONS = ('below', 'at_least')


@dataclass(frozen=True)
class Inputs:
    initial: int
    amount: int
    rate: int
    conditional_rate: int | None = None

    def __post_init__(self):
        if any(type(value) is not int or not 0 <= value <= limit for value, limit in (
            (self.initial, 1_000_000), (self.amount, 1_000_000), (self.rate, 100),
        )):
            raise ValueError('Valori fuori dal dominio dell’esperimento')
        if self.conditional_rate is not None and (
            type(self.conditional_rate) is not int or not 0 <= self.conditional_rate <= 100
        ):
            raise ValueError('Percentuale condizionale fuori dal dominio')

    def document(self):
        return {key: value for key, value in asdict(self).items() if value is not None}


@dataclass(frozen=True)
class Procedure:
    fixed: str
    percent: str
    order: str
    comparison: str | None = None
    threshold: int | None = None
    conditional: str | None = None

    def __post_init__(self):
        if self.fixed not in _OPERATIONS or self.percent not in _OPERATIONS or self.order not in _ORDERS:
            raise ValueError('Procedura sconosciuta')
        condition = (self.comparison, self.threshold, self.conditional)
        if any(value is not None for value in condition) and (
            self.comparison not in _COMPARISONS or type(self.threshold) is not int
            or self.threshold not in THRESHOLDS or self.conditional not in _OPERATIONS
        ):
            raise ValueError('Condizione fuori dal dominio dell’esperimento')

    def document(self):
        return {key: value for key, value in asdict(self).items() if value is not None}

    def run(self, values):
        if (self.comparison is None) != (values.conditional_rate is None):
            return None
        relations = [Relation('quantity_total', 'balance_0', Fraction(values.initial), 'Quantità iniziale',
                              precision='exact', target='unità', basis='laboratory_input')]
        timing = ('percent', 'fixed') if self.order == 'rate_first' else ('fixed', 'percent')
        for index, step in enumerate(timing, 1):
            prior, next_balance = f'balance_{index - 1}', f'balance_{index}'
            if step == 'fixed':
                relations.append(Relation(self.fixed, prior, Fraction(values.amount), 'Variazione fissa',
                                          target=next_balance, precision='exact', basis='learned_procedure'))
            else:
                base = 'current' if self.order == 'fixed_then_current' else 'initial'
                relations.extend((
                    Relation(f'percent_{self.percent}', prior, Fraction(values.rate), 'Variazione percentuale',
                             target=next_balance, precision='exact', basis='learned_procedure'),
                    Relation('percentage_base', next_balance, base, 'Base della percentuale',
                             basis='learned_procedure'),
                ))
        problem = QuantitySequence(ReasoningWorkspace(tuple(relations)), 'it', 'unità', number_only=True)
        _, outcome, _, details = solve_sequence(problem)
        if outcome != 'entailed':
            return None
        result = {'total': details['solution'], 'intermediate': details['steps'][0]['output'][0],
                  'steps': details['steps']}
        if self.comparison is None:
            return result
        return apply_condition(result, values.conditional_rate, self.comparison, self.threshold, self.conditional)


def apply_condition(result, rate, comparison, threshold, operation):
    balance = Fraction(result['total'])
    applied = (balance < threshold) == (comparison == 'below')
    result['condition'] = {'balance': str(balance), 'comparison': comparison,
                           'threshold': threshold, 'applied': applied}
    step = Relation('percent_' + operation, 'balance_2', Fraction(rate), 'Variazione condizionale',
                    target='balance_3', precision='exact', basis='learned_procedure')
    current = (balance, balance)
    change, output = _apply_step(step, current, current) if applied else ((Fraction(0),) * 2, current)
    result['total'] = str(output[0])
    result['steps'].append({'operation': operation, 'operand': str(step.value), 'basis': 'current',
                            'executed': applied, 'input': list(map(str, current)), 'change': list(map(str, change)),
                            'reference': list(map(str, current)), 'output': list(map(str, output))})
    return result


def condition_options():
    return product(_COMPARISONS, THRESHOLDS, _OPERATIONS)


@dataclass(frozen=True)
class ComposedProcedure:
    source: str
    revision: int
    prefix: Procedure
    comparison: str
    threshold: int
    conditional: str

    def __post_init__(self):
        if self.prefix.comparison is not None or (self.comparison, self.threshold, self.conditional) not in condition_options():
            raise ValueError('Composizione fuori dal dominio dell’esperimento')

    def document(self):
        return {'dependency': {'name': self.source, 'revision': self.revision},
                'comparison': self.comparison, 'threshold': self.threshold, 'conditional': self.conditional}

    def routing_plan(self):
        return replace(self.prefix, comparison=self.comparison, threshold=self.threshold, conditional=self.conditional)

    def run(self, values):
        if values.conditional_rate is None:
            return None
        result = self.prefix.run(Inputs(values.initial, values.amount, values.rate))
        if result is None:
            return None
        return apply_condition(result, values.conditional_rate, self.comparison, self.threshold, self.conditional)


@dataclass(frozen=True)
class Observation:
    reference: str
    phase: str
    values: Inputs
    total: str
    intermediate: str | None = None
    verified: bool = True

    def __post_init__(self):
        if self.phase not in ('formation', 'validation', 'review') or not isinstance(self.reference, str):
            raise ValueError('Provenienza non valida')
        if not self.reference or len(self.reference) > 160 or type(self.verified) is not bool:
            raise ValueError('Riscontro non valido')
        if not isinstance(self.values, Inputs):
            raise ValueError('Dati del riscontro non validi')
        for value in (self.total, self.intermediate):
            if value is not None and (not isinstance(value, str) or len(value) > 32 or str(Fraction(value)) != value):
                raise ValueError('Usa un valore esatto nel riscontro')
        if self.total is None:
            raise ValueError('Risultato del riscontro mancante')

    def matches(self, plan):
        outcome = plan.run(self.values)
        return bool(outcome and outcome['total'] == self.total and (
            self.intermediate is None or outcome['intermediate'] == self.intermediate
        ))

    @classmethod
    def read(cls, record):
        return cls(**{**record, 'values': Inputs(**record['values'])})

    def document(self):
        return {**asdict(self), 'values': self.values.document()}


def _check_evidence(rows, phase, previous=()):
    refs = {row.reference for row in previous}
    values = {row.values for row in previous}
    for row in rows:
        if row.phase != phase or row.verified is not True:
            raise ValueError('Servono osservazioni verificate nella fase corretta')
        if row.reference in refs or row.values in values:
            raise ValueError('Un riscontro già visto non vale come nuova prova')
        refs.add(row.reference)
        values.add(row.values)


def hypotheses(conditional):
    guards = tuple(condition_options()) if conditional else ((None, None, None),)
    return (Procedure(fixed, percent, order, *guard)
            for fixed, percent, order, guard in product(_OPERATIONS, _OPERATIONS, _ORDERS, guards))


def propose(formation, *, options=None, counts=None):
    _check_evidence(formation, 'formation')
    if len(formation) < 2:
        return ()
    family = {row.values.conditional_rate is not None for row in formation}
    if len(family) != 1:
        raise ValueError('Usa esempi della stessa famiglia')
    plans = hypotheses(True in family) if options is None else options
    accepted = []
    for plan in plans:
        if counts is not None:
            counts['hypotheses'] += 1
        if all(_matches(row, plan, counts) for row in formation):
            accepted.append(plan)
    return tuple(accepted)


def _matches(row, plan, counts):
    if counts is not None:
        counts['evaluations'] += 1
    return row.matches(plan)


def design_check(candidates, values):
    outcomes = [plan.run(values) for plan in candidates]
    endpoints = {outcome['total'] for outcome in outcomes if outcome}
    paths = {(outcome['intermediate'], outcome['total']) for outcome in outcomes if outcome}
    return {'values': values.document(), 'measure_intermediate': len(paths) > len(endpoints),
            'distinct_results': len(endpoints), 'distinct_paths': len(paths)}


def verify(formation, validation, *, options=None, counts=None):
    candidates = propose(formation, options=options, counts=counts)
    _check_evidence(validation, 'validation', formation)
    trials = [
        {'plan': plan.document(), 'counterexamples': [row.reference for row in validation if not _matches(row, plan, counts)]}
        for plan in candidates
    ]
    survivors = [row['plan'] for row in trials if not row['counterexamples']]
    status = 'refuted' if not survivors else 'ambiguous'
    if len(validation) < 2:
        status = 'insufficient'
    elif len(survivors) == 1:
        status = 'verified'
    return {'status': status, 'trials': trials, 'selected': survivors[0] if status == 'verified' else None}


def review(snapshot, observation):
    if snapshot['status'] != 'active' or observation.phase != 'review':
        return {'status': 'unavailable'}
    if not observation.verified:
        return {'status': 'pending_verification'}
    prior = tuple(Observation.read(row) for row in [*snapshot['formation'], *snapshot['validation']])
    _check_evidence((observation,), 'review', prior)
    plan = Procedure(**snapshot['plan'])
    prediction = plan.run(observation.values)
    return {'status': 'confirmed' if observation.matches(plan) else 'suspended',
            'prediction': prediction, 'evidence': observation.document()}
