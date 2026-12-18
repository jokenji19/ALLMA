"""Bounded reasoning followed by a reserved answer budget on the same prompt."""
import time
from .generation_control import check_cancelled
from .output_contract import complete_sentence_prefix
from .repetition_guard import repetition_start, completion_with_compat


def bounded_completion(llm, prompt, kwargs, thought_budget, callback=None, cancel_event=None,
                       allow_repetition=False, answer_grammar=None, answer_sentence_limit=None,
                       prompt_token_ids=None, context_limit=None):
    total_budget = int(kwargs['max_tokens'])
    if total_budget < 2 or int(thought_budget) < 1:
        raise ValueError("A positive reasoning budget and at least two total tokens are required")
    thought_budget = min(int(thought_budget), total_budget - 1 if context_limit is not None else total_budget // 2)
    started = time.perf_counter()
    first_token_ms = None
    stages = []

    def stage(stage_prompt, budget, stops, grammar=None, sentence_limit=None):
        nonlocal first_token_ms
        check_cancelled(cancel_event)
        options = dict(kwargs, max_tokens=budget, stop=stops, stream=True)
        if grammar is not None:
            options['grammar'] = grammar
        output = completion_with_compat(llm, stage_prompt, options)
        text = ''
        generated = ''
        finish = None
        try:
            for chunk in output:
                check_cancelled(cancel_event)
                choice = chunk['choices'][0]
                token = choice.get('text', '')
                generated += token
                finish = choice.get('finish_reason') or finish
                if token and first_token_ms is None:
                    first_token_ms = (time.perf_counter() - started) * 1000
                candidate = text + token
                loop = None if allow_repetition else repetition_start(candidate, checked_prefix=len(text))
                if loop is not None:
                    text = candidate[:loop]
                    finish = 'repetition'
                    break
                if sentence_limit and (complete := complete_sentence_prefix(candidate, sentence_limit)):
                    if callback and len(complete) > len(text):
                        callback(complete[len(text):])
                    text = complete
                    finish = 'stop'
                    break
                text = candidate
                if callback and token:
                    callback(token)
        finally:
            if hasattr(output, 'close'):
                output.close()
        check_cancelled(cancel_event)
        # Stream API does not guarantee usage; identify these as retokenized counts.
        count = len(llm.tokenize(generated.encode('utf-8')))
        stages.append({'tokens': count, 'budget': budget, 'finish_reason': finish})
        return text, finish

    thought, thought_stop = stage(prompt if prompt_token_ids is None else prompt_token_ids,
                                 thought_budget, list(kwargs.get('stop') or []) + ['</think>'])
    check_cancelled(cancel_event)
    boundary = '\n</think>\n\n'
    if callback:
        callback(boundary)
    # Reserve answer tokens even when the model never closes its reasoning tag.
    answer_prompt = prompt + thought + boundary
    answer_budget = total_budget - thought_budget
    if context_limit is not None:
        # Retokenize the complete prefix. Its length includes the actual thought,
        # the closing tag and any token merges at the phase boundary.
        answer_prompt = llm.tokenize(answer_prompt.encode('utf-8'))
        answer_budget = context_limit - len(answer_prompt)
        if answer_budget < 1:
            raise ValueError('Native context left no room after reasoning')
    answer, finish = stage(answer_prompt, answer_budget, kwargs.get('stop'), answer_grammar, answer_sentence_limit)
    elapsed = time.perf_counter() - started
    count = sum(item['tokens'] for item in stages)
    prompt_count = len(llm.tokenize(prompt.encode('utf-8')) if prompt_token_ids is None else prompt_token_ids)
    return {
        'choices': [{'text': thought + boundary + answer, 'finish_reason': finish or 'unknown'}],
        'usage': {'completion_tokens': count, 'prompt_tokens': prompt_count, 'total_tokens': prompt_count + count},
        'budget_meta': {'reasoning_tokens': stages[0]['tokens'], 'answer_tokens': stages[1]['tokens'],
                        'reasoning_finish_reason': thought_stop,
                        'reasoning_truncated': thought_stop in ('length', 'max_tokens', 'repetition'),
                        'reasoning_budget': thought_budget,
                        'answer_budget': answer_budget, 'token_count_source': 'retokenized',
                        'generation_ms': elapsed * 1000, 'ttft_ms': first_token_ms,
                        'generation_tok_s': count / elapsed if elapsed else None},
    }
