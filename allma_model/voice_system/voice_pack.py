"""Install optional, verified assets for on-device speech synthesis."""
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import shutil
import tarfile
import tempfile
import threading
import urllib.request

PACK_URL = 'https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/kokoro-int8-multi-lang-v1_0.tar.bz2'
PACK_SHA256 = '4c3052abaa60943a341f193888cf6abd68787dae6ab8ae5c925a706caa247e4e'
PACK_BYTES = 132303094
PACK_DIRECTORY = 'kokoro-int8-multi-lang-v1_0'
FILES = {'model.int8.onnx': '4b86207ef680e394d8343bee22dfc4c512e5c707c6d9578e3f35ab09bffd6b36',
         'voices.bin': '1c5a5b983d3d50d8586d437a51f3faa2da7919ce76a013c081e65671a3447c29',
         'tokens.txt': '6ebb6bb288f20f3ae8d004d3c2ca27697da27c037d75e81a60e2a6a663f95425'}


@dataclass(frozen=True)
class VoicePackSource:
    url: str
    sha256: str
    size: int
    folder: str
    files: dict
    required: tuple = ()


_SUPERTONIC_FOLDER = 'sherpa-onnx-supertonic-3-tts-int8-2026-05-11'
SUPERTONIC_3 = VoicePackSource(
    url=f'https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/{_SUPERTONIC_FOLDER}.tar.bz2',
    sha256='82fa96f91c4ef8abaae3a14a3f4153facf88bed821d1f7331cec2700f432c427',
    size=128774318,
    folder=_SUPERTONIC_FOLDER,
    files={
        'duration_predictor.int8.onnx': 'c3eb91414d5ff8a7a239b7fe9e34e7e2bf8a8140d8375ffb14718b1c639325db',
        'text_encoder.int8.onnx': 'c7befd5ea8c3119769e8a6c1486c4edc6a3bc8365c67621c881bbb774b9902ff',
        'vector_estimator.int8.onnx': '20cd86fa5c6effedfda0e7cffe5b0569ca401c440a0c3a1d72bf39286c0db3fd',
        'vocoder.int8.onnx': 'e923d60f53f95eb1ce235f1dc33ec56d9c057823c96fa6f8acf98f32b0da6152',
        'tts.json': '42078d3aef1cd43ab43021f3c54f47d2d75ceb4e75f627f118890128b06a0d09',
        'unicode_indexer.bin': '8402ca48e5189a8950138580b0fff64db6f072f24ac07cd54ba8b2fbb9883b30',
        'voice.bin': '67d5209b0ee8ce6c74105ffbe12fe6a7628aea3b4ba2fcb308a4a67938a93ce8',
    },
)


def digest(path):
    hasher = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024*1024), b''): hasher.update(block)
    return hasher.hexdigest()


class VoicePack:
    def __init__(self, directory, on_change=None, source=None):
        self.directory = Path(directory)
        self.source = source or VoicePackSource(
            PACK_URL, PACK_SHA256, PACK_BYTES, PACK_DIRECTORY, FILES, ('espeak-ng-data/it_dict',))
        self.on_change = on_change
        self.progress = 0
        self.busy = False
        self.error = None
        self._lock = threading.Lock()
        self._lifecycle_lock = threading.Lock()
        self._verification_lock = threading.Lock()
        self._cancel = threading.Event()
        self._verified = False
        self._fingerprint = None
        self._closed = False
        self._corrupt = False

    @property
    def ready(self):
        marker = self.directory / 'verified.json'
        try:
            return (not self._corrupt and json.loads(marker.read_text()) == {'sha256': self.source.sha256}
                    and all((self.directory/name).is_file() for name in self.source.files)
                    and all((self.directory/name).is_file() for name in self.source.required))
        except (OSError, ValueError): return False

    def verify(self):
        with self._verification_lock:
            return self._verify()

    def _verify(self):
        # Stat is cheap; hashing 114 MB is only needed after installation/change.
        # A cached successful hash must not authorize deleted/replaced assets.
        try:
            stats = [(self.directory/name).stat() for name in self.source.files]
            fingerprint = tuple((stat.st_ino, stat.st_size, stat.st_mtime_ns) for stat in stats)
            valid = self.ready
            if valid and (not self._verified or fingerprint != self._fingerprint):
                valid = all(digest(self.directory/name) == expected for name, expected in self.source.files.items())
        except OSError:
            valid = False
        if not valid:
            self._verified = False
            self._fingerprint = None
            self._corrupt = True
            self.error = 'Dati vocali non integri. Scarica nuovamente le voci.'
            self._notify()
            raise ValueError(self.error)
        self._verified = True
        self._fingerprint = fingerprint
        return str(self.directory)

    def _notify(self):
        if self.on_change: self.on_change()

    def install_archive(self, archive):
        """Authenticate before extraction, reject links/traversal and cap disk use."""
        with self._verification_lock:
            self._install_archive(archive)

    def _install_archive(self, archive):
        archive = Path(archive)
        if archive.stat().st_size != self.source.size or digest(archive) != self.source.sha256:
            raise ValueError('Verifica del download vocale fallita.')
        parent = self.directory.parent
        parent.mkdir(parents=True, exist_ok=True)
        temporary = Path(tempfile.mkdtemp(prefix='.voice-install-', dir=parent))
        try:
            with tarfile.open(archive, 'r:bz2') as package:
                members = package.getmembers()
                if sum(m.size for m in members) > 500*1024*1024: raise ValueError('Archivio vocale troppo grande.')
                for member in members:
                    target = Path(member.name)
                    if (target.is_absolute() or '..' in target.parts or not target.parts
                            or target.parts[0] != self.source.folder or not (member.isfile() or member.isdir())):
                        raise ValueError('Contenuto vocale non valido.')
                # Explicit extraction also works with Android's older Python.
                for member in members:
                    if self._cancel.is_set(): raise InterruptedError('Download interrotto.')
                    target = temporary / member.name
                    if member.isdir(): target.mkdir(parents=True, exist_ok=True)
                    else:
                        target.parent.mkdir(parents=True, exist_ok=True)
                        with package.extractfile(member) as source, target.open('wb') as output:
                            shutil.copyfileobj(source, output, 1024*1024)
            source = temporary / self.source.folder
            if (any(digest(source/name) != value for name, value in self.source.files.items())
                    or not all((source/name).is_file() for name in self.source.required)):
                raise ValueError('File vocali non integri.')
            if self._cancel.is_set(): raise InterruptedError('Download interrotto.')
            if self.directory.exists():
                if self.ready: return
                # These are replaceable model assets, never user memories.
                retired = parent / (self.directory.name + '.invalid')
                if retired.exists(): shutil.rmtree(retired)
                os.replace(self.directory, retired)
            (source/'verified.json').write_text(json.dumps({'sha256':self.source.sha256}))
            os.replace(source, self.directory)
            self._verified = True
            self._corrupt = False
            self.error = None
            retired = parent / (self.directory.name + '.invalid')
            if retired.exists(): shutil.rmtree(retired)
        finally:
            shutil.rmtree(temporary, ignore_errors=True)

    def download(self):
        with self._lifecycle_lock:
            if self._closed or not self._lock.acquire(blocking=False): return False
            self.busy, self.error, self.progress = True, None, 0
            self._cancel.clear()
        def worker():
            partial = self.directory.parent / f'.{self.directory.name}-download.part'
            try:
                if self._cancel.is_set(): raise InterruptedError('Download interrotto.')
                self.directory.parent.mkdir(parents=True, exist_ok=True)
                if shutil.disk_usage(self.directory.parent).free < 700*1024*1024:
                    raise OSError('Servono almeno 700 MB liberi per preparare le voci.')
                if self._cancel.is_set(): raise InterruptedError('Download interrotto.')
                with urllib.request.urlopen(self.source.url, timeout=30) as response, partial.open('wb') as writer:
                    count = 0
                    for block in iter(lambda: response.read(256*1024), b''):
                        if self._cancel.is_set(): raise InterruptedError('Download interrotto.')
                        count += len(block)
                        if count > self.source.size: raise ValueError('Dimensione vocale non valida.')
                        writer.write(block)
                        progress = min(98, int(count*98/self.source.size))
                        if progress != self.progress:
                            self.progress = progress; self._notify()
                self.install_archive(partial)
                self.progress = 100
            except Exception as error:
                self.error = str(error)
            finally:
                partial.unlink(missing_ok=True)
                self.busy = False
                self._lock.release()
                self._notify()
        threading.Thread(target=worker, daemon=True, name='ALLMA-VoiceDownload').start()
        self._notify()
        return True

    def close(self):
        with self._lifecycle_lock:
            self._closed = True
            self._cancel.set()

    def status(self):
        return {'ready': self.ready, 'busy': self.busy, 'progress': self.progress, 'error': self.error}
