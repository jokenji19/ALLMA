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
    from itertools import permutations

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
