from types import SimpleNamespace

import pytest

from allma_model.utils.runtime_capabilities import capability_reply, self_description_reply
from tests.regression.test_exact_text_core import core


@pytest.mark.parametrize('prompt, text', [
    ('Quanto sei brava?', 'calcoli precisi'), ('How capable are you?', 'exact calculations'),
    ('¿Qué tan buena eres?', 'cálculos exactos'),
])
def test_capability_assessment_is_grounded_without_inference(core, prompt, text):
    core._llm.generate.side_effect = AssertionError('The assessment should use the wired capabilities')
    cid = core.start_conversation('u')
    reply = core.process_message('u', cid, prompt)
    assert reply.is_valid and text in reply.content
    assert reply.metadata['generation']['llm_used'] is False
    core._llm.generate.assert_not_called()


def test_quoted_missing_assessment_uses_the_recorded_failure(core):
    core._llm.generate.side_effect = AssertionError('No new inference is needed')
    cid = core.start_conversation('u')
    for role, content, metadata in (
        ('user', 'Quanto sei brava?', {}),
        ('assistant', '', {'is_valid': False, 'delivery_state': 'unresolved',
                          'generation': {'status': 'identity_conflict'}, 'turn_review': {'repair_status': 'power_limit'}}),
        ('user', 'Perché non hai risposto?', {}),
        ('assistant', 'Ho bisogno di controllare il contesto.', {'is_valid': True, 'source': 'model_generated'}),
    ):
        core.conversational_memory.store_message(cid, content, metadata, role, 'u')
    message = 'Prima ti ho fatto questa domanda: " Quanto sei brava? " e tu non hai risposto. Perché?'
    response = core.process_message('u', cid, message)
    assert response.is_valid and response.metadata['evidence'] == ['Quanto sei brava?']
    assert all(text in response.content for text in ('identità', 'temperatura', 'calcoli precisi'))
    core._llm.generate.assert_not_called()


def test_a_failure_reason_is_never_inferred_from_an_unrelated_chat_turn():
    history = [SimpleNamespace(role='user', content='Quanto sei brava?'),
               SimpleNamespace(role='assistant', metadata={'is_valid': False,
                               'generation': {'status': 'identity_conflict'}})]
    unrelated = 'Prima ti ho chiesto «Quanto fa 9 più 3?» e tu non hai risposto. Perché?'
    assert self_description_reply(unrelated, SimpleNamespace(), history) is None
    assert capability_reply('Traduci «Quanto sei brava?»', SimpleNamespace(), []) is None
    generic = self_description_reply('Perche non hai risposto alla mia domanda', SimpleNamespace(), history)
    assert 'identità' in generic[0] and 'temperatura' not in generic[0]


@pytest.mark.parametrize('prompt', [
    'E cosa sai fare allma', 'Quindi tu cosa puoi fare di preciso?', 'E quali sono le tue capacità, Allma?',
])
def test_conversational_capability_question_uses_runtime_instead_of_backend_identity(core, prompt):
    core._llm.generate.side_effect = AssertionError('The runtime knows its own capabilities')
    cid = core.start_conversation('u')
    reply = core.process_message('u', cid, prompt)
    assert reply.is_valid and 'calcoli aritmetici' in reply.content
    assert reply.metadata['source'] == 'runtime_capabilities'
    core._llm.generate.assert_not_called()
