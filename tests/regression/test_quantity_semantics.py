from fractions import Fraction

import pytest

from allma_model.utils.relational_reasoning import relational_reasoning_reply


def reply(text):
    return relational_reasoning_reply(text)


def test_a_subset_and_an_extra_group_have_different_roles():
    part = 'Ho 22 fiches,   di cui 6 rosse. Quante fiches ho in tutto? Rispondi solo con un numero.'
    plus = 'Ho 22 fiches più 6 rosse. Quante fiches ho in tutto? Rispondi solo con un numero.'
    for message,result,roles in ((part,'22',['total','subset']),(plus,'28',['total','add'])):
        (text,source,_),decision=reply(message)
        assert (text,source)==(result,'verified_calculation')
        assert decision['roles']==roles
        premises=decision['workspace']['premises']
        assert all(p['provenance']['text'] in message for p in premises)
        assert premises[-1]['provenance']['source']=='user_request'


def test_uncertainty_and_conflicting_counts_are_distinct():
    (rough,_,_),estimate=reply('Ho circa 42 fogli. Ne tolgo 5. Quanti fogli ho in totale?')
    assert '37' in rough and estimate['precision']=='approximate'
    (clarification,source,_),needed=reply('Ho 24 fogli. Aggiungo 4 fogli bianchi. Quanti fogli bianchi ho?')
    assert source=='reasoning_clarification' and needed['outcome']=='missing_data'
    assert 'bianchi' in clarification
    (_,_,_),contradiction=reply('Ho 7 fogli, di cui 10 bianchi. Quanti fogli ho in tutto?')
    assert contradiction['outcome']=='inconsistent' and 'solution' not in contradiction


def test_negation_carries_a_role_through_the_workspace():
    (_,_,_),decision=reply('Ci sono 12 tappeti. Non ne aggiungo 3. Quanti tappeti ci sono ora?')
    assert decision['solution']=='12'
    assert decision['roles']==['total','unchanged']


@pytest.mark.parametrize('message, result', [
    ('There are 52 pencils in total. I add 3 pencils, then remove 8 pencils. How many pencils remain? Answer with only a number.', '47'),
    ('Hay quince cartas en total. Quito siete cartas. Luego añado doce cartas. ¿Cuántas cartas quedan? Responde solo con un número.', '20'),
    ('Nel borsello ho 34,50 euro. Ne pago 12,25 e poi mi rimborsano 1,50 euro. Quanti euro ci sono ora nel borsello? Rispondi solo con un numero.', '23.75'),
    ('Percorro tre tratte di 950 metri ciascuna e alla fine cammino per altri 2 km. Quanti km ho percorso complessivamente? Rispondi solo con un numero.', '4.85'),
    ('Ho 5 borse, ognuna con 2 buste da 6 tessere. Regalo 2 buste intere e una tessera sfusa. Quante tessere restano? Rispondi solo con un numero.', '47'),
])
def test_equivalent_roles_compose_with_exact_units_and_numbers(message,result):
    (text,source,_),decision=reply(message)
    assert source=='verified_calculation'
    assert Fraction(text)==Fraction(result)==Fraction(decision['solution'])
    assert all(p['provenance']['text'] in message for p in decision['workspace']['premises'])


def test_condition_and_mixed_referents_do_not_authorize_an_exact_result():
    for text in ('Ho 15 monete. Se piove ne regalo 3. Quante monete restano?',
                 'Ho 15 monete. Tolgo 5 banconote. Quante monete restano?'):
        (_,source,_),decision=reply(text)
        assert source=='reasoning_clarification' and decision['outcome']=='missing_data'
        assert 'solution' not in decision and decision['unresolved_clause'] in text


@pytest.mark.parametrize('question', ['Quanti ne restano?', 'Quanti ce ne sono?', 'Quanti ci sono ora?'])
def test_anaphoric_questions_reuse_the_item_in_the_premises(question):
    message = f'Abbiamo 91 fogli. Ne consegniamo 29. Riceviamo altri 13 fogli. {question} Rispondi solo con un numero.'
    (answer,source,_),decision=reply(message)
    assert (answer,source)==('75','verified_calculation')
    assert decision['roles']==['total','subtract','add']
    assert decision['workspace']['premises'][-1]['subject']=='fogli'


@pytest.mark.parametrize('message, expected_gap, words', [
    ('Ho 14 cucchiai. Aggiungo 9 piatti. Quante stoviglie ho includendo anche quelle che non ho menzionato?',
     'unlisted_count', ('stoviglie','elencato')),
    ('I have 38 books. I add 7 books. How many books do I have including the ones I haven’t listed?',
     'unlisted_count', ('unlisted','books')),
    ('Tengo 20 fichas. Agrego 5 fichas. ¿Cuántas fichas tengo contando también las que no he mencionado?',
     'unlisted_count', ('cantidad','fichas')),
    ('Ho 38 gettoni. Tolgo 7 gettoni e 3 sacchetti che contengono alcuni degli altri gettoni. Quanti gettoni restano?',
     'contained_count', ('gettoni','3 sacchetti')),
    ('Ho 38 gettoni. Tolgo 3 sacchetti che contengono alcuni gettoni. Quanti gettoni restano?',
     'contained_count', ('gettoni','3 sacchetti')),
    ('I have 38 cards. I remove 7 cards and 3 boxes that contain some of the other cards. How many cards are left?',
     'contained_count', ('cards','3 boxes')),
    ('Hay 42 fichas. Quito 5 fichas y 2 bolsas que contienen algunas de las otras fichas. ¿Cuántas fichas quedan?',
     'contained_count', ('fichas','2 bolsas')),
])
def test_asks_for_the_specific_missing_quantity(message, expected_gap, words):
    (answer,source,_),decision=reply(message)
    assert source=='reasoning_clarification' and all(word in answer for word in words)
    assert decision['outcome']=='missing_data' and 'solution' not in decision
    (gap,)=[p for p in decision['workspace']['premises'] if p['relation']=='information_gap']
    assert gap['value']==expected_gap==decision['missing_quantity']
    assert gap['provenance']['text'] in message


def test_a_defined_count_stays_exact_and_a_negated_removal_does_not_ask_for_contents():
    known = reply('Ho 38 gettoni. Tolgo 7 gettoni. Poi ne tolgo altri 3. Quanti ne restano?')
    assert known[1]['solution']=='28' and 'missing_quantity' not in known[1]
    disputed = reply('Ho 38 gettoni. Non tolgo 7 gettoni e 3 sacchetti che contengono alcuni degli altri gettoni. '
                     'Quanti gettoni restano?')
    assert disputed is None or 'missing_quantity' not in disputed[1]
