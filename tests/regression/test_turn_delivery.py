"""Tests for attribution, request scope and completion under an existing token limit."""
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from allma_model.utils.dialogue_continuity import DialogueContinuity
from allma_model.utils.dialogue_pragmatics import interpret, listening_request, new_lookup
from allma_model.utils.generation_budget import bounded_completion
from allma_model.utils.output_contract import borrowed_user_experience
from tests.regression.test_core_response import MemoryProbeEngine, core


def row(text, role='user', **meta):
    return SimpleNamespace(role=role, content=text, metadata=meta)


def read(text, history=()):
    context = DialogueContinuity(text, list(history))
    return interpret(text, list(history), context.thread, context.chat_focus, {})


@pytest.mark.parametrize('lead,answer', [
    ('Ho comprato una lampada per il mio terrazzo.', 'Come la sistemerai sul terrazzo?'),
    ('Sono stata al mercato a ritirare un cesto.', 'Hai trovato il cesto che cercavi?'),
    ('I lost my hearing aid and my wallet.', 'Where did you last have them?'),
])
def test_model_input_keeps_the_original_speaker_in_the_user_turn(core, lead, answer):
    engine = core._llm = MemoryProbeEngine(answer)
    engine.binding.reasoning = True
    engine.generate = Mock(wraps=engine.generate)
    result = core.process_message('u', core.start_conversation('u'), lead)
    assert result.content == answer
    assert engine.messages[-1]['role'] == 'user'
    assert lead in engine.messages[-1]['content']
    assert lead not in engine.messages[0]['content']
    assert engine.generate.call_count == 1
    assert engine.generate.call_args.kwargs['thought_budget'] >= 64


def test_a_closed_reference_keeps_reasoning_and_only_bounds_the_answer(core):
    session = core.start_conversation('u')
    report = 'Io sono tranquilla, la mia collega è impaziente.'
    core.conversational_memory.store_message(session,report,{}, role='user',user_id='u')
    engine = core._llm = MemoryProbeEngine('La tua collega.')
    engine.binding.reasoning = True
    engine.generate = Mock(wraps=engine.generate)
    result = core.process_message('u',session,'Chi è impaziente?')
    assert result.content.rstrip('.') == 'La tua collega'
    assert result.metadata['turn_review']['role_span'] == 'matched'
    opts = engine.generate.call_args.kwargs
    assert opts['thought_budget'] >= 64
    assert opts['answer_sentence_limit'] == 1
    assert engine.generate.call_count == 1


@pytest.mark.parametrize('text', [
    'Ho perso la gara. Mi dai un consiglio per la prossima volta?',
    'I lost the match. Can you give me one tip for the next game?',
])
def test_single_request_keeps_user_evidence(text):
    reading = read(text)
    assert reading.intent == 'single_tip'
    system, data = reading.frame()
    assert data == text and text not in system


@pytest.mark.parametrize('text', [
    'Ho perso la gara. Mi dai un consiglio per la prossima volta e un piano?',
    'Ho perso la gara. Mi dai un consiglio per la prossima volta? Spiegami i passaggi.',
    'Un personaggio dice «Mi dai un consiglio per la prossima volta?»',
    'Ho un problema medico. Mi dai un consiglio per la visita?',
    'Ho perso la gara. Mi dai un consiglio per la prossima volta? Rispondi in JSON.',
])
def test_other_tasks_never_inherit_the_single_suggestion_plan(text):
    reading = read(text)
    assert not reading or reading.intent != 'single_tip'


def test_a_question_about_an_observed_gesture_supersedes_a_pending_question():
    earlier = 'Marta ha conservato un posto per me.'
    history = [row(earlier),row('Che cosa provi? Hai qualche dubbio?', 'assistant')]
    question = 'Secondo te cosa significa quel gesto?'
    assert DialogueContinuity(question, history).question_task is None
    reading = read(question, history)
    assert reading.intent == 'gesture'
    assert reading.reports == (earlier,)
    assert reading.question == question
    assert 'dubbio' not in reading.frame()[1]


@pytest.mark.parametrize('previous', [
    row('Marta ha preparato un regalo per me.', revoked=True),
    row('Marta ha preparato un regalo per me.', source='tool'),
    row('Marta ha preparato un regalo per me.', 'assistant'),
    row('Un regalo per me?'),
])
def test_gesture_does_not_use_unconfirmed_evidence(previous):
    assert not new_lookup('Cosa significa quel gesto?', [previous])


@pytest.mark.parametrize('message, expected', [
    ('Sono esausta e voglio essere ascoltata.', True),
    ('Non sono triste. Vorrei essere ascoltato.', True),
    ('Non voglio essere ascoltato.', False),
    ('Mio cugino mi ha detto che vuole essere ascoltato.', False),
    ('Mi ha detto «voglio essere ascoltata».', False),
])
def test_listening_belongs_to_the_current_speaker(message, expected):
    assert listening_request(message) is expected


def generator(parts, thought='I can finish.', end='stop'):
    def chunks(items, reason):
        for item in items:
            yield {'choices':[{'text':item, 'finish_reason':None}]}
        yield {'choices':[{'text':'', 'finish_reason':reason}]}
    engine = Mock(side_effect=[chunks([thought],end),chunks(parts,'stop')])
    engine.tokenize.side_effect = lambda text: text.split()
    return engine


@pytest.mark.parametrize('end', ['stop', 'length', 'max_tokens', 'repetition'])
def test_spare_budget_comes_only_from_an_actual_early_end(end):
    model = generator(['Done.'], end=end)
    fragments = []
    result = bounded_completion(model, 'Context <think>\n', {'max_tokens':112}, 40,
        prompt_token_ids=[b'Context', b'<think>'], callback=fragments.append,
        reuse_spare_tokens=True)
    stats = result['budget_meta']
    assert stats['reasoning_budget'] == 40
    assert stats['reasoning_finish_reason'] == end
    assert stats['unused_reasoning_reallocated'] == (36 if end == 'stop' else 0)
    assert stats['answer_budget'] == (108 if end == 'stop' else 72)
    assert stats['reasoning_tokens'] + stats['answer_budget'] <= 112
    assert model.call_count == 2
    assert ''.join(fragments) == result['choices'][0]['text']


def test_a_borrowed_opening_is_not_a_valid_completion_boundary():
    report = 'Ho visitato il museo ieri.'
    wrong = 'Ho visitato il museo.'
    real = ' Che cosa ti ha colpito di più?'
    assert borrowed_user_experience(wrong,report)
    engine = generator([wrong,real,' Un secondo argomento.'])
    result = bounded_completion(engine, 'Q', {'max_tokens':192}, 64,
                                answer_sentence_limit=1,reply_openings=(report,))
    answer = result['choices'][0]['text'].split('</think>')[-1].strip()
    assert answer == wrong + real
    # Generation does not rewrite, approve or remove the invalid assertion.
    assert borrowed_user_experience(answer, report)
    assert engine.call_count == 2


@pytest.mark.parametrize('report, anchored, english', [
    ('Ho portato le chiavi.', 'Hai portato le chiavi.', False),
    ("Il taxi è partito e ho perso il treno.", "Il taxi è partito e hai perso il treno.", False),
    ('I lost my coat.', 'You lost your coat.', True),
])
def test_exact_report_reorients_only_the_copied_action(report, anchored, english):
    from allma_model.utils.dialogue_grounding import reanchor_copied_report

    reading = SimpleNamespace(intent='accumulation', reports=(report, '…'), english=english)
    rest = '  How frustrating!' if english else '\nChe disdetta!'
    assert reanchor_copied_report(reading, report + rest) == anchored + rest


@pytest.mark.parametrize('report, opening', [
    ('Ho perso il treno.', 'Ho perso il volo.'),
    ('Ho perso il treno.', 'Ho perso il treno.oggi'),
    ('Marta ha perso il treno.', 'Ho perso il treno.'),
    ('Ho detto che ho perso il treno.', None),
    ('Ho chiesto «Quando torni?» al telefono.', None),
    ('Ho parlato con lei.', None),
    ('Ho pensato che forse arriverà.', None),
    ('I asked if he lost his coat.', None),
    ('I met you at the gym.', None),
    ('Sono stata al cinema.', None),
])
def test_reorientation_excludes_changed_or_uncertain_reports(report, opening):
    from allma_model.utils.dialogue_grounding import reanchor_copied_report

    reading = SimpleNamespace(intent='motive', reports=(report, '…'), english=report.startswith('I '))
    assert not reanchor_copied_report(reading, (opening or report) + ' …')


@pytest.mark.parametrize('intent, more', [('motive', ()), ('single_tip', ('…',)), ('listening', ('…',))])
def test_reorientation_requires_a_supported_follow_up(intent, more):
    from allma_model.utils.dialogue_grounding import reanchor_copied_report

    report = 'Ho perso la borsa.'
    reading = SimpleNamespace(intent=intent, reports=(report, *more), english=False)
    assert not reanchor_copied_report(reading, report + ' …')


@pytest.mark.parametrize('lead, marker', [
    ('Che disdetta.', '**Ripasso:**'),
    ('That sounds rough! 😔', '## Analysis'),
    ('È proprio un bel gesto.', '__Nota__'),
])
def test_spontaneous_boundary_is_independent_of_markdown(lead, marker):
    engine = generator([lead, '\n\n', marker, ' More details.'])
    result = bounded_completion(engine, 'Q', {'max_tokens':192}, 64,
                                answer_sentence_limit=1, reply_openings=('News.',))
    assert result['choices'][0]['text'].split('</think>')[-1].strip() == lead
    assert result['budget_meta']['reasoning_budget'] == 64
    assert engine.call_count == 2


@pytest.mark.parametrize('candidate', [
    'Ne parlo col dott.\n\n**Verdi** domani.',
    'Dice «Certo.\n\n**Arrivo** subito».',
    'Ne parliamo. **Domani** mattina.',
    'Un momento.\n\n**',
    'Un momento.\n\n- Primo punto.',
    'Un momento.\n\n```python',
])
def test_a_markup_fragment_is_not_a_confirmed_boundary(candidate):
    from allma_model.utils.output_contract import complete_sentence_prefix

    assert not complete_sentence_prefix(candidate, 1, informal=True)
    assert not complete_sentence_prefix('Primo passo.\n\n**Secondo**', 1)


def test_unanswered_local_question_does_not_invent_more_chat_turns(core):
    session = core.start_conversation('u')
    message = 'Dove ti ho detto di aver parcheggiato in questa chat?'
    engine = core._llm = MemoryProbeEngine('Non mi hai detto dove hai parcheggiato.')
    engine.binding.reasoning = True
    engine.generate = Mock(wraps=engine.generate)
    result = core.process_message('u', session, message)
    assert result.content == 'Non mi hai detto dove hai parcheggiato.'
    assert engine.generate.call_args.kwargs['answer_sentence_limit'] == 1
    assert engine.generate.call_args.kwargs['thought_budget'] >= 64
    assert engine.generate.call_count == 1


def test_reconnection_is_a_message_from_the_speaker(core):
    message = 'Ho sentito mio zio dopo un anno.'
    engine = core._llm = MemoryProbeEngine('Come ti sei sentito dopo la chiamata?')
    engine.binding.reasoning = True
    result = core.process_message('u',core.start_conversation('u'),message)
    assert result.content == 'Come ti sei sentito dopo la chiamata?'
    assert engine.messages[-1]['content'].strip() == message
    assert message not in engine.messages[0]['content']


def test_company_request_gets_reviewed_before_visible_delivery(core):
    engine = core._llm = MemoryProbeEngine('Di che cosa ti piacerebbe parlare?')
    engine.binding.reasoning = True
    result = core.process_message('u', core.start_conversation('u'),
                                  'Mi sento un po’ solo stasera. Mi fai compagnia?')
    assert result.content == 'Di che cosa ti piacerebbe parlare?'
    assert result.metadata['generation']['delivery_mode'] == 'complete'


def test_gesture_keeps_the_two_messages_without_artificial_labels(core):
    session = core.start_conversation('u')
    report = 'Marta ha conservato un posto per me.'
    question = 'Secondo te cosa significa quel gesto?'
    core.conversational_memory.store_message(session,report,{}, role='user',user_id='u')
    engine = core._llm = MemoryProbeEngine('Potrebbe aver voluto farti sentire parte del gruppo.')
    engine.binding.reasoning = True
    engine.generate = Mock(wraps=engine.generate)
    result = core.process_message('u',session,question)
    assert result.content == 'Potrebbe aver voluto farti sentire parte del gruppo.'
    assert engine.messages[-1]['content'].strip() == report + '\n' + question
    assert report not in engine.messages[0]['content']
    opts = engine.generate.call_args.kwargs
    assert opts['thought_budget'] >= 64
    assert not opts.get('answer_sentence_limit')
    assert engine.generate.call_count == 1


@pytest.mark.parametrize('text', [
    'Dove ti ho detto in questa chat di aver parcheggiato e perché?',
    'Dove ti ho detto in questa chat di aver parcheggiato? Dammi anche le indicazioni.',
    'Where did I park in this chat and why?',
])
def test_multi_part_recall_cannot_use_an_empty_lookup_boundary(text):
    reading = read(text)
    assert not reading or not reading.empty_local_lookup
