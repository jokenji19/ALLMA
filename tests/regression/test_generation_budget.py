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
