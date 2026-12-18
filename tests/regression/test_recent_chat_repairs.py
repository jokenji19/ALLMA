from unittest.mock import Mock

import pytest

from allma_model.core.autobiographical_identity import POLICY_VERSION, history_eligible
from allma_model.core.response_feedback import latest_correction
from allma_model.utils.answer_stream import AnswerStream
from allma_model.utils.dialogue_output import project_answer
from allma_model.utils.source_claims import unbacked_source_claim
from tests.regression.test_exact_text_core import core


def test_real_chat_questions_use_the_clock_and_calendar_reference(core):
    core._tool_system_time = Mock(return_value='2026-12-14 21:07:55')
    chat = core.start_conversation('u')
    for question, snippets in (
        ('Molto bene, che ora è', ('21:07',)),
        ('Quanti giorni abbiamo in 1 anno', ('365', '366')),
        ('Come mai sono 365 giorni?', ('365,2422', '400')),
        ('Voglio una spiegazione scientifica', ('stagioni', '97 giorni', '365,2425')),
        ('Mi piace come spiegazione, ma non devi sempre scrivermi ciao all’inizio. Solo quando ci salutiamo, va bene?',
         ('Ti saluterò quando ci salutiamo',)),
    ):
        reply = core.process_message('u', chat, question)
        assert reply.is_valid and all(snippet in reply.content for snippet in snippets)
        assert not reply.content.startswith('Ciao')
    core._tool_system_time.assert_called_once()
    core._llm.generate.assert_not_called()


@pytest.mark.parametrize(('question', 'fragment'), [
    ('Chi era Alessandro magno?', 're di Macedonia'),
    ('Who was Alexander the Great?', 'king of Macedonia'),
    ('¿Quién fue Alejandro Magno?', 'rey de Macedonia'),
])
def test_historical_biography_has_a_local_source(core, question, fragment):
    reply = core.process_message('u', core.start_conversation('u'), question)
    assert fragment in reply.content
    assert 'pers' in reply.content.lower()
    assert reply.metadata['reference_review']['citation']['url'].startswith('https://www.iranicaonline.org/')
    assert reply.metadata['reference_review']['network_used'] is False
    core._llm.generate.assert_not_called()


def seed_disputed_turn(core, chat, question, wrong):
    memory = core.conversational_memory
    core._store_user_message(chat, question, {'source': 'user_statement'}, 'u')
    memory.store_message(chat, wrong, {'identity_policy': POLICY_VERSION, 'is_valid': True,
                                       'source': 'model_generated'}, 'assistant', 'u')


def test_inline_historical_correction_rechecks_and_disputes_persisted_answer(core):
    question = 'Chi era Alessandro magno?'
    wrong = 'Alessandro Magno era un re che ha unito l’Impero di Roma con la sua capitale, Atene.'
    correction = 'Alessandro magno non ha mai unificato roma con la sua capitale atene'
    chat = core.start_conversation('u')
    seed_disputed_turn(core, chat, question, wrong)
    reply = core.process_message('u', chat, correction)
    assert 'Rettifico' in reply.content and 're di Macedonia' in reply.content
    assert reply.metadata['reference_review']['fact'] == 'alexander_macedon'
    assert latest_correction(core.conversational_memory, 'u', question, chat) == correction
    old = next(row for row in core.conversational_memory.get_conversation_history(chat) if row.content == wrong)
    assert not history_eligible(old)
    assert old.metadata['response_feedback']['status'] == 'user_correction'
    core._llm.generate.assert_not_called()


def test_unsupported_correction_stays_attributed_to_user_offline(core):
    question = 'Chi era Carlo Cattaneo?'
    chat = core.start_conversation('u')
    seed_disputed_turn(core, chat, question, 'Carlo Cattaneo ha fondato il Politecnico di Milano.')
    note = 'Carlo Cattaneo non ha mai fondato il Politecnico di Milano.'
    reply = core.process_message('u', chat, note)
    assert reply.metadata['source'] == 'correction_pending_source'
    assert not reply.metadata['reference_review']['truth_verified']
    assert latest_correction(core.conversational_memory, 'u', question, chat) == note
    core._llm.generate.assert_not_called()


def test_stream_and_final_remove_only_unsolicited_opening():
    request = 'Spiegami le fasi lunari'
    events = []
    stream = AnswerStream(request, events.append)
    pieces = ['Ci', 'ao.', '\n\nLe fasi', ' dipendono dalla geometria.']
    for part in pieces:
        stream.feed(part)
    stream.feed('', final=True)
    final = project_answer(''.join(pieces), request)
    assert final.reasons == ('unsolicited_greeting',)
    assert ''.join(event['content'] for event in events) == final.text
    assert project_answer('Ciao! Come stai?', 'Ciao').text.startswith('Ciao!')
    assert project_answer('Ciao! Ci vediamo domani.', 'Scrivi un saluto').text.startswith('Ciao!')
    assert project_answer('Ciao! La Luna orbita attorno alla Terra.', 'Spiega in una frase.').text.startswith('La Luna')


def test_unperformed_source_verification_cannot_be_claimed():
    assert unbacked_source_claim('I dati sono basati su documenti storici primari e fonti secondarie verificate.')
