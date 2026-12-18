from dataclasses import replace
from fractions import Fraction
from itertools import product
from pathlib import Path
from random import Random
import shutil
import subprocess

import pytest

from allma_model.experience_lab import procedure_experiment as experiment
from allma_model.experience_lab import procedures
from allma_model.experience_lab.procedures import Inputs, Observation
from allma_model.ui.experience_lab_controller import ExperienceLabController


@pytest.mark.parametrize(('fixed', 'percent', 'order'), product(
    ('add', 'subtract'), ('add', 'subtract'), ('rate_first', 'fixed_then_initial', 'fixed_then_current')
))
def test_each_procedure_is_identified_by_fresh_examples_and_the_first_step(fixed, percent, order):
    teacher = {'fixed': fixed, 'percent': percent, 'order': order}

    def example(number, phase, values, *, reveal_first=False):
        middle, result = experiment._oracle(teacher, values)
        return Observation(f'{phase}-{number}', phase, values, str(result), str(middle) if reveal_first else None)

    formation = (example(1, 'formation', Inputs(133, 0, 25)),
                 example(2, 'formation', Inputs(179, 17, 0)))
    candidates = procedures.propose(formation)
    assert len(candidates) == 3
    suggestion = procedures.design_check(candidates, Inputs(221, 12, 25))
    assert suggestion['distinct_paths'] == 3 and suggestion['distinct_results'] == 2
    assert suggestion['measure_intermediate']
    first = example(3, 'validation', Inputs(221, 12, 25))
    second = example(4, 'validation', Inputs(385, 19, 20))
    # The two procedures that commute cannot be safely distinguished from endpoints alone.
    endpoints = procedures.verify(formation, (first, second))
    assert endpoints['status'] == ('verified' if order == 'fixed_then_current' else 'ambiguous')
    verified = procedures.verify(formation, (example(3, 'validation', first.values, reveal_first=True), second))
    assert verified['selected'] == teacher


def test_validation_rejects_recycled_values_and_unverified_observations(tmp_path):
    store = experiment.ProcedureStore(tmp_path)
    snapshot = experiment.start(store, rng=Random(91))
    formation = tuple(Observation.read(row) for row in snapshot['formation'])
    with pytest.raises(ValueError, match='già visto'):
        procedures.verify(formation, (replace(formation[0], phase='validation', reference='new'),))
    with pytest.raises(ValueError, match='verificate'):
        procedures.verify(formation, (Observation('new', 'validation', Inputs(184, 20, 10), '1', verified=False),))


def test_reopening_uses_only_saved_procedure_and_verified_review_suspends_it(tmp_path, monkeypatch):
    store = experiment.ProcedureStore(tmp_path)
    proposed = experiment.start(store, rng=Random(27))
    name = proposed['name']
    assert store.predict(name, Inputs(285, 23, 18)) == {'status': 'proposed', 'result': None}
    verified = experiment.verify(store, proposed)
    reopened = experiment.ProcedureStore(tmp_path)
    assert reopened.latest() == verified
    values = Inputs(917, 23, 18)
    intermediate, total = experiment._oracle(store.evaluator(name)['plan'], values)
    with monkeypatch.context() as patch:
        def unexpected(*_):
            pytest.fail('Prediction must use only the saved procedure')
        patch.setattr(reopened, 'evaluator', unexpected)
        patch.setattr(procedures, 'propose', unexpected)
        result = reopened.predict(name, values)['result']
        assert Fraction(result['intermediate']) == intermediate and Fraction(result['total']) == total

    checked = experiment.reuse(reopened, verified)
    assert all(r['prediction'] == r['expected'] and r['intermediate'] == r['expected_intermediate']
               and r['empty'] is r['examples_only'] is None for r in checked['reuse']['rows'])
    suspended = experiment.simulate_counterexample(reopened, checked)
    assert suspended['review']['unconfirmed'] == {'status': 'pending_verification'}
    assert suspended['status'] == 'suspended' and suspended['revision'] == 2
    assert suspended['plan'] == verified['plan']
    assert experiment.ProcedureStore(tmp_path).predict(name, values) == {'status': 'suspended', 'result': None}
    with pytest.raises(ValueError, match='cambiato'):
        store.save(verified, proposed)


def test_procedure_actions_keep_the_existing_laboratory_archive_separate(tmp_path):
    controller = ExperienceLabController(tmp_path, lambda _: None)
    assert controller.handle_procedures('experience_procedure_status', {}) == {'study': None}
    proposed = controller.handle_procedures('experience_procedure_run', {})['study']
    assert not (tmp_path / 'latest.json').exists()
    assert 'error' in controller.handle_procedures('experience_procedure_verify', {'name': 'old-round'})
    verified = controller.handle_procedures('experience_procedure_verify', {'name': proposed['name']})['study']
    application = {'name': verified['name'], 'values': {'initial': 281, 'amount': 13, 'rate': 20}}
    assert controller.handle_procedures('experience_procedure_apply', application)['application']['status'] == 'applied'
    assert 'error' in controller.handle_procedures('experience_procedure_apply', {
        **application, 'values': {**application['values'], 'rate': 120},
    })


@pytest.mark.skipif(shutil.which('node') is None, reason='Node.js not installed')
def test_procedure_screen_renders_a_proposal_before_a_plan_exists():
    root = Path(__file__).resolve().parents[2]
    subprocess.run(['node', 'tests/regression/procedure_ui_checks.cjs'], cwd=root, check=True)
