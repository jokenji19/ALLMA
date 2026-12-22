from types import SimpleNamespace

import pytest

from allma_model.memory_system.conversational_memory import ConversationalMemory
from allma_model.utils.conversation_language import bilingual_reply, character_language, language_request
from allma_model.utils.dialogue_continuity import DialogueContinuity
from allma_model.utils.dialogue_reasoning import TurnWorkspace
from allma_model.utils.memory_evidence import explicit_memory_request
from allma_model.utils.memory_prompt import memory_prompt_context
from allma_model.utils.prompt_budget import reasoning_budget


@pytest.mark.parametrize('message, expected', [
    ('Spiegamelo in inglese.', ('en', False)),
    ('Spiega il fenomeno in inglese.', ('en', False)),
    ('Da ora in poi rispondi in portoghese.', ('pt', True)),
    ('D’ora in poi scrivi in tedesco.', ('de', True)),
    ('Explain in English why it is warm.', ('en', False)),
    ('From now on answer in English.', ('en', True)),
    ('Responde en español, por favor.', ('es', False)),
    ('Désormais réponds en français.', ('fr', True)),
    ('한국어로 답변해 주세요.', ('ko', False)),
    ('用中文回答。', ('zh', False)),
    ('أجب بالعربية.', ('ar', False)),
    ('In italiano, per favore.', ('it', False)),
    ('Il menu è in inglese e non compare in italiano.', (None, False)),
    ('Mi hanno detto «da ora in poi rispondi in spagnolo». Che ne pensi?', (None, False)),
    ('Traduci «sempre» in inglese.', ('en', False)),
    ('Traduci la locuzione da ora in poi in inglese.', ('en', False)),
    ('Rispondi in italiano, da ora in poi.', ('it', True)),
    ('Non rispondere in francese. Rispondi in italiano.', ('it', False)),
    ('Non rispondere in francese.', (None, False)),
    ('La frase è `rispondi in tedesco`.', (None, False)),
    ('Rispondi in inglese. Anzi, rispondi in italiano.', ('it', False)),
])
def test_instruction_scope(message, expected):
    assert language_request(message) == expected


def test_bilingual_request_does_not_create_permanent_preference():
    request = 'Scrivi un messaggio bilingue in italiano e in inglese.'
    assert bilingual_reply(request)
    assert language_request(request) == (None, False)
    assert not bilingual_reply('I miei amici parlano di una scuola bilingue.')


@pytest.mark.parametrize('message, code', [
    ('친구한테 말하고 싶어요', 'ko'), ('どう思いますか', 'ja'), ('朋友已经到了', 'zh'),
    ('Що ти думаєш?', 'uk'), ('Расскажи мне', 'ru'), ('كيف حالك؟', 'ar'),
    ('Πώς είσαι;', 'el'), ('מה דעתך?', 'he'), ('วันนี้ฉันเหนื่อย', 'th'),
    ('मुझे बताओ कैसे', 'hi'),
])
def test_distinctive_writing_systems(message, code):
    assert character_language(message) == code


@pytest.mark.parametrize('revision', [
    'Anzi venti, falla ancora più breve.', 'Actually, make it lighter.',
    'En fait demain, garde le même ton.', 'Mañana. Mantén el mismo tono.',
    'Morgen, mach es etwas kürzer.',
])
def test_revision_keeps_previous_task(revision):
    history = [SimpleNamespace(role='user', content='Scrivi un breve messaggio a Chiara.', metadata={}),
               SimpleNamespace(role='assistant', content='Ciao Chiara, ti scrivo più tardi.', metadata={})]
    continuity = DialogueContinuity(revision, history)
    workspace = TurnWorkspace.build(revision, continuity, history)
    assert workspace.purpose == 'revision'
    assert workspace.anchor == history[0].content
    assert 'destinatario' in continuity.guidance()
    assert workspace.hold_delivery


def test_language_preference_is_owner_scoped_across_reopen(tmp_path):
    first = ConversationalMemory(storage_dir=str(tmp_path), incremental=True)
    cid = first.create_conversation('u')
    first.update_context(cid, {'reply_language':'fr'}, user_id='u')
    first.update_context(cid, {'reply_language':'de'}, user_id='other')
    reopened = ConversationalMemory(storage_dir=str(tmp_path), incremental=True)
    assert reopened.context_value('u',cid,'reply_language') == 'fr'
    assert reopened.context_value('other',cid,'reply_language') is None


@pytest.mark.parametrize('message', [
    'Ti ricordi qual era il codice originale?', 'Mi ricordi dove ho lasciato la borsa?',
    'Do you remember which train I mentioned?', '¿Recuerdas cuál era la primera parada?',
    'Tu te souviens de ce que je t’ai dit ?', 'Erinnerst du dich, was ich gesagt habe?',
])
def test_explicit_autobiographical_recall_is_not_subordinate_to_decider(message):
    assert explicit_memory_request(message)
    assert not explicit_memory_request('Traduci «Ti ricordi qual era il codice originale?»')


def test_dates_qualify_testimony_without_becoming_new_facts():
    records = [{'content':'Prima prova: A.', 'metadata':{'conversation_id':'old'}, 'timestamp':'2021-02-02T10:00:00'},
               {'content':'Aggiornamento: B.', 'metadata':{'conversation_id':'recent'}, 'timestamp':'2025-01-03T11:00:00'}]
    text = memory_prompt_context(records,'new',lambda s:s)
    assert '2021-02-02' in text and '2025-01-03' in text
    assert 'correzione esplicita più recente' in text


def test_heading_does_not_count_as_a_pending_question():
    from allma_model.utils.conversation_reply import questions, reply_task
    previous = 'Un thermos isola la bevanda.\n\n### Perché funziona?\n\nIl vuoto riduce gli scambi.'
    assert questions(previous) == ()
    actual_question = questions(previous + '\n\nChe cosa bevi di solito?')
    assert actual_question == ('Che cosa bevi di solito?',)
    assert reply_task('Il tè, quasi sempre.', actual_question) is not None
    assert reply_task('Spiega come si forma la rugiada.', ('Quale argomento scegli?',)) is not None


@pytest.mark.parametrize('message, independent', [
    ('Scrivi una guida operativa in italiano per organizzare un archivio fotografico.', True),
    ('Write a guide to catalog family photographs.', True),
    ('Écris un guide pour organiser des photos.', True),
    ('Aiutami a scrivere a un amico: arrivo dieci minuti dopo.', True),
    ('Scrivi un messaggio a un amico usando il testo precedente.', False),
    ('Scrivi una guida per sviluppare il piano di prima.', False),
    ('Scrivi un messaggio a un amico.', False),
])
def test_new_writing_task_only_drops_unrelated_transcript(message, independent):
    history = [SimpleNamespace(role='user', content='Mi spieghi come funziona un thermos?', metadata={}),
               SimpleNamespace(role='assistant', content='Il vuoto riduce gli scambi termici.', metadata={})]
    workspace = TurnWorkspace.build(message, DialogueContinuity(message, history), history)
    assert workspace.independent is independent
    assert workspace.project_history(history) == ([] if independent else history)


@pytest.mark.parametrize('message', [
    'Confronta le alternative e verifica questi vincoli.',
    'Compare the alternatives and verify the constraints.',
    'Compara las alternativas y verifica las restricciones.',
    'Comparez les alternatives et vérifie les contraintes.',
])
def test_extended_reasoning_preserves_the_thermal_and_answer_budget(message):
    assert reasoning_budget(message,'COMPLEX',512) == 256
    assert reasoning_budget(message,'COMPLEX',384) == 192
    assert reasoning_budget(message,'COMPLEX',64) == 21
    assert reasoning_budget('Spiega perché il thermos mantiene il caffè caldo.','COMPLEX',512) == 128
    assert reasoning_budget('Traduci «confronta le alternative e verifica i vincoli».','COMPLEX',512) == 128
