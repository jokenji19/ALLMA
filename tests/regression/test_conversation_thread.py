from types import SimpleNamespace

import pytest

from allma_model.memory_system.conversational_memory import ConversationalMemory
from allma_model.utils.conversation_thread import ConversationThread
from allma_model.utils.dialogue_continuity import DialogueContinuity
from allma_model.utils.dialogue_reasoning import TurnWorkspace


@pytest.mark.parametrize('message, cue', [
    ('Il treno è stato soppresso e ho perso anche l’ultimo autobus. Che fortuna.', 'contrast'),
    ('The printer jammed again and I missed the deadline. Just perfect.', 'contrast'),
    ('Si è alzato il vento e la finestra è ancora spalancata.', 'possible_request'),
    ('That music is pretty loud. I’m trying to concentrate.', 'possible_request'),
    ('Finalmente hanno annullato la multa. Che fortuna.', ''),
    ('Il treno è arrivato in orario. Che fortuna.', ''),
    ('Il treno è arrivato in orario e ho preso anche l’ultimo autobus. Che fortuna.', 'positive_outcome'),
    ('La finestra è aperta e si sta bene.', ''),
    ('Ha detto «il treno è soppresso, che fortuna».', ''),
    ('Spiega l’ironia nella frase «il treno è soppresso, che fortuna».', ''),
])
def test_pragmatic_cues_use_context_not_praise_words_alone(message, cue):
    reading = ConversationThread.read(message, [])
    assert reading.cue == cue
    assert reading.breaks_pending_question == bool(cue)
    if cue:
        assert reading.instruction()


def row(text, role='user'):
    return SimpleNamespace(role=role, content=text, metadata={})


def test_topic_reopen_does_not_answer_an_unrelated_assistant_question():
    current = 'Riprendiamo il plastico del faro. Quale colla dovevo prendere?'
    history = [row('Ieri parlavamo di un libro.'), row('Vuoi un altro romanzo?', 'assistant')]
    continuity = DialogueContinuity(current, history)
    workspace = TurnWorkspace.build(current, continuity, history)
    assert continuity.thread.topic == 'il plastico del faro'
    assert continuity.question_task is None
    assert not workspace.independent
    assert current in workspace.model_request()


def test_followup_loads_condition_without_discarding_its_original_subject():
    prior = 'Torniamo alla gita a Ferrara. Dove devo incontrare Elisa?'
    current = 'E in caso di pioggia?'
    history = [row(prior), row('Al parco.', 'assistant')]
    reading = ConversationThread.read(current, history)
    assert reading.topic == 'gita a Ferrara'
    ordinary = 'Per la gita a Ferrara incontro Elisa al parco.'
    rain = 'Per la gita a Ferrara, se piove incontro Elisa sotto il portico della biblioteca.'
    other = 'Per la gita a Genova, Lorenzo aspetta alla stazione.'
    reports = reading.reports(current, [other, ordinary, rain, prior])
    assert reports == (ordinary, rain)
    assert prior in reading.instruction(reports)
    assert reading.project_history(history, request=current, reports=reports) == []
    assert reading.project_history(history, request=current, reports=(ordinary,)) == history
    changed_topic = ConversationThread.read(current, [*history, row('Parliamo della semina a marzo.')])
    assert not changed_topic.topic


def test_ironic_followup_can_point_back_to_an_actual_user_event():
    first = 'Il treno è stato soppresso e ho perso l’ultimo autobus.'
    reading = ConversationThread.read('Già, mi mancava solo la pioggia.', [
        row(first), row('Ci sono taxi?', 'assistant')])
    assert reading.incident == first
    assert first in reading.instruction()


def test_scoped_report_lookup_keeps_users_and_chat_distinct(tmp_path):
    memory = ConversationalMemory(storage_dir=str(tmp_path))
    uid = 'first'
    chat = memory.create_conversation(uid)
    another = memory.create_conversation(uid)
    foreign = memory.create_conversation('second')
    for index in range(10):
        memory.store_message(another, f'Plastico del faro colla nera, appunto {index}.', {}, 'user', uid)
    memory.store_message(foreign, 'Il plastico del faro usa la colla verde.', {}, 'user', 'second')
    memory.store_message(chat, 'Per il plastico del faro serviva colla bianca.', {}, 'user', uid)
    current = 'Per il plastico del faro, correzione: compra la colla trasparente.'
    memory.store_message(chat, current, {}, 'user', uid)
    memory.store_message(chat, 'Secondo me allora va usata la colla rossa.', {}, 'assistant', uid)
    for index in range(132):
        memory.store_message(chat, f'Appunto {index} sul terrazzo.', {}, 'user', uid)
    assert not any('colla' in item.content for item in memory.recent_messages(128, conversation_id=chat))

    reopened = ConversationalMemory(storage_dir=str(tmp_path))
    records = reopened.search_user_reports(uid, 'plastico del faro', conversation_id=chat)
    assert len(records) == 2
    assert all(record['metadata']['conversation_id'] == chat for record in records)
    candidates = [record['content'] for record in sorted(records, key=lambda record: record['timestamp'])]
    thread = ConversationThread.read('Riprendiamo il plastico del faro. Quale colla dovevo prendere?', [])
    assert thread.reports('Quale colla dovevo prendere?', candidates)[-1] == current


def test_sincere_report_stays_local_without_overriding_the_assistants_question():
    message = 'Il treno è arrivato in orario e ho preso anche l’ultimo autobus. Che fortuna.'
    continuity = DialogueContinuity(message, [row('Sto tornando a casa.'), row('Hai preso il bus?', 'assistant')])
    assert continuity.thread.owns_event and continuity.thread.prefers_local_context
    assert not continuity.thread.cue
    assert continuity.question_task is not None


def test_stale_search_projection_cannot_supply_a_different_chats_report(tmp_path, monkeypatch):
    memory = ConversationalMemory(storage_dir=str(tmp_path), incremental=True)
    uid = 'first'
    chat = memory.create_conversation(uid)
    another = memory.create_conversation(uid)
    memory.store_message(another, 'La colla per il faro era viola.', {}, 'user', uid)
    real = memory.search_user_reports(uid, 'colla viola', conversation_id=another)
    assert len(real) == 1
    # The canonical history carries the real chat even if a stale derived
    # index mislabels the source and nominates it for the current conversation.
    stale = {**real[0], 'metadata': {**real[0]['metadata'], 'conversation_id': chat}}
    monkeypatch.setattr(memory.vector_engine, 'search', lambda **kwargs: [stale])
    assert not memory.search_user_reports(uid, 'colla viola', conversation_id=chat)


def test_recalled_correction_and_exception_are_presented_only_for_the_matching_question():
    regular = 'Torniamo alla gita a Ferrara. Dove devo incontrare Elisa?'
    base = 'Per la gita a Ferrara, aspetto Elisa all’ingresso del museo.'
    update = 'Per la gita a Ferrara, incontro Elisa all’ingresso del parco, non al museo.'
    rain = 'Per la gita a Ferrara, se piove incontro Elisa sotto il portico della biblioteca.'
    reading = ConversationThread.read(regular, [])
    assert reading.language == 'it'
    prompt = reading.instruction((base, update, rain), request=regular)
    assert update in prompt and base not in prompt and rain not in prompt

    followup = 'E in caso di pioggia?'
    reading = ConversationThread.read(followup, [row(regular), row('Al parco.', 'assistant')])
    prompt = reading.instruction((base, update, rain), request=followup)
    assert rain in prompt and base not in prompt and update not in prompt
    assert regular in prompt


def test_pragmatic_response_filters_only_explicit_non_dialogue_scaffolding():
    from allma_model.utils.dialogue_output import project_answer

    message = 'The printer jammed again and I missed the deadline. Just perfect.'
    continuity = DialogueContinuity(message, [])
    prelude = message + '\n\n**Analysis:**\nThe user is frustrated.'
    answer = 'What rotten timing. Did you manage to send it through another way?'
    assert continuity.hold_prefix(message)
    assert continuity.hold_prefix(prelude)
    assert not continuity.hold_prefix(answer)
    assert project_answer(prelude + '\n\n**Response:**\n' + answer, message, continuity).text == answer
    assert project_answer(answer, message, continuity).text == answer
    assert project_answer(prelude, message, continuity).text == ''


def test_ironical_followup_does_not_repeat_the_preceding_acknowledgement():
    previous = 'Eh, ci mancava anche questa.'
    reading = ConversationThread.read('Già, mi mancava solo la pioggia.', [
        row('Il treno è stato soppresso.'), row(previous, 'assistant')])
    assert not reading.usable_reaction(previous)
    assert not reading.usable_reaction('Eh, ci mancava anche questa!')
    assert reading.usable_reaction('Che seccatura, e adesso pure la pioggia.')


def test_subtext_requires_a_remedy_not_a_disputed_action():
    prompt = 'Si è alzato il vento e la finestra è ancora spalancata.'
    thread = DialogueContinuity(prompt, []).thread
    assert thread.cue == 'possible_request'
    assert not thread.usable_reaction('La finestra è aperta, come se avessi deciso di non chiudere la porta.')
    assert not thread.usable_reaction('Con quel vento, potresti chiudere un po’ la porta.')
    assert not thread.usable_reaction('Il vento ha rotto il silenzio. Sembra quasi una poesia. Potresti chiudere la finestra.')
    assert not thread.usable_reaction('Potresti chiudere la finestra. Ho verificato che il vento passa da lì.')
    assert not thread.usable_reaction('**Soluzione:**\nPotresti chiudere la finestra.')
    assert thread.usable_reaction('Con quel vento, potresti chiudere un po’ la finestra.')
    assert thread.usable_reaction('Potresti chiuderla un po’, se il vento dà fastidio.')


def test_indirect_air_request_keeps_the_open_object_in_the_reply():
    thread = DialogueContinuity('It is cold and the door is still wide open.', []).thread
    assert thread.cue == 'possible_request' and thread.practical_object == 'door'
    assert thread.usable_reaction('You could close the door a little.')
    assert not thread.usable_reaction('You could close the window a little.')
    assert 'door' in thread.local_reaction('en')


def test_preview_waits_for_a_usable_reaction():
    from allma_model.utils.answer_stream import AnswerStream

    prompt = 'Il treno è stato soppresso e ho perso anche l’ultimo autobus. Che fortuna.'
    continuity = DialogueContinuity(prompt, [])
    thread = continuity.thread
    unusable = 'Ah, la fortuna è che non ho mai viaggiato solo. Il mio compito è quello di essere un modello linguistico. '
    assert not thread.usable_reaction(unusable)
    events = []
    stream = AnswerStream(prompt, events.append, continuity=continuity)
    stream.feed(unusable)
    assert events == []

    natural = 'Che seccatura, e tutte e due insieme. '
    stream = AnswerStream(prompt, events.append, continuity=continuity)
    stream.feed(natural)
    assert events == [{'type': 'answer', 'content': natural.strip()}]
