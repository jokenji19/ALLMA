"""Native GGUF dialogue contract; independent of ALLMA identity and memory."""
from dataclasses import dataclass
from pathlib import Path
import re
from datetime import datetime
from jinja2.sandbox import ImmutableSandboxedEnvironment

from .model_catalog import MODELS


class ModelSelectionRequired(ValueError):
    """Personal state is available; a local motor must be selected separately."""


class ContextWindowExceeded(ValueError):
    """The current request and mandatory instructions cannot fit together."""


def saved_model_selection(directory,preference_path):
    """Resolve a portable filename locally, without downloads or silent fallback."""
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
    try:
        preferred = data.get('model_name')
        default = MODELS['qwen35_2b']['filename']
        if preferred is None and (Path(directory) / default).is_file():
            preferred = default
        selected=select_model(directory,preferred)
    except ValueError as error:
        raise ModelSelectionRequired('Il modello scelto non è disponibile qui. Scegli o scarica un modello nelle Impostazioni.') from error
    return selected,data.get('reasoning')


def select_model(directory, preferred=None):
    root = Path(directory).resolve()
    if preferred is not None:
        if Path(preferred).name != preferred or not preferred.endswith('.gguf'):
            raise ValueError('Select a GGUF filename inside the models directory')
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
        self.template = ImmutableSandboxedEnvironment(trim_blocks=True, lstrip_blocks=True).from_string(template)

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
        limit = self.context_size - budget - 32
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


class NativeCompletion:
    """Use template-provided special tokens once, as native chat handlers do."""
    def __init__(self, llm):
        self.llm = llm

    def tokenize(self, data):
        return self.llm.tokenize(data, add_bos=False, special=True)

    def __call__(self, prompt, **options):
        return self.llm(self.tokenize(prompt.encode('utf-8')), **options)
