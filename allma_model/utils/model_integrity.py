"""Full model checksums shared by download and inference, within one process.

No persistent trust flag: a new process or changed file must hash the bytes again.
The cache only avoids rereading unchanged models after a native context closes.
"""
import hashlib
import os
from stat import S_ISREG
import threading


class VerifiedModels:
    def __init__(self):
        self._verified = {}
        self._locks = {}
        self._guard = threading.Lock()

    @staticmethod
    def fingerprint(path, info):
        stat = os.stat(path)
        if not S_ISREG(stat.st_mode) or stat.st_size != info['size_bytes']:
            return None
        return (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns,
                stat.st_ctime_ns, info['sha256'])

    def inventory(self, path, info):
        """Report cached integrity without opening the model."""
        try:
            fingerprint = self.fingerprint(path, info)
        except (OSError, KeyError):
            fingerprint = None
        return {'available': fingerprint is not None,
                'verified': fingerprint is not None and self._verified.get(fingerprint[:2]) == fingerprint}

    def valid(self, path, info):
        path = os.path.abspath(path)
        try:
            fingerprint = self.fingerprint(path, info)
            if fingerprint is None:
                return False
            # Android bind mounts can address the same private file with distinct
            # real paths. Share checks by device and inode, with metadata validation.
            identity = fingerprint[:2]
            with self._guard:
                lock = self._locks.setdefault(identity, threading.Lock())
            with lock:
                if self.fingerprint(path, info) != fingerprint:
                    return False
                if self._verified.get(identity) == fingerprint:
                    return True
                digest = hashlib.sha256()
                with open(path, 'rb') as handle:
                    for chunk in iter(lambda: handle.read(1024 * 1024), b''):
                        digest.update(chunk)
                if digest.hexdigest() != info['sha256']:
                    return False
                # A download/replacement during verification cannot be certified.
                if self.fingerprint(path, info) != fingerprint:
                    return False
                self._verified[identity] = fingerprint
                return True
        except (OSError, KeyError):
            return False


verified_models = VerifiedModels()
