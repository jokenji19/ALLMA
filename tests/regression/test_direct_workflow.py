import io
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from PIL import Image

from allma_model.agency_system.action_authority import ActionAuthority
from allma_model.ui.photo_controller import PhotoController
from allma_model.workflow.frame_gate import ChangeGate
from allma_model.workflow.handoff import handoff_roster
from allma_model.workflow.work import WorkStore


def test_persistent_work_keeps_provenance_and_exports_one_verified_result(tmp_path):
    work = WorkStore(tmp_path / 'work')
    key = work.create('Confronto fatture')
    assert work.add(key, 'Prima fattura', 'fotocamera', 'photo-1', '12,30')
    assert not work.add(key, 'Prima fattura duplicata', 'fotocamera', 'photo-1', '12,30')
    work.transition(key, 'raccolta', 'sospeso')
    with pytest.raises(ValueError, match='Riprendi'):
        work.add(key, 'Seconda fattura', 'documento', 'pdf-2')
    reopened = WorkStore(tmp_path / 'work')
    assert reopened.get(key)['status'] == 'sospeso'
    reopened.transition(key, 'sospeso', 'raccolta')
    assert reopened.add(key, 'Seconda fattura', 'documento', 'pdf-2', '8.12')
    report = reopened.review(key)
    assert 'Fotocamera' in report and 'Documento condiviso' in report and '20.42' in report
    authority = ActionAuthority()
    with pytest.raises(ValueError, match='cambiato'):
        reopened.export(key, 1, 'user', authority)
    with pytest.raises(ValueError, match='cambiato'):
        reopened.export(key, 2, 'user', authority)
    reopened.approve(key, 2, reopened.preview_digest(report))
    result = reopened.export(key, 2, 'user', authority)
    assert result.read_text() == report
    assert reopened.export(key, 2, 'user', authority) == result
    assert list(reopened.artifacts.iterdir()) == [result]
    assert not authority.active_goals('user')


def test_changing_observations_invalidates_a_previous_review(tmp_path):
    work = WorkStore(tmp_path / 'work')
    key = work.create('Prova')
    work.add(key, 'Primo dato', 'schermo', 'frame')
    work.review(key)
    work.add(key, 'Nuovo dato', 'utente', 'user')
    with pytest.raises(ValueError, match='cambiato'):
        work.export(key, 1, 'user', ActionAuthority())
    assert list(work.artifacts.iterdir()) == []


def test_queue_resumes_reviews_and_only_exports_the_exact_approved_revision(tmp_path):
    store = WorkStore(tmp_path / 'work')
    key = store.create('Ricevute')
    store.add(key, 'Prima ricevuta', 'fotocamera', 'shot-a', '12,30')
    reopened = WorkStore(store.directory)
    assert reopened.pending() == [(key, 'raccolta')]
    first = reopened.review(key)
    assert reopened.pending() == [] and reopened.approval_count() == 1
    reopened.add(key, 'Seconda ricevuta', 'documento', 'file-b', '8,12')
    total = reopened.review(key)
    with pytest.raises(ValueError, match='cambiato'):
        reopened.approve(key, 2, reopened.preview_digest(first))
    assert list(reopened.artifacts.iterdir()) == []
    reopened.approve(key, 2, reopened.preview_digest(total))
    assert reopened.pending() == [(key, 'approvato')]
    recovered = WorkStore(reopened.directory)
    assert recovered.pending() == [(key, 'approvato')]
    assert '20.42' in recovered.export(key, 2, 'user', ActionAuthority()).read_text()
    assert recovered.pending() == []


def test_paused_work_does_not_enter_the_local_queue(tmp_path):
    store = WorkStore(tmp_path)
    key = store.create('In pausa')
    store.add(key, 'Appunto', 'utente', 'user-1')
    store.transition(key, 'raccolta', 'sospeso')
    assert WorkStore(tmp_path).pending() == []
    store.transition(key, 'sospeso', 'raccolta')
    assert WorkStore(tmp_path).pending() == [(key, 'raccolta')]


def test_restart_after_file_verification_preserves_the_original_file(tmp_path):
    store = WorkStore(tmp_path)
    key = store.create('Ricevuta')
    store.add(key, 'Prima ricevuta', 'documento', 'file-a', '12,30')
    preview = store.review(key)
    digest = store.preview_digest(preview)
    store.approve(key, 1, digest)
    path = store.result(store.get(key))
    path.write_text(preview)
    before = path.stat().st_mtime_ns
    authority = ActionAuthority()
    goal = authority.open_goal('user', 'Salvare il riepilogo verificato del percorso',
                               event_id=f'percorso:{key}:1', allowed_actions={'save_work': 'state_write'})
    assert authority.complete('user', goal, evidence=digest, verify=lambda value: value == digest)
    assert WorkStore(tmp_path).export(key, 1, 'user', authority) == path
    assert path.stat().st_mtime_ns == before
    assert store.get(key)['status'] == 'completato'


def test_handoff_preserves_visibility_of_an_existing_hidden_grant():
    assert handoff_roster('osserva', ('osserva', 'verifica', 'riepiloga'), ('privato',),
                          ('verifica', 'privato'), False) == (['verifica', 'privato'], 2)


def test_freefall_gate_and_camera_share_in_memory_attachment():
    gate = ChangeGate()
    a = Image.new('RGB', (40, 35), 'white')
    b = Image.new('RGB', a.size, 'black')
    assert gate.check(a, 1)[:2] == (True, True)
    assert gate.check(a, 1.2)[:2] == (False, False)
    assert gate.check(b, 1.3)[:2] == (True, True)
    stream = io.BytesIO()
    a.save(stream, format='JPEG')
    photos = PhotoController(Mock())
    photos._prepare_attachment(stream.getvalue(), photos.revision, 'fotocamera')
    token = photos.token
    attachment, origin = photos.take_attachment(token)
    assert attachment and origin == 'fotocamera'
    assert photos.take_attachment(token) is None


def test_shared_pdf_waits_for_chat_to_resume(monkeypatch):
    module = 'allma_model.ui.photo_controller'
    uri = Mock()
    uri.getScheme.return_value = 'content'
    intent = Mock()
    intent.getAction.return_value = 'android.intent.action.SEND'
    intent.getType.return_value = 'application/pdf'
    intent.getParcelableExtra.return_value = uri
    converter = Mock()
    monkeypatch.setitem(sys.modules, 'jnius', SimpleNamespace(
        cast=lambda _, value: value, autoclass=lambda _: SimpleNamespace(firstPdfPage=converter)))
    monkeypatch.setattr(module + '.supports_photo', lambda _: True)
    thread = Mock()
    monkeypatch.setattr(module + '.threading.Thread', thread)
    bridge = Mock(running=False, _startup_revealed=False)
    photos = PhotoController(bridge)
    photos._shared_intent(intent)
    assert photos.pending_share == (uri, converter)
    thread.assert_not_called()
    bridge.running = True
    photos.resume_share()
    thread.assert_not_called()
    bridge._startup_revealed = True
    photos.resume_share()
    photos.resume_share()
    thread.assert_called_once_with(target=photos._read_shared,
                                   args=(uri, converter, bridge.core.models_dir, 0),
                                   name='ALLMA-ShareDecode', daemon=True)
    thread.return_value.start.assert_called_once()


def test_android_document_inlines_workflow_under_existing_offline_policy():
    root = Path(__file__).resolve().parents[2]
    bridge = (root / 'allma_model/ui/webview_bridge.py').read_text()
    assert "os.path.join(base_path, 'workflow.js')" in bridge
    from allma_model.ui.web_assets import inline_stylesheets, isolate_document
    web = root / 'assets/web'
    page = isolate_document(inline_stylesheets((web / 'index.html').read_text(), web))
    assert '.workflow-entry {' in page and 'id="workflow-dialog"' in page
    assert "connect-src 'none'" in page
