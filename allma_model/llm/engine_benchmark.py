"""Small controlled comparison of installed language models on the same CPU."""
import json
from pathlib import Path
import time

from allma_model.utils.generation_control import GenerationCancelled, check_cancelled
from allma_model.utils.persistence import atomic_write_json
from .context_inference import ContextInferenceRun, ExperimentCancellation
from .inference import engine_requirement, open_engine
from .model_catalog import MODELS
from .native_backend import native_work

CASES = (
    ('formato', 'Rispondi soltanto con la parola CORALLO in maiuscolo, senza punteggiatura.', 'CORALLO'),
    ('calcolo', 'Una scatola ha 32 dadi. Ne tolgo 9 e ne aggiungo 4. Quanti sono adesso? Solo il numero.', '27'),
    ('rettifica', 'La consegna era a Lucca lunedì. Rettifica: la consegna è a Siena giovedì. '
                 'Rispondi con luogo e giorno, separati da una virgola.', 'Siena, giovedì'),
    ('spagnolo', 'La reunión de Clara cambió del martes al sábado. ¿Qué día es ahora? '
                 'Escribe solo el día en minúsculas.', 'sábado'),
    ('python', 'In Python, che cosa stampa print(len(set([2, 2, 7, 9, 7])))? '
               'Rispondi soltanto con il numero.', '3'),
    ('deduzione', 'Ivo è arrivato prima di Mara. Ada è arrivata dopo Mara. '
                  'Scrivi soltanto il nome di chi è arrivato per ultimo.', 'Ada'),
)


class EngineComparisonRun(ContextInferenceRun):
    report_name = 'engine_comparison'

    def _write(self, summary):
        path = Path(self.report_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_json(path.with_suffix('.json'), summary)
        lines = ['# Confronto motori locali', '',
                 'CPU, contesto 2.048, generazione diretta. Casi sintetici e pesi differenti.',
                 'Le misure sono riferite alle coppie modello/motore. Il sensore USB non misura il consumo totale.',
                 '', '| Motore | Modello | Caso | Esatto | Primo testo ms | Durata ms |',
                 '| --- | --- | --- | --- | ---: | ---: |']
        for row in summary['results']:
            lines.append(f"| {row['engine']} | {row['model']} | {row['case']} | "
                         f"{'sì' if row['exact'] else 'no'} | {row['first_visible_ms']} | {row['elapsed_ms']} |")
        lines.extend(('', f"Esito {summary['stop_reason']}", f"Modello iniziale ripristinato {summary['restored']}"))
        path.write_text('\n'.join(lines) + '\n')

    @native_work
    def run_tests(self, progress_callback=None):
        source = self.source
        root = Path(source.models_dir)
        models = [MODELS[key] for key in ('qwen35_2b', 'minicpm5_2b', 'lfm3_litert')
                  if (root / MODELS[key]['filename']).is_file() and not engine_requirement(MODELS[key])]
        if len({model.get('engine', 'llama.cpp') for model in models}) < 2:
            raise RuntimeError('Installa un modello GGUF e Liquid AI LFM3 · LiteRT-LM.')
        with source._lock:
            if (source._user_active.is_set() or getattr(source, '_benchmark_active', False)
                    or source._shutdown_event.is_set() or source.dream_manager.is_dreaming
                    or getattr(source, '_llm_disabled', False)):
                raise RuntimeError('Attiva un modello e attendi che ALLMA sia libera.')
            old = source._llm
            if old is None or not source._owns_llm:
                raise RuntimeError('Serve un modello in uso.')
            original = (Path(old.model_path).name, old.binding.reasoning, old.backend_preference)
            source._benchmark_active = True
            source._user_active.set()

        summary = self.manifest = {'results': [], 'restored': False, 'stop_reason': 'running'}
        trial = None
        released = False
        cancel = ExperimentCancellation(self)
        try:
            check_cancelled(cancel)
            old.close()
            released = True
            self._link(None)
            for info in models:
                cancel = ExperimentCancellation(self)
                check_cancelled(cancel)
                trial = open_engine(root, info['filename'], n_ctx=2048, system_monitor=source.system_monitor,
                                    backend_preference='cpu', reasoning=info['reasoning'])
                if not trial.llm or trial.backend_info['kind'] != 'cpu':
                    raise RuntimeError('Il modello non ha avviato il backend richiesto.')
                for case, prompt, expected in CASES:
                    cancel = ExperimentCancellation(self)
                    check_cancelled(cancel)
                    if progress_callback:
                        progress_callback(len(summary['results']), len(models) * len(CASES), info['name'])
                    messages = [{'role': 'system', 'content': 'Rispondi brevemente e rispetta il formato.'},
                                {'role': 'user', 'content': prompt}]
                    prepared = trial.prepare_working_chat(messages, 96, reasoning=False)
                    request = 'ENGINE_BENCHMARK:' + case
                    before = self.sample(source)
                    began = time.monotonic()
                    first_visible = None

                    def observe(chunk):
                        nonlocal first_visible
                        if first_visible is None and chunk.strip():
                            first_visible = round((time.monotonic() - began) * 1000, 1)

                    answer = trial.generate(prepared.prompt, max_tokens=96, native_prompt=True,
                                            request_id=request, stop=prepared.stops, callback=observe,
                                            temperature=0, top_k=1, top_p=1, seed=104, cancel_event=cancel)
                    summary['results'].append({
                        'model': info['name'], 'engine': trial.engine_name, 'case': case, 'answer': answer,
                        'exact': answer.strip() == expected,
                        'elapsed_ms': round((time.monotonic() - began) * 1000, 1),
                        'first_visible_ms': first_visible, 'generation': trial.get_generation_meta(request),
                        'before': before, 'after': self.sample(source), 'sampled_peak_rss_mib': cancel.rss_peak_mib,
                    })
                trial.close()
                trial = None
            summary['stop_reason'] = 'completed'
        except GenerationCancelled:
            summary.update(cancelled=True, stop_reason=cancel.reason or 'cancelled')
        except Exception as error:
            summary.update(stop_reason='error', error=type(error).__name__)
        finally:
            try:
                if trial is not None:
                    trial.close()
                if not released:
                    summary['restored'] = True
                elif not source._shutdown_event.is_set():
                    name, reasoning, preference = original
                    restored = open_engine(root, name, system_monitor=source.system_monitor,
                                           reasoning=reasoning, backend_preference=preference)
                    if not restored.llm:
                        restored.close()
                        raise RuntimeError('Ripristino del motore non riuscito.')
                    self._link(restored)
                    summary['restored'] = True
            except Exception:
                source._model_selection_required = True
                source._mobile_llm_error = 'Riattiva il modello dalle impostazioni.'
                summary['restore_error'] = 'model_selection_required'
            finally:
                with source._lock:
                    source._benchmark_active = False
                    source._user_active.clear()
                self._write(summary)
        return summary['results']
