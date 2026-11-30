from types import SimpleNamespace

import pytest

from allma_model.utils.output_contract import sentence_count
from allma_model.utils.price_comparison import price_comparison_reply


@pytest.mark.parametrize('question, fragments', [
    ('Alfa costa 280 euro e Beta costa 320 euro. Il mio budget è 300 euro. Confronta le opzioni.',
     ('Alfa (280 €, 20 € sotto)', 'Beta (320 €, 20 € sopra)')),
    ('Model Cedar costs 140.50 USD and model Birch costs 160.95 USD. My budget is 150 USD. Which models fit my budget?',
     ('Cedar (140.5 USD, 9.5 USD under)', 'Birch (160.95 USD, 10.95 USD over)')),
    ('Modelo Sol cuesta 279,99 euros y modelo Luna cuesta 320,01 euros. ¿Qué opción cuesta menos de 300 euros?',
     ('Sol (279,99 €, 20,01 € por debajo)', 'Luna (320,01 €, 20,01 € por encima)')),
    ('Alfa costa 300 euro e Beta costa 305 euro. Quale opzione costa meno di 300 euro?',
     ('Sotto il limite: nessuna opzione', 'Alfa (300 €, esattamente al limite)')),
])
def test_exact_prices(question, fragments):
    (answer, source, _), decision = price_comparison_reply(question)
    assert source == 'verified_calculation'
    assert decision['source'] == 'price_comparison'
    assert all(fragment in answer for fragment in fragments)


@pytest.mark.parametrize('facts', [
    'Alfa costa 280 USD e Beta costa 320 euro.',
    'Alfa costa 280 euro e Alfa costa 320 euro.',
    'Alfa costa 280 euro.',
])
def test_mixed_units_conflicting_prices_and_missing_option_ask_for_clarification(facts):
    answer, decision = price_comparison_reply(f'{facts} Il budget è 300 euro. Confronta le due opzioni.')
    assert answer[1] == 'price_comparison_clarification' and decision is None


@pytest.mark.parametrize('question', [
    'Se Alfa costa 280 euro e Beta costa 320 euro. Il budget è 300 euro. Confronta le opzioni.',
    'Alfa costa 280 euro e Beta costa 320 euro. Il budget è 300 euro. Confronta qualità e prezzo.',
    'Alfa costa 280 euro e Beta costa 320 euro. Il budget è 300 euro. Confronta le opzioni. Cerca online.',
    'Alfa costa 280 euro e Beta costa 320 euro. Il budget è 300 euro. Confronta le opzioni. Rispondi solo in JSON.',
])
def test_out_of_scope_requests_continue_through_normal_dialogue(question):
    assert price_comparison_reply(question) is None


def test_updated_budget_reuses_only_user_prices_and_preserves_explicit_format():
    history = [
        SimpleNamespace(role='user', content='Il modello Zefiro costa 280 euro e il modello Quarzo costa 320 euro. Il budget iniziale è 500 euro. Conferma in una frase.', metadata={}),
        SimpleNamespace(role='assistant', content='Il prezzo di Zefiro è 500 euro.', metadata={}),
    ]
    question = ('Confronta le due opzioni di prima. Correggo il mio budget da 500 a 300 euro. '
                'Indica in due frasi quale modello rientra nel nuovo budget e perché.')
    (answer, _, _), decision = price_comparison_reply(question, history)
    assert sentence_count(answer) == 2
    assert 'Zefiro (280 €, 20 € sotto)' in answer and 'Quarzo (320 €, 20 € sopra)' in answer
    history.append(SimpleNamespace(role='assistant', content=answer, metadata={'source': 'verified_calculation', 'decision': decision}))
    (answer, _, _), changed = price_comparison_reply('E con 275 euro?', history)
    assert 'Zefiro (280 €, 5 € sopra)' in answer and 'Quarzo (320 €, 45 € sopra)' in answer
    assert changed['price_comparison']['budget'] == ['275', 'EUR']
    assert price_comparison_reply('E con 275 euro?') is None
