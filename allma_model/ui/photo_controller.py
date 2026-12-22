"""Camera, screen and gallery share a single in-memory vision attachment."""
import base64
import json
import logging
import os
import threading
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import uuid4

from allma_model.llm.vision import (MAX_PHOTO_BYTES, PROJECTOR, prepare_photo,
                                    projector_path, supports_photo)
from allma_model.utils.model_integrity import verified_models


class PhotoController:
    PICK_PHOTO = 7851
    CAMERA_PHOTO = 7852

    def __init__(self, bridge):
        self.bridge = bridge
        self.lock = threading.RLock()
        self.closed = False
        self.bound = False
        self.busy = False
        self.draft = None
        self.revision = 0
        self.capture = None
        self.sharing_bound = False
        self.pending_share = None

    def _emit(self, state, **data):
        if not self.closed:
            self.bridge.call_js_function('photoState', json.dumps({'state': state, **data}))

    def clear(self):
        with self.lock:
            self.revision += 1
            self.draft = None
            if not self.busy:
                self._emit('idle')

    def take(self, token):
        attachment = self.take_attachment(token)
        return attachment[0] if attachment else None

    @property
    def token(self):
        with self.lock:
            return self.draft[0] if self.draft else None

    def bind_sharing(self):
        if self.sharing_bound or not self.bridge.is_android:
            return
        from android import activity
        from android.runnable import run_on_ui_thread
        from jnius import autoclass

        @run_on_ui_thread
        def bind():
            if self.closed or self.sharing_bound:
                return
            activity.bind(on_new_intent=self._shared_intent)
            self.sharing_bound = True
            app = autoclass('org.kivy.android.PythonActivity').mActivity
            self._shared_intent(app.getIntent())
        bind()

    def _shared_intent(self, intent):
        if intent is None or str(intent.getAction()) != 'android.intent.action.SEND':
            return
        mime = str(intent.getType())
        if mime != 'application/pdf' and not mime.startswith('image/'):
            return
        uri = intent.getParcelableExtra('android.intent.extra.STREAM')
        if uri is None:
            clip = intent.getClipData()
            if clip is None or clip.getItemCount() != 1:
                return
            uri = clip.getItemAt(0).getUri()
            if uri is None:
                return
        from jnius import autoclass, cast
        uri = cast('android.net.Uri', uri)
        if str(uri.getScheme()) != 'content':
            return
        with self.lock:
            if self.closed or self.busy or self.draft:
                return
            # Resolve app DEX classes on the Android callback thread, which has
            # the activity class loader. The decoding worker only invokes them.
            render_pdf = (autoclass('org.allma.direct.DirectFiles').firstPdfPage
                          if mime == 'application/pdf' else None)
            self.pending_share = (uri, render_pdf)
        self.resume_share()

    def resume_share(self):
        with self.lock:
            if (self.closed or not self.pending_share or not self.bridge.running
                    or not self.bridge._startup_revealed):
                return
            uri, render_pdf = self.pending_share
            self.pending_share = None
            if self.busy or self.draft:
                return
            core = self.bridge.core
            if core is None or not supports_photo(getattr(core, '_llm', None)):
                self._emit('error', text='Per leggere il contenuto condiviso, attiva Qwen 3.5 2B e condividilo di nuovo.')
                return
            self.busy = True
            revision = self.revision
            self._emit('busy', text='Preparo il contenuto condiviso…')
        threading.Thread(target=self._read_shared, args=(uri, render_pdf, core.models_dir, revision),
                         name='ALLMA-ShareDecode', daemon=True).start()

    def _read_shared(self, uri, render_pdf, models_dir, revision):
        try:
            if not verified_models.valid(projector_path(models_dir), PROJECTOR):
                self._finish('needs_download', text='Componente visivo di Qwen · 668 MB')
                return
            if render_pdf is not None:
                from jnius import autoclass
                app = autoclass('org.kivy.android.PythonActivity').mActivity
                raw = self._read_uri(uri)
                if not raw or len(raw) > MAX_PHOTO_BYTES:
                    raise ValueError('PDF too large or empty')
                with NamedTemporaryFile(dir=str(app.getCacheDir().getAbsolutePath()), suffix='.pdf') as source:
                    source.write(raw)
                    source.flush()
                    data = str(render_pdf(source.name))
                self._prepare_attachment(base64.b64decode(data, validate=True), revision, 'documento')
            else:
                self._read_photo(uri, revision)
        except Exception as error:
            logging.warning('[Vision] Shared input unavailable: %s',
                            getattr(error, 'classname', None) or type(error).__name__)
            self._finish('error', text='Impossibile leggere il contenuto condiviso.')

    def take_attachment(self, token):
        with self.lock:
            if self.draft is None or self.draft[0] != token:
                return None
            photo = self.draft[1]
            source = self.draft[2] if len(self.draft) > 2 else 'galleria'
            self.clear()
            return photo, source

    def handle(self, action):
        if action == 'photo_clear':
            self.clear()
            return
        with self.lock:
            if self.busy or self.closed or self.draft is not None:
                return
            core = self.bridge.core
            if not self.bridge.is_android or core is None or not core.models_dir:
                self._emit('error', text='Il selettore foto è disponibile nell’app Android.')
                return
            if not supports_photo(getattr(core, '_llm', None)):
                self._emit('error', text='Per analizzare foto, seleziona Qwen 3.5 2B e attendi che sia pronto.')
                return
            self.busy = True
            self._emit('busy', text='Controllo il componente visivo…')
            threading.Thread(target=self._prepare_picker, args=(core.models_dir, action, self.revision),
                             name='ALLMA-PhotoSetup', daemon=True).start()

    def _finish(self, state, **data):
        with self.lock:
            self.busy = False
            self._emit(state, **data)

    def _prepare_picker(self, models_dir, action, revision):
        path = projector_path(models_dir)
        download = action in ('photo_download', True)
        try:
            if not verified_models.valid(path, PROJECTOR):
                if not download:
                    self._finish('needs_download', text='Componente visivo di Qwen · 668 MB')
                    return
                from allma_model.utils.model_downloader import ModelDownloader
                last = -1

                def progress(done, total):
                    nonlocal last
                    percent = int(done * 100 / total)
                    if percent != last:
                        last = percent
                        self._emit('busy', text=f'Scarico il componente visivo… {percent}%')

                success, _ = ModelDownloader(str(path.parent)).download_asset(PROJECTOR, progress)
                if not success:
                    self._finish('needs_download', text='Download incompleto. Puoi riprendere da qui.')
                    return
            if download:
                self._finish('ready', text='Componente pronto. Tocca Foto per scegliere un’immagine.')
            elif action == 'photo_screen':
                controller = getattr(self.bridge, 'workflow_controller', None)
                snapshot = controller.snapshot() if controller is not None else None
                if snapshot:
                    self._prepare_attachment(snapshot, revision, 'schermo')
                else:
                    self._finish('error', text='Attendi che la finestra condivisa sia visibile e riprova.')
            elif action == 'photo_camera':
                self._launch_camera(revision)
            else:
                self._launch_picker(revision)
        except Exception as error:
            logging.warning('[Vision] Setup failed: %s', type(error).__name__)
            self._finish('error', text='Il componente visivo non è disponibile. Riprova.')

    def _launch_picker(self, revision):
        from android import activity
        from android.runnable import run_on_ui_thread
        from jnius import autoclass

        @run_on_ui_thread
        def launch():
            with self.lock:
                if self.closed or revision != self.revision or not self.bridge.running:
                    self._finish('idle')
                    return
                try:
                    if not self.bound:
                        activity.bind(on_activity_result=self._result)
                        self.bound = True
                    self.picker_revision = revision
                    Intent = autoclass('android.content.Intent')
                    intent = Intent(Intent.ACTION_OPEN_DOCUMENT)
                    intent.addCategory(Intent.CATEGORY_OPENABLE)
                    intent.setType('image/*')
                    autoclass('org.kivy.android.PythonActivity').mActivity.startActivityForResult(intent, self.PICK_PHOTO)
                except Exception:
                    self._finish('error', text='Impossibile aprire il selettore delle foto.')

        launch()

    def _launch_camera(self, revision):
        from android import activity
        from android.runnable import run_on_ui_thread
        from jnius import autoclass

        @run_on_ui_thread
        def launch():
            with self.lock:
                if self.closed or revision != self.revision or not self.bridge.running:
                    self._finish('idle')
                    return
                context = autoclass('org.kivy.android.PythonActivity').mActivity
                if context.checkSelfPermission('android.permission.CAMERA') != 0:
                    from android.permissions import request_permissions
                    def permitted(permissions, grants):
                        if grants and grants[0]:
                            launch()
                        else:
                            self._finish('error', text='Consenti la fotocamera per scattare una foto.')
                    request_permissions(['android.permission.CAMERA'], permitted)
                    return
                try:
                    if not self.bound:
                        activity.bind(on_activity_result=self._result)
                        self.bound = True
                    workflow = getattr(self.bridge, 'workflow_controller', None)
                    if workflow is not None:
                        workflow.stop_projection()
                    files = autoclass('org.allma.direct.DirectFiles')
                    name = files.createName('camera')
                    intent = files.cameraIntent(context, name)
                    self.capture = (Path(str(files.pathFor(context, name))), revision)
                    context.startActivityForResult(intent, self.CAMERA_PHOTO)
                except Exception as error:
                    logging.warning('[Vision] Camera unavailable: %s', type(error).__name__)
                    if self.capture:
                        self.capture[0].unlink(missing_ok=True)
                        self.capture = None
                    self._finish('error', text='Impossibile aprire la fotocamera.')

        launch()

    def _result(self, request_code, result_code, intent):
        if request_code == self.CAMERA_PHOTO and not self.closed:
            with self.lock:
                capture, self.capture = self.capture, None
            if capture is None:
                return
            file, revision = capture
            if result_code != -1:
                file.unlink(missing_ok=True)
                self._finish('idle')
                return
            self._emit('busy', text='Preparo lo scatto…')
            threading.Thread(target=self._read_camera, args=(file, revision),
                             name='ALLMA-CameraDecode', daemon=True).start()
            return
        if request_code != self.PICK_PHOTO or self.closed:
            return
        if result_code != -1 or intent is None or intent.getData() is None:
            self._finish('idle')
            return
        self._emit('busy', text='Preparo la foto…')
        threading.Thread(target=self._read_photo, args=(intent.getData(), self.picker_revision),
                         name='ALLMA-PhotoDecode', daemon=True).start()

    @staticmethod
    def _read_uri(uri):
        from jnius import autoclass
        resolver = autoclass('org.kivy.android.PythonActivity').mActivity.getContentResolver()
        descriptor = resolver.openFileDescriptor(uri, 'r')
        if descriptor is None:
            raise ValueError('Attachment unavailable')
        try:
            with os.fdopen(os.dup(descriptor.getFd()), 'rb') as handle:
                return handle.read(MAX_PHOTO_BYTES + 1)
        finally:
            descriptor.close()

    def _read_photo(self, uri, revision):
        try:
            self._prepare_attachment(self._read_uri(uri), revision, 'galleria')
        except Exception as error:
            logging.warning('[Vision] Photo unavailable: %s', type(error).__name__)
            self._finish('error', text='Scegli una foto JPEG, PNG o WebP fino a 20 MB.')

    def _read_camera(self, file, revision):
        try:
            with file.open('rb') as handle:
                self._prepare_attachment(handle.read(MAX_PHOTO_BYTES + 1), revision, 'fotocamera')
        except Exception as error:
            logging.warning('[Vision] Camera image unavailable: %s', type(error).__name__)
            self._finish('error', text='Scatto non disponibile. Prova a scattare di nuovo.')
        finally:
            file.unlink(missing_ok=True)

    def _prepare_attachment(self, raw, revision, source):
        photo, thumbnail = prepare_photo(raw)
        with self.lock:
            if self.closed or revision != self.revision:
                self._finish('idle')
                return
            token = uuid4().hex
            self.draft = (token, photo, source)
            self._finish('attached', token=token, source=source, preview=base64.b64encode(thumbnail).decode('ascii'))

    def close(self):
        with self.lock:
            self.closed = True
            self.pending_share = None
            self.clear()
            if self.capture:
                self.capture[0].unlink(missing_ok=True)
                self.capture = None
            if self.bound:
                from android import activity
                activity.unbind(on_activity_result=self._result)
            if self.sharing_bound:
                from android import activity
                activity.unbind(on_new_intent=self._shared_intent)
