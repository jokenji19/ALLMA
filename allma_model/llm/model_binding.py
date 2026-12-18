"""Native GGUF dialogue contract; independent of ALLMA identity and memory."""
from dataclasses import dataclass
from pathlib import Path
import logging
import re
from datetime import datetime
from jinja2 import nodes
from jinja2.ext import Extension
from jinja2.sandbox import ImmutableSandboxedEnvironment

from allma_model.utils.generation_control import check_cancelled
from allma_model.utils.prompt_budget import PROMPT_MARGIN

from .model_catalog import MODELS


class ModelSelectionRequired(ValueError):
    """Personal state is available; a local motor must be selected separately."""


class ContextWindowExceeded(ValueError):
    """The current request and mandatory instructions cannot fit together."""


class _GenerationBlock(Extension):
    """Render assistant spans in GGUF templates without building token masks."""

    tags = {'generation'}

    def parse(self, parser):
        lineno = next(parser.stream).lineno
        body = parser.parse_statements(('name:endgeneration',), drop_needle=True)
        return nodes.Scope(body).set_lineno(lineno)


def read_model_preference(preference_path):
    import json
    from allma_model.utils.operational_preferences import validate_model_preference,MAX_BYTES
    path=Path(preference_path)
    data={}
    if path.exists():
        try:
            if path.stat().st_size>MAX_BYTES:raise ValueError('Oversized model preference')
            data=validate_model_preference(json.loads(path.read_text()))
        except (OSError,ValueError,TypeError) as error:
            raise ModelSelectionRequired('La scelta salvata richiede verifica. Scegli un modello nelle Impostazioni.') from error
    return data


def saved_model_selection(directory,preference_path, *, include_backend=False):
    """Resolve a portable filename locally, without downloads or silent fallback."""
    data = read_model_preference(preference_path)
    if data.get('enabled') is False:
        selection = (None, data.get('reasoning'))
        return (*selection, data.get('backend')) if include_backend else selection
    try:
        preferred = data.get('model_name')
        default = MODELS['qwen35_2b']['filename']
        if preferred is None and (Path(directory) / default).is_file():
            preferred = default
        selected=select_model(directory,preferred)
    except ValueError as error:
        raise ModelSelectionRequired('Il modello scelto non è disponibile qui. Scegli o scarica un modello nelle Impostazioni.') from error
    info = next((entry for entry in MODELS.values() if entry['filename'] == selected.name), {})
    if not info.get('engine_supported', True):
        from .inference import engine_requirement
        if reason := engine_requirement(info):
            raise ModelSelectionRequired(reason)
    selection = (selected, data.get('reasoning'))
    return (*selection, data.get('backend')) if include_backend else selection


def select_model(directory, preferred=None):
    root = Path(directory).resolve()
    if preferred is not None:
        from .model_catalog import model_info
        supported_file = preferred.endswith('.gguf') or (
            preferred.endswith('.litertlm') and (model_info(preferred) or {}).get('engine') == 'litert-lm')
        if Path(preferred).name != preferred or not supported_file:
            raise ValueError('Select a supported model inside the models directory')
        path = (root/preferred).resolve()
        if path.parent != root or not path.is_file():
            raise ValueError('Selected model is unavailable')
        return path
    files = sorted(p for p in root.glob('*.gguf') if p.is_file() and p.resolve().parent == root)
    if len(files) != 1:
        raise ValueError('Select a model explicitly when no unique GGUF is available')
    return files[0]


@dataclass(frozen=True)
class PreparedChat:
    prompt: str
    stops: tuple
    reasoning: bool
    history_removed: int
    omitted_context: tuple = ()
    prompt_tokens: int = 0
    prompt_limit: int = 0


class ModelBinding:
    def __init__(self, metadata, bos='', eos='', context_size=2048, reasoning=None):
        self.architecture = str(metadata.get('general.architecture', 'unknown'))
        template = metadata.get('tokenizer.chat_template')
        if not isinstance(template, str) or not template.strip():
            raise ValueError('GGUF has no native chat template; an explicit adapter is required')
        self.context_size = context_size
        if reasoning is not None and type(reasoning) is not bool:
            raise ValueError('Reasoning capability must be explicitly boolean')
        self.minicpm5 = self.architecture == 'llama' and metadata.get('tokenizer.ggml.pre') == 'minicpm5'
        detected_reasoning = self.minicpm5 or self.architecture in {'qwen3', 'qwen3moe', 'qwen35', 'qwen35moe'}
        self.reasoning = detected_reasoning if reasoning is None else reasoning
        self.extra_stops = ()
        self.bos, self.eos = bos, eos
        self.template_source = template
        self.template = ImmutableSandboxedEnvironment(
            trim_blocks=True, lstrip_blocks=True, extensions=[_GenerationBlock],
        ).from_string(template)

    @classmethod
    def from_native(cls, llm, context_size, reasoning=None):
        metadata = llm.metadata
        def special(key):
            token = metadata.get(key)
            if token is None:
                return ''
            return llm.detokenize([int(token)], special=True).decode('utf-8')
        binding = cls(metadata, special('tokenizer.ggml.bos_token_id'),
                   special('tokenizer.ggml.eos_token_id'), context_size, reasoning)
        binding.extra_stops = tuple(filter(None, (special('tokenizer.ggml.eot_token_id'), special('tokenizer.ggml.eom_token_id'))))
        return binding

    def sampling(self):
        if self.minicpm5:
            return dict(temperature=1.0, top_p=.95, top_k=40, min_p=0.)
        if self.architecture in {'qwen3', 'qwen3moe', 'qwen35', 'qwen35moe'}:
            return dict(temperature=.6, top_p=.95, top_k=20, min_p=0.)
        return dict(temperature=.4, top_p=.9)

    def contains_context(self, prompt, context):
        return context in prompt

    def prepare(self, messages, tokenize, budget, reasoning=True, *, optional_context=(), protect_latest=False):
        turns = [dict(m) for m in messages]
        if not turns or turns[-1]['role'] != 'user':
            raise ValueError('A current user message is required')
        if any(m['role'] not in {'system','user','assistant'} or not isinstance(m['content'], str) for m in turns):
            raise ValueError('Unsupported text dialogue message')
        optional = list(optional_context)
        omitted = []
        system = turns.pop(0)['content'] if turns[0]['role'] == 'system' else None
        if optional and system is None:
            raise ValueError('Optional context requires a system instruction')
        # For a dependent request keep the last exchange with its user anchor.
        # With no identifiable user turn, keep the latest preceding message.
        protected = 0
        if protect_latest and len(turns) > 1:
            protected = next((len(turns) - 1 - index for index in range(len(turns) - 2, -1, -1)
                              if turns[index]['role'] == 'user'), 1)
        # Gemma templates accept user/assistant only: preserve the system contract
        # as a distinct preamble in the first user turn rather than dropping it.
        enabled = self.reasoning and reasoning
        removed = 0
        limit = self.context_size - budget - PROMPT_MARGIN
        if limit <= 0:
            raise ValueError('Completion budget exceeds native context')
        def fail(message):
            raise ValueError(message)
        while True:
            system_content = '\n'.join([system] + [content for _, content in optional]) if system is not None else ''
            rendered_turns = ([{'role': 'system', 'content': system_content}] + turns
                              if system is not None else turns)
            if self.architecture.startswith('gemma'):
                rendered_turns = []
                for turn in turns:
                    if not rendered_turns and turn['role'] == 'assistant':
                        continue  # An orphan historical answer is not a user turn.
                    if rendered_turns and rendered_turns[-1]['role'] == turn['role']:
                        rendered_turns[-1]['content'] += '\n\n' + turn['content']
                    else:
                        rendered_turns.append(dict(turn))
                if system_content:
                    rendered_turns[0]['content'] = system_content + '\n\n' + rendered_turns[0]['content']
            prompt = self.template.render(messages=rendered_turns, bos_token=self.bos, eos_token=self.eos,
                add_generation_prompt=True, enable_thinking=enabled, raise_exception=fail,
                strftime_now=lambda fmt: datetime.now().strftime(fmt))
            if enabled and not prompt.rstrip().endswith('<think>'):
                prompt += '<think>\n'
            elif self.reasoning and not enabled and not prompt.rstrip().endswith('</think>'):
                prompt += '<think>\n\n</think>\n\n'
            prompt_tokens = len(tokenize(prompt.encode('utf-8')))
            if prompt_tokens <= limit:
                stops = tuple(dict.fromkeys(filter(None, (self.eos, *self.extra_stops))))
                return PreparedChat(prompt, stops, enabled, removed, tuple(omitted), prompt_tokens, limit)
            if optional:
                omitted.append(optional.pop(0)[0])
                continue
            removable = len(turns) - 1 - protected
            if removable <= 0:
                raise ContextWindowExceeded('Required turn context exceeds the native window')
            # Remove an entire old exchange where possible.
            count = 2 if removable >= 2 and turns[1]['role'] == 'assistant' else 1
            del turns[:count]
            removed += 1


def legacy_messages(prompt):
    """Migrate internal ChatML call sites into messages, never an identity store."""
    matches = list(re.finditer(r'<\|im_start\|>(system|user|assistant)\n(.*?)<\|im_end\|>', prompt, re.S))
    if not matches or matches[0].start() != 0:
        return None
    tail = prompt[matches[-1].end():].strip()
    if tail and not re.fullmatch(r'<\|im_start\|>assistant\n(?:(?!<\|im_start\|>).)*', tail):
        return None
    return [{'role':m[1], 'content':m[2]} for m in matches]


class _StreamingDetokenizer:
    """Reuse decoded bytes for llama-cpp-python's growing completion list."""

    def __init__(self, detokenize, bos, prompt_length):
        self.detokenize = detokenize
        self.bos = bos
        self.prompt_length = prompt_length
        self.tokens = None
        self.count = 0
        self.saved_tokens = 0
        self.decoded = bytearray()

    def __call__(self, tokens, prev_tokens=None, special=False):
        # The default native tokenizer ignores prev_tokens. The binding passes
        # the same append-only list for full-text stop/UTF-8 checks and new
        # lists for the smaller per-fragment detokenization calls.
        if (special or not isinstance(tokens, list) or not tokens or tokens[0] == self.bos
                or prev_tokens is None or len(prev_tokens) != self.prompt_length):
            return self.detokenize(tokens, prev_tokens=prev_tokens, special=special)
        if (self.tokens is not tokens or len(tokens) < self.count
                or (len(tokens) > self.count and tokens[self.count] == self.bos)):
            self.decoded[:] = self.detokenize(tokens, prev_tokens=prev_tokens)
            self.tokens = tokens
        else:
            self.saved_tokens += self.count
            # A suffix beginning with BOS needs the original leading-space
            # behavior on the entire list, handled above.
            if len(tokens) > self.count:
                self.decoded.extend(self.detokenize(tokens[self.count:], prev_tokens=prev_tokens))
        self.count = len(tokens)
        return bytes(self.decoded)


class NativeCompletion:
    """Use template-provided special tokens once, as native chat handlers do."""
    def __init__(self, llm, *, fresh_context=False, cancel_event=None):
        self.llm = llm
        self.fresh_context = fresh_context
        self.cancel_event = cancel_event
        self._started = False
        self.reused_tokens = 0
        self.detokenization_tokens_saved = 0

    def tokenize(self, data):
        return self.llm.tokenize(data, add_bos=False, special=True)

    def _finite_last_logits(self):
        import numpy as np
        from llama_cpp import llama_cpp

        scores = llama_cpp.llama_get_logits_ith(self.llm.ctx, -1)
        return bool(scores and np.isfinite(np.ctypeslib.as_array(scores, shape=(self.llm.n_vocab(),))).all())

    def _extend_opencl_prefix(self, tokens):
        cached = self.llm.n_tokens
        if type(cached) is not int:
            return 0
        remaining = len(tokens) - cached
        # A long prefix must offset the cost of individual GPU decodes.
        if not (1 <= remaining <= 8 and cached >= 12 * remaining):
            return 0
        if self.llm._requires_eval or list(self.llm.input_ids[:cached]) != tokens[:cached]:
            return 0

        # b11960 OpenCL can produce NaNs when a multi-token batch extends
        # live state. Append one token at a time and verify it before sampling.
        try:
            self._eval_opencl_tail(tokens[cached:])
        except (ArithmeticError, RuntimeError, ValueError, ImportError, AttributeError) as error:
            logging.warning('[OpenCL] Continuation failed, rebuilding prompt: %s', type(error).__name__)
            return 0
        return cached

    def _eval_opencl_tail(self, tokens):
        for token in tokens:
            check_cancelled(self.cancel_event)
            self.llm.eval([token])
            if not self._finite_last_logits():
                raise FloatingPointError('OpenCL returned non-finite logits')

    def _reset_opencl_context(self, tokens):
        self.llm.reset()
        self.llm._ctx.kv_cache_clear()
        batch = self.llm.context_params.n_ubatch
        if type(batch) is int and 0 < batch < len(tokens):
            tail = len(tokens) % batch
            if 2 <= tail <= 4:
                # A full prompt can also end in a vulnerable physical batch.
                check_cancelled(self.cancel_event)
                self.llm.eval(tokens[:-tail])
                self._eval_opencl_tail(tokens[-tail:])

    def _stream_with_incremental_detokenization(self, output, prompt_length):
        # The inference lock in MobileGemmaWrapper spans the whole generator.
        # Keep the binding's sampling, stopping and UTF-8 handling intact.
        native = self.llm
        decoder = _StreamingDetokenizer(native.detokenize, native.token_bos(), prompt_length)
        native.detokenize = decoder
        try:
            yield from output
        finally:
            del native.detokenize
            self.detokenization_tokens_saved += decoder.saved_tokens

    def __call__(self, prompt, **options):
        tokens = self.tokenize(prompt.encode('utf-8')) if isinstance(prompt, str) else prompt
        if self.fresh_context:
            # Each turn starts fresh. Only an exact in-turn prefix can be extended.
            self.reused_tokens = self._extend_opencl_prefix(tokens) if self._started else 0
            self._started = True
            if not self.reused_tokens:
                self._reset_opencl_context(tokens)
        check_cancelled(self.cancel_event)
        output = self.llm(tokens, **options)
        if (self.fresh_context and options.get('stream') and not options.get('echo')
                and options.get('suffix') is None and options.get('logprobs') is None
                and type(self.llm).__module__ == 'llama_cpp.llama'
                and 'detokenize' not in vars(self.llm)):
            try:
                from llama_cpp import Llama
                from llama_cpp.llama_tokenizer import LlamaTokenizer
            except ImportError:
                pass
            else:
                if type(self.llm) is Llama and type(self.llm.tokenizer_) is LlamaTokenizer:
                    return self._stream_with_incremental_detokenization(output, len(tokens))
        return output
