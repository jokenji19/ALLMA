from itertools import permutations, product
from types import SimpleNamespace

import pytest

from allma_model.utils.binary_deduction import binary_deduction_reply


SWITCHES = ('Due interruttori logici A e B sono diversi. B e C sono uguali. '
            'C è acceso. Quale tra A e B è spento?')


def test_switches_respect_the_letter_contract_and_keep_the_proof():
    (answer, source, evidence), decision = binary_deduction_reply(SWITCHES + ' Scrivi solo la lettera.')
    assert (answer, source) == ('A', 'verified_deduction')
    assert decision['states'] == {'A': 'spento', 'B': 'acceso'}
    assert evidence == ['C è acceso', 'B e C sono uguali', 'A e B sono diversi']


@pytest.mark.parametrize('question,expected', [
    ('Gli interruttori possono essere solo accesi o spenti. Vela è diverso da Timo. Timo è spento. '
     'Qual è lo stato di Vela?', 'acceso'),
    ('The logic switches can only be on or off. R is equal to J. J is off. What is the state of R?', 'off'),
    ('Los interruptores solo pueden estar encendidos o apagados. Luz es distinta de Río. Río está apagado. '
     '¿Cuál es el estado de Luz?', 'encendido'),
    ('Gli interruttori possono essere solo accesi o spenti. Alba è diversa da Rame. Alba è accesa. '
     'Qual è lo stato di Rame?', 'spento'),
    ('Los interruptores solo pueden estar encendidos o apagados. Faro es distinto de Río. Río está apagado. '
     '¿Cuál es el estado de Faro?', 'encendido'),
    ('Dos interruptores P y Q son distintos. Q está encendido. ¿Cuál de P y Q está apagado? '
     'Escribe solo la letra.', 'apagado'),
])
def test_new_labels_and_multilingual_explicit_switch_problems(question, expected):
    result = binary_deduction_reply(question)
    _, decision = result
    assert decision['outcome'] == 'entailed'
    assert expected in decision['states'].values()


def test_reordering_premises_keeps_the_same_deduction():
    facts = ('A e B sono diversi', 'B e C sono uguali', 'C è acceso')
    for order in permutations(facts):
        result = binary_deduction_reply('. '.join([
            'Gli interruttori possono essere solo accesi o spenti', *order,
            'Quale tra A e B è spento? Scrivi solo la lettera.']))
        assert result[0][0] == 'A'
        assert set(result[1]['proof']) == set(facts)


@pytest.mark.parametrize('middle', ['A e C sono diversi.', 'A è acceso. C è spento.'])
def test_unanchored_odd_cycle_and_conflicting_assignments(middle):
    # A and C must be equal through B. Either extra premise creates a conflict.
    text = ('Due interruttori A e B sono diversi. B e C sono diversi. '
            f'{middle} Qual è lo stato di A?')
    _, decision = binary_deduction_reply(text)
    assert decision['outcome'] == 'inconsistent'
    assert decision['proof'] and decision['states'] == {}


def test_only_the_revised_premise_changes_in_the_current_problem():
    _, original = binary_deduction_reply(SWITCHES)
    history = [SimpleNamespace(role='assistant', metadata={'decision': original})]
    assert binary_deduction_reply('In realtà D è spento.', history) is None
    assert binary_deduction_reply('In realtà C è spento.', []) is None
    _, corrected = binary_deduction_reply('In realtà C è spento.', history)
    assert corrected['states'] == {'A': 'acceso', 'B': 'spento'}
    assert 'C è acceso' not in corrected['proof']
    history[0].metadata['decision'] = corrected
    assert binary_deduction_reply('Anzi C è acceso.', history)[1]['states'] == original['states']


@pytest.mark.parametrize('question', [
    'A e B sono diversi. C è acceso. Quale tra A e B è spento?',
    'Due interruttori A e B sono diversi. Forse B è acceso. Quale tra A e B è spento?',
    'Due interruttori A e B sono diversi. A è in pausa. Quale tra A e B è spento?',
    'Due interruttori A e B sono diversi. B è acceso. A e B sono uguali se piove. Qual è lo stato di A?',
    'Due interruttori A e B sono diversi. B è acceso. Quale tra A e B è spento? Rispondi con una poesia.',
])
def test_open_domain_and_non_explicit_premises_do_not_get_verified_answers(question):
    assert binary_deduction_reply(question) is None


def test_binary_solver_and_its_witnesses_against_exhaustive_assignments():
    pairs = ((0, 1), (0, 2), (1, 2))
    names = 'ABC'
    assignments = list(product((False, True), repeat=3))
    for settings in product((None, False, True), repeat=6):
        relations = [(a, b, delta) for (a, b), delta in zip(pairs, settings[:3]) if delta is not None]
        states = [(a, None, value) for a, value in enumerate(settings[3:]) if value is not None]
        equations = {}
        for a, b, delta in relations + states:
            text = (f'{names[a]} è {"acceso" if delta else "spento"}' if b is None else
                    f'{names[a]} e {names[b]} sono {"diversi" if delta else "uguali"}')
            equations[text] = (a, b, delta)
        if not equations:
            continue

        def satisfies(values, premises):
            return all(values[a] ^ (values[b] if b is not None else False) == delta
                       for a, b, delta in premises)

        question = '. '.join(['Gli interruttori possono essere solo accesi o spenti',
                              *equations, 'Qual è lo stato di A?'])
        _, decision = binary_deduction_reply(question)
        valid = [values for values in assignments if satisfies(values, equations.values())]
        proof = [equations[item] for item in decision['proof']]
        proof_valid = [values for values in assignments if satisfies(values, proof)]
        if not valid:
            assert decision['outcome'] == 'inconsistent' and not proof_valid
        elif len({values[0] for values in valid}) == 1:
            assert decision['outcome'] == 'entailed'
            assert {values[0] for values in proof_valid} == {valid[0][0]}
            assert decision['states']['A'] == ('acceso' if valid[0][0] else 'spento')
        else:
            assert decision['outcome'] == 'undetermined'
            assert decision['valid_states'] in ([{'A': 'acceso'}, {'A': 'spento'}],
                                                [{'A': 'spento'}, {'A': 'acceso'}])
