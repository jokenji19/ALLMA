"""Adapter for the packaged LiteRT-LM Android text engine."""
import json
import logging
from functools import lru_cache
from pathlib import Path
import re
import threading
import time

from allma_model.utils.generation_control import GenerationCancelled, check_cancelled
from allma_model.utils.model_integrity import verified_models
from allma_model.utils.thinking_stream import answer_from_completion
from .model_binding import ModelBinding, legacy_messages
from .model_catalog import model_info
from .native_backend import NativeGuard, native_operation, native_work


@lru_cache(maxsize=1)
def _android_bridge():
    # JNI FindClass from Python workers uses the system class loader.
    # Resolve app and SDK classes once on Android's thread, then run inference off it.
    from android.runnable import run_on_ui_thread
    ready = threading.Event()
    result = []
    errors = []

    @run_on_ui_thread
    def resolve():
        try:
            from jnius import autoclass
            autoclass('org.allma.runtime.LiteRTModel$Run')
            autoclass('com.google.ai.edge.litertlm.BenchmarkInfo')
            result.append(autoclass('org.allma.runtime.LiteRTModel'))
        except Exception as error:
            errors.append(error)
        finally:
            ready.set()

    resolve()
    if not ready.wait(8):
        raise RuntimeError('Android non ha risposto al caricamento di LiteRT-LM.')
    if errors:
        raise RuntimeError('Il ponte Android di LiteRT-LM non è disponibile.') from errors[0]
    return result[0]


def available():
    from kivy.utils import platform
    if platform != 'android':
        return False
    try:
        _android_bridge()
    except Exception as error:
        logging.warning('[LiteRT-LM] bridge unavailable: %s', error.__cause__ or error)
        return False
    return True


def _estimate_tokens(data):
    # The SDK reports real counts after prefill. This conservative estimate
    # only guides the removal of optional context before handing it to the SDK.
    text = json.loads(data)
    estimate = 8
    for message in text:
        content = message['content']
        words = re.findall(r'\w+|[^\w\s]', content, re.UNICODE)
        estimate += 8 + max(len(words), (len(content.encode('utf-8')) + 2) // 3)
    return range(estimate)


def _final_answer(completion):
    # LFM3 mixed-int4 can emit a closing tag without an opening one, even
    # with thinking disabled. Only commit the answer after that boundary.
    _, boundary, answer = completion.rpartition('</think>')
    return answer_from_completion(answer if boundary else completion)


class LiteRTBinding(ModelBinding):
    def sampling(self):
        return {'temperature': .1, 'top_p': .95, 'top_k': 50}

    def contains_context(self, prompt, context):
        messages = json.loads(prompt)
        return bool(messages and messages[0]['role'] == 'system'
                    and context in messages[0]['content'])


class LiteRTInference:
    engine_name = 'litert-lm'
    estimated_context_fit = True

    @native_work
    def __init__(self, models_dir, model_name, n_ctx=2048, system_monitor=None, reasoning=None,
                 backend_preference=None):
        from jnius import autoclass
        from .model_binding import select_model

        selected = select_model(models_dir, model_name)
        info = model_info(selected.name)
        if not info or info.get('engine') != self.engine_name or not verified_models.valid(selected, info):
            raise ValueError('Il file LiteRT-LM non corrisponde al modello verificato nel catalogo.')
        if n_ctx != 2048:
            raise ValueError('Questa conversione LiteRT-LM usa un contesto di 2.048 token.')
        if backend_preference not in (None, 'cpu'):
            raise ValueError('Backend LiteRT-LM non abilitato per questo modello.')
        self.model_path = str(selected)
        self.n_ctx = n_ctx
        self.backend_preference = backend_preference
        self.backend_info = {'kind': 'cpu', 'engine': self.engine_name, 'threads': 4}
        self.binding = LiteRTBinding({'general.architecture': info['architecture'],
                                      'tokenizer.chat_template': '{{ messages | tojson }}'},
                                     context_size=n_ctx - 96, reasoning=False)
        self._lock = threading.RLock()
        self._pending = None
        self.last_generation = {}
        activity = autoclass('org.kivy.android.PythonActivity').mActivity
        cache = Path(str(activity.getCacheDir().getAbsolutePath())) / 'litert-lm'
        cache.mkdir(exist_ok=True)
        self._native_guard = NativeGuard(cache, 'litert-lm-0.19.1-lfm3-mixed-int4-cpu',
                                         filename='litert-lfm3-pending.json')
        if self._native_guard.blocked():
            raise RuntimeError('LiteRT-LM è temporaneamente sospeso dopo un arresto nativo.')
        started = time.monotonic()
        with self._native_guard.operation('load'):
            self.llm = _android_bridge()(self.model_path, str(cache), 'cpu', n_ctx)
        self.backend_info['load_ms'] = round((time.monotonic() - started) * 1000, 2)

    def prepare_chat(self, messages, budget, reasoning=True):
        return self.prepare_working_chat(messages, budget, reasoning)

    def prepare_working_chat(self, messages, budget, reasoning=True, *, optional_context=(), protect_latest=False):
        return self.binding.prepare(messages, _estimate_tokens, budget, reasoning=False,
                                    optional_context=optional_context, protect_latest=protect_latest)

    def get_generation_meta(self, request_id):
        return dict(self.last_generation) if self.last_generation.get('request_id') == request_id else {}

    def _release_finished(self):
        if self._pending is not None:
            if not self._pending.isDone():
                raise RuntimeError('LiteRT-LM sta ancora chiudendo la generazione precedente.')
            self._pending.close()
            self._pending = None

    @native_work
    def close(self):
        with self._lock:
            self._release_finished()
            if self.llm is not None:
                self.llm.close()
                self.llm = None

    @native_operation
    def generate(self, prompt, max_tokens=-1, *, callback=None, request_id=None, cancel_event=None,
                 temperature=.1, top_p=.95, top_k=None, seed=None, stop=None, native_prompt=False,
                 use_context_budget=False, **options):
        with self._lock:
            check_cancelled(cancel_event)
            self._release_finished()
            if self.llm is None:
                raise RuntimeError('Il motore LiteRT-LM è spento.')
            budget = min(max_tokens, 512) if max_tokens > 0 else 256
            if not native_prompt:
                messages = legacy_messages(prompt) or [{'role': 'user', 'content': prompt}]
                prompt = self.prepare_chat(messages, budget).prompt
            expanded = {}
            if use_context_budget and native_prompt:
                from .model_binding import ContextWindowExceeded
                from allma_model.utils.prompt_budget import PROMPT_MARGIN
                prompt_tokens = len(_estimate_tokens(prompt.encode('utf-8')))
                capacity = self.binding.context_size - prompt_tokens - PROMPT_MARGIN
                if capacity < budget:
                    raise ContextWindowExceeded('LiteRT-LM prompt exceeds estimated capacity')
                expanded = {'planned_completion': max_tokens, 'answer_budget': capacity,
                            'budget_source': 'estimated_window', 'context_tokens': self.n_ctx}
                budget = capacity
            meta = {'request_id': request_id, 'engine': self.engine_name, 'backend': 'cpu',
                    'max_tokens': budget, 'stream': callback is not None, 'finish_reason': 'error', **expanded}
            self.last_generation = meta
            started = time.monotonic()
            last_progress = started
            run = self.llm.start(prompt, budget, top_k or 50, top_p, temperature, int(seed or 0) & 0x7fffffff)
            self._pending = run
            answer = ''
            stop_at = -1
            markers = tuple(marker for marker in (stop or ()) if isinstance(marker, str) and marker)
            try:
                while True:
                    check_cancelled(cancel_event)
                    chunk = run.take()
                    if chunk is None:
                        if run.isDone():
                            break
                        if time.monotonic() - last_progress > 120:
                            raise TimeoutError('LiteRT-LM ha impiegato troppo tempo.')
                        time.sleep(.015)
                        continue
                    last_progress = time.monotonic()
                    if not answer:
                        meta['ttft_ms'] = round((last_progress - started) * 1000, 2)
                    answer += chunk
                    stop_at = min((answer.find(marker) for marker in markers if marker in answer), default=-1)
                    if stop_at >= 0:
                        answer = answer[:stop_at]
                        run.cancel()
                        break
                check_cancelled(cancel_event)
                if run.error() and stop_at < 0:
                    raise RuntimeError('Errore di generazione LiteRT-LM: ' + run.error())
                if run.isDone() and stop_at < 0:
                    native = run.benchmark()
                    prompt_tokens = native.getLastPrefillTokenCount()
                    completion_tokens = native.getLastDecodeTokenCount()
                    meta.update(prompt_tokens=prompt_tokens, completion_tokens=completion_tokens,
                                total_tokens=prompt_tokens + completion_tokens,
                                token_count_source='litert_native',
                                prefill_tokens_per_second=native.getLastPrefillTokensPerSecond(),
                                decode_tokens_per_second=native.getLastDecodeTokensPerSecond(),
                                finish_reason='max_tokens' if completion_tokens >= budget else 'stop')
                else:
                    meta['finish_reason'] = 'stop'
                answer = _final_answer(answer)
                if callback is not None and answer:
                    callback(answer)
                return answer
            except GenerationCancelled:
                meta['finish_reason'] = 'cancelled'
                raise
            finally:
                meta['generation_ms'] = round((time.monotonic() - started) * 1000, 2)
                if not run.isDone():
                    run.cancel()
                    deadline = time.monotonic() + 3
                    while not run.isDone() and time.monotonic() < deadline:
                        time.sleep(.04)
                if run.isDone():
                    self._release_finished()
