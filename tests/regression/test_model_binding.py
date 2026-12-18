from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
import pytest
from allma_model.llm.model_binding import ModelBinding, NativeCompletion, legacy_messages, saved_model_selection, select_model


TEMPLATE = '{{ bos_token }}{% for m in messages %}[{{ m.role }}]{{ m.content }}{{ eos_token }}{% endfor %}[assistant]'


def test_qwen35_native_binding_keeps_reasoning_independent_of_filename():
    b = binding('qwen35')
    assert b.reasoning
    messages = [{'role':'system','content':'Mi chiamo ALLMA.'}, {'role':'user','content':'Ciao'}]
    assert b.prepare(messages, lambda d:d.split(), 64).prompt.endswith('<think>\n')
    assert b.prepare(messages, lambda d:d.split(), 64, reasoning=False).prompt.endswith('</think>\n\n')


def test_gguf_generation_block_preserves_assistant_history_and_thinking_mode():
    template = (
        '{% for m in messages %}<|im_start|>{{ m.role }}\n'
        '{% if m.role == "assistant" %}{% generation %}{{ m.content }}<|im_end|>{% endgeneration %}'
        '{% else %}{{ m.content }}<|im_end|>{% endif %}\n{% endfor %}'
        '<|im_start|>assistant\n{% if enable_thinking %}<think>{% else %}<think></think>{% endif %}'
    )
    model = ModelBinding({'general.architecture': 'lfm3', 'tokenizer.chat_template': template},
                         eos='<|im_end|>', reasoning=True)
    messages = [
        {'role': 'user', 'content': 'Colore?'},
        {'role': 'assistant', 'content': 'Blu.'},
        {'role': 'user', 'content': 'E la forma?'},
    ]

    for reasoning, suffix in [(True, '<think>'), (False, '<think></think>')]:
        turn = model.prepare(messages, bytes.split, 64, reasoning=reasoning)
        assert '<|im_start|>assistant\nBlu.<|im_end|>' in turn.prompt
        assert turn.prompt.endswith('<|im_start|>assistant\n' + suffix)
        assert turn.stops == ('<|im_end|>',)


def binding(arch='llama', **kwargs):
    return ModelBinding({'general.architecture':arch,'tokenizer.chat_template':TEMPLATE},'<B>','<E>',**kwargs)


def test_metadata_drives_format_reasoning_and_sampling_even_if_model_is_renamed():
    b=binding('qwen3')
    p=b.prepare([{'role':'system','content':'Mi chiamo ALLMA.'},{'role':'user','content':'Domanda'}],lambda data:data.split(),64)
    assert p.prompt.startswith('<B>[system]Mi chiamo ALLMA.')
    assert p.prompt.endswith('<think>\n') and p.reasoning
    assert p.stops==('<E>',) and b.sampling()['top_k']==20
    b=binding('llama');p=b.prepare([{'role':'user','content':'Domanda'}],lambda data:data.split(),64)
    assert not p.reasoning and '<think>' not in p.prompt


def test_minicpm_native_template_sets_thinking_and_its_own_sampling():
    b=ModelBinding({'general.architecture':'llama','tokenizer.ggml.pre':'minicpm5',
        'tokenizer.chat_template':TEMPLATE + "{% if enable_thinking %}<think>\n{% else %}<think>\n\n</think>\n\n{% endif %}"})
    messages=[{'role':'system','content':'Sei ALLMA.'},{'role':'user','content':'Domanda'}]
    for enabled in [True,False]:
        result=b.prepare(messages,lambda data:data.split(),64,reasoning=enabled)
        assert result.reasoning is enabled
        assert result.prompt.strip().endswith('<think>' if enabled else '</think>')
        assert result.prompt.count('<think>') == 1 and 'Sei ALLMA.' in result.prompt
    assert b.sampling() == {'temperature':1.,'top_p':.95,'top_k':40,'min_p':0.}


def test_qwen35_is_default_until_an_explicit_minicpm_selection(tmp_path):
    import json
    from allma_model.llm.model_catalog import MODELS
    qwen,mini=(tmp_path / MODELS[key]['filename'] for key in ('qwen35_2b','minicpm5_2b'))
    qwen.touch()
    mini.touch()
    saved=tmp_path/'model_binding.json'
    assert saved_model_selection(tmp_path,saved) == (qwen,None)
    saved.write_text(json.dumps({'version':1,'model_name':mini.name,'reasoning':True}))
    assert saved_model_selection(tmp_path,saved) == (mini,True)


def test_gemma_keeps_identity_without_unsupported_system_role():
    b=binding('gemma3')
    p=b.prepare([{'role':'system','content':'IDENTITA ALLMA'},{'role':'user','content':'Ciao'}],lambda data:data.split(),64)
    assert '[system]' not in p.prompt
    assert '[user]IDENTITA ALLMA\n\nCiao' in p.prompt


def test_native_context_trims_old_turns_without_cutting_current_request_or_identity():
    b=binding(context_size=180)
    messages=[{'role':'system','content':'IDENTITA ALLMA'},
              {'role':'user','content':'vecchio '*50},{'role':'assistant','content':'risposta '*50},
              {'role':'user','content':'RICHIESTA CORRENTE'}]
    p=b.prepare(messages,lambda data:data.split(),64)
    assert p.history_removed==1 and 'vecchio' not in p.prompt
    assert 'IDENTITA ALLMA' in p.prompt and 'RICHIESTA CORRENTE' in p.prompt
    assert 'vecchio' in messages[1]['content']


def test_missing_native_template_fails_instead_of_assuming_qwen():
    with pytest.raises(ValueError,match='native chat template'):
        ModelBinding({'general.architecture':'unknown'})


def test_explicit_reasoning_capability_and_background_mode():
    b=binding('other',reasoning=True)
    assert b.prepare([{'role':'user','content':'Domanda'}],lambda data:data.split(),64).reasoning
    assert not b.prepare([{'role':'user','content':'Domanda'}],lambda data:data.split(),64,reasoning=False).reasoning
    with pytest.raises(ValueError):
        binding(reasoning='guess')


def test_selection_is_explicit_and_never_based_on_file_size(tmp_path):
    (tmp_path/'small.gguf').write_bytes(b'GGUF')
    assert select_model(tmp_path).name=='small.gguf'
    (tmp_path/'large.gguf').write_bytes(b'GGUF'*100)
    with pytest.raises(ValueError,match='explicitly'):
        select_model(tmp_path)
    assert select_model(tmp_path,'small.gguf').name=='small.gguf'
    with pytest.raises(ValueError):
        select_model(tmp_path,'../outside.gguf')


def test_template_special_tokens_are_not_added_twice():
    llm=Mock();llm.tokenize.return_value=[1,2,3]
    NativeCompletion(llm)('<B>[user]test<E>',max_tokens=4)
    llm.tokenize.assert_called_once_with(b'<B>[user]test<E>',add_bos=False,special=True)
    llm.assert_called_once_with([1,2,3],max_tokens=4)


def test_legacy_background_prompts_become_messages():
    p='<|im_start|>system\nIdentita<|im_end|>\n<|im_start|>user\nTest<|im_end|>\n<|im_start|>assistant\n<think>'
    assert legacy_messages(p)==[{'role':'system','content':'Identita'},{'role':'user','content':'Test'}]
    assert legacy_messages('ordinary request') is None


def test_gemma_truncation_keeps_identity_and_current_request():
    b=binding('gemma3',context_size=160)
    p=b.prepare([{'role':'system','content':'IDENTITA ALLMA'},
        {'role':'user','content':'vecchio '*70},{'role':'assistant','content':'prima risposta'},
        {'role':'user','content':'attuale'}],lambda data:data.split(),64)
    assert p.history_removed==1 and p.prompt.count('IDENTITA ALLMA')==1
    assert 'attuale' in p.prompt and 'vecchio' not in p.prompt


def test_native_wrapper_does_not_use_chatml_trimming_for_other_templates():
    from threading import Lock
    from allma_model.llm.mobile_gemma_wrapper import MobileGemmaWrapper
    w=MobileGemmaWrapper.__new__(MobileGemmaWrapper)
    w.inference_lock=Lock();w.n_ctx=128
    llm=Mock();llm.tokenize.return_value=[1,2]
    llm.return_value={'choices':[{'text':'Risposta nativa.','finish_reason':'stop'}]}
    w.llm=llm
    assert w.generate('[user]Domanda[assistant]',max_tokens=20,native_prompt=True)=='Risposta nativa.'
    assert llm.call_args.args[0]==[1,2]
    assert w.last_generation['prompt_tokens']==2


@pytest.mark.parametrize('backend', ['cpu', 'opencl'])
def test_bounded_opencl_completion_rebuilds_context_before_each_stage(backend):
    from threading import Lock
    from unittest.mock import call
    from allma_model.llm.mobile_gemma_wrapper import MobileGemmaWrapper

    wrapper = MobileGemmaWrapper.__new__(MobileGemmaWrapper)
    wrapper.inference_lock = Lock()
    wrapper.n_ctx = 128
    wrapper.backend_info = {'kind': backend}
    llm = wrapper.llm = Mock()
    llm.tokenize.side_effect = lambda data, **_: data.split()
    llm.side_effect = [
        iter([{'choices': [{'text': 'Verifico', 'finish_reason': 'length'}]}]),
        iter([{'choices': [{'text': 'Risposta.', 'finish_reason': 'stop'}]}]),
    ]

    answer = wrapper.generate('Domanda <think>', max_tokens=20, thought_budget=4, native_prompt=True)

    assert answer.strip() == 'Risposta.'
    assert llm.call_args_list[-1].args[0] == [b'Domanda', b'<think>Verifico', b'</think>']
    native_calls = [entry for entry in llm.mock_calls if entry[0] in ('reset', '_ctx.kv_cache_clear', '')]
    expected = [call.reset(), call._ctx.kv_cache_clear()] if backend == 'opencl' else []
    first, second = llm.call_args_list
    assert native_calls == [*expected, first, *expected, second]


@pytest.mark.parametrize('case', ['extension', 'different_prefix', 'invalid_logits', 'new_turn'])
def test_opencl_reuses_only_verified_tokens_in_the_same_turn(case, monkeypatch):
    from unittest.mock import call

    prefix = list(range(128))
    suffix = [200, 201, 202]
    llm = Mock()
    llm.n_tokens = len(prefix)
    llm.input_ids = prefix.copy()
    llm._requires_eval = False
    llm.tokenize.side_effect = [prefix, prefix + suffix]
    native = NativeCompletion(llm, fresh_context=True)
    native('ragionamento')
    llm.reset.assert_called_once()
    llm._ctx.kv_cache_clear.assert_called_once()
    llm.reset_mock()

    if case == 'different_prefix':
        llm.input_ids[-1] = -1
    if case == 'new_turn':
        native = NativeCompletion(llm, fresh_context=True)
    check = Mock(return_value=case != 'invalid_logits')
    monkeypatch.setattr(native, '_finite_last_logits', check)
    native('risposta')

    if case == 'extension':
        llm.eval.assert_has_calls([call([token]) for token in suffix])
        assert check.call_count == len(suffix)
        assert native.reused_tokens == len(prefix)
        llm.reset.assert_not_called()
        llm._ctx.kv_cache_clear.assert_not_called()
    else:
        if case == 'invalid_logits':
            llm.eval.assert_called_once_with([suffix[0]])
        else:
            llm.eval.assert_not_called()
        assert native.reused_tokens == 0
        llm.reset.assert_called_once()
        llm._ctx.kv_cache_clear.assert_called_once()
    llm.assert_called_once_with(prefix + suffix)


@pytest.mark.parametrize('finite', [True, False])
def test_opencl_full_prompt_splits_a_small_physical_tail(finite, monkeypatch):
    from unittest.mock import call

    tokens = list(range(132))
    llm = Mock()
    llm.context_params.n_ubatch = 64
    llm.tokenize.return_value = tokens
    complete = NativeCompletion(llm, fresh_context=True)
    monkeypatch.setattr(complete, '_finite_last_logits', lambda: finite)

    if finite:
        complete('prompt')
        llm.eval.assert_has_calls([call(tokens[:-4]), *[call([token]) for token in tokens[-4:]]])
        llm.assert_called_once_with(tokens)
    else:
        with pytest.raises(FloatingPointError, match='non-finite logits'):
            complete('prompt')
        llm.eval.assert_has_calls([call(tokens[:-4]), call([tokens[-4]])])
        llm.assert_not_called()


def test_streaming_detokenizer_reuses_prefix_without_changing_bytes():
    from allma_model.llm.model_binding import _StreamingDetokenizer

    pieces = {0: b'', 1: b' caf', 2: b'\xc3', 3: b'\xa8', 4: b'</', 5: b'think>'}
    native_lengths = []

    def native(tokens, prev_tokens=None, special=False):
        value = b''.join(pieces[token] for token in tokens)
        if tokens and tokens[0] == 0 and value.startswith(b' '):
            return value[1:]
        return value

    def original(tokens, prev_tokens=None, special=False):
        if not special and tokens[:1] != [0]:
            native_lengths.append(len(tokens))
        return native(tokens, prev_tokens, special)

    prompt = [7, 8, 9]
    decode = _StreamingDetokenizer(original, 0, len(prompt))
    for sequence in ([1, 2, 3, 4, 5], [0, 1, 2, 3], [1, 0, 1]):
        growing = []
        for token in sequence:
            growing.append(token)
            assert decode(growing, prompt) == native(growing)
            assert decode([token], prompt + [7]) == native([token])
        assert decode(growing, prompt, special=True) == native(growing)
    assert decode.saved_tokens > 10
    assert max(native_lengths) <= 2


def test_incremental_opencl_stream_restores_decoder_after_close():
    class Binding:
        def detokenize(self, tokens, prev_tokens=None, special=False):
            return bytes(tokens)

        def token_bos(self):
            return 0

    binding = Binding()
    completion = NativeCompletion(binding, fresh_context=True)

    def chunks():
        generated = [65]
        assert binding.detokenize(generated, [11]) == b'A'
        generated.append(66)
        yield binding.detokenize(generated, [11])

    stream = completion._stream_with_incremental_detokenization(chunks(), 1)
    assert next(stream) == b'AB'
    assert 'detokenize' in vars(binding)
    stream.close()
    assert 'detokenize' not in vars(binding)
    assert completion.detokenization_tokens_saved == 1


def test_gemma_consecutive_user_messages_preserve_current_request_and_identity():
    template='{% for m in messages %}{% if (m.role == "user") != (loop.index0 % 2 == 0) %}{{ raise_exception("roles must alternate") }}{% endif %}[{{ m.role }}]{{ m.content }}{% endfor %}'
    b=ModelBinding({'general.architecture':'gemma3','tokenizer.chat_template':template},context_size=256)
    p=b.prepare([{'role':'system','content':'IDENTITA ALLMA'},
        {'role':'user','content':'Messaggio precedente'},
        {'role':'user','content':'Richiesta attuale'}],lambda d:d.split(),64)
    assert 'IDENTITA ALLMA' in p.prompt and 'Messaggio precedente' in p.prompt and 'Richiesta attuale' in p.prompt


@pytest.mark.parametrize('architecture', ['qwen35', 'gemma3'])
def test_optional_context_is_removed_before_the_exchange_referenced_by_the_user(architecture):
    model = binding(architecture, context_size=180)
    messages = [
        {'role': 'system', 'content': 'Sei ALLMA. Dato attribuito all’utente: budget 300 euro.'},
        {'role': 'user', 'content': 'Alfa costa 280 euro e Beta costa 320 euro.'},
        {'role': 'assistant', 'content': 'Ho annotato i due prezzi.'},
        {'role': 'user', 'content': 'Confronta i due telefoni in due frasi.'},
    ]
    optional = [('social_context', 'spunto ' * 96), ('style', 'Tono professionale.')]
    result = model.prepare(messages, bytes.split, 64, optional_context=optional, protect_latest=True)
    assert result.omitted_context == ('social_context',)
    assert result.history_removed == 0
    assert 'Alfa costa 280' in result.prompt and 'budget 300' in result.prompt
    assert 'due frasi' in result.prompt and 'Tono professionale.' in result.prompt
    assert result.prompt_tokens == len(result.prompt.encode().split()) <= result.prompt_limit == 84


def test_protected_exchange_causes_explicit_limit_if_it_cannot_fit():
    from allma_model.llm.model_binding import ContextWindowExceeded
    model = binding(context_size=180)
    messages = [
        {'role': 'system', 'content': 'Sei ALLMA.'},
        {'role': 'user', 'content': 'Storia precedente ' * 60},
        {'role': 'assistant', 'content': 'Storia registrata.'},
        {'role': 'user', 'content': 'Prosegui da quel punto.'},
    ]
    with pytest.raises(ContextWindowExceeded):
        model.prepare(messages, bytes.split, 64, protect_latest=True)
    assert model.prepare(messages, bytes.split, 64).history_removed == 1
