"""Inference boundary. Engines receive turn context and own only native resources."""
from importlib import import_module
import json
import os
from pathlib import Path
from typing import Protocol

from .model_catalog import model_info


class InferenceEngine(Protocol):
    binding: object
    backend_info: dict
    backend_preference: str | None
    engine_name: str
    model_path: str

    def prepare_working_chat(self, messages, budget, reasoning=True, *, optional_context=(), protect_latest=False): ...
    def generate(self, prompt, max_tokens=-1, **options) -> str: ...
    def get_generation_meta(self, request_id): ...
    def close(self): ...


_ENGINES = {
    'llama.cpp': ('mobile_gemma_wrapper', 'MobileGemmaWrapper'),
    'litert-lm': ('litert_engine', 'LiteRTInference'),
}


def engine_requirement(info):
    if not info.get('engine_supported', True):
        library = os.environ.get('LLAMA_CPP_LIB')
        if info.get('architecture') == 'lfm3' and library and Path(library).is_file():
            try:
                metadata = json.loads(Path(library).with_name('allma_runtime.json').read_text())
                if metadata.get('lfm3') is True:
                    return None
            except (OSError, ValueError):
                pass
        return info['engine_requirement']
    if info.get('engine') == 'litert-lm':
        from .litert_engine import available
        if not available():
            return 'LiteRT-LM è disponibile nelle build Android che includono il motore.'
    return None


def open_engine(models_dir, model_name, **options) -> InferenceEngine:
    info = model_info(model_name) or {}
    if reason := engine_requirement(info):
        raise ValueError(reason)
    module, name = _ENGINES[info.get('engine', 'llama.cpp')]
    factory = getattr(import_module('.' + module, __package__), name)
    return factory(models_dir, model_name=model_name, **options)
