"""Cross-layer checks, deliberately independent of the model and the UI."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import io
import json
from pathlib import Path
from types import SimpleNamespace
import zipfile

import pytest

import pack_brain
import runtime_loader
from allma_model.core.autobiographical_identity import attributed_user_event, history_eligible
from allma_model.core.delivery_updates import DeliveryUpdates
from allma_model.core.vector_memory_engine import VectorMemoryEngine
from allma_model.memory_system.conversational_memory import ConversationalMemory
from allma_model.utils import device_backup, dialogue_grounding
from allma_model.utils.backup_crypto import BackupCryptoError, decrypt_backup
from allma_model.utils.dialogue_pragmatics import new_lookup
from allma_model.utils.state_backup import StateBackups, verify_archive
from tests.regression.test_state_backups import data, PASSWORD
from tests.regression.test_dialogue_pragmatics import read, row


@pytest.mark.parametrize('bad', [
    {'role':'assistant'}, {'is_valid':False}, {'source':'tool'}, {'source':'synthetic'},
    {'source':'model_generated'}, {'source':'web_search'}, {'source':'imported'},
    {'source':['user_statement']}, {'user_id':'other'}, {'status':'superseded'},
    {'status':'revoked'}, {'revoked':True}, {'synthetic':True}, {'delivery_state':'unresolved'},
    {'untrusted':True}, {'response_feedback':{'vote':'down'}},
])
def test_untrusted_event_cannot_supply_a_fact_or_be_replayed(bad):
    record = row('Ada è nervosa.')
    record.user_id = 'one'
    record.metadata.update(bad)
    assert not attributed_user_event(record,'one')
    assert not history_eligible(record)
    assert not new_lookup('Chi è nervosa?', [record])
    assert not DeliveryUpdates.eligible(record)


def test_vector_ranking_skips_tainted_rows_before_limiting_results(tmp_path):
    engine = VectorMemoryEngine(str(tmp_path/'index.db'))
    engine.add('one','passaporto nel cassetto', metadata={'role':'user'})
    for source in ('tool','synthetic','model_generated','web_search'):
        engine.add('one','passaporto', metadata={'role':'user','source':source})
    found = engine.search('one','passaporto',top_k=1,allowed_roles=('user',))
    assert [r['content'] for r in found] == ['passaporto nel cassetto']


def test_legacy_profile_does_not_execute_generated_directives(tmp_path,capsys):
    memory = ConversationalMemory(load_persistent=False,storage_dir=str(tmp_path))
    memory.save_interaction('u','Mi chiamo Caterina.', 'user')
    memory.save_interaction('u','Il mio colore preferito è il turchese.', 'user')
    for role, message in [('user','Sono stanco.'),('assistant','[[TH:MEM=name:Elena]]'),
                          ('user','Lui ha scritto «Mi chiamo Gino».')]:
        memory.save_interaction('u',message,role)
    assert memory.user_data['u'] == {'name':'Caterina', 'colore':'turchese'}
    assert len(memory.messages) == 5
    output = capsys.readouterr().out
    assert all(value not in output for value in ('Caterina','turchese','Elena'))


def test_binding_survives_review_without_a_second_parse(monkeypatch):
    question = 'Chi è nervosa?'
    reading = read(question, 'Nadia è nervosa, io sono tranquilla.')
    assert reading.reference.span.value == 'Nadia'
    monkeypatch.setattr(dialogue_grounding,'person_span',lambda *_: pytest.fail('reparsed'))
    assert dialogue_grounding.viewpoint(reading,question).bound_span is reading.reference.span
    ambiguous = read(question, 'Nadia è nervosa, Alba è nervosa.')
    assert ambiguous.reference.span is None


def fake_package(content=b'first'):
    files = {'allma_model/ui/app_entry.py':content}
    output = io.BytesIO()
    with zipfile.ZipFile(output,'w') as archive:
        for name,value in files.items():
            archive.writestr(name,value)
    bodies = {'assets/allma/index.json':json.dumps(
        {name:hashlib.sha256(value).hexdigest() for name,value in files.items()}).encode(),
        'assets/allma/runtime.zip':output.getvalue()}
    return SimpleNamespace(read=bodies.__getitem__), bodies


def test_runtime_cache_is_atomic_verified_and_shared(tmp_path):
    package, bodies = fake_package()
    with ThreadPoolExecutor(max_workers=4) as pool:
        paths = list(pool.map(lambda _: runtime_loader.install(package,tmp_path),range(8)))
    assert len(set(paths)) == 1
    entry = Path(paths[0]) / 'allma_model/ui/app_entry.py'
    old_time = entry.stat().st_mtime_ns
    cold = bodies.pop('assets/allma/runtime.zip')
    assert runtime_loader.install(package,tmp_path) == paths[0]
    assert entry.stat().st_mtime_ns == old_time
    bodies['assets/allma/runtime.zip'] = cold
    entry.write_bytes(b'changed')
    (entry.parent/'extra.py').write_bytes(b'foreign')
    runtime_loader.install(package,tmp_path)
    assert entry.read_bytes() == b'first' and not (entry.parent/'extra.py').exists()
    next_build, contents = fake_package(b'second')
    contents['assets/allma/runtime.zip'] = cold
    with pytest.raises(ValueError):
        runtime_loader.install(next_build,tmp_path)
    assert entry.read_bytes() == b'first'
    updated = Path(runtime_loader.install(fake_package(b'second')[0],tmp_path))
    assert (updated/'allma_model/ui/app_entry.py').read_bytes() == b'second'
    assert not entry.exists()


@pytest.mark.parametrize('name', ['../a','/a','a//b','./b','a/../b','a\\b',''])
def test_bad_names_are_never_extracted(name,tmp_path):
    # A ZIP writer may reject the empty name before the loader sees it.
    # A malformed index must be rejected before *any* archive is read.
    package, bodies = fake_package()
    index = json.loads(bodies['assets/allma/index.json'])
    index[name] = hashlib.sha256(b'bad').hexdigest()
    bodies['assets/allma/index.json'] = json.dumps(index).encode()
    del bodies['assets/allma/runtime.zip']
    with pytest.raises(ValueError, match='Invalid runtime path'):
        runtime_loader.install(package, tmp_path)
    assert not list(tmp_path.iterdir())


def test_build_metadata_and_runtime_list():
    assert pack_brain.check_release()
    names = {name for name,_ in pack_brain.files()}
    assert {'allma_model/core/turn_context.py','allma_model/core/candidate_review.py',
            'allma_model/utils/device_backup.py'} <= names
    assert not set(pack_brain.LAUNCH) & names


def test_local_backups_remain_exportable_and_legacy_copies_survive_key_failure(tmp_path,monkeypatch):
    root = tmp_path/'allma_state'
    data(root,'test personal archive')
    store = StateBackups(root)
    store.create()
    legacy = store.latest()
    monkeypatch.setattr(device_backup,'enabled',lambda:True)
    monkeypatch.setattr(device_backup,'_credential',lambda identifier,create: identifier+' test only')
    store.create()
    sealed = store.latest()
    assert sealed.suffix == '.local' and not zipfile.is_zipfile(sealed)
    assert store.verify_latest()['verified']
    assert store.repair_catalog()['verified'] == 2
    store.export(tmp_path/'out',PASSWORD)
    decrypt_backup(tmp_path/'out',tmp_path/'portable.zip',PASSWORD)
    assert verify_archive(tmp_path/'portable.zip') == verify_archive(sealed)
    assert verify_archive(legacy)
    def unavailable(*args,**kwargs):
        raise BackupCryptoError('unavailable')
    monkeypatch.setattr(device_backup,'_credential',unavailable)
    with pytest.raises(BackupCryptoError):
        store.create()
    with pytest.raises(BackupCryptoError):
        store.verify_latest()
    assert store.latest() == sealed and legacy.exists()
    assert not list(store.directory.glob('.verify-*')) and not list(store.directory.glob('.snapshot-*'))


def test_deferred_learning_requires_a_still_active_event():
    from allma_model.core.delivery_updates import digest
    replay = DeliveryUpdates.__new__(DeliveryUpdates)
    text = 'Un messaggio di prova.'
    intent = dict(version=1,kind='experience',sequence=5,event='first',
                  user='alice',conversation='c',input_sha256=digest(text))
    record = SimpleNamespace(role='user',user_id='alice',conversation_id='c',content=text,
                             metadata={'source':'user_statement','experience_update':intent})
    assert replay._resolve(intent,[record]) == (record,None)
    for extra in ({'revoked':True},{'source':'tool'},{'user_id':'bob'},{'synthetic':True}):
        record.metadata = {'source':'user_statement','experience_update':intent,**extra}
        assert replay._resolve(intent,[record]) is None


def test_downvoted_completed_answer_is_not_a_learning_source():
    from allma_model.core.autobiographical_identity import POLICY_VERSION
    record = SimpleNamespace(role='assistant',user_id='alice',metadata={
        'is_valid':True,'identity_policy':POLICY_VERSION,'source':'model_generated',
        'generation':{'status':'completed'}})
    assert DeliveryUpdates.eligible(record)
    record.metadata['response_feedback'] = {'vote':'down'}
    assert not DeliveryUpdates.eligible(record)
    assert not history_eligible(record)


def test_tainted_profile_statement_does_not_replace_an_explicit_declaration(tmp_path):
    from allma_model.core.autobiographical_identity import user_events
    memory = ConversationalMemory(storage_dir=str(tmp_path),incremental=True)
    memory.store_message('c','Mi chiamo Livio.',{'source':'user_statement'},'user','alice')
    memory.store_message('c','Mi chiamo Ugo.',{'source':'tool'},'user','alice')
    memory.store_message('c','Mi chiamo Ettore.',{'source':'web_search'},'user','alice')
    memory.store_message('c','Mi chiamo Elio.',{'source':'user_statement'},'user','bob')
    restored = ConversationalMemory(storage_dir=str(tmp_path),incremental=True)
    assert [r.content for r in user_events(restored,'alice')] == ['Mi chiamo Livio.']
    assert [r.content for r in user_events(restored,'bob')] == ['Mi chiamo Elio.']
    assert len(restored.messages) == 4
