from dataclasses import replace
from random import Random
import sqlite3
from unittest.mock import Mock

import pytest

from allma_model.core.learning_insights import response_origin
from allma_model.experience_lab import procedure_experiment as lab
from allma_model.experience_lab.procedure_chat import automatic_procedure_reply
from allma_model.experience_lab.procedure_match import match_plan
from allma_model.experience_lab.procedures import Procedure
from tests.regression.test_exact_text_core import core


ITALIAN = ('Ho 35 unità. Aggiungo 38 unità. Aggiungo il 20% del totale iniziale. '
           'Se dopo due passaggi il saldo è inferiore a 80, aggiungo il 15% del saldo. Quante unità restano?')
ENGLISH = ('I start with 35 tokens. I add 38 tokens. I add 20% of the initial total. '
           'If the balance is below 80, I add 15% of the balance. How many tokens are left?')
SPANISH = ('Tengo 35 fichas. Añado 38 fichas. Añado el 20 por ciento del total inicial. '
           'Si el saldo es menor que 80, añado el 15 por ciento del saldo actual. ¿Cuántas fichas quedan?')


def study(store, expected, *, start_only=False):
    class Teacher(Random):
        fixed_choices = iter((expected.fixed, expected.percent, expected.order,
                              expected.comparison, expected.threshold, expected.conditional))

        def choice(self, choices):
            return next(self.fixed_choices)

    proposed = lab.start(store, rng=Teacher(95), conditional=expected.comparison is not None)
    if start_only:
        return proposed
    active = lab.verify(store, proposed)
    assert active['plan'] == expected.document()
    return active


@pytest.mark.parametrize('prompt, language', [(ITALIAN, 'it'), (ENGLISH, 'en'), (SPANISH, 'es')])
def test_learned_procedure_is_identified_without_a_name_and_at_the_exact_boundary(tmp_path, prompt, language):
    plan, values, shape = match_plan(prompt)
    assert shape.language == language and plan.comparison == 'below'
    store = lab.ProcedureStore(tmp_path)
    pending = study(store, plan, start_only=True)
    assert automatic_procedure_reply(prompt, tmp_path) is None
    active = lab.verify(store, pending)
    _, decision = automatic_procedure_reply(prompt, tmp_path)
    assert decision['name'] == active['name'] and decision['activation'] == 'matched'
    assert decision['result']['total'] == '80' and not decision['result']['condition']['applied']
    assert decision['result'] == plan.run(values)


@pytest.mark.parametrize('prompt', [
    ITALIAN.replace('inferiore a 80', 'inferiore a 100'),
    ITALIAN.replace('inferiore a 80', 'almeno 80'),
    ITALIAN.replace('inferiore a 80', 'al massimo 80'),
    ITALIAN.replace('inferiore a 80', 'inferiore a una soglia'),
    ITALIAN.replace('del totale iniziale', 'del saldo attuale'),
    ITALIAN.replace('Aggiungo il 20%', 'Tolgo il 20%'),
    ITALIAN.replace('aggiungo il 15% del saldo', 'aggiungo il 15% del totale iniziale'),
    ITALIAN.replace('aggiungo il 15%', 'non aggiungo il 15%'),
    ITALIAN.replace('aggiungo il 15% del saldo', 'aggiungo il 15% del saldo e sottraggo 4 unità'),
    ITALIAN.replace('il saldo è inferiore', 'il saldo di Marta è inferiore'),
    ITALIAN.replace('Ho 35 unità', 'Ho circa 35 unità'),
    'Traduci questa frase: «' + ITALIAN + '»',
    'Spiega come scegliere una percentuale e riconoscere una soglia.',
])
def test_verified_procedure_never_substitutes_for_incompatible_requests(tmp_path, prompt):
    plan, _, _ = match_plan(ITALIAN)
    study(lab.ProcedureStore(tmp_path), plan)
    assert automatic_procedure_reply(prompt, tmp_path) is None


def test_migration_indexes_only_active_verified_studies_and_preserves_equivalent_independent_proof(tmp_path):
    plan, _, _ = match_plan(ITALIAN)
    store = lab.ProcedureStore(tmp_path)
    first = study(store, plan)
    second = study(store, plan)
    study(store, plan, start_only=True)
    with sqlite3.connect(store.path) as db:
        db.execute('DROP TABLE procedure_routes')
        db.execute('PRAGMA user_version=0')
    assert store.match_verified(plan) == second['name']
    lab.simulate_counterexample(store, second)
    assert store.match_verified(plan) == first['name']
    lab.simulate_counterexample(store, first)
    assert automatic_procedure_reply(ITALIAN, tmp_path) is None


def test_core_uses_the_matching_rule_and_leaves_an_unmatched_turn_to_the_ordinary_solver(core):
    plan, _, _ = match_plan(ITALIAN)
    store = lab.ProcedureStore(core.procedure_store_dir)
    selected = study(store, plan)
    study(store, replace(plan, comparison='at_least'))
    core._llm.generate.side_effect = AssertionError('The local reasoning path must run without a model')
    cid = core.start_conversation('u')
    exact = core.process_message('u', cid, ITALIAN + ' Rispondi solo con un numero.')
    assert exact.content == '80'
    assert exact.metadata['decision']['name'] == selected['name']
    assert exact.metadata['decision']['activation'] == 'matched'
    assert response_origin(exact.metadata)['label'] == 'Procedura appresa'
    ordinary = core.process_message('u', cid, ITALIAN.replace('inferiore a 80', 'inferiore a 100'))
    assert ordinary.metadata['decision']['source'] != 'learned_procedure'
    core._llm.generate.assert_not_called()


def test_unrelated_input_does_not_read_the_procedure_archive(tmp_path, monkeypatch):
    lookup = Mock(side_effect=AssertionError('The input has no quantitative signature'))
    monkeypatch.setattr(lab.ProcedureStore, 'match_verified', lookup)
    assert automatic_procedure_reply('Mi racconti una storia?', tmp_path) is None
    lookup.assert_not_called()
