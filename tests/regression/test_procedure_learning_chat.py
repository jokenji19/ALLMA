from fractions import Fraction
from random import Random
import sqlite3
from types import SimpleNamespace

from allma_model.experience_lab.procedure_chat import automatic_procedure_reply, procedure_reply
from allma_model.experience_lab.procedure_composition import correct_and_revalidate, run_comparison, suspend_source
from allma_model.experience_lab.procedure_experiment import ProcedureStore, simulate_counterexample
from allma_model.experience_lab.procedure_learning_chat import procedure_learning_reply
from allma_model.experience_lab.procedures import Inputs, Procedure
from tests.regression.test_exact_text_core import core


KNOWN = 'ALLMA, quando il saldo è 80 ottengo 80, mentre quando è 60 ottengo 59,4.'
AMBIGUOUS = 'ALLMA, quando il saldo è 80 ottengo 79,2, mentre quando è 120 ottengo 120.'


def _send(path, question, history=(), *, conversation='first', owner='u'):
    text, decision = procedure_learning_reply(question, history, path, owner, conversation)
    return text[0], [SimpleNamespace(role='assistant', metadata={'decision': decision})]


def _ambiguous_orion(store):
    original = run_comparison(store, rng=Random(72), repeats=1)
    suspend_source(store, original)
    return correct_and_revalidate(store, original, changed_outcomes=True,
                                  alternative_scenario='ambiguous_partial', rng=Random(80))


def _prompt(plan, values):
    start = f"Ho {values.initial} unità."
    fixed = f"{'Aggiungo' if plan.fixed == 'add' else 'Tolgo'} {values.amount} unità."
    basis = 'del saldo attuale' if plan.order == 'fixed_then_current' else 'del totale iniziale'
    rate = f"{'Aggiungo' if plan.percent == 'add' else 'Tolgo'} il {values.rate}% {basis}."
    first, second = (rate, fixed) if plan.order == 'rate_first' else (fixed, rate)
    condition = 'inferiore a' if plan.comparison == 'below' else 'almeno'
    action = 'aggiungo' if plan.conditional == 'add' else 'tolgo'
    return (f"{start} {first} {second} Se dopo due passaggi il saldo è {condition} {plan.threshold}, "
            f"{action} il {values.conditional_rate}% del saldo attuale. Quante unità restano?")


def test_original_examples_find_one_candidate_instead_of_an_unnecessary_question(core):
    core._llm.generate.side_effect = AssertionError('The experiment should use the local procedure solver')
    cid = core.start_conversation('u')
    result = core.process_message('u', cid, KNOWN)
    assert result.is_valid and 'Resta una sola ipotesi' in result.content and 'Prova indipendente 1/8' in result.content
    stored = ProcedureStore(core.procedure_store_dir).dialogue('u')
    assert stored['phase'] == 'confirm' and stored['candidates'][0]['threshold'] == 80
    assert stored['rate'] == 1 and not stored['confirmation']
    core._llm.generate.assert_not_called()


def test_learning_in_chat_survives_reopen_but_numeric_replies_stay_scoped(tmp_path):
    text, history = _send(tmp_path, AMBIGUOUS)
    assert 'saldo 100' in text and '2 procedure compatibili' in text
    state = ProcedureStore(tmp_path).dialogue('u')
    assert procedure_learning_reply('Ottengo 100', history, tmp_path, 'u', 'other') is None
    assert procedure_learning_reply('Ottengo 100', history, tmp_path, 'other', 'first') is None
    assert procedure_learning_reply('Ottengo 100 euro', history, tmp_path, 'u', 'first') is None
    assert procedure_learning_reply('Ottengo 100', [], tmp_path, 'u', 'first') is None
    assert ProcedureStore(tmp_path).dialogue('u') == state
    text, history = _send(tmp_path, 'Ottengo 100', history)
    assert 'esclude 1 ipotesi' in text and 'Prova indipendente 1/8' in text
    text, history = _send(tmp_path, 'Riprendi la verifica', conversation='other')
    assert 'Riprendo la verifica salvata' in text
    path = ProcedureStore(tmp_path)
    checked = path.dialogue('u')
    method = Procedure(**checked['candidates'][0])
    assert method.threshold == 100 and path.lookup(state['name'], owner='u') is None
    assert not {tuple(sorted(entry['values'].items())) for entry in checked['observed']}.intersection(
        tuple(sorted(values.items())) for values in checked['queue'])
    stale = history
    for values in checked['queue']:
        result = Fraction(method.run(Inputs(**values))['total'])
        text, history = _send(tmp_path, f'Ottengo {float(result):.2f}'.replace('.', ','), history, conversation='other')
        if stale:
            assert procedure_learning_reply('Ottengo 100', stale, tmp_path, 'u', 'other') is None
            stale = None
    assert 'Ho attivato' in text
    learned = procedure_reply(f"Applica {state['name']} al saldo di 80", [], tmp_path, owner='u')
    assert '79,2' in learned[0][0] and learned[1]['user_observations']
    hidden = procedure_reply(f"Applica {state['name']} al saldo di 80", [], tmp_path, owner='other')
    assert hidden[1]['outcome'] == 'unknown'
    assert path.lookup(state['name'], owner='u')['observed_rate'] == 1
    assert path.latest() is None


def test_upgrade_resumes_the_exact_missing_orion_case_and_preserves_dependency(tmp_path):
    store = ProcedureStore(tmp_path)
    original = _ambiguous_orion(store)
    missing = original['revalidation']['alternative']['distinguishing'][-1]['values']
    with sqlite3.connect(store.path) as db:
        db.execute('DROP TABLE procedure_dialogues')
        db.execute('PRAGMA user_version=2')
    _, history = _send(tmp_path, 'Riprendi la verifica di ' + original['name'])
    assert ProcedureStore(tmp_path).dialogue('u')['values'] == missing
    source = store.lookup(original['source']['name'])
    new_plan = Procedure(**{**source['plan'], 'comparison': 'below', 'threshold': 100, 'conditional': 'add'})
    value = Fraction(new_plan.run(Inputs(**missing))['total'])
    text, history = _send(tmp_path, f'Ottengo {float(value):.2f}'.replace('.', ','), history)
    assert 'Prova indipendente 1/8' in text
    state = ProcedureStore(tmp_path).dialogue('u')
    assert store.lookup(original['name'])['status'] == 'blocked_revalidation'
    for case in state['queue']:
        value = Fraction(new_plan.run(Inputs(**case))['total'])
        text, history = _send(tmp_path, f'Ottengo {float(value):.2f}'.replace('.', ','), history)
    assert 'Ho attivato' in text
    reopened = ProcedureStore(tmp_path)
    saved = reopened.lookup(original['name'], owner='u')
    assert saved['status'] == 'active' and saved['revision'] == 3
    assert saved['plan']['dependency']['revision'] == 3
    prompt = _prompt(new_plan, Inputs(80, 12, 15, 5))
    assert automatic_procedure_reply(prompt, tmp_path, owner='u')[1]['name'] == original['name']
    assert automatic_procedure_reply(prompt, tmp_path, owner='other') is None


def test_contradiction_or_new_source_suspension_prevents_activation(tmp_path):
    store = ProcedureStore(tmp_path)
    _, history = _send(tmp_path, KNOWN)
    name = store.dialogue('u')['name']
    text, _ = _send(tmp_path, 'Ottengo 0', history)
    assert 'resta bloccato' in text and store.lookup(name, owner='u') is None

    original = _ambiguous_orion(store)
    _, history = _send(tmp_path, 'Riprendi la verifica di ' + original['name'])
    simulate_counterexample(store, store.lookup(original['source']['name']))
    text, _ = _send(tmp_path, 'Ottengo 100', history)
    assert 'resta bloccato' in text and store.lookup(original['name'])['status'] == 'blocked_revalidation'
