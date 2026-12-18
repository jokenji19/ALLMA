from dataclasses import replace
from fractions import Fraction
from random import Random
import sqlite3

import pytest

from allma_model.experience_lab import procedure_composition as composition, procedures
from allma_model.core.learning_insights import response_origin
from allma_model.experience_lab.procedure_chat import automatic_procedure_reply, procedure_reply
from allma_model.experience_lab.procedure_match import match_plan
from allma_model.experience_lab.procedure_experiment import ProcedureStore, _observe, start, verify
from allma_model.experience_lab.procedures import ComposedProcedure, Inputs
from tests.regression.test_automatic_procedure_chat import ENGLISH, ITALIAN, SPANISH
from tests.regression.test_exact_text_core import core


def learn_example(store, prompt=ITALIAN):
    plan, _, _ = match_plan(prompt)

    class Teacher(Random):
        choices = iter((plan.fixed, plan.percent, plan.order, (plan.comparison, plan.threshold, plan.conditional)))

        def choice(self, choices):
            return next(self.choices)

    return composition.run_comparison(store, rng=Teacher(95), repeats=1)


def test_comparison_reuses_only_verified_revision_and_blocks_chat_after_suspension(tmp_path):
    store = ProcedureStore(tmp_path)
    independent = verify(store, start(store, rng=Random(81)))
    study = composition.run_comparison(store, rng=Random(72), repeats=3)
    flat = study['comparison']['flat']
    composed = study['comparison']['composed']
    assert study['status'] == 'active' and study['plan']['dependency'] == study['source']
    assert (flat['hypotheses'], composed['hypotheses']) == (192, 16)
    assert flat['evaluations'] > composed['evaluations']
    assert len(flat['samples_ns']) == len(composed['samples_ns']) == 3
    holdout = study['comparison']['holdout']
    assert len(holdout) == 24 and all(row['flat']['correct'] and row['composed']['correct'] for row in holdout)
    row = holdout[0]
    values = Inputs(**row['values'])
    prompt = (f"Applica {study['name']} a {values.initial} unità, quota fissa {values.amount}, "
              f"percentuale {values.rate}%, percentuale condizionale {values.conditional_rate}%.")
    _, applied = procedure_reply(prompt, [], tmp_path)
    assert applied['outcome'] == 'applied' and applied['dependency'] == study['source']
    assert applied['result']['total'] == row['expected']

    blocked = composition.suspend_source(store, study)
    assert blocked['status'] == 'blocked_dependency'
    reopened = ProcedureStore(tmp_path)
    assert reopened.lookup(study['source']['name'])['status'] == 'suspended'
    assert reopened.predict(study['name'], values)['result'] is None
    text, decision = procedure_reply(prompt, [], tmp_path)
    assert decision['outcome'] == 'blocked_dependency' and study['source']['name'] in text[0]
    assert reopened.predict(independent['name'], Inputs(400, 40, 15))['status'] == 'applied'


def test_a_new_source_revision_does_not_reactivate_old_orion(tmp_path):
    store = ProcedureStore(tmp_path)
    study = composition.run_comparison(store, rng=Random(37), repeats=1)
    source = store.lookup(study['source']['name'])
    store.save({**source, 'revision': source['revision'] + 1}, source)
    values = Inputs(**study['comparison']['holdout'][0]['values'])
    assert store.predict(study['name'], values)['status'] == 'blocked_dependency'
    with pytest.raises(ValueError, match='revisione di Aster'):
        store.save(study, study)


def test_composed_search_must_reject_an_incompatible_prefix():
    teacher = {'fixed': 'add', 'percent': 'subtract', 'order': 'rate_first',
               'comparison': 'below', 'threshold': 80, 'conditional': 'add'}
    formation, validation = composition._evidence('Orion-check', teacher, Random(0))
    incompatible = procedures.Procedure('subtract', 'subtract', 'rate_first')
    options = (ComposedProcedure('Aster-test', 1, incompatible, *guard) for guard in procedures.condition_options())
    assert procedures.verify(formation, validation, options=options)['status'] == 'refuted'


def test_orion_search_matches_unrestricted_search_across_supported_plans():
    for index, teacher in enumerate(procedures.hypotheses(True)):
        rng = Random(index)
        prefix = procedures.Procedure(teacher.fixed, teacher.percent, teacher.order)
        formation, validation = composition._evidence('Orion-check', teacher.document(), rng)
        flat = procedures.verify(formation, validation)
        composed = procedures.verify(formation, validation, options=(
            ComposedProcedure('Aster-test', 1, prefix, *guard) for guard in procedures.condition_options()))
        assert flat['selected'] == teacher.document()
        assert composed['selected'] == ComposedProcedure(
            'Aster-test', 1, prefix, teacher.comparison, teacher.threshold, teacher.conditional).document()
        holdout = composition._holdout(prefix, 'Aster-test', 1, teacher.document(), flat['selected'],
                                       composed['selected'], rng)
        assert len(holdout) == 24 and all(row['flat']['correct'] and row['composed']['correct'] for row in holdout)


@pytest.mark.parametrize('prompt', [ITALIAN, ENGLISH, SPANISH])
def test_composition_is_applied_from_the_operation_description(tmp_path, prompt):
    study = learn_example(ProcedureStore(tmp_path))
    content, decision = automatic_procedure_reply(prompt, tmp_path)
    assert content[0].startswith(study['name'])
    assert decision['name'] == study['name'] and decision['activation'] == 'matched'
    assert decision['dependency'] == study['source']
    assert decision['result']['total'] == '80' and not decision['result']['condition']['applied']


def test_only_the_exact_composition_applies_through_the_normal_chat(core):
    study = learn_example(ProcedureStore(core.procedure_store_dir))
    core._llm.generate.side_effect = AssertionError('The local reasoning path must run without a model')
    cid = core.start_conversation('u')
    exact = core.process_message('u', cid, ITALIAN + ' Rispondi solo con un numero.')
    assert exact.content == '80'
    assert exact.metadata['decision']['name'] == study['name']
    origin = response_origin(exact.metadata)
    assert origin['label'] == 'Procedura appresa' and study['source']['name'] in origin['detail']
    ordinary = core.process_message('u', cid, ITALIAN.replace('inferiore a 80', 'inferiore a 100'))
    assert ordinary.metadata['decision']['source'] != 'learned_procedure'
    core._llm.generate.assert_not_called()


def test_near_matches_cannot_activate_orion(tmp_path):
    learn_example(ProcedureStore(tmp_path))
    variations = (
        ITALIAN.replace('inferiore a 80', 'almeno 80'),
        ITALIAN.replace('inferiore a 80', 'inferiore a 100'),
        ITALIAN.replace('inferiore a 80', 'inferiore a una soglia'),
        ITALIAN.replace('totale iniziale', 'saldo attuale'),
        ITALIAN.replace('aggiungo il 15% del saldo', 'aggiungo il 15% del totale iniziale'),
        ITALIAN.replace('aggiungo il 15%', 'non aggiungo il 15%'),
        ITALIAN.replace('il saldo è inferiore', 'il saldo di Marta è inferiore'),
        ITALIAN.replace('Ho 35 unità', 'Ho circa 35 unità'),
        ITALIAN.replace('Aggiungo 38 unità. Aggiungo il 20% del totale iniziale.',
                        'Aggiungo il 20% del totale iniziale. Aggiungo 38 unità.'),
        'Traduci questa frase: «' + ITALIAN + '»',
        ITALIAN.replace('del saldo.', 'del saldo. Poi aggiungo altre 4 unità.'),
    )
    for text in variations:
        assert automatic_procedure_reply(text, tmp_path) is None, text


def test_old_archive_migrates_active_orion_but_not_suspended_dependency(tmp_path):
    store = ProcedureStore(tmp_path)
    active = learn_example(store)
    other_prompt = ITALIAN.replace('inferiore a 80', 'almeno 100')
    blocked = learn_example(store, other_prompt)
    composition.suspend_source(store, blocked)
    # Version 0.9.1.97 persisted Orion's study but only indexed standalone methods.
    with sqlite3.connect(store.path) as db:
        db.execute('DROP TABLE procedure_routes')
        db.execute('CREATE TABLE procedure_routes (name TEXT NOT NULL PRIMARY KEY, signature TEXT NOT NULL)')
        db.execute('CREATE INDEX procedure_routes_signature ON procedure_routes(signature)')
        db.execute('PRAGMA user_version=1')
    assert automatic_procedure_reply(other_prompt, tmp_path) is None
    _, decision = automatic_procedure_reply(ITALIAN, tmp_path)
    assert decision['name'] == active['name']
    reopened = ProcedureStore(tmp_path)
    assert reopened.lookup(blocked['name']) == blocked
    assert reopened.display(blocked)['status'] == 'blocked_dependency'


def test_suspension_removes_only_the_routes_of_the_affected_revision(tmp_path):
    store = ProcedureStore(tmp_path)
    other = learn_example(store)
    active = learn_example(store)
    plan, values, _ = match_plan(ITALIAN)
    selected = store.match_verified(plan)
    assert selected == active['name']
    # A name selected just before a simultaneous suspension must be rechecked.
    composition.suspend_source(store, active)
    assert store.predict(selected, values, expected_plan=plan)['status'] == 'blocked_dependency'
    assert automatic_procedure_reply(ITALIAN, tmp_path)[1]['name'] == other['name']
    composition.suspend_source(store, other)
    assert automatic_procedure_reply(ITALIAN, tmp_path) is None


@pytest.mark.parametrize('changed, status, good_cases', [(True, 'active', 8), (False, 'blocked_revalidation', 0)])
def test_corrected_aster_only_reactivates_orion_if_fresh_cases_agree(tmp_path, changed, status, good_cases):
    store = ProcedureStore(tmp_path)
    study = learn_example(store)
    composition.suspend_source(store, study)
    result = composition.correct_and_revalidate(store, study, changed_outcomes=changed, rng=Random(311))
    reopened = ProcedureStore(tmp_path)
    source = reopened.lookup(study['source']['name'])
    assert source['status'] == 'active' and source['revision'] == 3
    assert source['plan']['percent'] == 'subtract'
    assert result['status'] == status and reopened.display(reopened.lookup(study['name'])) == result
    cases = result['revalidation']['cases']
    assert len(cases) == 8 and sum(case['correct'] for case in cases) == good_cases
    assert {case['expected_branch'] for case in cases} == {True, False}
    prior = {tuple(sorted(row['values'].items())) for row in [*study['formation'], *study['validation'],
                                                           *study['comparison']['holdout']]}
    assert not prior.intersection(tuple(sorted(case['evidence']['values'].items())) for case in cases)
    assert automatic_procedure_reply(ITALIAN, tmp_path) is None
    new_prompt = ITALIAN.replace('Aggiungo il 20%', 'Tolgo il 20%')
    recall = automatic_procedure_reply(new_prompt, tmp_path)
    if changed:
        _, decision = recall
        assert decision['name'] == result['name'] and decision['revision'] == 2
        assert decision['dependency']['revision'] == 3 and decision['result']['total'] == '759/10'
        assert all(':r2:validation:' in ref for ref in decision['verification'])
    else:
        assert recall is None
        assert result['revalidation']['alternative']['status'] == 'no_match'
        prompt = f"Applica {study['name']} a 35 unità, quota fissa 38, percentuale 20%, percentuale condizionale 15%."
        text, decision = procedure_reply(prompt, [], tmp_path)
        assert decision['outcome'] == 'blocked_revalidation' and 'revisione 3' in text[0]


def test_conflicting_orion_update_rolls_back_aster_correction(tmp_path, monkeypatch):
    store = ProcedureStore(tmp_path)
    study = learn_example(store)
    composition.suspend_source(store, study)
    source = store.lookup(study['source']['name'])
    save = store.save_revalidation

    def stale(snapshot, previous, *args, **kwargs):
        return save(snapshot, {**previous, 'revision': 9}, *args, **kwargs)

    monkeypatch.setattr(store, 'save_revalidation', stale)
    with pytest.raises(ValueError, match='stato della procedura'):
        composition.correct_and_revalidate(store, study, changed_outcomes=True, rng=Random(50))
    assert store.lookup(source['name']) == source
    assert store.display(store.lookup(study['name']))['status'] == 'blocked_dependency'


@pytest.mark.parametrize('scenario, status', [('changed_condition', 'verified'), ('conflicting_confirmation', 'refuted')])
def test_alternative_needs_a_second_independent_verification(tmp_path, scenario, status):
    store = ProcedureStore(tmp_path)
    study = learn_example(store)
    composition.suspend_source(store, study)
    result = composition.correct_and_revalidate(store, study, changed_outcomes=True,
                                               alternative_scenario=scenario, rng=Random(311))
    review = result['revalidation']
    search = review['alternative']
    assert review['status'] == 'refuted' and search['status'] == status
    assert search['hypotheses'] == 15 and len(search['compatible']) == 1 and len(search['cases']) == 8
    evidence = {Inputs(**case['evidence']['values']) for case in review['cases']}
    assert not evidence.intersection(Inputs(**case['evidence']['values']) for case in search['cases'])
    reopened = ProcedureStore(tmp_path)
    assert reopened.lookup(study['name']) == result
    changed_prefix = ITALIAN.replace('Aggiungo il 20%', 'Tolgo il 20%')
    alternative = changed_prefix.replace('inferiore a 80', 'almeno 80')
    assert automatic_procedure_reply(changed_prefix, tmp_path) is None
    recalled = automatic_procedure_reply(alternative, tmp_path)
    if status == 'verified':
        assert all(case['correct'] for case in search['cases']) and result['status'] == 'active'
        _, decision = recalled
        assert decision['name'] == study['name'] and decision['verified_alternative']
        assert decision['dependency']['revision'] == 3 and decision['result']['total'] == '66'
        assert all(':alternativa:validation:' in ref for ref in decision['verification'])
    else:
        assert any(not case['correct'] for case in search['cases']) and result['status'] == 'blocked_revalidation'
        assert recalled is None


def test_alternative_cannot_confirm_itself_on_repeated_observations(tmp_path):
    study = learn_example(ProcedureStore(tmp_path))
    plan, _, _ = match_plan(ITALIAN)
    prefix = procedures.Procedure(plan.fixed, plan.percent, plan.order)
    original = ComposedProcedure('Aster-test', 3, prefix, 'at_least', 80, 'add')
    discovery = composition._revalidation_evidence(study, 2, plan.document(), Random(7))
    candidate, report = composition._alternative_search(original, discovery, lambda _: discovery)
    assert candidate is None and report['status'] == 'not_independent' and len(report['compatible']) == 1


def test_ambiguous_alternatives_stay_blocked_without_opening_confirmation():
    prefix = procedures.Procedure('add', 'subtract', 'fixed_then_initial')
    original = ComposedProcedure('Aster-test', 3, prefix, 'at_least', 80, 'add')
    teacher = ComposedProcedure('Aster-test', 3, prefix, 'below', 80, 'add').routing_plan().document()
    discovery = []
    for i, initial in enumerate((41, 42, 43, 44, 251, 252, 253, 254), 1):
        values = Inputs(initial, 5, 10, 25)
        row = _observe('Orion-check', 'validation', i, teacher, values, checkpoint=True)
        balance = str(Fraction(initial) * Fraction(9, 10) + 5)
        discovery.append((row, balance, i <= 4))
    candidate, report = composition._alternative_search(
        original, discovery, lambda _: pytest.fail('A blocked search must not select an arbitrary candidate'))
    assert candidate is None and report['status'] == 'ambiguous' and len(report['compatible']) == 4


@pytest.mark.parametrize('scenario, status, remaining', [
    ('ambiguous_condition', 'verified', 1), ('ambiguous_partial', 'ambiguous', 2), ('ambiguous_conflict', 'refuted', 1),
])
def test_distinguishing_evidence_must_leave_one_candidate_before_confirmation(tmp_path, scenario, status, remaining):
    store = ProcedureStore(tmp_path)
    study = learn_example(store)
    composition.suspend_source(store, study)
    result = composition.correct_and_revalidate(store, study, changed_outcomes=True,
                                               alternative_scenario=scenario, rng=Random(311))
    review = result['revalidation']
    alternative = review['alternative']
    assert review['status'] == 'refuted' and alternative['status'] == status
    assert len(alternative['compatible']) == 4 and len(alternative['remaining']) == remaining
    first, second = alternative['distinguishing']
    assert (first['before'], first['after']) == (4, 2)
    assert sorted(group['candidates'] for group in first['predictions']) == [2, 2]
    assert (second['before'], second['after']) == (2, remaining)
    assert tuple(sorted(first['values'].items())) != tuple(sorted(second['values'].items()))
    if status == 'ambiguous':
        assert second['evidence'] is None and not alternative['cases']
    else:
        assert second['evidence'] is not None and len(alternative['cases']) == 8
        used = {Inputs(**case['evidence']['values']) for case in review['cases']}
        used.update(Inputs(**test['values']) for test in alternative['distinguishing'])
        assert not used.intersection(Inputs(**case['evidence']['values']) for case in alternative['cases'])
    reopened = ProcedureStore(tmp_path)
    assert reopened.lookup(study['name']) == result
    prompt = ITALIAN.replace('Aggiungo il 20%', 'Tolgo il 20%').replace('inferiore a 80', 'almeno 80')
    reply = automatic_procedure_reply(prompt, tmp_path)
    if status == 'verified':
        assert result['status'] == 'active' and all(case['correct'] for case in alternative['cases'])
        assert reply[1]['verified_alternative'] and reply[1]['result']['total'] == '66'
        assert reply[1]['dependency']['revision'] == 3
        assert sum(':distinzione:validation:' in ref for ref in reply[1]['verification']) == 2
    else:
        assert result['status'] == 'blocked_revalidation' and reply is None


def test_unverified_distinguishing_observation_does_not_remove_candidates(tmp_path):
    snapshot = learn_example(ProcedureStore(tmp_path))
    plan, _, _ = match_plan(ITALIAN)
    prefix = procedures.Procedure(plan.fixed, plan.percent, plan.order)
    original = ComposedProcedure('Aster-test', 3, prefix, 'at_least', 80, 'add')
    discovery = composition._revalidation_evidence(snapshot, 2, plan.document(), Random(7), ambiguous=True)

    def unverified(values):
        row, balance, branch = composition._observed_case('Orion-distinguish', 1, plan.document(), values)
        return replace(row, verified=False), balance, branch

    found, result = composition._alternative_search(original, discovery, lambda _: pytest.fail('No unique choice'),
                                                    observe=unverified)
    assert found is None and result['status'] == 'ambiguous' and len(result['remaining']) == 4
    assert result['distinguishing'][0]['evidence'] is None


def test_distinguishing_evidence_cannot_be_reused_as_confirmation(tmp_path):
    snapshot = learn_example(ProcedureStore(tmp_path))
    plan, _, _ = match_plan(ITALIAN)
    prefix = procedures.Procedure(plan.fixed, plan.percent, plan.order)
    original = ComposedProcedure('Aster-test', 3, prefix, 'at_least', 80, 'add')
    discovery = composition._revalidation_evidence(snapshot, 2, plan.document(), Random(7), ambiguous=True)
    observations = []

    def observation(values):
        row = composition._observed_case('Orion-distinguish', len(observations) + 1, plan.document(), values)
        observations.append(row)
        return row

    found, result = composition._alternative_search(original, discovery, lambda _: tuple(observations),
                                                    observe=observation)
    assert found is None and result['status'] == 'not_independent' and len(result['remaining']) == 1
