"""Paired measurements of native reasoning, answer delivery and context size."""
import hashlib
import re
import time
import uuid

from .context_diagnostics import NOTES
from .context_inference import ContextInferenceRun, evaluate, requests
from allma_model.utils.answer_stream import AnswerStream
from allma_model.utils.output_contract import requested_sentence_count, valid_sentence_count
from allma_model.utils.thinking_stream import ThinkingStream

ANSWER_BUDGET = 160
REASONING_BUDGETS = (48, 128)
SYSTEM = 'Rispondi in italiano e segui il formato richiesto.'
QUESTIONS = (
    ('arcobaleno', 'Spiega perché si forma un arcobaleno e perché si vedono diversi colori.', None),
    ('eclissi', 'Spiega in due frasi come avviene un’eclissi lunare.', None),
    ('interruttori', 'Due interruttori logici A e B sono diversi. B e C sono uguali. C è acceso. Quale tra A e B è spento? Scrivi solo la lettera.', 'A'),
    ('passaggi', 'Una macchina raddoppia un numero, poi somma 6; una seconda macchina divide il risultato per 4. Si ottiene 8. Qual era il numero iniziale? Scrivi solo il numero.', '13'),
)


def grade_case(case_id, text, expected, retained):
    if case_id == 'archivio':
        return evaluate('long', text, retained)
    if expected is not None:
        return {'correct': text.strip().rstrip('.').upper() == expected}
    lower = text.casefold()
    if case_id == 'arcobaleno':
        checks = {'refraction': 'rifraz' in lower or 'rifrang' in lower,
                  'reflection': 'rifless' in lower or 'riflet' in lower,
                  'dispersion': bool(re.search(r'dispers|separ|lunghezz[ae] d.onda', lower))}
    else:
        checks = {'earth_shadow': bool(re.search(r'ombra (?:dell[ao’\x27]a? )?terra|ombra terrestre', lower)),
                  'alignment': bool(re.search(r'terra\b[^.!?]{0,45}\btra\b[^.!?]{0,45}\bsole\b[^.!?]{0,45}\bluna\b|sole\s*[–-]\s*terra\s*[–-]\s*luna', lower)),
                  'sentence_count': valid_sentence_count(text, 2)}
    return {**checks, 'rubric_pass': all(checks.values())}


class DeliveryInferenceRun(ContextInferenceRun):
    orders = ((2048, 4096),)
    report_name = 'delivery_inference'
    report_prefix = 'ALLMA_DELIVERY_INFERENCE'
    preview = None

    def cases(self, size):
        for_context = QUESTIONS if size == 2048 else QUESTIONS[:1]
        cases = []
        for index, (case_id, question, expected) in enumerate(for_context):
            messages = [{'role': 'system', 'content': SYSTEM},
                        {'role': 'user', 'content': question}]
            budgets = REASONING_BUDGETS if size == 2048 else (48,)
            if index % 2:
                budgets = tuple(reversed(budgets))
            cases.extend((case_id, messages, expected, 24061 + index, budget) for budget in budgets)
        _, history, seed = requests()[1]
        cases.append(('archivio', history, None, seed, 48))
        return cases

    def run_case(self, engine, original_backend, round_index, size, case, cancellation):
        case_id, messages, expected, seed, budget = case
        question = messages[-1]['content']
        sentence_limit = requested_sentence_count(question)
        progressive = case_id == 'arcobaleno'
        with engine.inference_lock:
            engine.llm.set_cache(None)
            engine.llm.reset()
        # Reserve the same prompt space in both arms and the same number of
        # answer tokens. Only the reasoning allowance differs within each pair.
        prepared = engine.prepare_chat(messages, ANSWER_BUDGET + max(REASONING_BUDGETS), reasoning=True)
        if not prepared.reasoning:
            raise RuntimeError('La prova richiede un modello con ragionamento nativo attivo')
        request_id = uuid.uuid4().hex
        parser = ThinkingStream(in_thought=True)
        first_answer = first_delivery = None
        before = self.sample(self.source)
        sampling = engine.binding.sampling()
        if self.preview:
            self.preview(request_id, 'begin', '')
        start = time.perf_counter()

        def deliver(event):
            nonlocal first_delivery
            if first_delivery is None and event['content'].strip():
                first_delivery = (time.perf_counter() - start) * 1000
                if self.preview:
                    self.preview(request_id, 'preview', event['content'])

        stream = AnswerStream(question, deliver)

        def observe(token):
            nonlocal first_answer
            for event in parser.feed(token):
                if event['type'] == 'answer':
                    if first_answer is None and event['content'].strip():
                        first_answer = (time.perf_counter() - start) * 1000
                    if progressive:
                        stream.feed(event['content'])

        answer = engine.generate(prompt=prepared.prompt, max_tokens=ANSWER_BUDGET + budget,
            thought_budget=budget, **sampling, repeat_penalty=1.10, repeat_last_n=128,
            stop=list(prepared.stops), native_prompt=True, request_id=request_id,
            seed=seed, cancel_event=cancellation, callback=observe,
            answer_contract='json' if case_id == 'archivio' else None)
        generation = dict(engine.get_generation_meta(request_id) or {})
        if generation.get('backend') != original_backend or answer.startswith('Error'):
            raise RuntimeError('Inferenza non completata sul backend atteso')
        visible = answer if valid_sentence_count(answer, sentence_limit) else ''
        if self.preview:
            self.preview(request_id, 'finish', visible)
        elapsed = (time.perf_counter() - start) * 1000
        retained = [note in prepared.prompt for note in NOTES]
        return {'id': request_id, 'round': round_index, 'context_tokens': size, 'case': case_id,
                'reasoning_budget': budget, 'answer_budget': ANSWER_BUDGET, 'sampling': sampling,
                'seed': seed, 'prompt_sha256': hashlib.sha256(prepared.prompt.encode()).hexdigest(),
                'answer': answer, 'checks': grade_case(case_id, answer, expected, retained),
                'history_pairs_removed': prepared.history_removed, 'notes_retained': retained if case_id == 'archivio' else None,
                'elapsed_ms': elapsed, 'generation': generation, 'first_model_answer_ms': first_answer,
                'first_delivery_ms': elapsed if first_delivery is None and visible.strip() else first_delivery,
                'delivery_mode': 'progressive' if progressive else 'complete', 'before': before,
                'after': self.sample(self.source), 'rss_sampled_peak_mib': cancellation.rss_peak_mib}

    def _write(self, summary):
        from pathlib import Path
        from allma_model.utils.persistence import atomic_write_json

        path = Path(self.report_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        summary.update(reasoning_budgets=list(REASONING_BUDGETS), answer_budget=ANSWER_BUDGET,
                       scope='synthetic native inference with optional WebView preview')
        summary.pop('total_budget', None)
        summary.pop('reasoning_budget', None)
        atomic_write_json(path.with_suffix('.json'), summary)
        if summary['phase'] == 'finished':
            lines = ['# Ragionamento, contesto e consegna', '',
                     f"Esito {summary['stop_reason']} · prove {summary['completed']}/{summary['total']}", '',
                     'Stesso campionamento, seed e spazio per la risposta in ciascuna coppia.', '']
            for row in summary['results']:
                lines.extend((f"## {row['case']} · {row['context_tokens']} · {row['reasoning_budget']}", '',
                              row['answer'], ''))
            path.write_text('\n'.join(lines))
