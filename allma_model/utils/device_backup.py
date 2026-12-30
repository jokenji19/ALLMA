"""Protect new private Android snapshots. Portable exports retain their own password."""
import base64
from contextlib import contextmanager
import os
from pathlib import Path
import tempfile
import threading

from .backup_crypto import BackupCryptoError, decrypt_backup, encrypt_backup

_ALIAS = 'org.allma.snapshots.v1'
_LOCK = threading.Lock()


def enabled():
    return 'ANDROID_PRIVATE' in os.environ or 'ANDROID_ARGUMENT' in os.environ


def _credential(identifier, *, create):
    """Use a non-exportable Keystore key to derive a distinct password per copy."""
    from jnius import autoclass
    with _LOCK:
        store = autoclass('java.security.KeyStore').getInstance('AndroidKeyStore')
        store.load(None)
        if not store.containsAlias(_ALIAS):
            if not create:
                raise BackupCryptoError('Chiave locale non disponibile. Usa una copia esportata.')
            props = autoclass('android.security.keystore.KeyProperties')
            builder = autoclass('android.security.keystore.KeyGenParameterSpec$Builder')
            spec = builder(_ALIAS, props.PURPOSE_SIGN).setKeySize(256).build()
            generator = autoclass('javax.crypto.KeyGenerator').getInstance('HmacSHA256', 'AndroidKeyStore')
            generator.init(spec)
            generator.generateKey()
        mac = autoclass('javax.crypto.Mac').getInstance('HmacSHA256')
        mac.init(store.getKey(_ALIAS, None))
        raw = mac.doFinal(identifier.encode('ascii'))
        return base64.b64encode(bytes(int(b) & 255 for b in raw)).decode('ascii')


def seal(archive, target, check):
    password = _credential(target.name, create=True)
    encrypt_backup(archive, target, password, check=check)
    # Verify a full authenticated round trip before publishing or rotating.
    with readable(target, check) as recovered:
        from .state_backup import file_digest
        if file_digest(recovered) != file_digest(archive):
            raise BackupCryptoError('Verifica della copia locale non riuscita')


@contextmanager
def readable(path, check=None):
    if not isinstance(path, (str, os.PathLike)) or Path(path).suffix != '.local':
        yield path
        return
    path = Path(path)
    with tempfile.TemporaryDirectory(prefix='.verify-', dir=path.parent) as work:
        plain = Path(work) / 'snapshot.zip'
        decrypt_backup(path, plain, _credential(path.name, create=False), check=check)
        yield plain
