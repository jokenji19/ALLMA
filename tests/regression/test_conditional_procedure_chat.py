from itertools import product
from random import Random

import pytest

from allma_model.core.learning_insights import response_origin
from allma_model.experience_lab import procedure_experiment as lab
from allma_model.experience_lab.procedures import THRESHOLDS
from allma_model.llm.native_health import backend_status
from allma_model.utils.runtime_storage import PROCEDURE_MODEL_OFF_PROBE, consume_procedure_model_off_probe
from tests.regression.test_exact_text_core import core


def command(name, values, *, omit=None):
    phrases = {'initial': f'a {values["initial"]} unità', 'amount': f'quota fissa {values["amount"]}',
               'rate': f'percentuale {values["rate"]}%',
               'conditional_rate': f'percentuale condizionale {values["conditional_rate"]}%'}
    return f'Applica {name} ' + ', '.join(part for key, part in phrases.items() if key != omit) + '.'


@pytest.mark.parametrize('seed', (2, 19, 41))
def test_fresh_conditional_procedure_has_independent_examples_and_two_branches(tmp_path, seed):
    store = lab.ProcedureStore(tmp_path)
    candidate = lab.start(store, rng=Random(seed), conditional=True)
    assert len(candidate['candidates']) == 48 and candidate['plan'] is None
    active = lab.verify(store, candidate)
    assert active['status'] == 'active' and active['plan'] == store.evaluator(active['name'])['plan']
    assert len(active['validation']) == 7
    reopened = lab.ProcedureStore(tmp_path)
    reuse = lab.reuse(reopened, active)['reuse']['rows']
    assert all(r['prediction'] == r['expected'] and r['empty'] is r['examples_only'] is None for r in reuse)
    assert {r['condition']['applied'] for r in reuse} == {True, False}
    assert reuse[1]['condition']['balance'] == str(active['plan']['threshold'])
    assert reuse[1]['condition']['applied'] is (active['plan']['comparison'] == 'at_least')


def test_each_learnable_condition_has_a_new_input_exactly_on_the_threshold():
    for fixed, percent, order, threshold in product(
        ('add', 'subtract'), ('add', 'subtract'),
        ('rate_first', 'fixed_then_initial', 'fixed_then_current'), THRESHOLDS,
    ):
        plan = dict(fixed=fixed, percent=percent, order=order, threshold=threshold)
        below, at, above, farther = lab._conditional_inputs(plan)
        values = [lab._unguarded(plan, row)[1] for row in (below, at, above, farther)]
        assert values[0] < values[1] == threshold < values[2] < values[3]


def test_normal_core_chat_recalls_by_name_and_never_uses_a_suspended_procedure(core, monkeypatch):
    def forbidden(*_args, **_kwargs):
        pytest.fail('A procedure recall must not ask the evaluator or start a model')

    core._procedure_model_off_probe = True
    core._llm = None
    core._ensure_mobile_llm = forbidden
    store = lab.ProcedureStore(core.procedure_store_dir)
    proposed = lab.start(store, rng=Random(87), conditional=True)
    name = proposed['name']
    chat = core.start_conversation('u')
    planned = core.process_message('u', chat, f'Applica {name}.')
    assert planned.metadata['decision']['outcome'] == 'proposed'
    verified = lab.verify(store, proposed)
    measured = lab.reuse(store, verified)
    row = measured['reuse']['rows'][1]
    with monkeypatch.context() as patch:
        patch.setattr(lab.ProcedureStore, 'evaluator', forbidden)
        question = command(name, row['values'], omit='amount')
        missing = core.process_message('u', chat, question)
        assert missing.metadata['decision']['missing'] == ['amount']
        corrected = core.process_message('u', chat, str(row['values']['amount']))
        decision = corrected.metadata['decision']
        assert decision['result']['total'] == row['expected']
        assert decision['result']['condition'] == row['condition']
        assert decision['inputs'] == [question, str(row['values']['amount'])]
        assert corrected.metadata['generation']['llm_used'] is False
        assert response_origin(corrected.metadata)['label'] == 'Procedura appresa'
        assert len(decision['verification']) == 7

    lab.simulate_counterexample(store, measured)
    rejected = core.process_message('u', core.start_conversation('u'), command(name, row['values']))
    assert rejected.metadata['decision']['outcome'] == 'suspended'
    assert 'sospesa' in rejected.content and rejected.metadata['generation']['llm_used'] is False
    assert backend_status(core)['qwen'] == {'kind': 'not_loaded', 'reason': 'procedure_probe_off'}


def test_model_off_startup_marker_is_debug_only_and_consumed_once(tmp_path):
    marker = tmp_path / PROCEDURE_MODEL_OFF_PROBE
    marker.touch()
    assert not consume_procedure_model_off_probe(tmp_path, debuggable=False)
    assert marker.exists()
    assert consume_procedure_model_off_probe(tmp_path, debuggable=True)
    assert not consume_procedure_model_off_probe(tmp_path, debuggable=True)
