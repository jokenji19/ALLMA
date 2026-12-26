from types import SimpleNamespace
from unittest.mock import Mock
from threading import RLock, Event
import json
import pytest
from allma_model.core.learning_insights import personality_snapshot, snapshot, response_origin
from allma_model.learning_system.answer_recall import AnswerRecall


def test_snapshot_reads_owned_documents_without_calling_a_model(tmp_path):
    recall=AnswerRecall(tmp_path/'answers.db')
    for user in ('u','other'):
        key=user+'_key'
        recall.observe(key,user,'Descrivi una bussola in una frase.','Indica il nord.','event_a')
        recall.feedback(key,user,'vote_a',True);recall.feedback(key,user,'vote_b',True)
    memory=SimpleNamespace(recent_messages=lambda limit,predicate: [])
    core=SimpleNamespace(_lock=RLock(),conversational_memory=memory,answer_recall=recall,
        goal_progress=None,meta_learner=None,_llm=Mock())
    before=(tmp_path/'answers.db').read_bytes()
    result=snapshot(core,'u')
    assert result['status']=='ok' and len(result['sections'][0]['items'])==1
    assert result['sections'][0]['items'][0]['usable'] is True
    core._llm.generate.assert_not_called()
    assert (tmp_path/'answers.db').read_bytes()==before
    recall.feedback('u_key','u','revoke',False)
    result=snapshot(core,'u')
    assert result['sections'][0]['items'][0]['usable'] is False
    assert 'Ritirata' in result['sections'][0]['items'][0]['detail']


@pytest.mark.parametrize('source,kind',[
    ('origin_identity','identity'),('confirmed_answer_recall','learned'),
    ('literal_user_memory','memory'),('user_declaration','memory'),('model_generated','model'),
    ('model_excerpt','model'),(None,'unknown')])
def test_sources_do_not_become_world_truth(source,kind):
    assert response_origin({'source':source})['kind']==kind


def test_snapshot_busy_does_not_block_a_live_turn():
    core=SimpleNamespace(_lock=SimpleNamespace(acquire=lambda **kw:False))
    assert snapshot(core,'u')=={'status':'busy','sections':[]}


def test_personality_snapshot_follows_persisted_development_without_exposing_conversations(tmp_path):
    from allma_model.core.personality_coalescence import CoalescenceProcessor
    from allma_model.core.personality_outcomes import delivery_receipt

    db = str(tmp_path/'core.db')
    processor = CoalescenceProcessor(db)
    core = SimpleNamespace(coalescence_processor=processor, _llm=Mock())
    empty = personality_snapshot(core, 'u')
    assert empty['identity']['name'] == 'ALLMA'
    assert empty['identity']['meaning'] == 'Advanced Learning and Memory Architecture'
    assert empty['preferences'] == empty['signals'] == []
    assert empty['disposition'] is None

    processor.observe_interaction('u', '1', 'Rispondi brevemente. Spiega il mare.')
    assert personality_snapshot(core, 'u')['signals'] == [
        {'label': 'risposte brevi', 'stage': 'suspended', 'observations': 1, 'overridden': False},
    ]
    for i, topic in enumerate(('il sole', 'le stelle'), 2):
        processor.observe_interaction('u', str(i), f'Rispondi brevemente. Spiega {topic}.')
    processor.observe_interaction('u', '4', 'Preferisco risposte dettagliate.')
    for i, topic in enumerate(('i colori', 'la pioggia', 'le conchiglie')):
        receipt = delivery_receipt('u', f'a{i}', f'Spiega {topic}.', 'Una risposta breve.',
                                   {'generation': {'status': 'completed', 'finish_reason': 'stop'}}, True)
        processor.observe_interaction('u', f'f{i}', 'La risposta breve mi è stata utile.', receipt)
    processor.observe_interaction('other', '5', 'Preferisco un tono formale.')

    core.coalescence_processor = CoalescenceProcessor(db)
    path = tmp_path/'cognitive_state.json'
    before = path.read_bytes()
    result = personality_snapshot(core, 'u')
    assert result['identity'] == empty['identity']
    assert result['preferences'] == ['risposte dettagliate']
    assert result['signals'] == [
        {'label': 'risposte brevi', 'stage': 'integrated', 'observations': 3, 'overridden': True},
        {'label': 'risposte brevi', 'stage': 'integrated', 'context': 'nelle spiegazioni',
         'positive': 3, 'negative': 0, 'overridden': True},
    ]
    other = personality_snapshot(core, 'other')
    assert other['preferences'] == ['tono formale'] and not other['signals']
    assert personality_snapshot(core, None) == {'status': 'unavailable'}
    assert path.read_bytes() == before
    assert not core._llm.mock_calls


def test_timeline_records_style_changes_only_and_forgetting_removes_historical_values(tmp_path, monkeypatch):
    from allma_model.core import personality_coalescence
    from allma_model.core.personality_coalescence import CoalescenceProcessor

    path = tmp_path/'core.db'
    processor = CoalescenceProcessor(str(path))
    core = SimpleNamespace(coalescence_processor=processor, db_path=path)
    monkeypatch.setattr(personality_coalescence.time, 'time', lambda: 1787000010)
    processor.observe_interaction('u', '1', 'Rispondi brevemente. Spiega il mare.')
    processor.observe_interaction('u', '2', 'Rispondi brevemente. Spiega il sole.')
    processor.observe_interaction('other', '3', 'Preferisco un tono informale.')
    first = personality_snapshot(core, 'u')['timeline']
    assert len(first) == 1
    assert first[0]['signals'][0]['stage'] == 'suspended'
    assert first[0]['at'] == 1787000010
    assert 'Spiega il mare' not in json.dumps(first)

    monkeypatch.setattr(personality_coalescence.time, 'time', lambda: 1787000080)
    processor.observe_interaction('u', '4', 'Rispondi brevemente. Spiega le stelle.')
    processor.observe_interaction('u', '5', 'Preferisco un tono formale.')
    processor.observe_interaction('u', '5', 'Preferisco un tono formale.')
    core.coalescence_processor = processor = CoalescenceProcessor(str(path))
    updated = personality_snapshot(core, 'u')['timeline']
    assert len(updated) == 3
    assert updated[1]['signals'][0]['stage'] == 'integrated'
    assert updated[2]['preferences'] == ['tono formale']
    assert len(personality_snapshot(core, 'other')['timeline']) == 1
    processor.observe_interaction('u', '6', 'Non usare più la mia preferenza di lunghezza.')
    remaining = personality_snapshot(core, 'u')['timeline']
    assert len(remaining) == 1 and remaining[0]['preferences'] == ['tono formale']
    assert not remaining[0]['signals']
    processor.observe_interaction('u', '7', 'Dimentica le mie preferenze di stile.')
    assert personality_snapshot(core, 'u')['timeline'] == []


def test_timeline_and_style_are_committed_together_and_remain_compatible_with_older_archives(tmp_path, monkeypatch):
    from allma_model.core.personality_coalescence import CoalescenceProcessor

    path = tmp_path/'core.db'
    processor = CoalescenceProcessor(str(path))
    processor.observe_interaction('u', '1', 'Preferisco risposte brevi.')
    archive = tmp_path/'cognitive_state.json'
    legacy = json.loads(archive.read_bytes())
    del legacy['sections']['personality']['expression_development']['profiles']['u']['timeline']
    archive.write_text(json.dumps(legacy))
    processor = CoalescenceProcessor(str(path))
    core = SimpleNamespace(coalescence_processor=processor, db_path=path)
    assert personality_snapshot(core, 'u')['timeline'] == []
    assert personality_snapshot(core, 'u')['preferences'] == ['risposte brevi']
    with monkeypatch.context() as patch:
        patch.setattr(processor._state_store, 'put', Mock(side_effect=OSError('synthetic disk failure')))
        with pytest.raises(OSError):
            processor.observe_interaction('u', '2', 'Preferisco risposte dettagliate.')
    assert personality_snapshot(core, 'u')['timeline'] == []
    processor.observe_interaction('u', '2', 'Preferisco risposte dettagliate.')
    result = personality_snapshot(core, 'u')
    assert result['timeline'][0]['preferences'] == result['preferences'] == ['risposte dettagliate']


def test_endurance_cancel_saves_partial_and_releases_runtime(tmp_path):
    import threading
    from allma_model.llm.endurance import LongSessionRun
    run=LongSessionRun();run.cancel_event.set()
    run.report_path=str(tmp_path/'session.md')
    run.source=SimpleNamespace(_lock=RLock(),_user_active=Event(),_shutdown_event=Event(),
        _foreground=True,_llm=SimpleNamespace(backend_info={'kind':'scripted'},n_ctx=2048),system_monitor=None)
    run.model.brain=SimpleNamespace(start_conversation=lambda user:'c')
    run.run_tests()
    assert run.manifest['summary']['stop_reason']=='cancelled'
    assert run.manifest['summary']['asr_microphone_tested'] is False
    assert not run.source._benchmark_active and not run.source._user_active.is_set()
    assert json.loads((tmp_path/'session.json').read_text())['elapsed_seconds']<5


def test_endurance_report_failure_still_releases_runtime(tmp_path,monkeypatch):
    from allma_model.llm.endurance import LongSessionRun
    run=LongSessionRun();run.cancel_event.set();run.report_path=str(tmp_path/'session.md')
    run.source=SimpleNamespace(_lock=RLock(),_user_active=Event(),_shutdown_event=Event(),
        _foreground=True,_llm=SimpleNamespace(backend_info={},n_ctx=2048),system_monitor=None)
    run.model.brain=SimpleNamespace(start_conversation=lambda user:'c')
    monkeypatch.setattr(run,'_save',Mock(side_effect=OSError('synthetic full disk')))
    with pytest.raises(OSError):run.run_tests()
    assert not run.source._benchmark_active and not run.source._user_active.is_set()


def test_endurance_initial_conversation_failure_releases_runtime(tmp_path):
    from allma_model.llm.endurance import LongSessionRun
    run=LongSessionRun();run.report_path=str(tmp_path/'session.md')
    run.source=SimpleNamespace(_lock=RLock(),_user_active=Event(),_shutdown_event=Event(),
        _foreground=True,_llm=SimpleNamespace(backend_info={},n_ctx=2048),system_monitor=None)
    run.model.brain=SimpleNamespace(start_conversation=Mock(side_effect=OSError('synthetic disk full')))
    with pytest.raises(OSError):run.run_tests()
    assert not run.source._benchmark_active and not run.source._user_active.is_set()
    assert json.loads((tmp_path/'session.json').read_text())['stop_reason']=='error'


def test_endurance_does_not_label_an_empty_time_window_as_complete(tmp_path,monkeypatch):
    from allma_model.llm.endurance import LongSessionRun
    from allma_model.llm import endurance
    run=LongSessionRun();run.duration=0.001;run.report_path=str(tmp_path/'session.md')
    run.source=SimpleNamespace(_lock=RLock(),_user_active=Event(),_shutdown_event=Event(),
        _foreground=True,_llm=SimpleNamespace(backend_info={},n_ctx=2048),system_monitor=None)
    run.model.brain=SimpleNamespace(start_conversation=lambda user:'c')
    ticks=iter(i*.01 for i in range(100))
    monkeypatch.setattr(endurance.time,'monotonic',lambda:next(ticks))
    run.run_tests()
    assert run.manifest['summary']['planned_tasks']==1
    assert run.manifest['summary']['workload_complete'] is False
    assert run.manifest['summary']['stop_reason']=='window_ended_with_pending_tasks'
    assert not run.source._benchmark_active


def test_only_explicitly_retained_layout_previews_are_visible():
    review = {'answer_layout': {'keep_preview': True}}
    meta = {'output_guard': {'reason':'format_mismatch'}, 'turn_review':review}
    assert response_origin(meta, False)['keep_preview']
    meta['output_guard']['reason'] = 'identity_conflict'
    assert 'keep_preview' not in response_origin(meta, False)
    assert 'keep_preview' not in response_origin({'output_guard':{'reason':'format_mismatch'}}, False)
