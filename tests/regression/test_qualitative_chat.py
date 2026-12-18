from fractions import Fraction
from itertools import combinations, product
from types import SimpleNamespace

import pytest

from allma_model.experience_lab.procedure_experiment import ProcedureStore
from allma_model.experience_lab.procedure_learning_chat import procedure_learning_reply
from allma_model.experience_lab.qualitative_chat import qualitative_reply
from tests.regression.test_exact_text_core import core


_EXAMPLES = ('Impara quando una scheda è archiviabile. '
             'Una scheda firmata, completa, leggibile e timbrata è archiviabile. '
             'Una scheda non firmata, non completa, non leggibile e non timbrata non è archiviabile.')


def _outcome(values):
    return values['firmata'] and values['completa']


def _example(values):
    attributes = ', '.join(name if value else 'non ' + name for name, value in values.items())
    return f'Una scheda {attributes} è archiviabile?'


def _direct(path, text, history=(), conversation='first', user='u'):
    answer, decision = qualitative_reply(text, history, path, user, conversation)
    return answer[0], [SimpleNamespace(role='assistant', metadata={'decision': decision})]


def test_chat_learns_non_numeric_rule_and_applies_to_unseen_combination(core):
    core._llm.generate.side_effect = AssertionError('The qualitative learner must run without a model')
    cid = core.start_conversation('u')
    reply = core.process_message('u', cid, _EXAMPLES)
    assert 'ipotesi' in reply.content
    store = ProcedureStore(core.procedure_store_dir)
    sizes = []
    while (state := store.dialogue('u'))['question']:
        if state['phase'] == 'distinguish':
            sizes.append(len(state['candidates']))
        assert store.lookup(state['name'], owner='u') is None
        core.process_message('u', cid, 'Sì' if _outcome(state['values']) else 'No')
    assert sizes and all(before > after for before, after in zip(sizes, [*sizes[1:], 1]))
    assert state['phase'] == 'verified' and len(state['confirmation']) == 4
    entry = store.lookup(state['name'], owner='u')
    assert entry['plan'] == {'operator': 'all', 'conditions': {'firmata': True, 'completa': True}}
    names = entry['attributes']
    observed = [row['attributes'] for row in state['observed'] + state['confirmation']]
    for wanted in (True, False):
        new_case = next(values for vector in product((False, True), repeat=len(names))
                        if (values := dict(zip(names, vector))) not in observed and _outcome(values) is wanted)
        result = core.process_message('u', cid, _example(new_case))
        assert result.is_valid and result.metadata['decision']['outcome'] is wanted
        assert result.metadata['decision']['source'] == 'qualitative_rule'
    assert store.lookup(state['name'], owner='other') is None
    assert qualitative_reply(_example(new_case), [], core.procedure_store_dir, 'other', 'first') is None
    core._llm.generate.assert_not_called()


def test_resume_preserves_question_and_contradiction_blocks_learning(tmp_path):
    first, history = _direct(tmp_path, _EXAMPLES)
    store = ProcedureStore(tmp_path)
    initial = store.dialogue('u')
    assert qualitative_reply('No', history, tmp_path, 'u', 'elsewhere') is None
    assert qualitative_reply('No', history, tmp_path, 'other', 'first') is None
    assert procedure_learning_reply('Ottengo 100', history, tmp_path, 'u', 'first') is None
    assert store.dialogue('u') == initial
    resumed, history = _direct(tmp_path, 'Riprendi la verifica', conversation='second')
    assert resumed == 'Riprendo la verifica salvata. ' + first
    assert store.dialogue('u')['question'] == initial['question']
    while (state := store.dialogue('u'))['phase'] == 'distinguish':
        answer = 'Sì' if _outcome(state['values']) else 'No'
        _, history = _direct(tmp_path, answer, history, conversation='second')
    assert state['phase'] == 'confirm'
    reply, _ = _direct(tmp_path, 'No' if _outcome(state['values']) else 'Sì', history, conversation='second')
    assert 'contraddice' in reply and store.lookup(initial['name'], owner='u') is None


_MIXED = ('Impara quando una richiesta è ammissibile con soglie da 90 a 110. '
          'Una richiesta firmata e completa con punteggio 150.25 è ammissibile. '
          'Una richiesta non firmata e non completa con punteggio 50,5 non è ammissibile.')


def test_chat_learns_one_rule_for_a_quality_and_an_exact_threshold(core):
    core._llm.generate.side_effect = AssertionError('Learning and applying a mixed rule is local')
    cid = core.start_conversation('u')
    reply = core.process_message('u', cid, _MIXED)
    assert 'ipotesi' in reply.content and 'con punteggio' in reply.content
    store = ProcedureStore(core.procedure_store_dir)
    for _ in range(20):
        state = store.dialogue('u')
        if not state['question']:
            break
        assert store.lookup(state['name'], owner='u') is None
        values = state['values']
        expected = values['firmata'] and Fraction(values['punteggio']) >= 100
        core.process_message('u', cid, 'Sì' if expected else 'No')
    assert state['phase'] == 'verified'
    assert state['candidates'] == [{'operator': 'all', 'conditions': {'firmata': True},
                                   'threshold': {'field': 'punteggio', 'boundary': 100, 'at_least': True}}]
    verified = [row['attributes'] for row in state['confirmation']]
    observed = [row['attributes'] for row in state['observed']]
    assert len(verified) == 4 and all(values not in observed for values in verified)
    assert sum(row['outcome'] for row in state['confirmation']) == 2
    assert any({**values, 'firmata': not values['firmata']} in verified for values in verified)

    for attributes, expected in (('completa, firmata con punteggio 100', True),
                                 ('completa, firmata con punteggio 99,99999', False),
                                 ('completa, non firmata con punteggio 100', False)):
        text = f'Una richiesta {attributes} è ammissibile?'
        result = core.process_message('u', cid, text)
        assert result.is_valid and result.metadata['decision']['outcome'] is expected
        assert result.metadata['decision']['source'] == 'qualitative_rule'
        assert qualitative_reply(text, [], core.procedure_store_dir, 'other', 'first') is None
    for value in ('', ' con punteggio circa 100', ' con importo 100'):
        result = core.process_message('u', cid, f'Una richiesta completa, firmata{value} è ammissibile?')
        assert 'valore esatto' in result.content
    core._llm.generate.assert_not_called()


def test_disjunction_with_negative_threshold_stays_inactive_when_refuted(tmp_path):
    examples = ('Impara quando un impianto è sospeso con soglie da -12 a -3. '
                'Un impianto guasto con temperatura -20 è sospeso. '
                'Un impianto non guasto con temperatura 1 non è sospeso.')
    _, history = _direct(tmp_path, examples)
    store = ProcedureStore(tmp_path)
    for _ in range(16):
        state = store.dialogue('u')
        if state['phase'] != 'distinguish':
            break
        values = state['values']
        expected = values['guasto'] or Fraction(values['temperatura']) < -7
        _, history = _direct(tmp_path, 'Sì' if expected else 'No', history)
    assert state['phase'] == 'confirm'
    assert state['candidates'] == [{'operator': 'any', 'conditions': {'guasto': True},
                                   'threshold': {'field': 'temperatura', 'boundary': -7, 'at_least': False}}]
    values = state['values']
    expected = values['guasto'] or Fraction(values['temperatura']) < -7
    reply, _ = _direct(tmp_path, 'No' if expected else 'Sì', history)
    assert 'contraddice' in reply and store.lookup(state['name'], owner='u') is None


def test_combined_rule_proves_each_of_four_predicates_and_applies_to_new_cases(tmp_path):
    examples = ('Impara quando un certificato è valido con soglie da 98 a 108. '
                'Un certificato firmato e completo con punteggio 115 e indice 80 è valido. '
                'Un certificato non firmato e non completo con punteggio 80 e indice 115 non è valido.')
    reply, history = _direct(tmp_path, examples)
    assert 'ipotesi' in reply and 'indice' in reply and 'punteggio' in reply
    store = ProcedureStore(tmp_path)
    for _ in range(25):
        state = store.dialogue('u')
        if not state['question']:
            break
        assert store.lookup(state['name'], owner='u') is None
        v = state['values']
        expected = v['firmato'] and v['completo'] and Fraction(v['indice']) < 101 and Fraction(v['punteggio']) >= 104
        _, history = _direct(tmp_path, 'Sì' if expected else 'No', history)
    assert state['phase'] == 'verified' and len(state['confirmation']) == 6
    assert state['candidates'] == [{
        'operator': 'all', 'conditions': {'completo': True, 'firmato': True},
        'thresholds': [{'field': 'indice', 'boundary': 101, 'at_least': False},
                       {'field': 'punteggio', 'boundary': 104, 'at_least': True}],
    }]
    observed = [row['attributes'] for row in state['observed']]
    tests = [row['attributes'] for row in state['confirmation']]
    assert all(case not in observed for case in tests)
    baseline = tests[0]
    changed = [set(key for key in baseline if baseline[key] != case[key]) for case in tests]
    assert all({field} in changed for field in baseline)
    for attributes, expected in (('completo, firmato con indice 100,9 e punteggio 104', True),
                                 ('completo, firmato con indice 101 e punteggio 104', False),
                                 ('completo, non firmato con indice 100,9 e punteggio 104', False),
                                 ('completo, firmato con indice 100,9 e punteggio 103,99', False)):
        text = f'Un certificato {attributes} è valido?'
        (answer, _, _), decision = qualitative_reply(text, [], tmp_path, 'u', 'new chat')
        assert answer.startswith('Sì,' if expected else 'No,')
        assert decision['source'] == 'qualitative_rule' and decision['outcome'] is expected


def test_same_measure_can_have_a_lower_and_upper_threshold(tmp_path):
    examples = ('Impara quando un pacco è accettato con soglie da 4 a 8. '
                'Un pacco sigillato con peso 6 è accettato. '
                'Un pacco non sigillato con peso 11 non è accettato.')
    _, history = _direct(tmp_path, examples)
    store = ProcedureStore(tmp_path)
    for _ in range(20):
        state = store.dialogue('u')
        if not state['question']:
            break
        case = state['values']
        valid = case['sigillato'] and 5 <= Fraction(case['peso']) < 8
        _, history = _direct(tmp_path, 'Sì' if valid else 'No', history)
    assert state['phase'] == 'verified'
    assert state['candidates'][0]['thresholds'] == [{'field': 'peso', 'boundary': 5, 'at_least': True},
                                                  {'field': 'peso', 'boundary': 8, 'at_least': False}]


def test_learns_conjunction_with_alternatives_and_refuses_a_counterexample(tmp_path):
    examples = ('Impara quando un filtro è utilizzabile con soglie da 100 a 108. '
                'Un filtro pulito e tarato con indice 110 è utilizzabile. '
                'Un filtro non pulito e non tarato con indice 98 non è utilizzabile.')
    store = ProcedureStore(tmp_path)
    for user in ('verified', 'refuted'):
        _, history = _direct(tmp_path, examples, user=user)
        for _ in range(25):
            state = store.dialogue(user)
            if not state['question']:
                break
            assert store.lookup(state['name'], owner=user) is None
            row = state['values']
            expected = row['pulito'] and (row['tarato'] or Fraction(row['indice']) >= 104)
            if user == 'refuted' and state['phase'] == 'confirm':
                expected = not expected
            _, history = _direct(tmp_path, 'Sì' if expected else 'No', history, user=user)
        assert state['phase'] == user
        if user == 'refuted':
            assert store.lookup(state['name'], owner=user) is None
            continue
        assert state['candidates'] == [{
            'operator': 'all', 'conditions': {'pulito': True},
            'group': {'operator': 'any', 'conditions': {'tarato': True},
                      'threshold': {'field': 'indice', 'boundary': 104, 'at_least': True}},
        }]
        training = [item['attributes'] for item in state['observed']]
        proofs = [item['attributes'] for item in state['confirmation']]
        assert all(row not in training for row in proofs)
        for key in ('pulito', 'tarato', 'indice'):
            assert any({name for name in left if left[name] != right[name]} == {key}
                       and a['outcome'] != b['outcome'] for a, b in combinations(state['confirmation'], 2)
                       for left, right in [(a['attributes'], b['attributes'])])
        for case, expected in (('pulito, tarato con indice 102,37', True),
                               ('pulito, non tarato con indice 104', True),
                               ('non pulito, tarato con indice 106,21', False),
                               ('pulito, non tarato con indice 103,99', False)):
            _, decision = qualitative_reply(f'Un filtro {case} è utilizzabile?', [], tmp_path, user, 'new chat')
            assert decision['source'] == 'qualitative_rule' and decision['outcome'] is expected
            assert decision['expression'] == 'pulito e (tarato o indice ≥ 104)'


def test_learns_disjunction_with_a_qualitative_conjunction(tmp_path):
    _, history = _direct(tmp_path, _EXAMPLES)
    store = ProcedureStore(tmp_path)
    for _ in range(16):
        state = store.dialogue('u')
        if not state['question']:
            break
        v = state['values']
        expected = v['timbrata'] or (v['firmata'] and v['completa'])
        _, history = _direct(tmp_path, 'Sì' if expected else 'No', history)
    assert state['phase'] == 'verified'
    assert state['candidates'] == [{'operator': 'any', 'conditions': {'timbrata': True},
                                   'group': {'operator': 'all', 'conditions': {'completa': True, 'firmata': True}}}]


def test_chat_learns_two_alternative_groups_with_independent_thresholds(core):
    examples = ('Impara quando un modulo è idoneo con soglie da 98 a 106. '
                'Un modulo firmato e controllato con indice 98 e punteggio 110 è idoneo. '
                'Un modulo non firmato e non controllato con indice 112 e punteggio 96 non è idoneo.')
    core._llm.generate.side_effect = AssertionError('The verified groups are evaluated locally')
    cid = core.start_conversation('u')
    result = core.process_message('u', cid, examples)
    assert 'ipotesi' in result.content
    store = ProcedureStore(core.procedure_store_dir)
    sizes = []
    for _ in range(25):
        state = store.dialogue('u')
        if not state['question']:
            break
        assert store.lookup(state['name'], owner='u') is None
        if state['phase'] == 'distinguish':
            sizes.append(len(state['candidates']))
        values = state['values']
        expected = ((values['controllato'] and Fraction(values['indice']) < 101)
                    or (values['firmato'] and Fraction(values['punteggio']) >= 104))
        core.process_message('u', cid, 'Sì' if expected else 'No')
    assert sizes[-1] == 2 and all(before > after for before, after in zip(sizes, sizes[1:]))
    assert state['phase'] == 'verified'
    assert store.lookup(state['name'], owner='u')['plan'] == {
        'operator': 'any', 'conditions': {}, 'groups': [
            {'operator': 'all', 'conditions': {'controllato': True},
             'threshold': {'field': 'indice', 'boundary': 101, 'at_least': False}},
            {'operator': 'all', 'conditions': {'firmato': True},
             'threshold': {'field': 'punteggio', 'boundary': 104, 'at_least': True}},
        ],
    }
    checked = state['confirmation']
    formation = [row['attributes'] for row in state['observed']]
    assert all(row['attributes'] not in formation for row in checked)
    changed = [
        {field for field, value in a['attributes'].items() if value != b['attributes'][field]}
        for a, b in combinations(checked, 2) if a['outcome'] != b['outcome']
    ]
    assert all({field} in changed for field in ('controllato', 'firmato', 'indice', 'punteggio'))
    fresh_chat = core.start_conversation('u')
    for values, expected in (('controllato, non firmato con indice 100,99 e punteggio 103,98', True),
                             ('non controllato, firmato con indice 101,01 e punteggio 104', True),
                             ('controllato, firmato con indice 100,8 e punteggio 104,21', True),
                             ('controllato, firmato con indice 101 e punteggio 103,91', False),
                             ('controllato, non firmato con indice 101,19 e punteggio 106,33', False)):
        answer = core.process_message('u', fresh_chat, f'Un modulo {values} è idoneo?')
        decision = answer.metadata['decision']
        assert answer.is_valid and decision['source'] == 'qualitative_rule' and decision['outcome'] is expected
        assert decision['expression'] == '(controllato e indice < 101) o (firmato e punteggio ≥ 104)'
    core._llm.generate.assert_not_called()


def test_two_qualitative_groups_remain_inactive_if_a_confirmation_disagrees(tmp_path):
    store = ProcedureStore(tmp_path)
    for user in ('verified', 'refuted'):
        _, history = _direct(tmp_path, _EXAMPLES, user=user)
        for _ in range(16):
            state = store.dialogue(user)
            if not state['question']:
                break
            values = state['values']
            expected = (values['completa'] or values['firmata']) and (values['leggibile'] or values['timbrata'])
            if user == 'refuted' and state['phase'] == 'confirm':
                expected = not expected
            _, history = _direct(tmp_path, 'Sì' if expected else 'No', history, user=user)
        assert state['phase'] == user
        entry = store.lookup(state['name'], owner=user)
        if user == 'verified':
            assert entry['plan'] == {
                'operator': 'all', 'conditions': {}, 'groups': [
                    {'operator': 'any', 'conditions': {'completa': True, 'firmata': True}},
                    {'operator': 'any', 'conditions': {'leggibile': True, 'timbrata': True}},
                ],
            }
        else:
            assert entry is None


@pytest.mark.parametrize(('positive', 'negative'), [
    ('0101', '0010'), ('0101', '1000'), ('0110', '0001'), ('0110', '1000'),
    ('1001', '0010'), ('1001', '0100'), ('1010', '0001'), ('1010', '0100'),
])
def test_distinguishing_questions_preserve_new_confirmations(tmp_path, positive, negative):
    fields = ('completa', 'firmata', 'leggibile', 'timbrata')

    def describe(bits):
        return ', '.join(field if bit == '1' else f'non {field}' for field, bit in zip(fields, bits))

    def qualifies(values):
        return (values['completa'] or values['firmata']) and (values['leggibile'] or values['timbrata'])

    _, history = _direct(tmp_path, 'Impara quando una scheda è archiviabile. '
                         f'Una scheda {describe(positive)} è archiviabile. '
                         f'Una scheda {describe(negative)} non è archiviabile.')
    store = ProcedureStore(tmp_path)
    for _ in range(16):
        state = store.dialogue('u')
        if not state['question']:
            break
        assert store.lookup(state['name'], owner='u') is None
        _, history = _direct(tmp_path, 'Sì' if qualifies(state['values']) else 'No', history)

    assert state['phase'] == 'verified'
    observed = {tuple(row['attributes'][field] for field in fields) for row in state['observed']}
    confirmations = state['confirmation']
    checked = {tuple(row['attributes'][field] for field in fields) for row in confirmations}
    assert len(checked) == len(confirmations) and observed.isdisjoint(checked)
    assert sum(row['outcome'] for row in confirmations) >= 2
    assert sum(not row['outcome'] for row in confirmations) >= 2

    for bits in product((False, True), repeat=len(fields)):
        text = _example(dict(zip(fields, bits)))
        answer, decision = qualitative_reply(text, [], tmp_path, 'u', 'application')
        assert answer[1] == 'verified_deduction'
        assert decision['outcome'] is qualifies(dict(zip(fields, bits)))


@pytest.mark.parametrize(('positive', 'negative', 'refute'), [
    ('1100', '1010', False), ('1110', '1000', False), ('1100', '1010', True),
])
def test_planned_questions_reach_fresh_confirmation(tmp_path, positive, negative, refute):
    fields = ('completa', 'firmata', 'leggibile', 'timbrata')

    def describe(bits):
        return ', '.join(field if bit == '1' else f'non {field}' for field, bit in zip(fields, bits))

    def qualifies(values):
        return values['timbrata'] or (values['completa'] and values['firmata'])

    _, history = _direct(tmp_path, 'Impara quando una scheda è archiviabile. '
                         f'Una scheda {describe(positive)} è archiviabile. '
                         f'Una scheda {describe(negative)} non è archiviabile.')
    store = ProcedureStore(tmp_path)
    for _ in range(16):
        state = store.dialogue('u')
        if not state['question']:
            break
        assert store.lookup(state['name'], owner='u') is None
        expected = qualifies(state['values'])
        if refute and state['phase'] == 'confirm' and len(state['confirmation']) == len(state['queue']) - 1:
            expected = not expected
        _, history = _direct(tmp_path, 'Sì' if expected else 'No', history)

    assert state['phase'] == ('refuted' if refute else 'verified')
    observed = {tuple(row['attributes'][field] for field in fields) for row in state['observed']}
    proofs = state['confirmation']
    checked = {tuple(row['attributes'][field] for field in fields) for row in proofs}
    assert len(checked) == len(proofs) >= 4 and observed.isdisjoint(checked)
    entry = store.lookup(state['name'], owner='u')
    if refute:
        assert entry is None
    else:
        assert sum(row['outcome'] for row in proofs) >= 2
        assert sum(not row['outcome'] for row in proofs) >= 2
        assert entry['status'] == 'active' and entry['validation'] == proofs


@pytest.mark.parametrize('mode', ['answered', 'unknown', 'contradiction'])
def test_relevance_is_separate_from_independent_confirmation(tmp_path, mode):
    examples = ('Impara quando una scheda è archiviabile. '
                'Una scheda non completa, non firmata, non leggibile, timbrata è archiviabile. '
                'Una scheda non completa, firmata, non leggibile, non timbrata non è archiviabile.')
    reply, history = _direct(tmp_path, examples)
    store = ProcedureStore(tmp_path)
    conversation = 'first'
    clarified = False
    for _ in range(20):
        state = store.dialogue('u')
        if not state['question']:
            break
        assert store.lookup(state['name'], owner='u') is None
        if state['phase'] == 'relevance':
            assert not clarified and 'non so' in reply
            assert qualitative_reply('Sì', history, tmp_path, 'u', 'elsewhere') is None
            conversation = 'resumed'
            resumed, history = _direct(tmp_path, 'Riprendi la verifica', conversation=conversation)
            assert resumed.endswith(reply)
            text = 'Sì' if state['field'] in ('completa', 'firmata', 'timbrata') else 'No'
            if mode == 'unknown':
                text = 'Non lo so'
            clarified = True
        else:
            values = state['values']
            expected = values['timbrata'] or (values['completa'] and values['firmata'])
            if mode == 'contradiction' and state['phase'] == 'confirm' and len(state['queue']) == len(state['confirmation']) + 1:
                expected = not expected
            text = 'Sì' if expected else 'No'
        reply, history = _direct(tmp_path, text, history, conversation=conversation)
    assert clarified
    entry = store.lookup(state['name'], owner='u')
    if mode == 'unknown':
        assert state['phase'] == 'incomplete' and not state.get('relevance') and entry is None
    elif mode == 'contradiction':
        assert state['phase'] == 'refuted' and entry is None
    else:
        assert state['phase'] == 'verified' and entry['status'] == 'active'
        assert len(entry['relevance']) == 1 and entry['relevance'][0]['source'] == 'user_report'
        checks = entry['validation']
        assert all(sum(row['outcome'] is outcome for row in checks) >= 2 for outcome in (True, False))
        observations = entry['formation'] + checks
        assert len({tuple(sorted(row['attributes'].items())) for row in observations}) == len(observations)


def test_fresh_checks_can_disprove_an_incorrect_relevance_answer(tmp_path):
    examples = ('Impara quando una scheda è archiviabile. '
                'Una scheda completa, firmata, leggibile, timbrata è archiviabile. '
                'Una scheda non completa, firmata, non leggibile, non timbrata non è archiviabile.')
    _, history = _direct(tmp_path, examples)
    store = ProcedureStore(tmp_path)
    for _ in range(20):
        state = store.dialogue('u')
        if not state['question']:
            break
        if state['phase'] == 'relevance':
            assert state['field'] == 'completa'
            response = 'No'  # The user underestimates the role of this attribute.
        else:
            values = state['values']
            result = values['timbrata'] or (values['completa'] and values['firmata'])
            response = 'Sì' if result else 'No'
        _, history = _direct(tmp_path, response, history)
    assert state['phase'] == 'refuted' and state['confirmation']
    assert store.lookup(state['name'], owner='u') is None


def test_premature_application_explains_pending_verification_in_its_chat(tmp_path):
    _, history = _direct(tmp_path, _EXAMPLES)
    store = ProcedureStore(tmp_path)
    for _ in range(20):
        state = store.dialogue('u')
        if state['phase'] == 'confirm' and len(state['queue']) - len(state['confirmation']) == 1:
            break
        _, history = _direct(tmp_path, 'Sì' if _outcome(state['values']) else 'No', history)
    question = _example(state['values'])
    assert qualitative_reply(question, [], tmp_path, 'u', 'elsewhere') is None
    reply, history = _direct(tmp_path, question, history)
    assert 'manca una conferma' in reply and store.dialogue('u') == state
    assert qualitative_reply('Sì', history, tmp_path, 'u', 'first') is None
    _, history = _direct(tmp_path, 'Riprendi la verifica', history)
    _direct(tmp_path, 'No' if _outcome(state['values']) else 'Sì', history)
    assert 'smentito' in _direct(tmp_path, question)[0]
    assert store.lookup(state['name'], owner='u') is None


@pytest.mark.parametrize("correct_hint", [True, False])
def test_group_checks_reconsider_alternative_pairs(tmp_path, correct_hint):
    examples = ('Impara quando una scheda è archiviabile. '
                'Una scheda non completa, non firmata, non leggibile, timbrata è archiviabile. '
                'Una scheda completa, firmata, leggibile, timbrata non è archiviabile.')
    _, history = _direct(tmp_path, examples)
    store = ProcedureStore(tmp_path)
    for _ in range(20):
        state = store.dialogue('u')
        if not state['question']:
            break
        if state['phase'] == 'relevance':
            # The report excludes "completa" in both sessions. Only the
            # independent concrete answers reveal whether it really matters.
            result = state['field'] != 'completa'
        else:
            v = state['values']
            result = ((not v['leggibile'] or (not correct_hint and v['completa']))
                      and (not v['firmata'] or not v['timbrata']))
        _, history = _direct(tmp_path, 'Sì' if result else 'No', history)
    assert state['relevance']
    assert state['phase'] == ('verified' if correct_hint else 'refuted')
