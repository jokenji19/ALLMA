from types import SimpleNamespace

import pytest

from allma_model.utils.label_deduction import label_deduction_reply, parse_label_puzzle
from allma_model.utils.output_contract import requested_word_limit, word_count


ITALIAN = (
    'Hai tre scatole etichettate Mele, Arance e Mele e Arance. Ogni scatola contiene rispettivamente '
    'solo mele, solo arance oppure entrambe, e tutte le etichette sono sbagliate. Puoi estrarre un solo '
    'frutto da una sola scatola, senza guardare dentro. Da quale scatola estrai il frutto e come '
    'determini il contenuto esatto di tutte e tre? Spiega il ragionamento in massimo 120 parole.'
)
ENGLISH = (
    'You have three boxes labeled Bolts, Nuts, and Nuts and Bolts. They contain only bolts, only '
    'nuts, or both, and all three labels are wrong. You can draw only one item from one box. '
    'What do you draw from? Explain in at most 80 words.'
)
SPANISH = (
    'Tienes tres cajas etiquetadas Fresas, Peras y Fresas y Peras. Contienen solo fresas, solo peras '
    'o ambas. Todas las etiquetas son incorrectas. Puedes sacar una sola pieza de una sola caja. '
    '¿De cuál? Explica en un máximo de 70 palabras.'
)
FRENCH = (
    'Tu as trois boîtes étiquetées Pommes, Poires et Pommes et Poires. Elles contiennent seulement '
    'des pommes, seulement des poires ou les deux. Toutes les étiquettes sont fausses. '
    'Tu peux tirer un seul fruit dans une boîte. Laquelle ? Explique en 90 mots maximum.'
)


@pytest.mark.parametrize('prompt,labels,limit', [
    (ITALIAN, ('Mele', 'Arance', 'Mele e Arance'), 120),
    (ENGLISH, ('Bolts', 'Nuts', 'Nuts and Bolts'), 80),
    (SPANISH, ('Fresas', 'Peras', 'Fresas y Peras'), 70),
    (FRENCH, ('Pommes','Poires','Pommes et Poires'), 90),
])
def test_two_unique_outcomes_from_one_draw(prompt, labels, limit):
    puzzle = parse_label_puzzle(prompt)
    assert puzzle.labels == labels
    box, branches = puzzle.solve()
    assert box == 2
    assert branches == {0: (1, 2, 0), 1: (2, 0, 1)}
    for layout in branches.values():
        assert sorted(layout) == [0, 1, 2]
        assert all(index != value for index, value in enumerate(layout))
    (text, source, _), decision = label_deduction_reply(prompt)
    assert source == 'verified_deduction'
    assert decision['word_limit'] == limit
    assert word_count(text) <= limit
    assert all(f'«{labels[index]}» → {labels[value]}' in text
               for layout in branches.values() for index, value in enumerate(layout[:2]))


@pytest.mark.parametrize('prompt', [
    'Traduci: ' + ITALIAN,
    '«' + ITALIAN + '»',
    ITALIAN.replace('tutte le etichette sono sbagliate','una sola etichetta è sbagliata'),
    ITALIAN.replace('un solo frutto','due frutti'),
    ITALIAN.replace('tutte le etichette sono sbagliate','tutte le etichette sono sbagliate, tranne una'),
    ITALIAN.replace('determini','ipotizzi') + ' Rispondi solo con JSON.',
])
def test_other_requests_are_not_silently_rewritten_as_the_puzzle(prompt):
    assert label_deduction_reply(prompt) is None


def test_retry_uses_only_the_users_premises():
    history = [SimpleNamespace(role='user',content=ITALIAN),
               SimpleNamespace(role='assistant',content='Arate. Mele contiene Mele.')]
    assert label_deduction_reply('Riprova.',history) == label_deduction_reply(ITALIAN)
    assert label_deduction_reply('Riprova.',history + [
        SimpleNamespace(role='user',content='Riprova.'),
        SimpleNamespace(role='assistant',content='Lo stesso errore.'),
    ]) == label_deduction_reply(ITALIAN)
    assert label_deduction_reply('Riprova.',history + [
        SimpleNamespace(role='user',content='Che ore sono?'),
        SimpleNamespace(role='assistant',content='Non ho un orologio.'),
    ]) is None


def test_small_limit_keeps_both_branches_or_reports_that_they_do_not_fit():
    short, decision = label_deduction_reply(ITALIAN.replace('120', '25'))
    assert short[1] == 'verified_deduction'
    assert '**Mele**' in short[0] and '**Arance**' in short[0]
    assert decision['observed_word_count'] <= 25
    tiny, decision = label_deduction_reply(ITALIAN.replace('120', '1'))
    assert tiny[1] == 'deduction_limit'
    assert decision['observed_word_count'] == 1


@pytest.mark.parametrize('message, expected', [
    ('Spiega in massimo 120 parole.',120),
    ('Spiega in 120 parole al massimo.',120),
    ('Write the answer in at most 20 words.',20),
    ('Explica en un máximo de 45 palabras.',45),
    ('Explique en 60 mots maximum.',60),
    ('Erkläre in höchstens 50 Wörtern.',50),
    ('Explique em até 40 palavras.',40),
    ('Usa la frase «Spiega in massimo 120 parole».',None),
    ('Non rispondere in massimo 120 parole.',None),
    ('Descrivi il concorso con elaborati di massimo 120 parole.',None),
])
def test_word_limit_explicit_request(message, expected):
    assert requested_word_limit(message) == expected
