from itertools import permutations, product
from fractions import Fraction
from types import SimpleNamespace

import pytest

from allma_model.core.learning_insights import response_origin
from allma_model.utils.quantity_language import Quantity, interpret_quantity
from allma_model.utils.reasoning_answer_review import reasoning_requirement
from allma_model.utils.relational_reasoning import relational_reasoning_reply


def reply(question, previous=None):
    history = [SimpleNamespace(role='assistant', metadata={'decision': previous})] if previous else []
    return relational_reasoning_reply(question, history)


@pytest.mark.parametrize('mode,weather,required', product(
    ('sufficient', 'necessary', 'equivalent'), (None, False, True), (False, True)))
def test_condition_directions_against_exhaustive_linear_orders(mode, weather, required):
    rule = {'sufficient': 'Se piove, Cedro precede Vela',
            'necessary': 'Cedro precede Vela solo se piove',
            'equivalent': 'Cedro precede Vela se e solo se piove'}[mode]
    conditions = ([weather] if weather is not None else [False, True])
    allowed = set()
    for rain, ordering in product(conditions, permutations('CVN')):
        precedes = ordering.index('C') < ordering.index('V')
        if ordering.index('V') > ordering.index('N') or required and not precedes:
            continue
        if mode in ('sufficient', 'equivalent') and rain and not precedes:
            continue
        if mode in ('necessary', 'equivalent') and precedes and not rain:
            continue
        allowed.add(precedes)
    facts = [rule, 'Vela precede Nebbia']
    if weather is not None:
        facts.append('Piove' if weather else 'Non piove')
    if required:
        facts.append('Cedro precede Vela')
    question = '. '.join([*facts, 'Cedro precede Vela?'])
    (_, _, evidence), decision = reply(question)
    expected = {frozenset(): 'inconsistent', frozenset((True,)): 'entailed',
                frozenset((False,)): 'refuted', frozenset((True, False)): 'undetermined'}[frozenset(allowed)]
    assert decision['outcome'] == expected
    assert rule in evidence
    assert decision['workspace']['premises'][0]['condition'] == {
        'name':'rain','value':True,'role':mode,
    }


@pytest.mark.parametrize('question,outcome', [
    ('Faro precede Bosco solo se piove. Faro precede Bosco. Piove?', 'entailed'),
    ('Se la condizione L è vera, la condizione M è vera. '
     'La condizione L è vera. La condizione M è vera?', 'entailed'),
    ('La condizione M è vera solo se la condizione L è vera. '
     'La condizione L è vera. La condizione M è vera?', 'undetermined'),
    ('Only if it rains, Cedar precedes Hazel. Hazel precedes Iris. It rains. Does Cedar precede Hazel?', 'undetermined'),
    ('Si llueve, Cobre precede a Hilo. Hilo precede a Marea. Llueve. ¿Cobre precede a Hilo?', 'entailed'),
    ('Se piove, Faro precede Bosco. Bosco precede Duna. Piove. Qual è l’ordine?', 'unique_order'),
    ('Faro precede Bosco solo se piove. Bosco precede Duna. Piove. Qual è l’ordine?', 'ambiguous_order'),
])
def test_conditional_questions_keep_truth_domains_and_locales(question, outcome):
    assert reply(question)[1]['outcome'] == outcome


def test_new_weather_information_replays_the_mixed_order_task():
    text = ('Se piove, Corallo precede Luna. Luna precede Menta. Menta ha lo stesso stato di Agata. '
            'Agata è accesa. Qual è lo stato dell’ultimo?')
    _, unknown = reply(text)
    assert unknown['outcome'] == 'undetermined'
    assert set(unknown['candidates']) == {'Corallo', 'Menta'}
    _, confirmed = reply('Piove.', unknown)
    assert confirmed['states'] == {'Menta': 'acceso'}
    assert confirmed['workspace']['premises'][-1]['provenance']['text'] == 'Piove.'
    assert confirmed['workspace']['premises'][-1]['provenance']['revision'] == 1
    _, changed = reply('In realtà non piove.', confirmed)
    assert changed['outcome'] == 'undetermined'
    assert changed['workspace']['premises'][-1]['value'] is False


def test_property_and_domain_can_be_supplied_in_separate_turns():
    setup = ('Faro precede Bosco. Bosco precede Duna. Duna è diversa da Quercia. Quercia è spenta. '
             'Qual è lo stato dell’ultimo?')
    (_, source, _), missing = reply(setup)
    assert source == 'deduction_clarification' and missing['outcome'] == 'missing_property'
    assert missing['workspace']['premises'][2]['property'] is None
    (_, source, _), typed = reply('Duna e Quercia hanno stati diversi.', missing)
    assert source == 'deduction_clarification' and typed['outcome'] == 'missing_domain'
    assert typed['workspace']['premises'][2]['property'] == 'state'
    _, resolved = reply('Gli stati possibili sono acceso e spento.', typed)
    assert resolved['states'] == {'Duna': 'acceso'}
    assert resolved['workspace']['premises'][-1]['relation'] == 'state_domain'
    assert resolved['workspace']['premises'][-1]['provenance']['revision'] == 2
    assert reply('Gli stati possibili sono acceso e spento. ' + setup)[1]['outcome'] == 'missing_property'


def test_unbounded_state_domain_can_still_detect_incompatible_equality():
    text = ('Faro precede Bosco. Bosco precede Duna. Duna ha lo stesso stato di Quercia. '
            'Quercia ha lo stesso stato di Pino. Duna e Pino hanno stati diversi. '
            'Qual è lo stato dell’ultimo?')
    assert reply(text)[1]['outcome'] == 'inconsistent'


@pytest.mark.parametrize('observation,precision,value', [
    ('Il risultato è 21', 'exact', '3'),
    ('Il risultato è circa 21', 'approximate', '3'),
    ('Il risultato finale è all’incirca 21', 'approximate', '3'),
    ('Il risultato è compreso fra 14 e 28', 'interval', ['2','4']),
])
def test_quantity_keeps_original_precision_through_verification(observation, precision, value):
    message = f'Parto da un numero. Lo moltiplico per 7. {observation}. Qual era il numero iniziale?'
    (answer, source, _), decision = reply(message)
    assert decision['precision'] == precision
    assert decision['workspace']['premises'][-1]['precision'] == precision
    assert decision[{'exact':'solution','approximate':'estimate','interval':'interval'}[precision]] == value
    origin = response_origin({'source':source,'knowledge_verified':True,'decision':decision})
    if precision == 'approximate':
        assert 'circa 3' in answer and 'solution' not in decision and 'interval' not in decision
        assert origin['label'] == 'Stima dalle premesse'
    elif precision == 'interval':
        assert 'tra 2 e 4' in answer and decision['verification']['endpoints'] == ['14','28']
        assert origin['label'] == 'Intervallo calcolato'


def test_negative_scale_and_precision_changes_in_a_revision():
    question = ('Parto da un numero. Lo moltiplico per -2. Il risultato è compreso tra 4 e 12. '
                'Qual era il numero iniziale?')
    _, first = reply(question)
    assert first['interval'] == ['-6', '-2']
    _, second = reply('In realtà il risultato è circa 8.', first)
    assert second['estimate'] == '-4' and second['precision'] == 'approximate'
    _, third = reply('Anzi il risultato è 8.', second)
    assert third['solution'] == '-4' and third['precision'] == 'exact'
    assert third['workspace']['premises'][0] == first['workspace']['premises'][0]


@pytest.mark.parametrize(('language', 'phrases', 'center'), [
    ('it', ('circa 37', 'all’incirca trentasette', 'un valore prossimo a trentasette'), 37),
    ('it', ('una quarantina', 'approssimativamente 40'), 40),
    ('en', ('approximately seventy-two', 'close to 72'), 72),
    ('es', ('cerca de cuarenta y uno', 'aproximadamente 41'), 41),
])
def test_equivalent_quantities_share_value_and_precision(language, phrases, center):
    for phrase in phrases:
        assert interpret_quantity(phrase, language) == Quantity(Fraction(center), 'approximate')


def test_semantic_parser_does_not_skip_an_unread_operation_or_downgrade_the_estimate():
    assert interpret_quantity('circa diciannove al massimo', 'it') is None
    assert interpret_quantity('entre treinta y uno y cuarenta y tres', 'es') == Quantity(
        (Fraction(31), Fraction(43)), 'interval')
    question = ('We start with a number. We divide it by four. We add a little more. '
                'The output is approximately twenty-three. What was the starting number?')
    assert reply(question) is None
    guard = reasoning_requirement(question)
    assert guard.language == 'en'
    assert guard.issues('The answer is exactly 92.', 'stop') == ['reasoning_precision']


def test_uninterpreted_mixed_premise_requires_clarification():
    question = ('Sole precede Mare. Mare è acceso. Sabbia rimane ferma se cade la rete. '
                'Che stato ha l’ultimo elemento?')
    assert reply(question) is None
    guard = reasoning_requirement(question)
    text, reason = guard.clarification()
    assert reason == 'unparsed_premise'
    assert '«Sabbia rimane ferma se cade la rete»' in text
    for candidate in (
        'Mare è acceso.',
        'L’ultimo elemento è Mare.\nConclusione: Non si può stabilire lo stato.',
        'Non si può stabilire lo stato. L’ultimo elemento è Sole.',
    ):
        assert guard.issues(candidate, 'stop') == ['reasoning_answer_type']
    assert not guard.issues('Non si può stabilire lo stato con questi dati.', 'stop')


@pytest.mark.parametrize(('question','candidate','reason','issues'), [
    ('A precede B forse. B è acceso. Qual è lo stato dell’ultimo?', 'Lo stato dell’ultimo è B.', 'stop', ['reasoning_answer_type']),
    ('A precede B forse. B è acceso. Qual è lo stato dell’ultimo?', 'È acceso.', 'length',
     ['required_answer_incomplete', 'reasoning_answer_type']),
    ('A precede B forse. B è acceso. Qual è lo stato dell’ultimo?', 'Non si può determinare lo stato.', 'stop', []),
    ('Il risultato è circa 21. Qual era il numero iniziale?', 'È esattamente 3.', 'stop', ['reasoning_precision']),
    ('Il risultato è circa 21. Qual era il numero iniziale?', 'Il numero iniziale è circa 3.', 'stop', []),
    ('Il risultato è compreso tra trenta e quaranta. Qual era il numero iniziale?', 'Circa 5.', 'stop', ['reasoning_precision']),
    ('Il risultato è compreso tra trenta e quaranta. Qual era il numero iniziale?', 'È compreso tra 3 e 4.', 'stop', []),
    ('Descrivi uno stato federale.', 'È uno stato.', 'length', []),
])
def test_fallback_review_request_shape_and_truncation(question, candidate, reason, issues):
    assert reasoning_requirement(question).issues(candidate, reason) == issues
