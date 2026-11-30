from types import SimpleNamespace

import pytest

from allma_model.utils.output_contract import sentence_count
from allma_model.utils.spec_comparison import spec_comparison_reply


OPTIONS = (
    'Portatile Aster costa 749 euro, ha 16 GB di RAM e pesa 1,45 kg. '
    'Portatile Brina costa 699 euro, ha 8 GB di RAM e pesa 1350 g. '
    'Portatile Cobalto costa 760 euro, ha 32 GB di RAM e pesa 1500 g.'
)
QUESTION = ('Quale portatile costa meno di 800 euro, ha almeno 16 GB di RAM '
            'e pesa meno di 1,5 kg?')


def previous(answer, source, decision):
    return [SimpleNamespace(role='assistant', content=answer, metadata={'source': source, 'decision': decision})]


def test_three_constraints_keep_boundary_and_explain_each_failure():
    (answer, source, _), _ = spec_comparison_reply(OPTIONS + ' ' + QUESTION + ' Rispondi in due frasi.')
    assert source == 'verified_calculation' and sentence_count(answer) == 2
    assert 'Rispettano i vincoli: Aster (prezzo 749 €, RAM 16 GB, peso 1,45 kg)' in answer
    assert 'Esclusi: Brina (RAM 8 GB), Cobalto (peso 1,5 kg)' in answer


def test_two_updates_replace_only_referenced_limits_and_keep_facts():
    (answer, source, _), state = spec_comparison_reply(OPTIONS + ' ' + QUESTION)
    (answer, source, _), state = spec_comparison_reply(
        'E con al massimo 1,5 kg?', previous(answer, source, state))
    assert 'Cobalto (prezzo 760 €, RAM 32 GB, peso 1,5 kg)' in answer
    (answer, source, _), state = spec_comparison_reply(
        'E con 750 euro e almeno 24 GB di RAM?', previous(answer, source, state))
    assert answer.startswith('Rispettano i vincoli: nessuna opzione.')
    limits = state['spec_comparison']['criteria']
    assert limits['price'] == ['750', 'EUR', False, False]
    assert limits['weight'] == ['1500.0', 'g', True, False]
    assert limits['ram'] == ['24', 'GB RAM', True, True]
    assert spec_comparison_reply('E con 750 euro e almeno 24 GB di RAM?') is None


def test_can_add_third_constraint_and_equalities_are_respected():
    (answer, source, _), state = spec_comparison_reply(
        OPTIONS + ' Quale portatile pesa al massimo 1,5 kg e ha almeno 16 GB di RAM?')
    (answer, source, _), state = spec_comparison_reply(
        'E con 749 euro?', previous(answer, source, state))
    assert 'Rispettano i vincoli: Aster (prezzo 749 €' in answer
    assert 'Esclusi: Brina (RAM 8 GB), Cobalto (prezzo 760 €)' in answer
    assert state['spec_comparison']['criteria']['price'] == ['749', 'EUR', True, False]


def test_missing_attributes_are_requested_only_for_still_eligible_options():
    (answer, source, _), state = spec_comparison_reply(
        'Portatile Brina costa 699 euro e ha 8 GB di RAM. '
        'Portatile Dalia costa 710 euro e ha 16 GB di RAM. ' + QUESTION)
    assert source == 'spec_comparison_clarification'
    assert answer == 'Dati mancanti: Dalia (peso).'
    (answer, source, _), _ = spec_comparison_reply('Portatile Dalia pesa 1450 g.', previous(answer, source, state))
    assert source == 'verified_calculation'
    assert 'Dalia (prezzo 710 €, RAM 16 GB, peso 1,45 kg)' in answer and 'Brina (RAM 8 GB)' in answer


@pytest.mark.parametrize('message, fragment', [
    ('Laptop Alder weighs 1500 g, has 16 GB RAM, and costs 750 USD. Which laptop weighs at most 1.5 kg and has at least 16 GB RAM?',
     'Meet the requirements: Alder (RAM 16 GB, weight 1.5 kg)'),
    ('Portátil Sol cuesta 730 euros, tiene 16 GB de RAM y pesa 1400 g. ¿Qué portátil pesa como máximo 1,4 kg y tiene al menos 16 GB de RAM?',
     'Cumplen los requisitos: Sol (RAM 16 GB, peso 1,4 kg)'),
])
def test_units_and_word_order_across_languages(message, fragment):
    assert fragment in spec_comparison_reply(message)[0][0]


@pytest.mark.parametrize('message', [
    'Non so se Aster costa 750 euro, ha 16 GB di RAM e pesa 1,4 kg. ' + QUESTION,
    'Portatile Aster costa 750 euro, ha 16 GB di SSD e pesa 1,4 kg. ' + QUESTION,
    OPTIONS + ' Quale portatile costa meno di 800 euro o pesa meno di 1,5 kg?',
    OPTIONS + ' ' + QUESTION + ' Cerca online.',
    OPTIONS + ' ' + QUESTION + ' Rispondi solo in JSON.',
    'Trovami un portatile sotto 800 euro, con almeno 16 GB di RAM e che pesi meno di 1,5 kg.',
])
def test_unsupported_and_external_requests_continue_to_dialogue(message):
    assert spec_comparison_reply(message) is None


def test_find_reuses_attributed_specs_without_using_assistant_text():
    history = [
        SimpleNamespace(role='user', content=OPTIONS + ' Conferma in una frase.', metadata={}),
        SimpleNamespace(role='assistant', content='Brina ha 64 GB di RAM.', metadata={}),
    ]
    (answer, source, _), _ = spec_comparison_reply(
        'Trovami un portatile sotto 800 euro, con almeno 16 GB di RAM e che pesi meno di 1,5 kg.', history)
    assert source == 'verified_calculation'
    assert 'Aster (prezzo 749 €' in answer and 'Brina (RAM 8 GB)' in answer


@pytest.mark.parametrize('facts, fragment', [
    ('Portatile Aster costa 749 USD, ha 16 GB di RAM e pesa 1,45 kg.', 'stessa valuta'),
    ('Portatile Aster costa 749 euro, ha 16 GiB di RAM e pesa 1,45 kg.', 'unità di RAM'),
    ('Portatile Aster costa 749 euro, ha 16 GB di RAM e pesa 1,45 kg. Portatile Aster pesa 1,8 kg.', 'conflitto'),
])
def test_unit_mismatches_and_conflicting_facts_never_marked_verified(facts, fragment):
    (answer, source, _), _ = spec_comparison_reply(facts + ' ' + QUESTION)
    assert source == 'spec_comparison_clarification' and fragment in answer


@pytest.mark.parametrize('limit', [
    'meno di 1,5 kg',
    'al di sotto di un chilo e mezzo',
    'senza arrivare a un chilo e mezzo',
    'non voglio che arrivi a un chilo e mezzo',
    'che non arrivi a uno virgola cinque chilogrammi',
    'sotto un chilo e cinquecento grammi',
    'sotto millecinquecento grammi',
    'sotto 1 kg e mezzo',
])
def test_italian_strict_paraphrases_produce_the_same_exclusions(limit):
    question = f'Quale portatile costa sotto ottocento euro, ha sedici gigabyte di RAM o più e {limit}?'
    (answer, source, _), decision = spec_comparison_reply(OPTIONS + ' ' + question)
    assert source == 'verified_calculation'
    assert 'Rispettano i vincoli: Aster' in answer
    assert 'Esclusi: Brina (RAM 8 GB), Cobalto (peso 1,5 kg)' in answer
    assert decision['spec_comparison']['criteria']['weight'][2:] == [False, False]


@pytest.mark.parametrize('change', [
    'Fino a un chilo e mezzo.',
    'E con al massimo uno virgola cinque chili?',
    'Senza superare millecinquecento grammi.',
    'Ma non oltre un chilo e cinquecento grammi.',
    'Che non superi un chilo e mezzo.',
])
def test_only_the_spoken_weight_limit_changes_on_followup(change):
    (answer, source, _), state = spec_comparison_reply(OPTIONS + ' ' + QUESTION)
    (answer, source, _), updated = spec_comparison_reply(change, previous(answer, source, state))
    assert source == 'verified_calculation' and 'Cobalto (prezzo 760 €' in answer
    old = state['spec_comparison']['criteria']
    new = updated['spec_comparison']['criteria']
    assert all(new[field] == old[field] for field in ('price', 'ram'))
    assert new['weight'][2:] == [True, False]


@pytest.mark.parametrize('facts, strict, inclusive, fragment', [
    ('Laptop Ash costs seven hundred and fifty USD, has sixteen GB RAM and weighs one thousand five hundred grams.',
     "Which laptop has at least sixteen GB RAM and I don't want it to reach one and a half kilos?",
     'Which laptop has sixteen GB RAM or more and weighs up to a kilo and a half?',
     'Ash (RAM 16 GB, weight 1.5 kg)'),
    ('Portátil Sol cuesta ochocientos euros, tiene dieciséis gigabytes de RAM y pesa mil quinientos gramos.',
     '¿Qué portátil tiene no menos de dieciséis GB de RAM y sin llegar a un kilo y medio?',
     '¿Qué portátil tiene dieciséis gigabytes de RAM o más y pesa hasta un kilo y medio?',
     'Sol (RAM 16 GB, peso 1,5 kg)'),
])
def test_spoken_decimals_units_and_boundary_in_english_and_spanish(facts, strict, inclusive, fragment):
    assert fragment not in spec_comparison_reply(facts + ' ' + strict)[0][0]
    assert fragment in spec_comparison_reply(facts + ' ' + inclusive)[0][0]


@pytest.mark.parametrize('limit', [
    'circa un chilo e mezzo',
    'meno di circa un chilo e mezzo',
    'meno di -1.5 kg',
    'meno di un chilo e mezzo oppure al di sopra di due chili',
    'non escludo un chilo e mezzo',
    'a un chilo e mezzo',
    'meno di mezzo chilo e mezzo',
])
def test_unresolved_and_approximate_limits_do_not_become_verified(limit):
    prompt = OPTIONS + f' Quale portatile costa meno di 800 euro e pesa {limit}?'
    assert spec_comparison_reply(prompt) is None


def test_optional_weight_ranks_only_eligible_devices_and_preserves_hard_limits_when_revised():
    facts = ('Portatile Aster costa 749 euro, ha 16 GB di RAM e pesa 1,45 kg. '
             'Portatile Rame costa 769 euro, ha 24 GB di RAM e pesa 1,25 kg. '
             'Portatile Brina costa 699 euro, ha 8 GB di RAM e pesa 1,1 kg.')
    question = 'Quale portatile costa al massimo 800 euro, ha almeno 16 GB di RAM e lo preferirei leggero?'
    (answer, source, _), state = spec_comparison_reply(facts + ' ' + question)
    assert source == 'verified_calculation'
    assert 'peso): Rame' in answer and 'Esclusi: Brina (RAM 8 GB)' in answer
    (reordered, source, _), changed = spec_comparison_reply(
        'Anzi, preferirei spendere meno.', previous(answer, source, state))
    assert 'prezzo): Aster' in reordered and 'Esclusi: Brina (RAM 8 GB)' in reordered
    assert changed['spec_comparison']['criteria'] == state['spec_comparison']['criteria']
    changed_budget, second = spec_comparison_reply('E con 740 euro?', previous(reordered, source, changed))
    assert 'Rispettano i vincoli: nessuna opzione' in changed_budget[0]
    assert second['spec_comparison']['preference'] == 'price'


def test_missing_preference_attribute_does_not_disqualify_a_laptop():
    message = ('Portatile Aster costa 749 euro, ha 16 GB di RAM e pesa 1,45 kg. '
               'Portatile Rame costa 769 euro e ha 24 GB di RAM. '
               'Quale portatile costa al massimo 800 euro e ha almeno 16 GB di RAM? Preferirei leggero.')
    (answer, source, _), _ = spec_comparison_reply(message)
    assert source == 'verified_calculation'
    assert 'preferenza da confrontare' in answer and 'Esclusi: nessuna opzione' in answer
    assert 'Aster (prezzo 749 €' in answer and 'Rame (prezzo 769 €' in answer
