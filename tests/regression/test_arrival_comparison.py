from types import SimpleNamespace

import pytest

from allma_model.utils.arrival_comparison import arrival_comparison_reply
from allma_model.utils.output_contract import sentence_count


OPTIONS = ('Treno A costa 34 euro e arriva alle 17:45. Treno B costa 30 euro e arriva alle 18:10. '
           'Treno C costa 39 euro e arriva alle 17:20. Treno D costa 42 euro e arriva alle 18:15.')
QUESTION = 'Quale treno costa meno di 40 euro e arriva prima delle 18?'


def test_joint_requirements_and_independent_corrections():
    (answer, source, _), decision = arrival_comparison_reply(OPTIONS + ' ' + QUESTION + ' Rispondi in due frasi.')
    assert source == 'verified_calculation' and sentence_count(answer) == 2
    assert 'A (prezzo 34 €, arrivo 17:45), C (prezzo 39 €, arrivo 17:20)' in answer
    assert 'B (arrivo 18:10), D (prezzo 42 €, arrivo 18:15)' in answer
    for change, expected in [
        ('E con 35 euro?', 'A (prezzo 34 €, arrivo 17:45). Esclusi: B (arrivo 18:10), C (prezzo 39 €)'),
        ('E prima delle 17:30?', 'Rispettano entrambi i vincoli: nessuna opzione'),
        ('E con 40 euro e prima delle 17:30?', 'C (prezzo 39 €, arrivo 17:20). Esclusi: A (arrivo 17:45)'),
        ('And with 35 euro?', 'Meet both limits: no option'),
    ]:
        history = [SimpleNamespace(role='assistant', content=answer,
            metadata={'source': 'verified_calculation', 'decision': decision})]
        (answer, _, _), decision = arrival_comparison_reply(change, history)
        assert expected in answer
    assert arrival_comparison_reply('E con 35 euro?') is None


@pytest.mark.parametrize('test, expected', [
    ('Train Cedar costs 39.50 USD and arrives at 18:00. Which train arrives by 18 and costs at most 39.50 USD?',
     'Meet both limits: Cedar (price 39.5 USD, arrival 18:00)'),
    ('Tren Sol cuesta 34 euros y llega a las 18:00. ¿Qué tren cuesta menos de 40 euros y llega antes de las 18?',
     'Cumplen ambos límites: ninguna opción. Excluidos: Sol (llegada 18:00)'),
    ('Treno Alfa costa 40 euro e arriva alle 17.30. Quale treno costa meno di 40 euro e arriva entro le 17:30?',
     'Rispettano entrambi i vincoli: nessuna opzione. Esclusi: Alfa (prezzo 40 €)'),
    ('Treno A costa 34 euro. Treno A arriva alle 17:45. ' + QUESTION,
     'Rispettano entrambi i vincoli: A (prezzo 34 €, arrivo 17:45)'),
])
def test_order_decimal_and_equal_limits(test, expected):
    assert expected in arrival_comparison_reply(test)[0][0]


@pytest.mark.parametrize('text, fragment', [
    (QUESTION, 'prezzo e orario di arrivo per ciascuna'),
    ('Treno A costa 34 euro. Treno B costa 36 euro e arriva alle 17:50. ' + QUESTION, 'l’orario di arrivo per A'),
    ('Treno A costa 34 USD e arriva alle 17:45. ' + QUESTION, 'stessa valuta'),
    ('Treno A costa 34 euro e arriva alle 17:45. Treno A arriva alle 19:00. ' + QUESTION, 'in conflitto'),
])
def test_ambiguity_does_not_publish_a_calculation(text, fragment):
    (answer, source, _), decision = arrival_comparison_reply(text)
    assert fragment in answer and source == 'arrival_comparison_clarification'
    assert 'verified' not in source


@pytest.mark.parametrize('text', [
    OPTIONS + ' Quale treno costa meno di 40 euro o arriva prima delle 18?',
    OPTIONS + ' ' + QUESTION + ' Cerca online.',
    'Treno A costa 34 euro e arriva alle 00:10 del giorno dopo. ' + QUESTION,
    OPTIONS + ' Quale treno costa meno di 40 euro e arriva prima delle 25:60?',
    OPTIONS + ' ' + QUESTION + ' Rispondi solo in JSON.',
])
def test_unsupported_conditions_continue_through_normal_dialogue(text):
    assert arrival_comparison_reply(text) is None


def test_previous_options_come_from_user_and_are_not_reused_after_unrelated_topic():
    history = [
        SimpleNamespace(role='user', content=OPTIONS + ' Conferma in una frase.', metadata={}),
        SimpleNamespace(role='assistant', content='B arriva alle 09:00.', metadata={}),
    ]
    (answer, source, _), _ = arrival_comparison_reply(QUESTION, history)
    assert source == 'verified_calculation' and 'B (arrivo 18:10)' in answer
    history.append(SimpleNamespace(role='user', content='Spiega la fotosintesi.', metadata={}))
    assert arrival_comparison_reply(QUESTION, history)[0][1] == 'arrival_comparison_clarification'



def test_clarification_can_be_completed_with_only_the_missing_arrival():
    (question, source, _), decision = arrival_comparison_reply('Treno A costa 34 euro. ' + QUESTION)
    assert question == 'Mi serve l’orario di arrivo per A.'
    history = [SimpleNamespace(role='assistant', content=question,
        metadata={'source': source, 'decision': decision})]
    (answer, source, _), _ = arrival_comparison_reply('Treno A arriva alle 17:45.', history)
    assert source == 'verified_calculation'
    assert 'A (prezzo 34 €, arrivo 17:45)' in answer


def test_preferred_price_and_arrival_order_never_include_a_late_train():
    facts = ('Treno A costa 39 euro e arriva alle 17:15. Treno B costa 32 euro e arriva alle 17:50. '
             'Treno C costa 25 euro e arriva alle 18:10.')
    (answer, source, _), state = arrival_comparison_reply(facts + ' ' + QUESTION + ' Preferirei spendere meno.')
    assert source == 'verified_calculation'
    assert 'prezzo): B' in answer and 'Esclusi: C (arrivo 18:10)' in answer
    history = [SimpleNamespace(role='assistant', content=answer, metadata={'source': source, 'decision': state})]
    (reordered, _, _), revised = arrival_comparison_reply('Preferirei arrivare prima.', history)
    assert 'arrivo): A' in reordered and 'Esclusi: C (arrivo 18:10)' in reordered
    assert revised['arrival_comparison']['deadline'] == state['arrival_comparison']['deadline']
