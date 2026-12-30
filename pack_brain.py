"""Prepare the Android inputs without rewriting any tracked source files."""
import configparser
import hashlib
import json
from pathlib import Path
import re
import zipfile

from runtime_loader import EARLY, checked_name

ROOT = Path(__file__).resolve().parent
BUILD = ROOT / '.allma-build'
LAUNCH = ('main.py', 'service.py', 'runtime_loader.py')


def files(root=ROOT):
    from allma_model.utils.runtime_storage import STATE_FILES
    names = (root / 'runtime-files.txt').read_text().splitlines()
    if sorted(set(names)) != names or not (EARLY | {'allma_model/ui/app_entry.py'}) <= set(names):
        raise ValueError('Runtime list must be sorted, unique and include the entry point')
    for name in names:
        path = root / checked_name(name)
        if (path.resolve() != path or name in STATE_FILES or path.suffix in
                {'.db', '.sqlite', '.pyc', '.gguf', '.zip'} or
                name.endswith(('/continuita_qa.py', '/allma_diary.json'))):
            raise ValueError(f'Unsafe runtime input {name}')
        data = path.read_bytes()
        if name.endswith('.py'):
            compile(data, name, 'exec')
        yield name, data


def check_release(root=ROOT):
    spec = configparser.ConfigParser(interpolation=None)
    spec.read(root / 'buildozer.spec')
    app = spec['app']
    version = app['version']
    match = re.fullmatch(r'0\.9\.1\.(\d+)', version)
    if not match or int(app['android.numeric_version']) != 102598 + int(match[1]):
        raise ValueError('Check Android version and versionCode')
    if f'**Android {version}**' not in (root / 'README.md').read_text().splitlines()[:5]:
        raise ValueError('README version does not match Android')
    if app['source.dir'] != '.allma-build/launcher':
        raise ValueError('Android must only package the generated launcher directory')
    from xml.etree import ElementTree
    manifest = ElementTree.parse(root / 'AndroidManifest.xml').getroot()
    ns = '{http://schemas.android.com/apk/res/android}'
    if (manifest.get(ns+'versionName') != version
            or manifest.get(ns+'versionCode') != app['android.numeric_version']):
        raise ValueError('Android manifest version does not match the build')
    if 'ZIP_DATA' in (root / 'main.py').read_text():
        raise ValueError('Do not embed generated code in main.py')
    return version


def launcher_source(name, root=ROOT):
    data = (root / name).read_bytes()
    marker = hashlib.sha256(data).hexdigest()
    return data + f"\n__allma_source__ = '{marker}'\n".encode()


def prepare():
    version = check_release()
    launcher = BUILD / 'launcher'
    launcher.mkdir(parents=True, exist_ok=True)
    if {p.name for p in launcher.iterdir()} - set(LAUNCH):
        raise ValueError('Unexpected files in the launcher directory')
    entries = {}
    temp = BUILD / 'runtime.tmp'
    with zipfile.ZipFile(temp, 'w') as archive:
        for name, data in files():
            item = zipfile.ZipInfo(name)
            item.create_system = 3
            item.external_attr = 0o100644 << 16
            if name not in EARLY:
                archive.writestr(item, data, compress_type=zipfile.ZIP_DEFLATED)
            entries[name] = hashlib.sha256(data).hexdigest()
    temp.replace(BUILD / 'runtime.zip')
    metadata = json.dumps(entries, sort_keys=True, separators=(',', ':')).encode()
    (BUILD / 'index.json').write_bytes(metadata)
    for name in LAUNCH:
        data = launcher_source(name)
        compile(data, name, 'exec')
        (launcher / name).write_bytes(data)
    print(f'ALLMA {version}, {len(entries)} files, index {hashlib.sha256(metadata).hexdigest()}')


if __name__ == '__main__':
    prepare()
