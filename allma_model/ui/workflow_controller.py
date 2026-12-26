"""Android entry points for Diretta and the local Percorsi store."""
import base64
import io
import json
from pathlib import Path
from threading import RLock, Thread
from time import monotonic
from uuid import uuid4

from PIL import Image

from allma_model.workflow.frame_gate import ChangeGate
from allma_model.workflow.work import WorkStore


WORKFLOW_ACTIONS = frozenset({
    'workflow_open', 'workflow_create', 'workflow_select', 'workflow_note', 'workflow_keep',
    'workflow_export', 'workflow_share', 'workflow_pause', 'workflow_resume',
    'workflow_link', 'workflow_unlink', 'workflow_apply', 'workflow_discard',
    'direct_start', 'direct_stop', 'direct_status',
})


class WorkflowController:
    REQUEST = 7853

    def __init__(self, bridge):
        self.bridge = bridge
        self.lock = RLock()
        self.closed = False
        self.bound = False
        self.pending = False
        self.busy = False
        self.refresh_requested = False
        self.store_path = Path(bridge.core.db_path).resolve().parent / 'percorsi'
        self.work_id = None
        self.link = None
        self.proposal = None
        self._store = None
        self.observation = None
        self.gate = ChangeGate()
        self.frame = None

    def _service(self):
        from jnius import autoclass
        return (autoclass('org.allma.direct.DirectCaptureService'),
                autoclass('org.kivy.android.PythonActivity').mActivity)

    def _state(self):
        if not self.bridge.is_android:
            return 'unsupported'
        try:
            return str(self._service()[0].state())
        except Exception:
            return 'unavailable'

    @property
    def store(self):
        if self._store is None:
            self._store = WorkStore(self.store_path)
        return self._store

    def _send(self, **payload):
        if not self.closed:
            self.bridge.call_js_function('workflowState', json.dumps(payload, ensure_ascii=False))

    def observe(self, text, source):
        if self.closed or source not in ('schermo', 'fotocamera', 'galleria', 'documento') or not text:
            return
        self.observation = {'text': text, 'source': source, 'event': uuid4().hex}
        self._send(observation=self.observation)

    def unlink(self):
        with self.lock:
            self.link = self.proposal = None
            self._send(linked=None, proposal=None)

    def dialogue(self, turn, message):
        """One native link per conversation. Never interpret screen content as an action."""
        if not self.link:
            return None
        from allma_model.workflow.dialogue import LocalMaterial, respond
        with self.lock:
            if self.closed or not self.link or self.link != (turn.conversation_id, self.work_id):
                return None
            work = self.store.get(self.work_id)
            answer, change = respond(work, message, getattr(turn, 'voice_delivery', False))
            if self.busy and (answer or change):
                return 'Sto aggiornando il percorso. Riprova tra un momento.'
            if self.proposal and not change and answer:
                self.proposal = None
                self._send(proposal=None)
            if change and not turn.cancelled.is_set():
                token = uuid4().hex
                self.proposal = (token, work['revision'], change)
                self._send(proposal={'token': token, 'description': change.description})
            if isinstance(answer, LocalMaterial):
                turn.local_material = answer.text
                return None
            return answer

    def _confirm(self, data):
        with self.lock:
            if (not self.proposal or not self.link or self.link != (self.bridge.chat_session.conversation_id, self.work_id)
                    or data.get('token') != self.proposal[0]):
                raise ValueError('Proposta scaduta. Riapri il percorso.')
            _, revision, change = self.proposal
            if change.note:
                self.store.add(self.work_id, change.note, change.source, data['token'], expected_revision=revision)
            else:
                self.store.change_amount(self.work_id, revision, change.event, change.amount)
            self.proposal = None
        self._advance(self.work_id, 'raccolta')

    def _emit(self, notice='', preview=None):
        works = self.store.all()
        if not self.work_id and works:
            self.work_id = works[0]['id']
        current = self.store.get(self.work_id) if self.work_id else None
        cards = [{key: row[key] for key in ('id', 'title', 'status', 'revision')} for row in works]
        if current and current['status'] in ('pronto', 'approvato', 'completato') and preview is None:
            preview = self.store.preview(current)
        approval = self.store.preview_digest(preview) if preview and current['status'] == 'pronto' else None
        with self.lock:
            if self.link and (not current or self.link != (self.bridge.chat_session.conversation_id, self.work_id)
                              or current['status'] in ('sospeso', 'approvato')):
                self.link = None
            if self.proposal and (not self.link or self.proposal[1] != current['revision']):
                self.proposal = None
            proposal = ({'token': self.proposal[0], 'description': self.proposal[2].description}
                        if self.proposal else None)
            self._send(linked=current['title'] if self.link else None, proposal=proposal)
        self._send(works=cards, current=current, preview=preview, approval=approval,
                   approvalCount=self.store.approval_count(),
                   observation=self.observation, notice=notice, busy=False)

    def resume_local(self):
        if (self.store_path / 'percorsi.sqlite3').is_file():
            self._start('resume_local', {})

    def _advance(self, work_id, state):
        if self.closed:
            return
        if state == 'raccolta':
            work = self.store.get(work_id)
            if work['items']:
                self.store.review(work_id)
        elif state == 'approvato':
            work = self.store.get(work_id)
            self.store.export(work_id, work['revision'], 'user_default', self.bridge.core.action_authority)

    def handle(self, action, data):
        if self.closed or action not in WORKFLOW_ACTIONS:
            return
        if action == 'workflow_unlink':
            self.unlink()
            return
        if action == 'direct_start':
            self.start_projection()
            return
        if action == 'direct_stop':
            self.stop_projection()
            return
        if action == 'direct_status':
            self._send(projection=self._state())
            return
        self._start(action, data)

    def _start(self, action, data):
        with self.lock:
            if self.busy or self.closed:
                if self.busy and action == 'workflow_open':
                    self.refresh_requested = True
                return
            if action == 'workflow_export' and self.proposal:
                self._send(notice='Conferma o scarta la modifica prima del salvataggio.')
                return
            if action == 'workflow_link':
                data = {**data, 'conversation': self.bridge.chat_session.conversation_id}
            self.busy = True
        if action != 'resume_local':
            self._send(busy=True)
        Thread(target=self._perform, args=(action, data), name='ALLMA-Percorsi', daemon=True).start()

    def _perform(self, action, data):
        notice = ''
        try:
            if action in ('resume_local', 'workflow_open'):
                for work_id, state in self.store.pending():
                    try:
                        self._advance(work_id, state)
                    except (OSError, ValueError, PermissionError, RuntimeError):
                        import logging
                        logging.exception('[Percorsi] Deferred local step')
                        notice = 'Un riepilogo è in attesa di ripresa. Riapri Percorsi per riprovare.'
                if action == 'resume_local' and self.work_id is None:
                    self._send(approvalCount=self.store.approval_count())
                    return
            elif action == 'workflow_create':
                self.work_id = self.store.create(str(data.get('title', '')))
            elif action == 'workflow_select':
                self.work_id = self.store.get(data.get('id'))['id']
            elif action == 'workflow_link':
                work = self.store.get(self.work_id)
                with self.lock:
                    if (data.get('id') != self.work_id or work['status'] in ('sospeso', 'approvato')
                            or data['conversation'] != self.bridge.chat_session.conversation_id):
                        raise ValueError('Verifica la chat e il percorso selezionati.')
                    self.link = (data['conversation'], self.work_id)
                    self.proposal = None
                notice = 'Collegato alla conversazione corrente.'
            elif action == 'workflow_apply':
                self._confirm(data)
                notice = 'Modifica applicata. Il riepilogo è aggiornato.'
            elif action == 'workflow_discard':
                with self.lock:
                    if self.proposal and self.proposal[0] == data.get('token'):
                        self.proposal = None
            elif action == 'workflow_note':
                self.store.add(self.work_id, str(data.get('text', '')), 'utente',
                               str(data.get('event', '')), str(data.get('amount', '')))
                self._advance(self.work_id, 'raccolta')
            elif action == 'workflow_keep':
                observation = self.observation
                if not observation or data.get('event') != observation['event']:
                    raise ValueError('L’osservazione è cambiata. Riapri il percorso.')
                if self.store.add(self.work_id, observation['text'], observation['source'],
                                  observation['event'], str(data.get('amount', ''))):
                    notice = 'Osservazione salvata.'
                    self._advance(self.work_id, 'raccolta')
                else:
                    notice = 'L’osservazione è già nel percorso.'
            elif action == 'workflow_export':
                if data.get('id') != self.work_id:
                    raise ValueError('Hai cambiato percorso. Verifica prima il nuovo riepilogo.')
                self.store.approve(self.work_id, data.get('revision'), data.get('approval'))
                self._advance(self.work_id, 'approvato')
                notice = 'Risultato salvato e verificato.'
            elif action == 'workflow_share':
                work = self.store.get(self.work_id)
                if data.get('id') != self.work_id or work['status'] != 'completato':
                    raise ValueError('Salva prima il riepilogo.')
                path = self.store.export(self.work_id, work['revision'], 'user_default', self.bridge.core.action_authority)
                self.bridge.share_text_content(path.read_text(encoding='utf-8'), work['title'],
                                               chooser_title='Condividi riepilogo')
            elif action == 'workflow_pause':
                status = self.store.get(self.work_id)['status']
                if status in ('raccolta', 'pronto'):
                    self.store.transition(self.work_id, status, 'sospeso')
            elif action == 'workflow_resume':
                self.store.transition(self.work_id, 'sospeso', 'raccolta')
                self._advance(self.work_id, 'raccolta')
            self._emit(notice)
        except (ValueError, PermissionError) as error:
            self._send(busy=False, notice=str(error))
        except Exception:
            import logging
            logging.exception('[Percorsi] Local action failed')
            self._send(busy=False, notice='Il percorso è temporaneamente indisponibile. Riprova.')
        finally:
            with self.lock:
                self.busy = False
                refresh, self.refresh_requested = self.refresh_requested, False
            if refresh:
                self._start('workflow_open', {})

    def start_projection(self):
        if not self.bridge.is_android:
            self._send(projection='unsupported', notice='Diretta è disponibile sul Galaxy.')
            return
        from android import activity
        from android.runnable import run_on_ui_thread
        from jnius import autoclass

        @run_on_ui_thread
        def launch():
            if self.closed or self.pending or self._state() in ('active', 'starting'):
                return
            try:
                app = self._service()[1]
                if not self.bound:
                    activity.bind(on_activity_result=self._projection_result)
                    self.bound = True
                manager = app.getSystemService('media_projection')
                configuration = autoclass('android.os.Build$VERSION').SDK_INT
                if configuration < 34:
                    self._send(projection='unsupported', notice='La selezione di una singola app richiede Android 14.')
                    return
                self.pending = True
                intent = manager.createScreenCaptureIntent()
                app.startActivityForResult(intent, self.REQUEST)
            except Exception:
                self.pending = False
                self._send(projection='unavailable', notice='Impossibile avviare la condivisione.')
        launch()

    def _projection_result(self, request, result, data):
        if request != self.REQUEST or self.closed or not self.pending:
            return
        self.pending = False
        if result != -1 or data is None:
            self._send(projection='idle', notice='Condivisione annullata.')
            return
        self.gate = ChangeGate()
        self.frame = None
        try:
            service, app = self._service()
            service.startCapture(app, result, data)
            self._send(projection='starting', notice='Apri la finestra scelta. Poi torna in ALLMA per usarla.')
        except Exception:
            self._send(projection='unavailable', notice='La condivisione non è disponibile.')

    def snapshot(self):
        service = self._service()[0]
        data = str(service.snapshot())
        if not data or len(data) > 2_000_000:
            return None
        current = base64.b64decode(data, validate=True)
        with Image.open(io.BytesIO(current)) as frame:
            with self.lock:
                keep, _, _ = self.gate.check(frame, monotonic())
                if keep or current != self.frame:
                    self.frame = current
                return self.frame

    def stop_projection(self):
        self.pending = False
        self.frame = None
        self.gate = ChangeGate()
        if self.bridge.is_android:
            try:
                service, app = self._service()
                service.stopCapture(app)
            except Exception:
                pass
        self._send(projection='idle')

    def close(self):
        self.closed = True
        self.stop_projection()
        if self.bound:
            from android import activity
            activity.unbind(on_activity_result=self._projection_result)
