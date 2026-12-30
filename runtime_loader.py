"""Install immutable code from the app's signed assets. Never store user data here."""
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import sys
import tempfile
import zipfile


# These resources are used before loading the runtime. Include them only once
# in the APK and install them in their normal relative positions on first use.
EARLY = frozenset(('startup_ui.py', 'assets/web/images/startup-connection.png',
                   'assets/web/fonts/Inter-Regular.ttf', 'assets/web/fonts/Inter-LICENSE.txt'))


def checked_name(name):
    path = PurePosixPath(name)
    if (not path.parts or path.is_absolute() or '..' in path.parts or
            str(path) != name or '\\' in name or '\x00' in name):
        raise ValueError(f'Invalid runtime path {name!r}')
    return name


def _matches(directory, entries):
    if directory.is_symlink() or not directory.is_dir():
        return False
    try:
        # Never execute stale modules or bytecode even if the package id matches.
        unseen = set(entries)
        for root, dirs, filenames in os.walk(directory, onerror=_raise):
            if any(os.path.islink(os.path.join(root, d)) for d in dirs):
                return False
            for name in filenames:
                file = Path(root) / name
                key = file.relative_to(directory).as_posix()
                if key not in unseen or file.is_symlink() or not file.is_file():
                    return False
                if hashlib.sha256(file.read_bytes()).hexdigest() != entries[key]:
                    return False
                unseen.remove(key)
        return not unseen
    except OSError:
        return False


def _raise(error):
    raise error


def install(package, root):
    """Serialize service and activity startup. Never publish a partial extraction."""
    import fcntl
    root = Path(root)
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    metadata = package.read('assets/allma/index.json')
    entries = json.loads(metadata)
    if 'allma_model/ui/app_entry.py' not in entries:
        raise ValueError('Missing ALLMA entry point')
    for name in entries:
        checked_name(name)
    target = root / ('code-' + hashlib.sha256(metadata).hexdigest())
    with (root / '.install.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if _matches(target, entries):
            return str(target)
        with tempfile.TemporaryDirectory(prefix='.install-', dir=root) as work:
            fresh = Path(work) / 'code'
            with zipfile.ZipFile(io.BytesIO(package.read('assets/allma/runtime.zip'))) as archive:
                if sorted(archive.namelist()) != sorted(set(entries) - EARLY):
                    raise ValueError('Unexpected runtime files')
                for name, digest in entries.items():
                    data = package.read('assets/startup/' + name) if name in EARLY else archive.read(name)
                    if hashlib.sha256(data).hexdigest() != digest:
                        raise ValueError(f'Invalid runtime file {name}')
                    output = fresh / name
                    output.parent.mkdir(parents=True, exist_ok=True)
                    output.write_bytes(data)
            if os.path.lexists(target):
                os.replace(target, Path(work) / 'stale')
            os.replace(fresh, target)
        # Android stops processes on package upgrade. Only prune our own code cache.
        for other in root.glob('code-' + '[0-9a-f]' * 64):
            if other != target and other.is_dir() and not other.is_symlink():
                shutil.rmtree(other, ignore_errors=True)
        return str(target)


def activate(context):
    sys.dont_write_bytecode = True
    root = Path(str(context.getNoBackupFilesDir().getAbsolutePath())) / 'allma_runtime'
    with zipfile.ZipFile(str(context.getApplicationInfo().sourceDir)) as package:
        directory = install(package, root)
    if directory not in sys.path:
        sys.path.insert(0, directory)
    return directory
