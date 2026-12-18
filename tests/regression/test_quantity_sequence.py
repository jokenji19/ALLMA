from fractions import Fraction
from types import SimpleNamespace

import pytest

from allma_model.utils.relational_reasoning import relational_reasoning_reply
from tests.regression.test_exact_text_core import core


QUESTION = ('Ho 120 pezzi. Ne tolgo 20. Poi sottraggo il 25% dei pezzi rimasti. '
            'Quanti pezzi mi restano?')


def turn(text, previous=None):
    history = [SimpleNamespace(role='assistant', metadata={'decision': previous})] if previous else []
    return relational_reasoning_reply(text, history)


def test_quantity_sequence_uses_its_previous_output_and_replays_correction():
    (answer, source, _), original = turn(QUESTION)
    assert source == 'verified_calculation' and original['solution'] == '75'
    assert '25% di 100' in answer
    assert original['steps'][1]['reference'] == ['100', '100']
    correction = 'In realtà ne avevo tolti 40 all’inizio.'
    (_, _, evidence), revised = turn(correction, original)
    assert revised['solution'] == '60'
    proof = revised['workspace']['premises']
    assert proof[1]['provenance']['text'] == correction
    assert proof[1]['provenance']['revision'] == 1
    assert all(r['provenance']['revision'] == 0 for r in proof if r != proof[1])
    assert correction in evidence


def test_resolving_a_bare_rate_keeps_the_original_rate_and_its_provenance():
    _, first = turn('Ho 100 biglie. Ne tolgo 20. Poi tolgo il 25%. Quante biglie restano?')
    assert first['outcome'] == 'missing_base'
    tail = 'Delle biglie rimaste.'
    _, resolved = turn(tail, first)
    assert resolved['solution'] == '60'
    rate, base = resolved['workspace']['premises'][2:4]
    assert rate['provenance']['text'] == 'Poi tolgo il 25%'
    assert base['provenance']['text'] == tail and base['value'] == 'current'
    assert turn('In realtà i tavoli sono di legno.', resolved) is None


def test_ambiguous_revision_preserves_steps_until_the_user_names_the_first_one():
    _, initial = turn('Ho 120 pezzi. Ne tolgo 20. Ne tolgo altri 12. '
                      'Poi tolgo il 25% dei pezzi rimasti. Quanti pezzi restano?')
    _, unclear = turn('In realtà ne tolgo 40.', initial)
    assert unclear['outcome'] == 'ambiguous_revision'
    assert unclear['workspace'] == initial['workspace']
    _, revised = turn('In realtà ne tolgo 40 nel primo passaggio.', unclear)
    assert revised['solution'] == '51'
    assert revised['steps'][1]['operand'] == '12'


@pytest.mark.parametrize(('quantity', 'result_field', 'expected'), [
    ('tra 96 e 104', 'interval', ['57', '63']),
    ('circa 100', 'estimate', '60'),
])
def test_relative_changes_preserve_input_precision(quantity, result_field, expected):
    _, decision = turn(f'Ho {quantity} euro. Spendo 20 euro. '
                       'Poi tolgo il 25% di quanto resta. Quanti euro restano?')
    assert decision[result_field] == expected
    assert 'solution' not in decision


def test_sequence_composition_is_independent_of_values_and_order():
    for stock in (100, 160, 240, 460):
        for removed in (16, 20, 32, 48):
            for rate in (5, 12, 25, 30):
                current = (f'Ho {stock} euro. Spendo {removed} euro. '
                           f'Spendo il {rate}% del saldo attuale. Quanti euro restano?')
                initial = current.replace('del saldo attuale', 'del saldo iniziale')
                before_rate = stock - removed
                assert Fraction(turn(current)[1]['solution']) == before_rate * (1 - Fraction(rate, 100))
                assert Fraction(turn(initial)[1]['solution']) == before_rate - stock * Fraction(rate, 100)


def test_core_keeps_the_new_deduction_and_provenance_inside_the_same_chat(core):
    from allma_model.core.learning_insights import response_origin

    core._llm.generate.side_effect = AssertionError('The local deduction must not call the model')
    conversation = core.start_conversation('u')
    original = core.process_message('u', conversation, QUESTION)
    corrected = core.process_message('u', conversation, 'In realtà ne avevo tolti 40 all’inizio.')
    assert original.metadata['decision']['solution'] == '75'
    assert corrected.metadata['decision']['solution'] == '60'
    assert corrected.metadata['generation']['llm_used'] is False
    assert corrected.metadata['source'] == 'verified_calculation'
    assert response_origin(corrected.metadata)['premises'] == [
        'Ho 120 pezzi', 'In realtà ne avevo tolti 40 all’inizio.', 'Poi sottraggo il 25% dei pezzi rimasti',
    ]
    core._llm.generate.assert_not_called()
