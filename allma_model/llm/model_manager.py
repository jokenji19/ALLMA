"""User-requested downloads and motor changes, independent of personal data."""
import os
import shutil
import tempfile
import threading
from pathlib import Path
from allma_model.utils.model_downloader import ModelDownloader
from .inference import engine_requirement
from .model_catalog import LEGACY_QWEN3


class ModelManager:
    def __init__(self, core):
        self.core = core
        self.downloader = ModelDownloader(core.models_dir)
        self._operation = threading.Lock()
        self._stop_download = None

    def _info(self, key):
        if not isinstance(key, str) or key not in self.downloader.models:
            raise ValueError('Modello non presente nel catalogo')
        return self.downloader.models[key]

    def _acquire(self):
        if not self._operation.acquire(blocking=False):
            raise RuntimeError('Un cambio di modello o trasferimento è già in corso')

    @staticmethod
    def _size(path):
        try:
            return path.stat().st_size if path.is_file() and not path.is_symlink() else 0
        except OSError:
            return 0

    def active_model(self):
        """Read the loaded engine's identity without consulting preferences or disk."""
        engine = getattr(self.core, '_llm', None)
        if engine is None or not getattr(self.core, '_llm_ready', False):
            return None
        filename = Path(engine.model_path).name
        key, info = next(
            ((key, info) for key, info in (*self.downloader.models.items(), ('legacy_qwen3', LEGACY_QWEN3))
             if info['filename'] == filename),
            (None, {}),
        )
        return {
            'key': key, 'name': info.get('name', Path(filename).stem),
            'short_name': info.get('short_name'), 'modalities': info.get('modalities', 'Testo'),
            'engine': info.get('engine', 'llama.cpp'),
            'backend': getattr(engine, 'backend_info', {}).get('kind'),
            'backend_preference': getattr(engine, 'backend_preference', None) or 'auto',
        }

    def snapshot(self):
        engine = getattr(self.core, '_llm', None)
        active = Path(engine.model_path).name if engine is not None else None
        backend = getattr(engine, 'backend_info', {}).get('kind')
        preference = getattr(engine, 'backend_preference', None) or 'auto'
        root = Path(self.core.models_dir)
        models = self.downloader.models
        if active == LEGACY_QWEN3['filename']:
            models = {**models, 'legacy_qwen3': LEGACY_QWEN3}
        try:
            storage = shutil.disk_usage(root if root.exists() else root.parent)
            free = storage.free
        except OSError:
            free = None
        items = [dict(key=key, name=info['name'], quantization=info['quantization'],
                               size_bytes=info['size_bytes'], reasoning=info['reasoning'],
                               family=info.get('family', 'Qwen'), modalities=info.get('modalities', 'Testo'),
                               hardware=info.get('hardware'),
                               license=info.get('license'), engine_supported=requirement is None,
                               engine_requirement=requirement, engine=info.get('engine', 'llama.cpp'),
                               installed_bytes=self._size(root / info['filename']),
                               partial_bytes=self._size(root / (info['filename'] + '.part')),
                               managed=key in self.downloader.models,
                               **self.downloader.local_status(os.path.join(self.core.models_dir, info['filename']), info),
                               backend=backend if info['filename'] == active else None,
                               backend_preference=preference if info['filename'] == active else 'auto',
                               active=info['filename'] == active and getattr(self.core, '_llm_ready', False))
                 for key, info in models.items() for requirement in (engine_requirement(info),)]
        return {'models': items, 'active_model': self.active_model(), 'free_bytes': free,
                'managed_bytes': sum(item['installed_bytes'] + item['partial_bytes'] for item in items),
                'busy': self._operation.locked(),
                'core_only': getattr(self.core, '_llm_disabled', False) is True,
                'selection_required':getattr(self.core,'_model_selection_required',False) is True,
                'selection_message':getattr(self.core,'_mobile_llm_error',None)
                    if getattr(self.core,'_model_selection_required',False) is True else None}

    def apply(self, key, notify, backend=None, *, installed_only=False):
        info = self._info(key)
        if requirement := engine_requirement(info):
            raise ValueError(requirement)
        if backend not in (None, 'auto', 'cpu'):
            raise ValueError('Backend non disponibile')
        self._acquire()
        try:
            if (self.core._user_active.is_set() or getattr(self.core, '_benchmark_active', False)
                    or self.core.dream_manager.is_dreaming or self.core._shutdown_event.is_set()):
                raise RuntimeError('Attendi la fine della risposta, del benchmark o del sogno')
            notify({'phase': 'verifying', 'key': key})
            if installed_only:
                path = Path(self.core.models_dir) / info['filename']
                if path.is_symlink() or not self.downloader._valid(path, info):
                    raise ValueError('Scarica o importa un file verificato prima di attivarlo')
            else:
                success, error = self.downloader.download_model(key,
                    lambda current, total: notify({'phase': 'download', 'key': key,
                                                  'progress': current/total if total else 0}))
                if not success:
                    raise RuntimeError(error or 'Download non riuscito')
            notify({'phase': 'loading', 'key': key})
            options = {'reasoning': info['reasoning']}
            if backend is not None:
                options['backend_preference'] = backend
            return self.core.switch_model(info['filename'], **options)
        finally:
            self._operation.release()

    def disable(self, notify):
        self._acquire()
        try:
            notify({'phase': 'disabling'})
            return self.core.switch_model(None)
        finally:
            self._operation.release()

    def download(self, key, notify):
        self._info(key)
        self._acquire()
        stop = self._stop_download = threading.Event()
        try:
            notify(dict(phase='download', key=key, progress=0))
            ok, error = self.downloader.download_model(key,
                lambda n, total: notify(dict(phase='download', key=key, progress=n/total)),
                stop=stop)
            if ok:
                return 'Modello verificato e pronto.'
            if stop.is_set() and error == 'in pausa':
                return 'Download in pausa. Puoi riprendere dal punto salvato.'
            raise RuntimeError(error or 'Download non riuscito')
        finally:
            self._stop_download = None
            self._operation.release()

    def pause_download(self):
        if (stop := self._stop_download) is not None:
            stop.set()

    def import_model(self, key, stream, notify, *, cancelled=lambda: False):
        info = self._info(key)
        self._acquire()
        try:
            root = Path(self.core.models_dir)
            root.mkdir(parents=True, exist_ok=True)
            path = root / info['filename']
            if not path.is_symlink() and self.downloader._valid(path, info):
                return 'Questo modello è già verificato.'
            expected = info['size_bytes']
            if shutil.disk_usage(root).free < expected:
                raise ValueError('Spazio insufficiente per importare il modello')
            with tempfile.TemporaryDirectory(prefix='.model-import-', dir=root) as scratch:
                candidate = Path(scratch) / 'candidate.model'
                size = 0
                with candidate.open('wb') as handle:
                    while block := stream.read(1024 * 1024):
                        if cancelled():
                            raise ValueError('Importazione interrotta')
                        size += len(block)
                        if size > expected:
                            raise ValueError('Il file è più grande del modello selezionato')
                        handle.write(block)
                        notify(dict(phase='importing', key=key, progress=size/expected))
                    handle.flush()
                    os.fsync(handle.fileno())
                if size != expected or not self.downloader._valid(candidate, info):
                    raise ValueError('Il file non corrisponde al modello verificato nel catalogo')
                if cancelled():
                    raise ValueError('Importazione interrotta')
                os.replace(candidate, path)
            return 'Modello importato e verificato.'
        finally:
            self._operation.release()

    def delete(self, key):
        info = self._info(key)
        self._acquire()
        try:
            with self.core._lock:
                engine = getattr(self.core, '_llm', None)
                if engine is not None and Path(engine.model_path).name == info['filename']:
                    raise ValueError('Attiva un altro modello prima di liberare questo spazio')
                root = Path(self.core.models_dir)
                (root / info['filename']).unlink(missing_ok=True)
                (root / (info['filename'] + '.part')).unlink(missing_ok=True)
            return 'Spazio liberato.'
        finally:
            self._operation.release()
