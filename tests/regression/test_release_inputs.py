"""Release checks run on a clean checkout before the native build."""
import ast
import hashlib
import io
from pathlib import Path
import shutil
import zipfile

import pytest

import pack_brain as build
from tools.heldout_dialogues import generate
from tools.verify_android_apk import verify_runtime


def test_android_inputs_are_reproducible_without_rewriting_source(tmp_path, monkeypatch):
    staging = tmp_path / 'build'
    monkeypatch.setattr(build, 'BUILD', staging)
    before = {name:(build.ROOT/name).read_bytes() for name in build.LAUNCH}
    build.prepare()
    archive = (staging/'runtime.zip').read_bytes()
    index = (staging/'index.json').read_bytes()
    build.prepare()
    assert (staging/'runtime.zip').read_bytes() == archive
    assert (staging/'index.json').read_bytes() == index
    assert {name:(build.ROOT/name).read_bytes() for name in build.LAUNCH} == before
    for name in build.LAUNCH:
        assert hashlib.sha256(before[name]).hexdigest().encode() in (staging/'launcher'/name).read_bytes()
    with zipfile.ZipFile(io.BytesIO(archive)) as runtime:
        assert not build.EARLY.intersection(runtime.namelist())
        assert 'tools/heldout_dialogues.py' not in runtime.namelist()
    package = io.BytesIO()
    with zipfile.ZipFile(package,'w') as apk:
        apk.writestr('assets/private.tar',b'launcher fixture')
        apk.writestr('assets/allma/index.json', index)
        apk.writestr('assets/allma/runtime.zip', archive)
        for name in build.EARLY:
            apk.write(build.ROOT/name, 'assets/startup/'+name)
    with zipfile.ZipFile(package) as apk:
        verify_runtime(apk)
        read = apk.read
        monkeypatch.setattr(apk, 'read', lambda n: b'{}' if n.endswith('/index.json') else read(n))
        with pytest.raises(ValueError,match='inventory'):
            verify_runtime(apk)


@pytest.mark.parametrize('bad', ['README.md','AndroidManifest.xml','buildozer.spec','main.py'])
def test_release_metadata_drift_is_an_error(tmp_path, bad):
    for name in ('README.md','AndroidManifest.xml','buildozer.spec','main.py'):
        shutil.copyfile(build.ROOT/name,tmp_path/name)
    version = build.check_release(tmp_path)
    target=tmp_path/bad
    if bad == 'main.py':
        target.write_text(target.read_text()+'\nZIP_DATA = "obsolete"\n')
    else:
        target.write_text(target.read_text().replace(version,'0.9.1.0'))
    with pytest.raises(ValueError):
        build.check_release(tmp_path)


def test_runtime_includes_direct_local_imports_and_has_no_engine_in_review():
    files=set((build.ROOT/'runtime-files.txt').read_text().splitlines())
    for name in sorted(files):
        if not name.endswith('.py'):
            continue
        tree = ast.parse((build.ROOT/name).read_bytes(), filename=name)
        for node in ast.walk(tree):
            modules = ([node.module or ''] if isinstance(node,ast.ImportFrom) else
                       [a.name for a in node.names] if isinstance(node,ast.Import) else [])
            for module in modules:
                if name in ('allma_model/core/turn_context.py','allma_model/core/candidate_review.py'):
                    assert not module.startswith(('allma_model.llm','llama_cpp','jnius','kivy','android'))
                if module.startswith('allma_model.'):
                    path = module.replace('.','/')+'.py'
                    if (build.ROOT/path).is_file():
                        assert path in files, (name,path)


def test_heldout_pairs_reproduce_without_exposing_scoring_notes():
    prompts, keys = generate(483)
    assert (prompts,keys) == generate(483)
    assert prompts != generate(484)[0]
    assert set(prompts) == set(keys)
    assert all(len(messages)==2 and all(isinstance(m,str) for m in messages) for messages in prompts.values())
    tone = [key for key in prompts if keys[key]['skill']=='tono']
    assert len(tone)==2 and prompts[tone[0]][1] == prompts[tone[1]][1]
    assert keys[tone[0]] != keys[tone[1]]


def test_long_dialogue_generator_separates_prompts_and_scoring():
    from tools.heldout_dialogues import series
    prompts, keys = series(337)
    assert (prompts, keys) == series(337)
    assert prompts != series(338)[0]
    assert prompts.keys() == keys.keys()
    assert len(prompts) == 6 and all(len(group) == 8 for group in prompts.values())
    for group, turns in prompts.items():
        assert all(isinstance(t, str) for t in turns)
        assert {str(i) for i, t in enumerate(turns, 1) if t.endswith('?')} == set(keys[group])
