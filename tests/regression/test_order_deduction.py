from itertools import permutations
from types import SimpleNamespace

import pytest

from allma_model.utils.order_deduction import order_deduction_reply


@pytest.mark.parametrize('message,outcome', [
    ('A precede B. C segue B. A precede C?', 'entailed'),
    ('A follows B; B follows C. Does A precede C?', 'refuted'),
    ('A va antes de B. C va antes de B. ¿A va antes de C?', 'undetermined'),
    ('X precede Y. Y precede X. A precede B. A precede B?', 'inconsistent'),
    ('X precede Y. X precede X?', 'irreflexive'),
])
def test_strict_order(message, outcome):
    assert order_deduction_reply(message)[1]['outcome'] == outcome


@pytest.mark.parametrize('message', ['Forse A precede B. B precede C. A precede C?',
                                    'A precede B. Se piove B precede C. A precede C?',
                                    'A precede B. Traduci: A precede B?'])
def test_incomplete_parse_falls_through(message):
    assert order_deduction_reply(message) is None


def test_long_order_and_multiple_revisions():
    premises = [f'P{i} precede P{i+1}' for i in range(25)]
    result = order_deduction_reply('. '.join(premises + ['P0 precede P25?']))
    assert result[0][0].endswith('P24 → P25.')
    for change, expected in [('P12 segue P13.', 'undetermined'),
                             ('In realtà P12 precede P13.', 'entailed')]:
        history = [SimpleNamespace(role='assistant', metadata={'decision':result[1]})]
        assert order_deduction_reply('Luna precede Marte.', history) is None
        result = order_deduction_reply(change, history)
        assert result[1]['outcome'] == expected


def test_deductions_match_exhaustive_permutation_oracle():
    items = 'ABCD'
    orders = list(permutations(items))
    relations = [('A', 'B'), ('B', 'C'), ('C', 'D'), ('D', 'A'), ('A', 'C'), ('D', 'B')]
    for mask in range(1, 1 << len(relations)):
        premises = [pair for i, pair in enumerate(relations) if mask & (1 << i)]
        models = [order for order in orders
                  if all(order.index(a) < order.index(b) for a, b in premises)]
        text = '. '.join(f'{a} precede {b}' for a, b in premises)
        for a, b in permutations(items, 2):
            values = {order.index(a) < order.index(b) for order in models}
            expected = {frozenset(): 'inconsistent', frozenset([True]): 'entailed',
                        frozenset([False]): 'refuted', frozenset([True, False]): 'undetermined'}
            reply = order_deduction_reply(f'{text}. {a} precede {b}?')
            assert reply[1]['outcome'] == expected[frozenset(values)]


@pytest.mark.parametrize('message,chain', [
    ('In una mostra inventata, il quadro Ocra è prima di Giada. '
     'Lilla è prima di Ocra, ma dopo di Rame. '
     'Disponi i quattro quadri nell’ordine corretto e indica il vincolo decisivo.',
     ['Rame', 'Lilla', 'Ocra', 'Giada']),
    ('Duo comes after Estro. the step Nova follows Duo and comes before Zed. '
     'Put the four steps in order and explain why.',
     ['Estro', 'Duo', 'Nova', 'Zed']),
    ('Cobre va antes de Hilo. el paso Marea va después de Hilo, pero antes de Faro. '
     'Ordena los cuatro pasos en el orden correcto.',
     ['Cobre', 'Hilo', 'Marea', 'Faro']),
    ('A precede E e segue Fuori. E precede F. Ordina i quattro nomi.',
     ['Fuori', 'A', 'E', 'F']),
    ('Quarzo precede Onda. Onda precede Cenere. Qual è l’ordine corretto?',
     ['Quarzo', 'Onda', 'Cenere']),
])
def test_complete_order_has_a_stated_premise_for_every_link(message, chain):
    (answer, source, evidence), decision = order_deduction_reply(message)
    assert source == 'verified_deduction'
    assert ' → '.join(chain) in answer
    assert decision['outcome'] == 'unique_order'
    assert decision['premise_count'] == len(chain) - 1
    assert [(step['before'], step['after']) for step in decision['proof']] == list(zip(chain, chain[1:]))
    assert evidence == [step['premise'] for step in decision['proof']]


def test_whole_order_exhaustive_oracle_with_conflicts_and_non_unique_orders():
    items = 'ABCD'
    relations = list(permutations(items, 2))
    orders = list(permutations(items))
    for mask in range(1, 1 << len(relations)):
        premises = [pair for i, pair in enumerate(relations) if mask & (1 << i)]
        if set().union(*map(set, premises)) != set(items):
            continue
        valid = [order for order in orders if all(order.index(a) < order.index(b) for a, b in premises)]
        message = '. '.join([*(f'{a} precede {b}' for a, b in premises), 'Ordina i quattro elementi.'])
        _, decision = order_deduction_reply(message)
        proof = [(step['before'], step['after']) for step in decision['proof']]
        assert all(edge in premises for edge in proof)
        if not valid:
            assert decision['outcome'] == 'inconsistent'
            assert proof[0][0] == proof[-1][1]
        elif len(valid) == 1:
            assert decision['outcome'] == 'unique_order'
            assert proof == list(zip(valid[0], valid[0][1:]))
        else:
            assert decision['outcome'] == 'ambiguous_order'
            examples = [tuple(order) for order in decision['valid_orders']]
            assert len(set(examples)) == 2 and all(example in valid for example in examples)


def test_order_checks_named_cardinality_and_rejects_partial_interpretations():
    (_, _, evidence), decision = order_deduction_reply('Alfa precede Beta. Ordina i tre elementi.')
    assert decision['outcome'] == 'entity_count_mismatch'
    assert not evidence and not decision['proof']
    for text in (
        'Alfa precede Beta, ma forse Gamma precede Alfa. Ordina i tre nomi.',
        'Alfa precede Beta o Gamma. Ordina i tre elementi.',
        'In caso di pioggia, Alfa precede Beta. Ordina i nomi.',
        'Alfa precede Beta. Beta e Gamma sono uguali. Ordina i tre elementi.',
        'Alfa precede Beta. Ordina i nomi al contrario.',
        'Alfa precede Beta. Ordina i nomi e inventa quelli che mancano.',
        'The painting Sun is before the step Sun. What is the correct order?',
    ):
        assert order_deduction_reply(text) is None


def test_correction_of_one_link_preserves_other_links_in_compound_statement():
    _, initial = order_deduction_reply(
        'Lilla è prima di Ocra, ma dopo di Rame. Ocra precede Giada. Ordina i quattro quadri.')
    history = [SimpleNamespace(role='assistant', metadata={'decision': initial})]
    _, corrected = order_deduction_reply('In realtà Lilla segue Ocra.', history)
    assert corrected['outcome'] == 'ambiguous_order'
    history = [SimpleNamespace(role='assistant', metadata={'decision': corrected})]
    _, restored = order_deduction_reply('Lilla precede Ocra.', history)
    assert restored['outcome'] == 'unique_order'
    assert [(s['before'], s['after']) for s in restored['proof']] == [
        ('Rame', 'Lilla'), ('Lilla', 'Ocra'), ('Ocra', 'Giada')]
