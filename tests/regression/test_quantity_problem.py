import pytest

from allma_model.utils.exact_text import text_transform_reply
from allma_model.utils.premise_dialogue import premise_reply
from allma_model.utils.relational_reasoning import relational_reasoning_reply


@pytest.mark.parametrize(('text', 'expected'), [
    ('Su 29 pastelli, 8 sono gialli. Se aggiungo altre 7 gialli e poi tolgo 2 gialli, quante sono in tutto?', '34'),
    ('Un autobus ha 35 posti. Fanno tre fermate e a ognuna scendono due persone e ne salgono quattro. '
     'Con 18 persone iniziali quante persone sono a bordo alla fine?', '24'),
    ('Ogni secchio contiene dodici litri. Devo riempire 11 secchi e ne ho già riempiti 4. Quanti litri servono ancora?', '84'),
    ('Un carrello trasporta 17 tavole per viaggio. Quanti viaggi servono per portarne 87?', '6'),
])
def test_exact_prose_quantities_use_the_same_workspace(text, expected):
    (answer, source, _), decision = relational_reasoning_reply(text+' Rispondi solo con un numero.')
    assert (answer, source) == (expected, 'verified_calculation')
    premises = decision['workspace']['premises']
    assert decision['solution'] == expected
    assert premises[-1]['relation'] == 'quantity_goal'
    assert all(p['provenance']['text'] in text for p in premises)
    assert set(decision['workspace']['proof']) == {p['id'] for p in premises}


@pytest.mark.parametrize('text', [
    'Ogni secchio contiene dodici litri. Devo riempire 11 vasche e ne ho già riempite 4. Quanti litri servono ancora?',
    'Su circa 32 monete, 8 sono dorate. Se aggiungo altre 7 dorate, quante sono in tutto?',
    'Un carrello trasporta 17 tavole per viaggio. Quanti viaggi servono per portarne 87, anche se ne posso lasciare 3?',
    'Un autobus ha 21 posti. Fanno tre fermate e a ognuna scendono due persone e ne salgono quattro. '
    'Con 18 persone iniziali quante persone sono a bordo alla fine?',
])
def test_partial_or_incompatible_premises_do_not_become_a_certified_number(text):
    assert relational_reasoning_reply(text) is None


def test_missing_document_is_a_clarification_with_a_different_origin_from_a_cycle():
    gap = 'Qual è il codice dispositivo sulla scheda che non ti ho mostrato?'
    (answer, source, _), decision = premise_reply(gap)
    assert 'scheda' in answer and source == 'reasoning_clarification'
    assert decision['outcome'] == 'missing_data'
    assert premise_reply(gap.replace('non ti ho', 'ti ho')) is None
    _, conflict = relational_reasoning_reply('Dado precede Sale. Sale precede Dado. Qual è l’ordine?')
    assert conflict['outcome'] == 'inconsistent'
    assert conflict['workspace']['proof']


def test_exact_text_edits_keep_whitespace_and_do_not_wrap_alphabet_boundaries():
    assert text_transform_reply('Copia esattamente il testo tra virgolette, senza virgolette: «area  319».')[0] == 'area  319'
    assert text_transform_reply('Scrivi solo la lettera che viene subito dopo H nell’alfabeto latino.')[0] == 'I'
    assert text_transform_reply('Scrivi solo la lettera che viene subito dopo Z nell’alfabeto latino.') is None
    assert text_transform_reply('Copia esattamente «dato» senza virgolette e poi spiegalo.') is None
