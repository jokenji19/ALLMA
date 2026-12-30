"""Bounded reasoning followed by a reserved answer budget on the same prompt."""
import re
import time
from .generation_control import check_cancelled
from .output_contract import complete_sentence_prefix
from .repetition_guard import repetition_start, completion_with_compat


# An introductory acknowledgment alone often carries no information about
# what happened. Only the automatic social boundary can move by one sentence.
_ACKNOWLEDGMENT = re.compile(
    r"(?:ehi|ah|oh|wow|ok(?:ay)?|capisco(?: (?:perfettamente|bene))?"
    r"(?: (?:la )?(?:tua )?(?:situazione|frustrazione|delusione))?|"
    r"grazie per (?:il (?:tuo )?messaggio|aver(?:mi|lo) (?:scritto|detto))|"
    r"thanks? for (?:sharing|your message)|"
    r"i (?:see|understand|hear you)|oh no|that['’]s (?:great|wonderful))"
    r"[.!?…]+", re.I
)


def _echo_or_filler(opening, reports):
    """Only for an automatic social boundary, never an explicit user limit."""
    if not reports or len(opening) > 400:
        return False
    def words(text):
        return re.findall(r"[^\W_]+", text.casefold())
    tokens = words(opening)
    if not tokens:
        return False
    if len(tokens) <= 4 and set(tokens) <= {
        'ah', 'oh', 'ehi', 'sì', 'ok', 'ottimo', 'capito', 'che', 'notizia', 'bene', 'bello', 'wow',
        'certo', 'i', 'see', 'okay', 'yes', 'got', 'it', 'understand',
    }:
        return True
    if any(tokens == words(report) for report in reports):
        return True
    # The first self-attributed sentence would be rejected by final review.
    # Let the same generation produce a possible independent reaction. The
    # full candidate still goes through every ordinary check before delivery.
    from .output_contract import borrowed_user_experience
    return any(borrowed_user_experience(opening, report) for report in dict.fromkeys(reports))


def bounded_completion(llm, prompt, kwargs, thought_budget, callback=None, cancel_event=None,
                       allow_repetition=False, answer_grammar=None, answer_sentence_limit=None,
                       prompt_token_ids=None, context_limit=None, reasoning_grace=0, reply_openings=(),
                       reuse_spare_tokens=False):
    total_budget = int(kwargs['max_tokens'])
    if total_budget < 2 or int(thought_budget) < 1:
        raise ValueError("A positive reasoning budget and at least two total tokens are required")
    thought_budget = min(int(thought_budget), total_budget - 1 if context_limit is not None else total_budget // 2)
    # The caller includes the optional extension in max_tokens. Keep both
    # stages within that allocation even if a caller has very little room.
    grace = (min(max(int(reasoning_grace), 0), 8, total_budget - thought_budget - 1)
             if prompt_token_ids is not None else 0)
    started = time.perf_counter()
    first_token_ms = None
    stages = []

    def stage(stage_prompt, budget, stops, grammar=None, sentence_limit=None, landing=False):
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
                if (landing and token and not finish and re.search(r'[.!?。！？\n]\s*$', candidate)
                        and len(llm.tokenize(candidate.encode('utf-8'))) >= thought_budget):
                    text = candidate
                    if callback:
                        callback(token)
                    finish = 'sentence_boundary'
                    break
                if sentence_limit and (complete := complete_sentence_prefix(
                        candidate, sentence_limit, informal=bool(reply_openings))):
                    # The automatic one-sentence boundary belongs to short
                    # conversational turns. A standalone salutation would be
                    # discarded at delivery, leaving no actual reply. Continue
                    # in this same stream until the content sentence instead.
                    if sentence_limit == 1:
                        from .conversation_opening import greeting_prefix
                        intro = greeting_prefix(complete, '')
                        if ((intro and not complete[intro.end():].strip())
                                or _ACKNOWLEDGMENT.fullmatch(complete.strip())
                                or _echo_or_filler(complete, reply_openings)):
                            sentence_limit += 1
                            complete = complete_sentence_prefix(candidate, sentence_limit,
                                                                informal=bool(reply_openings))
                            if not complete:
                                text = candidate
                                if callback and token:
                                    callback(token)
                                continue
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
                                 thought_budget + grace, list(kwargs.get('stop') or []) + ['</think>'], landing=bool(grace))
    check_cancelled(cancel_event)
    boundary = '\n</think>\n\n'
    if callback:
        callback(boundary)
    # Reserve answer tokens even when the model never closes its reasoning tag.
    answer_prompt = prompt + thought + boundary
    answer_budget = total_budget - thought_budget - grace
    reclaimed = 0
    if context_limit is None and reuse_spare_tokens and prompt_token_ids is not None and thought_stop == 'stop':
        # Only a natural stop releases unused tokens. Count the actual native
        # prefix, including the closing delimiter. No extra inference and no
        # change to the original total, thought allowance or thermal limits.
        encoded = llm.tokenize(answer_prompt.encode('utf-8'))
        used = max(stages[0]['tokens'], len(encoded) - len(prompt_token_ids))
        reclaimed = max(0, thought_budget + grace - used)
        answer_budget += reclaimed
        answer_prompt = encoded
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
                        'reasoning_truncated': thought_stop in ('length', 'max_tokens', 'repetition', 'sentence_boundary'),
                        'reasoning_budget': thought_budget + grace,
                        'answer_budget': answer_budget, 'unused_reasoning_reallocated': reclaimed,
                        'token_count_source': 'retokenized',
                        'generation_ms': elapsed * 1000, 'ttft_ms': first_token_ms,
                        'generation_tok_s': count / elapsed if elapsed else None},
    }
