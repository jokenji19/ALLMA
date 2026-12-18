import threading
from types import SimpleNamespace
from unittest.mock import Mock
import hashlib
import io
import pytest
from allma_model.llm.model_manager import ModelManager
from allma_model.llm.model_catalog import LEGACY_QWEN3, MODELS
from allma_model.utils.model_downloader import ModelDownloader


def make_core(tmp_path):
    return SimpleNamespace(models_dir=str(tmp_path), _lock=threading.RLock(), _user_active=threading.Event(),
        _shutdown_event=threading.Event(), dream_manager=SimpleNamespace(is_dreaming=False),
        _llm_ready=True, _llm=SimpleNamespace(model_path=str(tmp_path/'qwen3-1.7b-q8_0.gguf')),
        switch_model=Mock(return_value={'changed':True}), personal_history={'name':'ALLMA','learned':'spenta'})


def test_optional_model_never_forces_a_startup_download(tmp_path):
    obj = ModelDownloader(str(tmp_path))
    assert obj.check_models_missing() == ['qwen35_2b']


@pytest.mark.parametrize('available', [LEGACY_QWEN3, MODELS['minicpm5_2b']])
def test_update_can_start_with_a_verified_existing_model(tmp_path, available):
    downloader = ModelDownloader(str(tmp_path))
    downloader._valid = Mock(side_effect=lambda path, info: info['filename'] == available['filename'])
    assert downloader.check_models_missing() == []


def test_catalog_lists_supported_and_candidate_choices_and_keeps_legacy_visible(tmp_path):
    core = make_core(tmp_path)
    manager = ModelManager(core)
    assert [m['key'] for m in manager.snapshot()['models']] == [*MODELS, 'legacy_qwen3']
    core._llm.model_path = str(tmp_path / MODELS['minicpm5_2b']['filename'])
    core._llm.backend_info = {'kind': 'opencl'}
    inventory = manager.snapshot()['models']
    assert [m['key'] for m in inventory] == list(MODELS)
    assert inventory[1]['active'] and inventory[1]['backend'] == 'opencl'
    assert not next(m for m in inventory if m['key']=='lfm3_1_7b')['engine_supported']


def test_unavailable_runtime_is_rejected_before_switch_or_download(tmp_path):
    core = make_core(tmp_path)
    manager = ModelManager(core)
    manager.downloader.download_model = Mock()
    with pytest.raises(ValueError, match='llama.cpp'):
        manager.apply('lfm3_1_7b', lambda _: None, installed_only=True)
    core.switch_model.assert_not_called()
    manager.downloader.download_model.assert_not_called()


def test_lfm3_gguf_requires_a_compatible_packaged_library(tmp_path, monkeypatch):
    from allma_model.llm.inference import engine_requirement

    info = MODELS['lfm3_1_7b']
    library = tmp_path / 'libllama.so'
    metadata = tmp_path / 'allma_runtime.json'
    monkeypatch.setenv('LLAMA_CPP_LIB', str(library))

    metadata.write_text('{"lfm3": true}')
    assert engine_requirement(info) == info['engine_requirement']
    library.touch()
    assert engine_requirement(info) is None
    metadata.write_text('{"lfm3": false}')
    assert engine_requirement(info) == info['engine_requirement']
    metadata.write_text('{"lfm3":')
    assert engine_requirement(info) == info['engine_requirement']


@pytest.mark.parametrize(('completion', 'answer'), [
    ('32 - 9 + 4 = 27.\n</think>27', '27'),
    ('<think>Calcolo in corso.</think>27', '27'),
    ('<think>Calcolo incompleto.', ''),
    ('Risposta diretta.', 'Risposta diretta.'),
])
def test_litert_returns_only_the_final_answer(completion, answer):
    from allma_model.llm.litert_engine import _final_answer

    assert _final_answer(completion) == answer


def test_litert_checks_context_inside_the_serialized_system_message():
    from allma_model.llm.litert_engine import LiteRTBinding, _estimate_tokens

    binding = LiteRTBinding({'tokenizer.chat_template': '{{ messages | tojson }}'}, reasoning=False)
    preference = 'Martedì\nPranzo: risotto'
    prepared = binding.prepare(
        [{'role': 'system', 'content': preference}, {'role': 'user', 'content': 'Colore blu'}],
        _estimate_tokens, 64)
    assert binding.contains_context(prepared.prompt, preference)
    assert not binding.contains_context(prepared.prompt, 'Colore blu')


def test_litert_foreground_answer_can_use_spare_window_past_the_old_cap(monkeypatch):
    from allma_model.llm import litert_engine

    readings = iter([0., 90., 149., 150., 151.])
    monkeypatch.setattr(litert_engine, 'time', SimpleNamespace(monotonic=lambda: next(readings), sleep=Mock()))
    native = Mock()
    native.take.side_effect = ['Una prima parte. ', None, 'La conclusione.', None]
    native.isDone.side_effect = [False, True, True, True, True, True]
    native.error.return_value = ''
    native.benchmark.return_value.getLastPrefillTokenCount.return_value = 120
    native.benchmark.return_value.getLastDecodeTokenCount.return_value = 700
    engine = litert_engine.LiteRTInference.__new__(litert_engine.LiteRTInference)
    engine._lock = threading.Lock()
    engine._pending = None
    engine.llm = Mock()
    engine.llm.start.return_value = native
    engine.n_ctx = 2048
    engine.binding = SimpleNamespace(context_size=1952)
    result = engine.generate('[{"role":"user","content":"Un testo lungo"}]', max_tokens=256,
                             native_prompt=True, use_context_budget=True)
    assert result == 'Una prima parte. La conclusione.'
    assert engine.llm.start.call_args.args[1] > 512
    assert engine.last_generation['finish_reason'] == 'stop'
    assert engine.last_generation['budget_source'] == 'estimated_window'


def test_gallery_pauses_preserves_bytes_and_resumes_with_verified_range(tmp_path, monkeypatch):
    manager = ModelManager(make_core(tmp_path))
    data = b'GGUF-synthetic-verified'
    prefix = data[:8]
    key = 'gemma3_1b'
    info = dict(MODELS[key], size_bytes=len(data), sha256=hashlib.sha256(data).hexdigest())
    manager.downloader.models[key] = info
    target = tmp_path / info['filename']
    partial = target.with_suffix('.gguf.part')

    def response(status, chunks, headers):
        body = Mock(status_code=status, headers=headers)
        body.iter_content.return_value = iter(chunks)
        from unittest.mock import MagicMock
        request = MagicMock()
        request.__enter__.return_value = body
        return request

    download = Mock(side_effect=[
        response(200, [prefix, data[8:]], {'Content-Length': str(len(data))}),
        response(206, [data[8:]], {'Content-Range': f'bytes 8-{len(data)-1}/{len(data)}'}),
    ])
    monkeypatch.setattr('allma_model.utils.model_downloader.requests.get', download)

    def pause_after_first_chunk(update):
        if update['progress'] > 0:
            manager.pause_download()

    assert 'in pausa' in manager.download(key, pause_after_first_chunk)
    assert partial.read_bytes() == prefix
    assert not target.exists()
    assert manager.download(key, lambda _: None) == 'Modello verificato e pronto.'
    assert not partial.exists()
    assert target.read_bytes() == data
    assert download.call_args.kwargs['headers']['Range'] == 'bytes=8-'


def test_verified_import_replace_and_delete_only_the_inactive_catalog_entry(tmp_path):
    core = make_core(tmp_path)
    manager = ModelManager(core)
    data = b'GGUF-test'
    info = dict(MODELS['gemma3_1b'],size_bytes=len(data),sha256=hashlib.sha256(data).hexdigest())
    manager.downloader.models['gemma3_1b'] = info
    with pytest.raises(ValueError, match='corrisponde'):
        manager.import_model('gemma3_1b', io.BytesIO(b'bad'), lambda _:None)
    target = tmp_path/info['filename']
    assert not target.exists()
    manager.import_model('gemma3_1b', io.BytesIO(data), lambda _:None)
    assert target.read_bytes() == data
    manager.apply('gemma3_1b', lambda _:None, 'cpu', installed_only=True)
    core.switch_model.assert_called_once_with(info['filename'],reasoning=False,backend_preference='cpu')
    core._llm.model_path = str(target)
    with pytest.raises(ValueError, match='Attiva un altro'):
        manager.delete('gemma3_1b')
    assert target.exists()
    core._llm.model_path = str(tmp_path/'other.gguf')
    manager.delete('gemma3_1b')
    assert not target.exists()


def test_minicpm_uses_the_normal_download_and_reasoning_switch(tmp_path):
    core = make_core(tmp_path)
    manager = ModelManager(core)
    manager.downloader.download_model = Mock(return_value=(True,None))
    assert manager.apply('minicpm5_2b',lambda _:None)['changed']
    assert manager.downloader.download_model.call_args.args[0] == 'minicpm5_2b'
    core.switch_model.assert_called_once_with('minicpm5-2b-q4_k_m.gguf',reasoning=True)


def test_user_choice_verified_download_then_switch_keeps_personal_state(tmp_path):
    core = make_core(tmp_path)
    manager = ModelManager(core)
    manager.downloader.download_model = Mock(return_value=(True,None))
    updates = []
    assert manager.apply('qwen35_2b', updates.append)['changed']
    core.switch_model.assert_called_once_with('qwen3.5-2b-q4_k_m.gguf', reasoning=True)
    assert core.personal_history == {'name':'ALLMA','learned':'spenta'}
    assert [x['phase'] for x in updates] == ['verifying','loading']
    assert not manager._operation.locked()


def test_bad_download_never_touches_current_motor(tmp_path):
    core = make_core(tmp_path)
    manager = ModelManager(core)
    manager.downloader.download_model = Mock(return_value=(False,'Checksum errato'))
    with pytest.raises(RuntimeError, match='Checksum'):
        manager.apply('qwen35_2b', lambda _:None)
    core.switch_model.assert_not_called()
    assert not manager._operation.locked()


def test_busy_core_rejects_switch_and_unknown_key_rejects_paths(tmp_path):
    core = make_core(tmp_path)
    manager = ModelManager(core)
    manager.downloader.download_model = Mock()
    core._user_active.set()
    with pytest.raises(RuntimeError, match='Attendi'):
        manager.apply('qwen35_2b', lambda _:None)
    with pytest.raises(ValueError):
        manager.apply('../custom.gguf', lambda _:None)
    manager.downloader.download_model.assert_not_called()


def test_failed_switch_unlocks_manager_for_retry(tmp_path):
    core = make_core(tmp_path)
    core.switch_model.side_effect = RuntimeError('failed')
    manager = ModelManager(core)
    manager.downloader.download_model = Mock(return_value=(True,None))
    with pytest.raises(RuntimeError):
        manager.apply('qwen35_2b', lambda _:None)
    assert not manager._operation.locked()


def test_model_inventory_does_not_read_or_hash_gguf(tmp_path, monkeypatch):
    import builtins
    core = make_core(tmp_path)
    manager = ModelManager(core)
    manager.downloader.models = {'tiny': dict(name='Tiny', quantization='Q4',
        size_bytes=4, reasoning=True, filename='tiny.gguf', sha256='0'*64)}
    (tmp_path/'tiny.gguf').write_bytes(b'bad!')
    # Even a same-size corrupt file may be listed, but never certified.
    monkeypatch.setattr(builtins, 'open', Mock(side_effect=AssertionError('Inventory read model bytes')))
    model = manager.snapshot()['models'][0]
    assert model['available'] is True
    assert model['verified'] is False


def test_verified_cache_shared_between_instances_but_invalidated_by_change(tmp_path, monkeypatch):
    import hashlib
    path = tmp_path/'tiny.gguf'
    path.write_bytes(b'good')
    info = {'size_bytes':4, 'sha256':hashlib.sha256(b'good').hexdigest()}
    alias = tmp_path/'storage-alias'
    alias.mkdir()
    aliased_path = alias/path.name
    aliased_path.hardlink_to(path)
    first = ModelDownloader(str(tmp_path))
    second = ModelDownloader(str(alias))
    assert first._valid(str(path), info)
    monkeypatch.setattr(hashlib, 'sha256', Mock(side_effect=AssertionError('Duplicate hash')))
    assert second._valid(str(aliased_path), info)
    assert second.local_status(str(aliased_path), info)['verified']
    path.write_bytes(b'evil')
    assert not second.local_status(str(aliased_path), info)['verified']
    with pytest.raises(AssertionError, match='Duplicate hash'):
        second._valid(str(aliased_path), info)


def test_concurrent_model_choices_never_start_two_loads(tmp_path):
    core = make_core(tmp_path)
    manager = ModelManager(core)
    entered, release = threading.Event(), threading.Event()
    errors = []
    def download(*args):
        entered.set()
        assert release.wait(3), 'Test did not release download'
        return True, None
    manager.downloader.download_model = Mock(side_effect=download)
    def first_choice():
        try:
            manager.apply('qwen35_2b', lambda _: None)
        except Exception as error:
            errors.append(error)
    worker = threading.Thread(target=first_choice)
    worker.start()
    try:
        assert entered.wait(2)
        with pytest.raises(RuntimeError, match='già in corso'):
            manager.apply('minicpm5_2b', lambda _: None)
        core.switch_model.assert_not_called()
    finally:
        release.set()
        worker.join(3)
    assert not worker.is_alive() and not errors
    assert manager.downloader.download_model.call_count == 1
    core.switch_model.assert_called_once()
    assert not manager._operation.locked()
