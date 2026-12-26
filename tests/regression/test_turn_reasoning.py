from types import SimpleNamespace as T
from unittest.mock import Mock
import threading
import time
import shutil

import pytest

from allma_model.utils.dialogue_continuity import DialogueContinuity
from allma_model.utils.dialogue_reasoning import TurnWorkspace, copied_without_progress, repair_admission
from allma_model.utils.generation_control import GenerationCancelled


QUESTION = 'Descrivi il funzionamento di una bussola.'
OLD = ('Una bussola contiene un ago magnetizzato che può ruotare liberamente su un perno. '
       'L’ago si dispone lungo la direzione del campo magnetico terrestre e permette di orientarsi.')
NEW = 'Vicino a un magnete o a un oggetto metallico l’indicazione può essere alterata.'


def history():
    return [T(role='user', content=QUESTION, metadata={}), T(role='assistant', content=OLD, metadata={})]


def test_workspace_resolves_followup_from_user_question_and_never_treats_assistant_as_evidence():
    q = 'Dimmi anche altro su di essa'
    work = TurnWorkspace.build(q, DialogueContinuity(q, history()))
    assert work.purpose == 'elaboration' and work.hold_delivery
    assert work.anchor == QUESTION
    messages = work.repair_messages('Identità', 'Dati attribuiti',
        [{'role':'user','content':QUESTION}, {'role':'assistant','content':OLD}], 'dialogue_repetition')
    assert messages[-1] == {'role':'user', 'content':work.model_request(include_covered=True)}
    assert QUESTION in messages[-1]['content'] and messages[-1]['content'].endswith(q)
    assert OLD in messages[-1]['content'] and 'NON usare come prova' in messages[-1]['content']
    assert not any(row['role']=='assistant' for row in messages)
    assert QUESTION in messages[0]['content']
    assert not work.audit()['assistant_is_evidence']
    assert QUESTION not in str(work.audit())


def test_subject_survives_multiple_followups_without_using_model_claims():
    turns = history() + [T(role='user',content='Dimmi anche altro su di essa',metadata={}),
        T(role='assistant',content=NEW,metadata={})]
    q='Puoi spiegare meglio?'
    workspace=TurnWorkspace.build(q,DialogueContinuity(q,turns),turns)
    assert workspace.anchor == QUESTION
    projected = workspace.project_history(turns)
    assert projected == turns[-2:]
    assert len(turns) == 4 and turns[1].content == OLD


def test_reference_normalization_preserves_original_request_and_quoted_user_data(core):
    cid=seed(core)
    core._llm.generate.return_value=NEW
    original='Dimmi anche altro su di essa.'
    reply=core.process_message('test-owner',cid,original)
    assert reply.is_valid
    prompt=core._llm.generate.call_args.kwargs['prompt']
    current=prompt.rsplit('<|im_start|>user',1)[-1]
    assert QUESTION in current and original in current
    assert core.conversational_memory.messages[-2].content==original


def test_unresolved_turn_ui_and_edit_preserve_user_draft():
    import subprocess
    from pathlib import Path
    subprocess.run([shutil.which('node') or 'node','tests/regression/unresolved_turn_checks.cjs'],
        cwd=Path(__file__).resolve().parents[2],check=True,capture_output=True,text=True)


@pytest.mark.parametrize('lead', ['Sono un modello linguistico.', 'Sono solo un modello linguistico.',
                                  'Sono entrambe, un modello di linguaggio.'])
def test_independent_question_can_keep_useful_answer_after_wrong_self_introduction(core, lead):
    explanation = 'L’acqua attraversa gli spazi tra i granelli e scende nel letto di sabbia per gravità.'
    core._llm.generate.return_value = lead + ' ' + explanation
    result = core.process_message('u', core.start_conversation('u'),
                                  'Come funziona la percolazione in un letto di sabbia?')
    assert result.is_valid and result.content == explanation
    assert result.metadata['recovery']['reason'] == 'identity_opening_removed'
    assert result.metadata['turn_review']['initial_issues'] == ['identity_conflict']
    core._llm.generate.assert_called_once()


@pytest.mark.parametrize('wrapper', ['ALLMA. ', 'Certo! ', 'Ecco altri dettagli. '])
def test_cosmetic_wrappers_do_not_make_a_copy_an_elaboration(wrapper):
    assert copied_without_progress(wrapper + OLD, OLD, 'Dimmi anche altro su di essa')
    assert DialogueContinuity('Dimmi anche altro su di essa',history()).duplicate(wrapper+OLD)


@pytest.mark.parametrize('query,answer', [
    ('Dimmi anche altro su di essa', OLD+' '+NEW),
    ('Ripeti la risposta precedente', OLD),
    ('Quindi confermi questo funzionamento?', OLD),
    ('Hai sbagliato: non funziona così.', OLD),
    ('Dimmi anche altro su di essa', NEW),
    ('Dimmi anche altro su di essa', OLD.replace('magnetizzato', 'non magnetizzato')),
])
def test_overlap_is_allowed_for_actual_new_content_and_legitimate_repetition(query, answer):
    assert not DialogueContinuity(query,history()).duplicate(answer)


@pytest.mark.parametrize('query', [
    'Dimmi anche altro, senza ripetere i punti già detti.',
    'Continua senza ripetere la parte già scritta.',
    'Approfondisci, non ripeterti.',
    'Tell me more without repeating the points already covered.',
])
def test_explicit_no_reuse_rejects_copied_sentences_even_with_new_details(query):
    view=DialogueContinuity(query,history())
    assert view.avoid_reuse
    assert view.duplicate(OLD+' '+NEW)
    assert not view.duplicate(NEW)


@pytest.mark.parametrize('query', [
    'Traduci «senza ripetere i punti già detti».',
    'Ripeti la risposta ma senza ripetere i titoli.',
    'Spiega questa istruzione: "non ripeterti".',
])
def test_quoted_instructions_and_only_titles_do_not_forbid_legitimate_body_reuse(query):
    assert not DialogueContinuity(query,history()).avoid_reuse


def test_repair_admission_keeps_controlled_benchmarks_single_pass_and_bounds_latency():
    monitor=T(is_android=False)
    assert repair_admission(['dialogue_repetition'], {'benchmark_seed':4}, 10, monitor)=='controlled_single_pass'
    assert repair_admission(['dialogue_repetition'], {}, 45001, monitor)=='latency_limit'
    assert repair_admission(['validation_unavailable'], {}, 10, monitor)=='not_repairable'
    assert repair_admission(['dialogue_repetition'], {}, 10, monitor)=='admitted'


@pytest.mark.parametrize('thermal', [2,3,4,5,6,None])
def test_repair_does_not_add_generation_under_thermal_pressure(thermal):
    monitor=T(is_android=True,get_metabolic_state=lambda:T(is_valid=True,source='android',
        observed_at=time.monotonic(),thermal_api_available=True,thermal_status=thermal,
        is_tired=False,is_power_save=False,battery_temp_celsius=35))
    assert repair_admission(['dialogue_repetition'], {}, 10, monitor)=='power_limit'


@pytest.fixture
def core(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    from allma_model.core.allma_core import ALLMACore
    value=ALLMACore(mobile_mode=True,db_path=str(tmp_path/'core.db'))
    value._ensure_mobile_llm=lambda:None
    value._llm=Mock()
    value._llm.get_generation_meta.return_value={'finish_reason':'stop'}
    value.decision_runtime.route=Mock(return_value={'status':'selected','choice':'reason'})
    value.answer_recall.observe=Mock()
    value.incremental_learner.learn_from_interaction=Mock()
    yield value
    value.close()


def seed(core):
    cid=core.start_conversation('test-owner')
    for turn in history():
        from allma_model.core.autobiographical_identity import POLICY_VERSION
        core.conversational_memory.store_message(cid,turn.content,{'identity_policy':POLICY_VERSION},turn.role,'test-owner')
    return cid


@pytest.mark.parametrize('question,language', [
    ('Come si forma un arcobaleno doppio?', 'it'), ('How does a rainbow form?', 'en'), ('¿Cómo se forma un arcoíris?', 'es'),
    ('Comment se forme un arc-en-ciel ?', 'fr'), ('Was ist ein Regenbogen?', 'de'), ('Como se forma um arco-íris?', 'pt'),
    ('Как образуется радуга?', 'ru'), ('كيف يتشكل قوس قزح؟', 'ar'), ('什么是彩虹？', 'zh'), ('虹とは何ですか？', 'ja'),
])
def test_independent_question_keeps_unrelated_requests_out_of_first_pass_and_repair(core, question, language):
    from allma_model.core.autobiographical_identity import POLICY_VERSION

    cid = core.start_conversation('test-owner')
    memory = core.conversational_memory
    memory.store_message(cid, '¿Quién es Zlatan Ibrahimović?', {}, 'user', 'test-owner')
    memory.store_message(cid, 'Zlatan es un futbolista sueco.',
        {'identity_policy': POLICY_VERSION, 'source': 'reference_excerpt'}, 'assistant', 'test-owner')
    core.decision_runtime.route.return_value = {'status': 'selected', 'choice': 'memory'}
    core._llm.generate.side_effect = ['[Fonte: Documentazione ufficiale del modello] Bozza.', NEW]
    reply = core.process_message('test-owner', cid, question)

    assert reply.is_valid
    assert reply.metadata['turn_review']['repair_status'] == 'accepted'
    assert reply.metadata['turn_review']['initial_issues'] == ['unbacked_source_claim']
    assert reply.metadata['turn_review']['standalone_request']
    for call in core._llm.generate.call_args_list:
        assert 'Zlatan' not in call.kwargs['prompt']
        assert question in call.kwargs['prompt']
        assert core._language_instruction(language) in call.kwargs['prompt']
    core.decision_runtime.route.assert_not_called()
    assert reply.metadata['decision']['source'] == 'standalone_request'
    assert 'action_cycle' not in reply.metadata['decision']
    assert memory.messages[0].content == '¿Quién es Zlatan Ibrahimović?'


def test_pronominal_followup_keeps_the_latest_public_subject_and_skips_bogus_search(core):
    from allma_model.core.autobiographical_identity import POLICY_VERSION

    cid = core.start_conversation('test-owner')
    memory = core.conversational_memory
    for role, content in [('user', 'Che cos’è una bussola?'), ('assistant', OLD),
                          ('user', 'Chi è Zlatan Ibrahimović?'), ('assistant', 'È un ex calciatore svedese.')]:
        memory.store_message(cid, content, {'identity_policy': POLICY_VERSION}, role, 'test-owner')
    core.public_references.configure(True)
    core.public_references.reader = Mock()
    core._llm.generate.return_value = 'Nel 2023 Ibrahimović ha annunciato il ritiro dal calcio giocato.'
    reply = core.process_message('test-owner', cid, 'Perché ha lasciato il Milan?')
    assert reply.is_valid and reply.metadata['turn_review']['purpose'] == 'followup'
    prompt = core._llm.generate.call_args.kwargs['prompt']
    assert 'Chi è Zlatan Ibrahimović?' in prompt and 'Perché ha lasciato il Milan?' in prompt
    assert 'Che cos’è una bussola?' not in prompt
    core.public_references.reader.fetch.assert_not_called()


def test_actual_pipeline_repairs_instead_of_publishing_notice_or_draft(core):
    cid=seed(core);events=[]
    def draft(**kwargs):
        kwargs['callback']('</think>'+OLD+' ')
        assert not [e for e in events if e['type']=='answer']
        return OLD+' DRAFT_UNSHARED.'
    def revision(**kwargs):
        assert kwargs['callback'] is None and kwargs['request_id'].endswith(':revision')
        assert 'DRAFT_UNSHARED' not in kwargs['prompt']
        assert 'bussola' in kwargs['prompt'] and 'una frase' in kwargs['prompt']
        return NEW
    core._llm.generate.side_effect=[None,None]
    core._llm.generate.side_effect=lambda **kw: revision(**kw) if kw['request_id'].endswith(':revision') else draft(**kw)
    reply=core.process_message('test-owner',cid,'Spiega come funziona una bussola. Rispondi in una frase.',stream_callback=events.append)
    assert reply.is_valid and reply.content==NEW
    assert reply.metadata['source']=='model_generated'
    assert reply.metadata['turn_review']['repair_status']=='accepted'
    assert reply.metadata['turn_review']['attempts']==2
    assert ''.join(e['content'] for e in events if e['type']=='answer')==NEW
    assert core.conversational_memory.messages[-1].content==NEW
    core.answer_recall.observe.assert_called_once()
    assert core.answer_recall.observe.call_args.args[3]==NEW
    core.incremental_learner.learn_from_interaction.assert_called_once()
    assert core.incremental_learner.learn_from_interaction.call_args.args[0]['response']==NEW
    from allma_model.core.learning_insights import response_origin
    assert response_origin(reply.metadata)['label']=='Rielaborata dopo un controllo'


def test_only_the_accepted_revision_can_be_confirmed_for_learning(core):
    core.answer_recall.observe=type(core.answer_recall).observe.__get__(core.answer_recall)
    cid=seed(core)
    core._llm.generate.side_effect=[OLD,NEW]
    reply=core.process_message('test-owner',cid,'Spiega come funziona una bussola. Rispondi in una frase.')
    records=list(core.answer_recall.records.values())
    assert len(records)==1 and records[0]['answer']==NEW
    assert not records[0]['confirmations']
    assert core.answer_recall.lookup(reply.metadata['recall_key'],'test-owner') is None
    confirmed=core.process_message('test-owner',cid,'Risposta corretta')
    assert confirmed.metadata['source']=='learning_feedback'
    assert len(list(core.answer_recall.records.values())[0]['confirmations'])==1


def test_unresolved_revision_has_no_fake_utterance_no_learning_and_no_loop(core):
    cid=seed(core);events=[]
    core._llm.generate.return_value=OLD
    reply=core.process_message('test-owner',cid,'Dimmi anche altro su di essa',stream_callback=events.append)
    assert not reply.is_valid and reply.content==''
    assert reply.metadata['generation']['status']=='dialogue_repetition'
    assert reply.metadata['delivery_state']=='unresolved'
    assert reply.metadata['turn_review']['repair_status']=='needs_new_evidence'
    assert core._llm.generate.call_count==1
    assert not ''.join(e['content'] for e in events if e['type']=='answer')
    core.answer_recall.observe.assert_not_called()
    core.incremental_learner.learn_from_interaction.assert_not_called()


def test_valid_first_attempt_needs_no_additional_model_call(core):
    cid=seed(core)
    core._llm.generate.return_value=NEW
    reply=core.process_message('test-owner',cid,'Dimmi anche altro su di essa')
    assert reply.is_valid and reply.content==NEW
    assert reply.metadata['turn_review']['attempts']==1
    core._llm.generate.assert_called_once()


@pytest.mark.parametrize('status', ['model_missing','thermal_pause','disabled'])
def test_unavailable_decider_does_not_trigger_irrelevant_personal_retrieval(core,monkeypatch,status):
    memory=Mock(return_value=([],{'status':'observed','record_count':0}))
    monkeypatch.setattr('allma_model.agency_system.operational_actions.memory_step',memory)
    core.decision_runtime.route.return_value={'status':status,'choice':None}
    core._llm.generate.return_value=NEW
    cid=core.start_conversation('test-owner')
    reply=core.process_message('test-owner',cid,'Come funziona una bussola?')
    assert reply.is_valid
    memory.assert_not_called()
    assert 'La ricerca nei ricordi non ha trovato' not in core._llm.generate.call_args.kwargs['prompt']
    core.process_message('test-owner',cid,'Ti avevo raccontato della mia passeggiata?')
    memory.assert_called_once()


def test_cancel_during_revision_is_propagated_and_not_saved_as_answer(core):
    cid=seed(core)
    core._llm.generate.side_effect=['', GenerationCancelled()]
    with pytest.raises(GenerationCancelled):
        core.process_message('test-owner',cid,'Dimmi anche altro su di essa')
    checkpoint = core.conversational_memory.messages[-1]
    assert not checkpoint.metadata['is_valid'] and checkpoint.content == ''
    assert QUESTION in checkpoint.metadata['resume_request']
    assert not core._user_active.is_set()
    core._llm.generate.side_effect = None
    core._llm.generate.return_value = NEW
    core.process_message('test-owner', cid, 'Continua')
    prompt = core._llm.generate.call_args.kwargs['prompt']
    assert QUESTION in prompt.rsplit('<|im_start|>user', 1)[-1]


def test_controlled_single_pass_diagnostic_does_not_silently_add_revision(core):
    cid=seed(core)
    core._llm.generate.return_value=OLD
    reply=core.process_message('test-owner',cid,'Dimmi anche altro su di essa',context={'benchmark_seed':42})
    assert not reply.is_valid
    assert reply.metadata['turn_review']['repair_status']=='controlled_single_pass'
    core._llm.generate.assert_called_once()


def test_empty_model_answer_gets_one_revision_instead_of_a_scripted_reply(core):
    cid=seed(core)
    core._llm.generate.side_effect=['',NEW]
    reply=core.process_message('test-owner',cid,'Dimmi anche altro su di essa')
    assert reply.is_valid and reply.content==NEW
    assert reply.metadata['turn_review']['initial_issues']==['empty_answer']
    assert reply.metadata['turn_review']['attempts']==2


def test_benchmark_entrypoint_accepts_actual_bridge_keyword():
    import inspect
    from allma_model.llm.dialogue_reasoning_diagnostics import DialogueReasoningRun
    assert 'existing_brain' in inspect.signature(DialogueReasoningRun.setup_brain).parameters


def test_unavailable_validator_never_publishes_an_unchecked_revision(core):
    from allma_model.core.cognitive_pipeline import CognitiveValidationError
    cid=seed(core)
    core._llm.generate.side_effect=[OLD,NEW]
    original=core.cognitive_pipeline.process
    count=0
    def validate(*args,**kwargs):
        nonlocal count
        count+=1
        if count==2:raise CognitiveValidationError('synthetic validator unavailable')
        return original(*args,**kwargs)
    core.cognitive_pipeline.process=validate
    reply=core.process_message('test-owner',cid,'Spiega come funziona una bussola. Rispondi in una frase.')
    assert not reply.is_valid and reply.content==''
    assert reply.metadata['turn_review']['repair_status']=='revision_unavailable'
    core.answer_recall.observe.assert_not_called()


@pytest.mark.parametrize('request_text,resumes', [('Continua', True), ('Resume', True),
    ('Quanto fa tre più cinque?', False)])
def test_interrupted_work_is_used_only_on_resume(request_text, resumes):
    attempts = history() + [T(role='assistant', content='', metadata={
        'source': 'interrupted_turn', 'is_valid': False, 'resume_request': QUESTION,
        'delivered_tail': 'Prima parte già inviata.'})]
    work = TurnWorkspace.build(request_text, DialogueContinuity(request_text, history(), attempts))
    assert work.interrupted is resumes
    if resumes:
        assert QUESTION in work.model_request()
        assert 'Prima parte già inviata.' in work.instruction()
        assert work.project_history(attempts) == []
    else:
        assert QUESTION not in work.model_request()


@pytest.mark.parametrize('original,draft,bad_candidate,command', [
    ('Racconta una storia su un gatto di nome Timo.',
     'Timo non è un gatto, è una volpe.', 'Timo era una volpe.', 'Continua'),
    ('Write a story about a baker named Rose.',
     'Rose is not a baker, but a pilot.', 'Rose was a pilot.', 'Resume'),
    ('Cuenta un relato sobre un médico llamado Martín.',
     'Martín no es un médico, es un juez.', 'Martín es un juez.', 'Continúa'),
])
def test_resume_discards_explicitly_conflicting_draft(original, draft, bad_candidate, command):
    attempts = [T(role='user', content=original, metadata={}),
        T(role='assistant', content='', metadata={'source': 'interrupted_turn',
            'resume_request': original, 'delivered_tail': draft})]
    work = TurnWorkspace.build(command, DialogueContinuity(command, [], attempts))
    assert work.model_request() == original
    assert f'{work.rejected_roles[0][0]} = {work.rejected_roles[0][1]}' in work.instruction()
    assert draft not in work.instruction()
    assert work.audit()['discarded_conflicting_draft']
    assert work.contradicts_resume(bad_candidate)
    assert not work.contradicts_resume('La giornata prosegue serenamente.')
    assert work.omits_corrected_role('La giornata prosegue serenamente.')


def test_resume_keeps_compatible_prefix_and_permits_requested_transformation():
    request = 'Racconta una storia su un gatto di nome Timo che si trasforma in una volpe.'
    draft = 'Timo non è un gatto, è una volpe.'
    attempts = [T(role='user', content=request, metadata={}),
        T(role='assistant', content=draft, metadata={'generation': {'status': 'truncated_answer'}})]
    work = TurnWorkspace.build('Continua', DialogueContinuity('Continua', [], attempts))
    assert request in work.model_request()
    assert draft in work.instruction()
    assert not work.contradicts_resume(draft)


@pytest.mark.parametrize('candidate,issue', [
    ('Timo era una volpe custode del faro.', 'resume_constraint_conflict'),
    ('Timo viveva nel faro.', 'resume_constraint_missing'),
])
def test_resume_revises_output_that_fails_to_correct_the_role(core, candidate, issue):
    cid = core.start_conversation('test-owner')
    request = 'Racconta una storia su un gatto di nome Timo.'
    draft = 'Timo non è un gatto, è una volpe.'
    core.conversational_memory.store_message(cid, request, {}, 'user', 'test-owner')
    core.conversational_memory.store_message(cid, '', {'source': 'interrupted_turn',
        'is_valid': False, 'resume_request': request, 'delivered_tail': draft},
        'assistant', 'test-owner')
    core._llm.generate.side_effect = [candidate,
        'Timo era un gatto dal pelo bianco che custodiva il faro.']
    reply = core.process_message('test-owner', cid, 'Continua')
    assert reply.is_valid and 'un gatto' in reply.content
    assert reply.metadata['turn_review']['initial_issues'] == [issue]
    assert core._llm.generate.call_count == 2
    assert all(draft not in call.kwargs['prompt'] for call in core._llm.generate.call_args_list)


def test_implicit_substitutions_in_multi_role_resume():
    original = 'Scrivi di un gatto di nome Tito e un cane di nome Bobo.'
    attempts = [T(role='user', content=original, metadata={}),
        T(role='assistant', content='', metadata={'source':'interrupted_turn',
          'resume_request':original, 'delivered_tail':'Tito era una volpe. Bobo era un lupo.'})]
    work = TurnWorkspace.build('Continua', DialogueContinuity('Continua', [], attempts))
    assert work.rejected_roles == (('Tito', 'gatto', 'volpe'), ('Bobo', 'cane', 'lupo'))
    assert work.contradicts_resume('Tito era un cane. Bobo era un gatto.')
    assert not work.contradicts_resume('Tito era un gatto coraggioso. Bobo era un cane.')
    assert work.omits_corrected_role('Tito era un gatto.')
    assert work.missing_corrected_roles('Tito era un gatto.') == [('Bobo', 'cane')]
    retry = work.repair_messages('', '', [], 'resume_constraint_missing', candidate='Tito era un gatto.')
    assert retry[-1]['content'].endswith('Bobo (cane).')
    assert work.omits_corrected_role('Tito vede un gatto. Bobo insegue un cane.')
    assert work.contradicts_resume('Tito era un gatto, mentre Bobo era una volpe.')
    assert not work.contradicts_resume('Tito era una volpe?')


def test_order_changes_in_chat(core):
    cid = core.start_conversation('test-owner')
    for message, expected in [('A precede B. B precede C. A precede C?', 'entailed'),
                              ('C precede B.', 'undetermined')]:
        reply = core.process_message('test-owner', cid, message)
        assert reply.metadata['decision']['outcome'] == expected
        assert reply.metadata['generation']['llm_used'] is False
    core._llm.generate.assert_not_called()


def test_complete_order_and_revised_premise_bypass_the_model_in_chat(core):
    uid = 'test-owner'
    cid = core.start_conversation(uid)
    reply = core.process_message(uid, cid,
        'La tappa Iride viene prima di Vela. Cerchio segue Vela. '
        'Nebbia è prima di Iride. Disponi le quattro tappe in base alle premesse.')
    decision = reply.metadata['decision']
    assert reply.is_valid and decision['outcome'] == 'unique_order'
    assert 'Nebbia → Iride → Vela → Cerchio' in reply.content
    assert reply.metadata['generation']['llm_used'] is False
    assert decision['proof'][-1] == {'before': 'Vela', 'after': 'Cerchio', 'premise': 'Cerchio segue Vela'}

    changed = core.process_message(uid, cid, 'In realtà Iride segue Vela.')
    assert changed.metadata['decision']['outcome'] == 'ambiguous_order'
    assert changed.metadata['generation']['llm_used'] is False
    core._llm.generate.assert_not_called()


def test_binary_state_deduction_and_revision_bypass_the_model_in_chat(core):
    uid = 'test-owner'
    cid = core.start_conversation(uid)
    first = core.process_message(uid, cid,
        'Due interruttori logici R e S sono diversi. T e S sono uguali. '
        'T è acceso. Quale tra R e S è spento? Scrivi solo la lettera.')
    assert first.content == 'R'
    assert first.metadata['decision']['proof'] == ['T è acceso', 'T e S sono uguali', 'R e S sono diversi']
    assert first.metadata['generation']['llm_used'] is False
    correction = core.process_message(uid, cid, 'In realtà T è spento.')
    assert correction.content == 'S'
    assert correction.metadata['decision']['states'] == {'R': 'acceso', 'S': 'spento'}
    assert correction.metadata['generation']['llm_used'] is False
    core._llm.generate.assert_not_called()


def test_composed_reasoning_and_equation_use_workspaces_in_normal_chat(core):
    uid = 'test-owner'
    cid = core.start_conversation(uid)
    mixed = ('Nebbia precede Iride. Iride precede Vela. Vela e Rame condividono lo stesso stato. Rame è spento. '
             'Qual è lo stato dell’ultimo?')
    equation = ('Una macchina moltiplica un numero per 3. Poi sottrae 2. '
                'Si ottiene 10. Qual era il numero iniziale? Scrivi solo il numero.')
    for text, source, answer in (
        (mixed, 'mixed_relations', 'Vela e il suo stato è spento'),
        ('In realtà Rame è acceso.', 'mixed_relations', 'Vela e il suo stato è acceso'),
        (equation, 'linear_equation', '4'),
        ('Anzi il risultato è 16.', 'linear_equation', '6'),
    ):
        reply = core.process_message(uid, cid, text)
        assert reply.is_valid and answer in reply.content
        assert reply.metadata['generation']['llm_used'] is False
        decision = reply.metadata['decision']
        assert decision['source'] == source and decision['workspace']['proof']
    core._llm.generate.assert_not_called()


def test_chat_repairs_an_incomplete_wrong_answer_before_delivery(core):
    text = ('A precede B solo se piove e tira vento. B precede C. C ha lo stesso stato di D. D è acceso. '
            'Qual è lo stato dell’ultimo?')
    cid = core.start_conversation('test-owner')
    core._llm.generate.side_effect = [
        'Lo stato dell’ultimo è B. Il passaggio successivo riguarda',
        'Non si può determinare lo stato dell’ultimo con queste premesse.',
    ]
    core._llm.get_generation_meta.side_effect = lambda key: {
        'finish_reason':'stop' if key.endswith(':revision') else 'length',
    }
    delivered = []
    answer = core.process_message('test-owner',cid,text,stream_callback=delivered.append)
    review = answer.metadata['turn_review']
    assert set(review['initial_issues']) >= {'reasoning_answer_type','required_answer_incomplete'}
    assert review['repair_status'] == 'accepted' and review['attempts'] == 2
    assert answer.is_valid and answer.metadata['generation']['status'] == 'completed'
    assert all('è B' not in event['content'] for event in delivered)
    assert core._llm.generate.call_count == 2


def test_chat_asks_about_the_unparsed_premise_after_a_second_truncated_answer(core):
    text = ('A precede B solo se piove e tira vento. B precede C. D è acceso. '
            'Qual è lo stato dell’ultimo?')
    cid = core.start_conversation('test-owner')
    core._llm.generate.side_effect = ['C è acceso. La condizione decisiva', 'C è acceso. Per inferirlo bisogna']
    core._llm.get_generation_meta.return_value = {'finish_reason': 'length'}
    answer = core.process_message('test-owner',cid,text)
    assert answer.is_valid and 'A precede B solo se piove e tira vento' in answer.content
    assert answer.content.endswith('?') and 'C è acceso' not in answer.content
    assert answer.metadata['generation']['status'] == 'reasoning_clarification'
    assert answer.metadata['source'] == 'reasoning_clarification' and not answer.metadata['knowledge_verified']
    assert 'response_feedback_id' not in answer.metadata
    assert core._llm.generate.call_count == 2


@pytest.mark.parametrize('draft', [
    'Se Tito era una volpe, dove viveva?',
    'Tito è una volpe?',
    'Lei chiese se Tito era una volpe.',
    'Bobo era una volpe. Tito era un gatto.',
])
def test_resume_species_requires_direct_claim_about_the_same_subject(draft):
    original = 'Racconta di un gatto di nome Tito.'
    attempts = [T(role='user', content=original, metadata={}),
        T(role='assistant', content='', metadata={'source': 'interrupted_turn',
          'resume_request': original, 'delivered_tail': draft})]
    work = TurnWorkspace.build('Continua', DialogueContinuity('Continua', [], attempts))
    assert not work.rejected_roles



def test_reference_to_previous_exchange_is_available_for_context_selection():
    request = 'Confronta le due opzioni di prima. Il budget aggiornato è 300 euro.'
    turns = [T(role='user',content='Alfa costa 280 euro e Beta costa 320 euro.', metadata={}),
             T(role='assistant',content='Ho annotato entrambi i prezzi.', metadata={})]
    workspace = TurnWorkspace.build(request, DialogueContinuity(request, turns), turns)
    assert workspace.purpose == 'followup'
    assert 'Alfa costa 280 euro' in workspace.model_request()
    assert workspace.model_request().endswith(request)


def test_canonical_followup_prompt_includes_user_evidence_once_in_system_and_user_roles():
    request = 'Dimmi anche altro su di essa'
    workspace = TurnWorkspace.build(request, DialogueContinuity(request, history()))
    user_prompt = workspace.model_request()
    system_prompt = workspace.instruction(user_prompt=user_prompt)
    assert request in user_prompt and QUESTION in user_prompt
    assert request not in system_prompt and QUESTION not in system_prompt
    assert QUESTION in workspace.instruction(user_prompt='Richiesta trasformata')


def test_resuming_topic_preserves_user_evidence_and_keeps_model_reasoning_path(core):
    owner = 'test-owner'
    cid = core.start_conversation(owner)
    other = core.start_conversation(owner)
    earlier = 'Il plastico del faro richiede colla bianca.'
    correction = 'Sul plastico del faro, rettifica: serve la colla trasparente.'
    core.conversational_memory.store_message(cid, earlier, {}, 'user', owner)
    core.conversational_memory.store_message(cid, correction, {}, 'user', owner)
    core.conversational_memory.store_message(other, 'Il plastico del faro richiede colla verde.', {}, 'user', owner)
    for i in range(24):
        core.conversational_memory.store_message(cid, f'Appunto {i} sulla passeggiata.', {}, 'user', owner)
        core.conversational_memory.store_message(cid, 'Quando vuoi puoi riprendere la passeggiata.', {}, 'assistant', owner)
    core._llm.generate.return_value = 'Prendi la colla trasparente per il plastico.'
    result = core.process_message(owner, cid, 'Riprendiamo il plastico del faro. Quale colla dovevo prendere?')
    assert result.is_valid
    audited = result.metadata['decision']
    assert audited['source'] == 'conversation_thread'
    assert len(audited['conversation_thread']['evidence']) == 2
    assert 'task_reasoning_mode' not in audited
    args = core._llm.generate.call_args.kwargs
    assert earlier not in args['prompt'] and correction in args['prompt']
    assert 'colla verde' not in args['prompt'] and 'Appunto 23 sulla passeggiata' not in args['prompt']
    core._llm.generate.assert_called_once()


@pytest.mark.parametrize("prompt,fresh_answer,cue", [
    ("The printer jammed again and I missed the deadline. Just perfect.",
     "That printer has spectacularly bad timing. Did you get the file through?", "contrast"),
    ("Il treno è arrivato in orario e ho preso anche l’ultimo autobus. Che fortuna.",
     "Hai preso l’autobus al volo! Ora puoi tirare il fiato.", "positive_outcome"),
])
def test_pragmatic_generation_keeps_the_models_own_words(core, prompt, fresh_answer, cue):
    owner = 'test-owner'
    cid = core.start_conversation(owner)
    core._llm.generate.return_value = fresh_answer
    result = core.process_message(owner, cid, prompt)
    assert result.is_valid
    assert result.content == fresh_answer
    assert result.metadata.get('source', 'model_generated') == 'model_generated'
    assert result.metadata['turn_review']['attempts']==1
    assert result.metadata['decision']['conversation_thread']['cue']==cue
    core._llm.generate.assert_called_once()


def test_self_repair_and_pronoun_followup_take_precedence_over_a_side_question(core):
    owner = 'test-owner'
    cid = core.start_conversation(owner)
    initial = 'Nora porta i bicchieri e io porto le sedie.'
    amendment = 'Anzi, io porto i bicchieri e Nora porta le sedie.'
    request = 'E lei cosa porta?'
    old_answer = 'Pensavo alla tovaglia. Vuoi una lista?'
    for prompt, answer in ((initial, old_answer), (amendment, 'Mi segno il cambio. Vuoi un promemoria?')):
        core._llm.generate.return_value = answer
        core.process_message(owner, cid, prompt)
    core._llm.generate.reset_mock()
    fresh = 'Le sedie le porta Nora.'
    core._llm.generate.return_value = fresh
    result = core.process_message(owner, cid, request)
    assert result.is_valid and result.content == fresh
    assert result.metadata['decision']['conversation_focus'] == 'reference'
    core._llm.generate.assert_called_once()
    options = core._llm.generate.call_args.kwargs
    prompt = options['prompt']
    current_role = amendment.split(' e ')[-1]
    assert current_role in prompt and request in prompt
    assert old_answer not in prompt and initial not in prompt and 'bicchieri' not in prompt
    assert prompt.count(current_role) == prompt.count(request) == 1
    assert core.conversational_memory.messages[-4].content == amendment
    assert core.conversational_memory.messages[-2].content == request


def test_streaming_and_final_do_not_substitute_a_canned_reaction(core):
    owner = 'test-owner'
    cid = core.start_conversation(owner)
    events = []
    answer = 'Accidenti, due corse saltate nello stesso giorno. Ti resta un modo per tornare?'
    def generate(**options):
        for text in ('<think>', 'riflessione', '</think>', answer[:45], answer[45:]):
            options['callback'](text)
        return answer

    core._llm.generate.side_effect = generate
    result = core.process_message(owner, cid, 'Il treno è stato soppresso e ho perso anche l’ultimo autobus. Che fortuna.',
                                  stream_callback=events.append)
    assert result.is_valid and result.content == answer
    shown = ''.join(v['content'] for v in events if v['type']=='answer')
    assert shown and shown.strip() in answer
    core._llm.generate.assert_called_once()


def test_standalone_route_keeps_referenced_requests_with_the_decider():
    for prompt in ('Spiega perché un thermos trattiene il calore.',
                   'Scrivi una guida per organizzare un archivio fotografico.',
                   'Scrivi una guida per le scansioni. Numera i due passaggi in questo ordine: scansione, verifica.',
                   'Write a guide to making tea. Number the two steps in this order: heating, steeping.'):
        workspace = TurnWorkspace.build(prompt, DialogueContinuity(prompt, []))
        assert workspace.has_standalone_route(prompt)
    for prompt in ('Spiega perché lui lo ha fatto.',
                   'Scrivi una guida per ordinare i documenti che ti ho mostrato.',
                   'Come funziona questa fotocamera?',
                   'Ti avevo detto come funziona il riscaldamento?',
                   'Scrivi una guida per le scansioni. Numera i due passaggi in questo ordine.',
                   'Scrivi una guida per le scansioni. Numera i due passaggi in questo ordine: scansione, verifica. '
                   'Riprendi anche quello che ti ho detto.'):
        workspace = TurnWorkspace.build(prompt, DialogueContinuity(prompt, []))
        assert not workspace.has_standalone_route(prompt)


def test_explicit_local_material_reaches_only_the_requested_turn(core):
    cid = seed(core)
    core._llm.generate.return_value = NEW
    question = 'Analizza le note del percorso e spiegami cosa manca.'
    private = 'preventivo-locale-77'
    core.process_message('test-owner', cid, question, local_material=private)
    request = core._llm.generate.call_args.kwargs
    assert private in request['prompt'] and question in request['prompt']
    assert core.conversational_memory.messages[-2].content == question
    fresh = core.start_conversation('test-owner')
    core.process_message('test-owner', fresh, 'Spiegami il funzionamento di una bussola.')
    assert private not in core._llm.generate.call_args.kwargs['prompt']


def test_direct_reply_removes_a_role_preface_from_both_chat_and_stream():
    from allma_model.utils.dialogue_output import project_answer
    from allma_model.utils.answer_stream import AnswerStream
    prompt = 'Perché ci sono le stagioni?'
    lead = 'Il tuo nome è ALLMA, un assistente locale. Il tuo compito è rispondere con chiarezza.'
    answer = 'Le stagioni dipendono dall’inclinazione dell’asse terrestre.'
    rendered = project_answer(lead + ' ' + answer, prompt)
    assert rendered.text == answer and rendered.reason == 'unrequested_role_note'
    events = []
    stream = AnswerStream(prompt, events.append)
    for token in (lead[:12], lead[12:]+' ', answer):
        stream.feed(token)
    stream.feed('', final=True)
    assert ''.join(row['content'] for row in events) == answer
    for request in ('Chi sei, ALLMA?', 'Traduci la frase', 'Ripeti il testo'):
        assert project_answer(lead, request).text == lead
    assert project_answer('«'+lead+'»', prompt).text == '«'+lead+'»'
