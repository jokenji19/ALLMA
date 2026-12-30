from threading import Event
from unittest.mock import Mock
import pytest
from allma_model.utils.generation_budget import bounded_completion
from allma_model.utils.generation_control import GenerationCancelled
from allma_model.utils.thinking_stream import answer_from_completion


def fake_llm():
    calls = []
    def generate(prompt, **kwargs):
        calls.append((prompt, kwargs))
        text = 'Ragionamento incompleto' if len(calls) == 1 else 'Risposta finale.'
        yield {'choices': [{'text': text, 'finish_reason': None}]}
        yield {'choices': [{'text': '', 'finish_reason': 'length' if len(calls) == 1 else 'stop'}]}
    llm = Mock(side_effect=generate)
    llm.tokenize.side_effect = lambda data: list(data.split())
    return llm, calls


def test_exhausted_reasoning_still_reserves_answer_and_reports_stages():
    llm, calls = fake_llm()
    events = []
    result = bounded_completion(llm, '<think>\n', {'max_tokens': 60, 'stop': ['END']}, 20, events.append)
    assert [c[1]['max_tokens'] for c in calls] == [20, 40]
    assert calls[1][0].endswith('Ragionamento incompleto\n</think>\n\n')
    assert answer_from_completion(result['choices'][0]['text'], '<think>') == 'Risposta finale.'
    assert result['budget_meta']['reasoning_finish_reason'] == 'length'
    assert result['choices'][0]['finish_reason'] == 'stop'
    assert ''.join(events) == result['choices'][0]['text']


def test_cancellation_prevents_answer_stage():
    llm, calls = fake_llm()
    event = Event()
    with pytest.raises(GenerationCancelled):
        bounded_completion(llm, '<think>', {'max_tokens': 60}, 20, lambda _: event.set(), event)
    assert len(calls) == 1


def test_reasoning_can_use_more_than_one_third_but_cannot_consume_answer_reserve():
    llm, calls = fake_llm()
    result = bounded_completion(llm, '<think>', {'max_tokens': 60}, 50)
    assert [item[1]['max_tokens'] for item in calls] == [30, 30]
    assert result['budget_meta']['reasoning_truncated'] is True
    assert result['usage']['total_tokens'] == result['usage']['prompt_tokens'] + result['usage']['completion_tokens']


def test_native_window_uses_the_actual_answer_prefix_without_adding_a_pass():
    llm, calls = fake_llm()
    prompt = 'Il compito <think>'
    prefix = list(prompt.encode().split())
    result = bounded_completion(llm, prompt, {'max_tokens': 100}, 70,
                                prompt_token_ids=prefix, context_limit=110)
    assert calls[0][0] == prefix
    assert calls[0][1]['max_tokens'] == 70
    assert calls[1][0] == b'Il compito <think>Ragionamento incompleto\n</think>\n\n'.split()
    assert calls[1][1]['max_tokens'] == 110 - len(calls[1][0])
    assert result['budget_meta']['answer_budget'] == calls[1][1]['max_tokens']
    assert len(calls) == 2


def test_window_policy_preserves_power_and_thermal_limits():
    from dataclasses import replace
    from time import monotonic
    from allma_model.core.system_monitor import MetabolicState
    from allma_model.utils.prompt_budget import context_budget_allowed

    state = MetabolicState(source='android', is_valid=True, observed_at=monotonic(),
                           battery_temp_celsius=34., thermal_api_available=True, thermal_status=1)
    assert context_budget_allowed(state, android=True)
    for limited in (replace(state, thermal_status=2), replace(state, battery_temp_celsius=41.5),
                    replace(state, is_power_save=True), replace(state, energy_level=.10),
                    replace(state, is_valid=False)):
        assert not context_budget_allowed(limited, android=True)


@pytest.mark.parametrize('chunks', [
    ['Ciao!', ' Capisco la tua delusione.', ' Spero che vada meglio.'],
    ['Ciao! Capisco la tua delusione. Spero che vada meglio.'],
    list('Ciao! Capisco la tua delusione. Spero che vada meglio.'),
])
def test_spontaneous_sentence_survives_a_discarded_salutation(chunks):
    from allma_model.utils.dialogue_output import project_answer

    calls = []

    def generate(prompt, **kwargs):
        calls.append(kwargs['max_tokens'])
        for piece in (['...'] if len(calls) == 1 else chunks):
            yield {'choices': [{'text': piece, 'finish_reason': None}]}

    llm = Mock(side_effect=generate)
    llm.tokenize.side_effect = lambda text: text.split()
    fragments = []
    result = bounded_completion(llm, 'Contesto <think>', {'max_tokens': 160}, 64,
                                callback=fragments.append, answer_sentence_limit=1)
    raw = result['choices'][0]['text'].split('</think>')[-1].strip()
    assert project_answer(raw, 'Non sono stato selezionato.').text == 'Capisco la tua delusione.'
    assert calls == [64, 96]
    assert 'Spero' not in ''.join(fragments)


@pytest.mark.parametrize('start', ['Capisco.', 'Ehi!', 'I hear you.', 'Capisco la tua situazione.'])
@pytest.mark.parametrize('limit', [1, 2])
def test_keep_content_after_generic_opening_without_another_generation(start, limit):
    llm = Mock(side_effect=[
        iter([{'choices': [{'text': '...', 'finish_reason': 'stop'}]}]),
        iter({'choices': [{'text': p, 'finish_reason': None}]}
             for p in (start, ' Tutta quella strada per niente!', ' Terza frase.')),
    ])
    llm.tokenize.side_effect = lambda text: text.split()
    result = bounded_completion(llm, 'Q', {'max_tokens': 160}, 64, answer_sentence_limit=limit)
    assert result['choices'][0]['text'].split('</think>')[-1].strip() == start + ' Tutta quella strada per niente!'
    assert llm.call_count == 2


@pytest.mark.parametrize('chunks,used,end', [
    (['Early.', ' Still planning', ' more details.', ' Excess'], 5, 'sentence_boundary'),
    (['A complete early idea.', ' More'], 4, 'sentence_boundary'),
    (['Short.'], 1, 'stop'),
])
def test_optional_reasoning_grace_preserves_ordinary_budget_and_stream(chunks, used, end):
    calls, stream = [], []
    def generate(prompt, **params):
        calls.append((prompt, params['max_tokens']))
        for part in chunks if len(calls) == 1 else ['Final.']:
            yield {'choices': [{'text': part, 'finish_reason': None}]}
        yield {'choices': [{'text': '', 'finish_reason': 'stop'}]}
    llm = Mock(side_effect=generate)
    llm.tokenize.side_effect = lambda text: text.split()
    result = bounded_completion(llm, 'Q', {'max_tokens': 48}, 4,
                                prompt_token_ids=[b'Q'], reasoning_grace=8, callback=stream.append)
    meta = result['budget_meta']
    assert meta['reasoning_tokens'] == used and meta['reasoning_finish_reason'] == end
    assert meta['answer_budget'] == 36 and meta['reasoning_budget'] == 12
    assert calls[0][1] == 12 and len(calls) == 2
    assert ''.join(stream) == result['choices'][0]['text']
    assert 'Excess' not in ''.join(stream)


def test_no_grace_for_legacy_prompt_and_no_fake_natural_closure():
    llm, calls = fake_llm()
    out = bounded_completion(llm,'Q',{'max_tokens': 60},20,reasoning_grace=8)
    assert [opts['max_tokens'] for _, opts in calls] == [20, 40]
    assert out['budget_meta']['reasoning_finish_reason']=='length'
    assert out['budget_meta']['reasoning_truncated']


def test_native_extension_cannot_overrun_a_small_total_or_hide_a_truncation():
    llm, calls = fake_llm()
    out = bounded_completion(llm, 'Q', {'max_tokens': 9}, 4,
                             prompt_token_ids=[b'Q'], reasoning_grace=8)
    sizes = [options['max_tokens'] for prompt, options in calls]
    assert sizes == [8, 1]
    assert out['budget_meta']['reasoning_truncated']


@pytest.mark.parametrize('context_size,window,thought', [
    (128, False, 12), (128, True, 12),
    (54, False, 4), (54, True, 4),
    (58, False, 8),
])
def test_native_adapter_respects_context_and_preserves_answer_capacity(context_size, window, thought):
    from threading import Lock
    from allma_model.llm.mobile_gemma_wrapper import MobileGemmaWrapper
    engine = MobileGemmaWrapper.__new__(MobileGemmaWrapper)
    engine.inference_lock = Lock()
    engine.n_ctx = context_size
    engine.backend_info = {'kind': 'opencl'}
    native = engine.llm = Mock()
    native.tokenize.side_effect = lambda data, **_: data.split()
    native.side_effect = [
        iter([{'choices': [{'text': 'Verifico', 'finish_reason': 'length'}]}]),
        iter([{'choices': [{'text': 'Risposta.', 'finish_reason': 'stop'}]}]),
    ]
    reply = engine.generate('Domanda <think>\n', max_tokens=20, thought_budget=4,
                            native_prompt=True, use_context_budget=window,
                            reasoning_grace=8)
    assert reply.strip() == 'Risposta.'
    thinking, answer = native.call_args_list
    assert thinking.kwargs['max_tokens'] == thought
    assert len(thinking.args[0]) == engine.last_generation['prompt_tokens'] == 2
    assert answer.args[0][:len(thinking.args[0])] == thinking.args[0]
    assert len(answer.args[0]) + answer.kwargs['max_tokens'] <= context_size
    if not window:
        assert answer.kwargs['max_tokens'] == 16
        assert engine.last_generation['max_tokens'] == thought + 16
