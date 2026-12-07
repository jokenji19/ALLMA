from fractions import Fraction
from itertools import product
from types import SimpleNamespace

import pytest

from allma_model.utils.relational_reasoning import relational_reasoning_reply


WORKFLOW = ('A precede B. B precede C. C ha lo stesso stato di D. D è acceso. '
            'Qual è lo stato dell’ultimo?')
MACHINE = ('Una macchina raddoppia un numero, poi somma 6; una seconda macchina divide il risultato per 4. '
           'Si ottiene 8. Qual era il numero iniziale? Scrivi solo il numero.')


def reply(text, prior=None):
    history = [SimpleNamespace(role='assistant', metadata={'decision': prior})] if prior else []
    return relational_reasoning_reply(text, history)


@pytest.mark.parametrize('prompt,last,expected', [
    (WORKFLOW, 'C', 'acceso'),
    ('Iris precedes Hazel; Hazel comes before Ruby. Ruby and Onyx share the same state. '
     'Onyx is off. What is the state of the last item?', 'Ruby', 'off'),
    ('Mar va antes de Río. Río va antes de Nube. Nube y Brisa comparten el mismo estado. '
     'Brisa está encendida. ¿Cuál es el estado del último elemento?', 'Nube', 'encendido'),
    ('Faro è dopo Lago. Bosco viene prima di Lago. '
     'Menta è accesa. Faro ha il medesimo stato di Menta. Qual è lo stato dell’ultimo elemento?', 'Faro', 'acceso'),
    ('Gli interruttori possono essere solo accesi o spenti. Vela precede Luna. Luna precede Sole. '
     'Sole ha uno stato diverso da Quercia. Quercia è spenta. Qual è lo stato dell’ultimo?', 'Sole', 'acceso'),
    ('Orma segue Cedro, ma precede Duna. Duna si trova nello stesso stato di Edera. Edera è spento. '
     'Qual è lo stato dell’ultimo?', 'Duna', 'spento'),
])
def test_order_and_state_are_composed_through_the_shared_workspace(prompt, last, expected):
    (answer, source, evidence), decision = reply(prompt)
    assert source == 'verified_deduction'
    assert decision['source'] == 'mixed_relations'
    assert decision['outcome'] == 'entailed'
    assert decision['states'] == {last: expected}
    assert last in answer and expected in answer
    premises = decision['workspace']['premises']
    assert {'precedes', 'state'} <= {p['relation'] for p in premises}
    assert all(p['provenance']['text'] in prompt for p in premises)
    assert set(decision['workspace']['proof']) == {p['id'] for p in premises}
    assert all(quote in prompt for quote in evidence)


def test_multiple_possible_last_items_can_share_a_known_state():
    question = ('Ambra precede Luna. Ambra precede Sole. Luna ha lo stesso stato di Sole. '
                'Sole è spento. Qual è lo stato dell’ultimo?')
    assert reply(question)[1]['states'] == {'Luna': 'spento', 'Sole': 'spento'}
    missing = question.replace('Luna ha lo stesso stato di Sole. ', '')
    assert reply(missing)[1]['outcome'] == 'undetermined'
    different = missing.replace('Sole è spento.', 'Sole è spento. Luna è accesa.')
    assert reply(different)[1]['outcome'] == 'undetermined'


def test_mixed_overview_and_revisions_keep_provenance_of_unmodified_premises():
    question = WORKFLOW.replace('Qual è lo stato dell’ultimo?', 'Che cosa si può dedurre?')
    (answer, _, _), first = reply(question)
    assert first['states'] == {'C': 'acceso', 'D': 'acceso'}
    assert 'A → B → C' in answer
    correction = 'In realtà D è spento.'
    _, second = reply(correction, first)
    assert second['states'] == {'C': 'spento', 'D': 'spento'}
    initial = first['workspace']['premises']
    effective = second['workspace']['premises']
    assert effective[:-1] == initial[:-1]
    assert effective[-1]['value'] is False
    assert effective[-1]['provenance'] == {'source':'user_statement','revision':1,'text':correction}
    (_, _, _), third = reply('Anzi C precede B.', second)
    assert third['workspace']['premises'][1]['provenance']['revision'] == 2
    assert third['workspace']['premises'][-1] == effective[-1]


@pytest.mark.parametrize('clause', ['A precede B solo se piove e tira vento', 'Forse A precede B',
                                    'Marco sostiene che A precede B', 'A non precede B',
                                    'A precede B oppure C', 'A era prima di B ieri',
                                    'A precede immediatamente B', '«A precede B»',
                                    'A precede B con almeno un elemento in mezzo'])
def test_unparsed_conditions_and_qualifiers_are_not_discarded(clause):
    assert reply(WORKFLOW.replace('A precede B', clause)) is None


def test_difference_needs_a_binary_domain_and_conflicts_block_conclusions():
    _, ambiguous = reply(WORKFLOW.replace('C ha lo stesso stato di D', 'C è diverso da D'))
    assert ambiguous['outcome'] == 'missing_property'
    blocked_state = WORKFLOW.replace('D è acceso.', 'D è acceso. C è spento.')
    blocked_order = WORKFLOW.replace('B precede C.', 'B precede C. C precede A.')
    for text, kinds in ((blocked_state, {'same_state', 'state'}), (blocked_order, {'precedes'})):
        _, decision = reply(text)
        workspace = decision['workspace']
        assert decision['outcome'] == 'inconsistent'
        assert 'states' not in decision
        assert {workspace['premises'][index - 1]['relation'] for index in workspace['proof']} == kinds


def test_machine_equation_is_verified_forward_and_recomputed_after_a_correction():
    (answer, source, evidence), first = reply(MACHINE)
    assert (answer, source) == ('13', 'verified_deduction')
    assert all(premise in MACHINE for premise in evidence)
    assert first['verification'] == {'left': '8', 'right': '8', 'steps': [
        {'premise': 1, 'input': '13', 'output': '26'},
        {'premise': 2, 'input': '26', 'output': '32'},
        {'premise': 3, 'input': '32', 'output': '8'},
    ]}
    premises = first['workspace']['premises']
    assert premises[0]['subject'] == 'x'
    assert all(previous['target'] == next_step['subject'] for previous, next_step in zip(premises, premises[1:]))
    (answer, _, _), second = reply('In realtà il risultato è 9.', first)
    assert answer == '15' and second['verification']['left'] == second['verification']['right'] == '9'
    assert second['workspace']['premises'][:-1] == first['workspace']['premises'][:-1]
    assert second['workspace']['premises'][-1]['provenance']['text'] == 'In realtà il risultato è 9.'
    assert reply('In realtà il risultato è 9.') is None


@pytest.mark.parametrize('question,value', [
    ('Parto da un numero. Lo moltiplico per 7, poi sottraggo 4. Il risultato è 31. Qual era il numero iniziale?', '5'),
    ('Parto da un numero. Lo divido per 3; aggiungo 0,1. Si ottiene -0,4. Qual è il numero di partenza?', '-3/2'),
    ('Risolvi per t: (3*t - 2)/4 = 7', '10'),
    ('Solve for z: -4*z + 13 = z - 2', '3'),
    ('Resuelve para t: t / 3 + 0.25 = 0.75', '3/2'),
])
def test_new_equation_forms(question, value):
    _, decision = reply(question)
    assert decision['solution'] == value
    assert decision['verification']['left'] == decision['verification']['right']


@pytest.mark.parametrize('question,outcome', [
    ('Risolvi per x: 2*x + 1 = 2*x + 1', 'undetermined'),
    ('Risolvi per x: 2*x + 1 = 2*x + 2', 'inconsistent'),
    ('Parto da un numero. Lo moltiplico per 0. Il risultato è 0. Qual era il numero iniziale?', 'undetermined'),
    ('Parto da un numero. Lo moltiplico per 0. Il risultato è 3. Qual era il numero iniziale?', 'inconsistent'),
])
def test_equations_without_a_unique_solution(question, outcome):
    _, decision = reply(question)
    assert decision['outcome'] == outcome
    assert 'solution' not in decision


@pytest.mark.parametrize('question', [
    'Risolvi per x: x*x = 4',
    'Risolvi per x: 1/(x+1) = 4',
    'Risolvi per x: x/0 = 1',
    'Risolvi per x: 2*x + y = 1',
    'Risolvi per x: x**999 = 2',
    'Risolvi per x: x + open(1) = 2',
    'Parto da un numero. Lo moltiplico per 7. Il risultato è forse 21, oppure 28. Qual era il numero iniziale?',
    'Parto da un numero. Lo moltiplico per 7. Il risultato è 21 oppure 28. Qual era il numero iniziale?',
    'Parto da un numero. Lo moltiplico per 7. Qual era il numero iniziale?',
    'Una macchina raddoppia un numero. Una seconda macchina somma 5. Si ottiene 9. Qual era il numero iniziale?',
    'Una macchina raddoppia un numero. Una seconda macchina divide un numero per 3. Si ottiene 9. Qual era il numero iniziale?',
])
def test_no_guessing_from_nonlinear_incomplete_or_disconnected_premises(question):
    assert reply(question) is None


def test_generated_linear_equations_are_verified_at_exact_roots():
    for a, b, d in product((-7, -2, 1, 4), (-3, 0, 7), (-6, -2, 0, 5, 11)):
        _, decision = reply(f'Risolvi per u: ({a})*u + ({b}) = ({d})')
        assert Fraction(decision['solution']) == Fraction(d - b, a)
        assert Fraction(decision['verification']['left']) == Fraction(decision['verification']['right']) == d
