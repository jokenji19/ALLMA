"""Android photo picker and a single, in-memory composer attachment."""
import base64
import json
import logging
import os
import threading
from uuid import uuid4

from allma_model.llm.vision import (MAX_PHOTO_BYTES, PROJECTOR, prepare_photo,
                                    projector_path, supports_photo)
from allma_model.utils.model_integrity import verified_models


class PhotoController:
    PICK_PHOTO = 7851

    def __init__(self, bridge):
        self.bridge = bridge
        self.lock = threading.RLock()
        self.closed = False
        self.bound = False
        self.busy = False
        self.draft = None
        self.revision = 0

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
        with self.lock:
            if self.draft is None or self.draft[0] != token:
                return None
            photo = self.draft[1]
            self.clear()
            return photo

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
            threading.Thread(target=self._prepare_picker, args=(core.models_dir, action == 'photo_download', self.revision),
                             name='ALLMA-PhotoSetup', daemon=True).start()

    def _finish(self, state, **data):
        with self.lock:
            self.busy = False
            self._emit(state, **data)

    def _prepare_picker(self, models_dir, download, revision):
        path = projector_path(models_dir)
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

    def _result(self, request_code, result_code, intent):
        if request_code != self.PICK_PHOTO or self.closed:
            return
        if result_code != -1 or intent is None or intent.getData() is None:
            self._finish('idle')
            return
        self._emit('busy', text='Preparo la foto…')
        threading.Thread(target=self._read_photo, args=(intent.getData(), self.picker_revision),
                         name='ALLMA-PhotoDecode', daemon=True).start()

    def _read_photo(self, uri, revision):
        try:
            from jnius import autoclass
            resolver = autoclass('org.kivy.android.PythonActivity').mActivity.getContentResolver()
            descriptor = resolver.openFileDescriptor(uri, 'r')
            if descriptor is None:
                raise ValueError('Photo unavailable')
            try:
                with os.fdopen(os.dup(descriptor.getFd()), 'rb') as handle:
                    photo, thumbnail = prepare_photo(handle.read(MAX_PHOTO_BYTES + 1))
            finally:
                descriptor.close()
            with self.lock:
                if self.closed or revision != self.revision:
                    self._finish('idle')
                    return
                token = uuid4().hex
                self.draft = (token, photo)
                self._finish('attached', token=token, preview=base64.b64encode(thumbnail).decode('ascii'))
        except Exception as error:
            logging.warning('[Vision] Photo unavailable: %s', type(error).__name__)
            self._finish('error', text='Scegli una foto JPEG, PNG o WebP fino a 20 MB.')

    def close(self):
        with self.lock:
            self.closed = True
            self.clear()
            if self.bound:
                from android import activity
                activity.unbind(on_activity_result=self._result)
