"""Speaker, recipient and evidence regressions, independent of generator or device."""
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from allma_model.utils.dialogue_grounding import Account, person_span
from allma_model.utils.dialogue_pragmatics import new_lookup
from tests.regression.test_core_response import MemoryProbeEngine, core
from tests.regression.test_dialogue_pragmatics import read, row


@pytest.mark.parametrize('report,question,actor', [
    ('Noemi mi ha scritto «Io sono esausta». Io sto bene.', 'Chi si sente esausta?', 'Noemi'),
    ('Noemi mi ha scritto «Io sono esausta». Io sono preoccupata.', 'Chi si sente preoccupata?', 'Tu'),
    ('Anita ha detto: “Mi sento serena”. Io sono triste.', 'Chi è serena?', 'Anita'),
    ('Dalia told me "I feel nervous." I am calm.', 'Who is nervous?', 'Dalia'),
    ('Avery said “I am calm”. I feel tired.', 'Who feels tired?', 'You'),
    ('My sister is tired. I feel anxious.', 'Who feels tired?', 'Your sister'),
    ('Anna si sente felice, io sono triste.', 'Chi si sente triste?', 'Tu'),
])
def test_one_predicate_one_speaker(report, question, actor):
    span = person_span(report, question)
    assert span and span.value == actor
    assert span.verify('Someone unrelated.') == actor
    reading = read(question, report, row('È un fatto che sia Patrizia.', 'assistant'))
    assert reading.reference.span == span
    assert reading.reports == (report,) and report not in reading.frame()[0]


@pytest.mark.parametrize('report', [
    'Bianca mi ha scritto «Io sono esausta». Io sono esausta.',
    'Bianca non mi ha scritto «Io sono esausta».',
    'Bianca mi ha scritto «Io non sono esausta».',
    'Bianca mi ha scritto «Io sono esausta?».',
    'Bianca mi ha scritto «Io sono esausta». No, era Gloria.',
    'Se Bianca mi ha scritto «Io sono esausta», rispondile.',
    'Ieri Bianca ha detto «Io sono esausta».',
    'Bianca mi ha scritto «Io sono esausta». «Anch’io».',
    'Chiara e Bianca mi hanno scritto «Io sono esausta».',
    'Bianca mi ha scritto «Tu sei esausta». Io sto bene.',
    '«Io sono esausta».', 'Bianca sembra esausta.', 'Bianca era esausta.',
    'Bianca è esausta, io pure.', 'Bianca si sente esausta o triste.',
])
def test_unresolved_speech_never_binds_a_speaker(report):
    assert person_span(report, 'Chi si sente esausta?') is None


@pytest.mark.parametrize('meta', [{'revoked': True}, {'source': 'document'}, {'synthetic': True},
                                  {'is_valid': False}, {'status': 'superseded'}])
def test_untrusted_or_superseded_quotes_are_not_actor_evidence(meta):
    record = row('Anita mi ha scritto «Io sono esausta».')
    record.metadata.update(meta)
    assert not new_lookup('Chi si sente esausta?', [record])
    assert not new_lookup('Chi si sente esausta?', [row(record.content), record])


@pytest.mark.parametrize('report,candidate,expected', [
    ('Mi hanno esclusa.', 'Mi dispiace, mi hanno esclusa.', 'Mi dispiace, ti hanno esclusa.'),
    ('Ci tenevo. Non mi hanno scelta.', 'Peccato, non mi hanno scelta.', 'Peccato, non ti hanno scelta.'),
    ('Ho rivisto mia zia.', 'Come sta mia zia?', 'Come sta tua zia?'),
    ('I met my uncle.', 'How is my uncle?', 'How is your uncle?'),
    ('Ho rivisto mia zia.', 'Che cosa intendi per «mia zia»?', 'Che cosa intendi per «mia zia»?'),
    ('Ho rivisto mia zia.', 'Come sta mia sorella?', 'Come sta mia sorella?'),
    ('Mi hanno esclusa.', 'Mi hanno esclusa dal gruppo.', 'Mi hanno esclusa dal gruppo.'),
    ('Non mi hanno scelta.', 'Mi hanno scelta.', 'Mi hanno scelta.'),
])
def test_inflection_requires_the_source_phrase(report, candidate, expected):
    account = Account.select(None, report, report.startswith('I '))
    assert account.align(candidate) == expected


@pytest.mark.parametrize('response,conflict', [
    ('Ho visto il tuo bagaglio.', True), ('I bought a bicycle.', True),
    ('Ho visto il tuo messaggio.', False), ('Ho visto la foto.', False),
    ('Ho visto che ne hai parlato.', False), ('Non ho visto la borsa.', False),
    ('I saw your message.', False), ('Hai visto la valigia?', False),
    ('«Ho visto il tuo bagaglio».', False),
])
def test_listening_to_a_story_is_not_eyewitness_evidence(response, conflict):
    report = 'Sono andato a prendere una valigia.'
    assert Account.select(None, report, False).conflict(response, report) == conflict


@pytest.mark.parametrize('source,generated,expected', [
    ('Ida è felice, io sono triste.', 'Tu sei felice, Ida è triste.', 'Tu sei triste, Ida è felice.'),
    ('Mia zia è felice, io sono triste.', 'Tua zia è triste mentre tu sei felice.',
     'Tua zia è felice mentre tu sei triste.'),
    ('Lena is nervous, I am calm.', 'Lena is calm, you are nervous.', 'Lena is nervous, you are calm.'),
    ('Ida è felice, io sono triste.', 'Forse tu sei felice, Ida è triste.', None),
    ('Ida è felice, io sono triste.', 'Tu sei felice, Lea è triste.', None),
    ('Ida è felice, io sono triste.', 'Tu sei felice, Ida è triste?', None),
    ('Ida è felice, io sono triste.', 'Tu sei felice, Ida è serena.', None),
])
def test_only_a_proven_swap_can_be_realigned(source, generated, expected):
    account = Account.select(SimpleNamespace(reports=(source,), intent='distinct_feelings'),
                             source, ' is ' in source)
    assert account.align(generated) == (expected or generated)


@pytest.mark.parametrize('report,reply', [
    ('Mia sorella ha perso il treno. Io sono arrivato in orario.', 'Almeno tu sei arrivato in orario.'),
    ('Ho lasciato il clarinetto in cantina.', 'Hai lasciato il clarinetto in cantina.'),
])
def test_role_validation_does_not_change_the_senders_words(core, report, reply):
    engine = core._llm = MemoryProbeEngine(reply)
    engine.binding.reasoning = True
    engine.generate = Mock(wraps=engine.generate)
    result = core.process_message('u', core.start_conversation('u'), report)
    assert result.is_valid
    assert report.rstrip('.') in engine.messages[-1]['content']
    assert report not in engine.messages[0]['content']
    assert engine.generate.call_count == 1
    assert engine.generate.call_args.kwargs['thought_budget'] >= 64


@pytest.mark.parametrize('lead', ['Ho', 'Hai'])
def test_reported_question_keeps_the_asker_and_recipient(lead):
    from allma_model.utils.dialogue_grounding import reported_receiver
    reports = ('Ho sentito mia cugina.', 'Mi ha chiesto tre volte come sto.')
    rest = ' Forse ci tiene a te.'
    assert reported_receiver(reports, lead + ' chiesto tre volte come stai.' + rest) == (
        'Ti ha chiesto tre volte come stai.' + rest)
    assert not reported_receiver(reports, lead + ' chiesto tre volte come stanno.')
    assert not reported_receiver(reports, lead + ' chiesto due volte come stai.')


def test_current_user_role_survives_earlier_assistant_prediction(core):
    session = core.start_conversation('u')
    report = 'Greta mi ha scritto «Io sono nervosa». Io sto bene.'
    for role, line in [('user', report), ('assistant', 'Tu sei nervosa, Greta sta bene.')]:
        core.conversational_memory.store_message(session, line, {}, role=role, user_id='u')
    engine = core._llm = MemoryProbeEngine('Tu sei nervosa.')
    engine.binding.reasoning = True
    engine.generate = Mock(wraps=engine.generate)
    result = core.process_message('u', session, 'Chi si sente nervosa?')
    assert result.content == 'Greta'
    assert report in engine.messages[-1]['content']
    assert 'Greta' not in engine.messages[0]['content']
    assert 'Greta sta bene' not in str(engine.messages)
    assert engine.generate.call_count == 1
    assert engine.generate.call_args.kwargs['thought_budget'] >= 64


def test_a_denial_can_only_be_matched_within_the_same_place():
    from allma_model.utils.dialogue_continuity import DialogueContinuity
    report = 'Ho lasciato il clarinetto in cantina.'
    scene = DialogueContinuity(report, []).thread.situation
    span = scene.frame(report, listener_view=False)[2].bound_span
    assert span.verify('Non ho lasciato nulla in cantina.') == 'Hai lasciato il clarinetto in cantina'
    other = 'Non ho lasciato niente in garage.'
    assert span.verify(other) == other


@pytest.mark.parametrize('verb,expected', [('preso', 'relief'), ('perso', 'irony')])
def test_same_reaction_different_outcome(verb, expected):
    report = 'Dopo una corsa ho ' + verb + ' il pullman per un soffio.'
    assert read('Magnifico.', report).intent == expected


def test_future_speech_is_bound_even_when_emphasized():
    from allma_model.utils.dialogue_grounding import reported_receiver
    reports = ('Bianca mi ha chiesto se a quell’ora tornerò a piedi.',)
    answer = "**Bianca mi ha chiesto se a quell'ora tornerò a piedi.**"
    assert reported_receiver(reports, answer) == '**Bianca ti ha chiesto se a quell’ora tornerai a piedi.**'
    assert not reported_receiver(reports, answer.replace('a piedi', 'in treno'))


def test_only_the_whole_exchange_can_be_removed_from_its_own_paragraph():
    from allma_model.utils.dialogue_grounding import separate_echo
    question = 'Ho perso la gara.\nNon voglio consigli.'
    reply = 'Ci tenevi tanto a questa gara.'
    for text in (question + '\n\n' + reply, reply + '\n\n' + question):
        assert separate_echo(question, text) == reply
    for text in (question, question + ' ' + reply, question + '\n\nUn pezzo',
                 'Ho perso la gara.\n\n' + reply, question + '\n\n' + question):
        assert separate_echo(question, text) == text


@pytest.mark.parametrize('lead,answer', [
    ('La cantante è arrivata con tre ore di anticipo.', 'La cantante non è arrivata.'),
    ('Il tecnico è partito in tempo.', 'Peccato, ma il tecnico non è partito.'),
    ('The coach has arrived two hours late.', 'The coach has not arrived.'),
])
def test_negation_of_timed_fact_is_not_a_valid_recognition(lead, answer):
    from allma_model.utils.dialogue_perspective import event_conflict
    assert event_conflict(lead, answer) == lead


@pytest.mark.parametrize('lead,answer', [
    ('Il tecnico non è partito in tempo.', 'Il tecnico è partito.'),
    ('Il tecnico è partito in tempo.', 'Il tecnico non è partito ieri.'),
    ('Il tecnico è partito in tempo.', 'Il tecnico non è partito?'),
    ('Il tecnico è partito in tempo.', 'Forse il tecnico non è partito.'),
    ('Il tecnico è partito in tempo.', 'Il dentista non è partito.'),
    ('Il tecnico è partito in tempo.', 'Il tecnico non è partito per lavoro.'),
])
def test_negation_never_crosses_conditions(lead, answer):
    from allma_model.utils.dialogue_perspective import event_conflict
    assert not event_conflict(lead, answer)


def test_occupation_is_not_a_name_in_an_exact_restatement():
    from allma_model.utils.dialogue_continuity import DialogueContinuity
    report = 'Greta ha lasciato il libro in biblioteca.'
    view = DialogueContinuity(report, []).thread.situation.frame(report)[2]
    response = 'La cuoca ha lasciato il libro in biblioteca.'
    assert view.bound_span.verify(response) == report.rstrip('.')
    for alternative in (response[:-1] + '?', 'Forse ' + response, response.replace('libro','giornale')):
        assert view.bound_span.verify(alternative) == alternative


def test_apostrophe_in_contraction_does_not_open_a_quote():
    from allma_model.utils.dialogue_perspective import reorient_account
    report = 'The train broke down and I missed the interview.'
    line = "You're right, the train broke down and I missed the interview."
    assert reorient_account(report,line) == line.replace('I missed','you missed')
    assert not reorient_account(report, "He said 'the train broke down and I missed the interview.'")


def test_route_is_already_known_for_first_report_but_not_for_next_turn(core):
    session = core.start_conversation('u')
    core.decision_runtime.route = Mock(return_value={'status': 'selected', 'choice': 'reason'})
    engine = core._llm = MemoryProbeEngine('Anche tu hai rivisto tuo zio.')
    engine.binding.reasoning = True
    engine.generate = Mock(wraps=engine.generate)
    result = core.process_message('u', session, 'Ho sentito mio zio dopo un anno.')
    assert result.metadata['decision']['source'] == 'conversation_thread'
    assert result.metadata['decision']['action_cycle']['proposal_source'] == 'host_memory_policy'
    core.decision_runtime.route.assert_not_called()
    assert engine.generate.call_count == 1
    assert engine.generate.call_args.kwargs['thought_budget'] >= 64
    core.process_message('u', session, 'Ho incontrato una vecchia amica.')
    core.decision_runtime.route.assert_called_once()


@pytest.mark.parametrize('message', [
    'Ti ho detto che ho incontrato un vecchio amico.',
    'Ho incontrato Luca. Scrivi un messaggio.',
    'Ho incontrato Luca. Ti ricordi di lui?',
    'Ho sentito mia zia. «Sono stanca».',
    'I went to Turin. Do you remember the other trip?',
])
def test_story_route_must_not_cover_a_request(message):
    from allma_model.utils.dialogue_continuity import DialogueContinuity
    from allma_model.utils.dialogue_reasoning import TurnWorkspace
    continuity = DialogueContinuity(message, [])
    assert not TurnWorkspace.build(message, continuity).has_opening_report(continuity)


@pytest.mark.parametrize('statement,answer,expected', [
    ('La mia pinza per tagliare i fili è nel mobile nero.', 'La tua pinza non è nel mobile nero, ma in quello bianco.', 'La tua pinza è nel mobile nero.'),
    ('My violin is in the cupboard.', 'Your violin is not in the cupboard.', 'Your violin is in the cupboard.'),
])
def test_denial_of_user_position_requires_same_subject_and_place(statement, answer, expected):
    account = Account.select(None, statement, statement.startswith('My'))
    assert account.align(answer) == expected
    for other in (answer[:-1] + '?', 'Forse ' + answer,
                  answer.replace('pinza','busta').replace('violin','guitar'),
                  answer.replace('nero', 'verde').replace('cupboard','kitchen')):
        assert account.align(other) == other


@pytest.mark.parametrize('question,place', [
    ('Mi correggo, la chiave è sul tavolo. È la borsa che ho lasciato in cucina. Dove si trova la chiave?', 'sul tavolo'),
    ('Mi correggo, la chiave è sul tavolo. È la borsa che ho lasciato in cucina. Dove si trova la borsa?', 'in cucina'),
    ('Actually, the bag is in the garage. The key is on the table. Where is the key?', 'on the table'),
    ('Rettifica, il violino è in salotto. Dove è il violino?', 'in salotto'),
])
def test_correction_selects_only_the_explicit_object(question, place):
    from allma_model.utils.dialogue_continuity import DialogueContinuity
    scene = DialogueContinuity(question, []).thread.situation
    assert scene.value == place
    span = scene.frame(question, listener_view=False)[2].bound_span
    assert span.verify('In un altro posto.') == place


@pytest.mark.parametrize('statement', [
    'la chiave è in cucina. La chiave è in salotto',
    'la chiave forse è in cucina', 'la chiave è in cucina o in salotto',
    'la chiave non è in cucina', 'la chiave è in cucina. Poi l’ho spostata',
    'la chiave è in cucina se serve', 'la borsa è in cucina',
    'la chiave è in cucina. È la chiave che ho lasciato in sala',
])
def test_uncertain_or_competing_positions_are_never_bound(statement):
    from allma_model.utils.dialogue_situation import interpret
    assert not interpret(f'Mi correggo, {statement}. Dove si trova la chiave?', [])


@pytest.mark.parametrize('report,expected', [
    ('Bianca mi ha scritto «Io sono triste». Io sto bene.', 'Bianca ti ha scritto «Io sono triste». Tu stai bene.'),
    ('Sonia told me “I am excited”. I am fine.', 'Sonia told you “I am excited”. You are fine.'),
])
def test_quoted_echo_moves_only_the_recipient_and_narrator(report, expected):
    account = Account.select(None, report, 'told me' in report)
    assert account.quoted and account.align(report) == expected
    for other in (report[:-1] + '?', report.replace('triste', 'felice').replace('excited', 'sad'),
                  '«' + report + '»', 'Forse ' + report):
        assert account.align(other) == other


def test_a_whole_affective_echo_has_a_proven_owner():
    report = 'Alice è felice, io sono triste.'
    account = Account.select(SimpleNamespace(reports=(report,), intent='distinct_feelings'), report, False)
    assert account.align('Io sono triste.') == 'Tu sei triste.'
    for different in ('Io sono felice.', 'Sono triste per te.', 'Io sono triste?', 'Io non sono triste.'):
        assert account.align(different) == different


def test_a_corrected_place_survives_the_full_response_pipeline(core):
    session = core.start_conversation('u')
    core.conversational_memory.store_message(session, 'Ho messo il violino in ingresso.', {}, role='user', user_id='u')
    engine = core._llm = MemoryProbeEngine('Il violino è in ingresso.')
    engine.binding.reasoning = True
    engine.generate = Mock(wraps=engine.generate)
    result = core.process_message('u', session,
        'Mi correggo, il violino è in camera. È il libro che ho messo in ingresso. Dove si trova il violino?')
    assert result.is_valid and 'in camera' in result.content and 'ingresso' not in result.content
    assert engine.generate.call_count == 1
    assert engine.generate.call_args.kwargs['thought_budget'] >= 64


def test_repeated_listener_for_distinct_actions_requires_both_exact_predicates():
    from allma_model.utils.dialogue_grounding import check_event
    source = 'Mia cugina ha trovato la chiave. Io ho perso la tessera.'
    expected = 'Tua cugina ha trovato la chiave. Tu hai perso la tessera.'
    for line in ('Tu hai trovato la chiave e tu hai perso la tessera.',
                 'Non è vero: tu hai perso la tessera e tu hai trovato la chiave.'):
        assert check_event(None, source, line)[0] == expected
    for other in (line[:-1] + '?', line.replace('chiave', 'borsa'), 'Forse ' + line,
                  'Tu hai perso la tessera.', '«' + line + '»'):
        assert check_event(None, source, other) is None
    assert check_event(None, 'My uncle has opened the shop. I have painted the wall.',
                       'You have painted the wall and you have opened the shop.')[0] == (
        'Your uncle has opened the shop. You have painted the wall.')


@pytest.mark.parametrize('source,expected', [
    ('Ada ha preparato un dolce per me ieri.', 'Ada ha preparato un dolce per te ieri.'),
    ('Laura baked a cake for me.', 'Laura baked a cake for you.'),
])
def test_exact_gesture_echo_keeps_the_beneficiary(source, expected):
    account = Account.select(None, source, 'for me' in source)
    assert account.align(source) == expected
    for other in (source[:-1] + '?', '«' + source + '»', source.replace('Ada','Nora').replace('Laura','Cora')):
        assert account.align(other) == other


@pytest.mark.parametrize('report,expected', [
    ('Oggi ho parlato con mia nonna dopo un anno.', 'Oggi hai parlato con tua nonna dopo un anno.'),
    ('Sono stata al porto a ritirare una valigia.', 'Sei stata al porto a ritirare una valigia.'),
    ('I went to the station to buy a ticket.', 'You went to the station to buy a ticket.'),
    ('Ieri ho incontrato la farmacista.', 'Ieri hai incontrato la farmacista.'),
])
def test_first_person_report_echo_moves_only_the_attested_action(report, expected):
    account = Account.select(None, report, report.startswith('I '))
    assert account.align(report) == expected
    assert account.align('«' + report + '»') == '«' + report + '»'


def test_revision_prompt_contains_no_diagnostic_and_cannot_serve_as_a_reply():
    from allma_model.utils.dialogue_continuity import DialogueContinuity
    from allma_model.utils.dialogue_reasoning import TurnWorkspace, repair_direction, revision_text
    report = 'Mia sorella mi ha chiesto se sono arrivata.'
    work = TurnWorkspace.build(report, DialogueContinuity(report, []))
    for reason in ('subject_mismatch', 'internal_commentary', 'format_mismatch'):
        messages = work.repair_messages('Sistema', '', [], reason)
        instruction = repair_direction(reason)
        answer = 'Forse tua sorella era in pensiero.'
        assert reason not in str(messages)
        assert instruction in messages[0]['content']
        assert not revision_text(instruction, [reason])
        assert not revision_text('**' + instruction + '**', [reason])
        assert not revision_text(answer + ' ' + instruction, [reason])
        assert revision_text(instruction + '\n' + answer, [reason]) == answer
        assert revision_text(answer, [reason]) == answer


def test_repeated_repair_instructions_cannot_be_learned_or_streamed(core):
    from allma_model.utils.dialogue_reasoning import repair_direction
    session = core.start_conversation('u')
    events = []
    engine = core._llm = MemoryProbeEngine('')
    engine.binding.reasoning = True
    engine.generate = Mock(side_effect=['', repair_direction('empty_answer')])
    result = core.process_message('u', session, 'Ho incontrato un vecchio amico.', stream_callback=events.append)
    assert engine.generate.call_count == 2
    assert result.metadata['turn_review']['repair_status'] == 'instruction_echo'
    assert not result.is_valid
    assert not any(e['type']=='answer' and e['content'] for e in events)
    assert all(repair_direction('empty_answer') not in m.content for m in core.conversational_memory.messages)


def test_dialogue_note_is_not_a_valid_answer_to_a_reported_question():
    from allma_model.utils.dialogue_pragmatics import Reading
    report = 'Erica mi ha chiesto se riesco a tornare a casa.'
    turn = Reading('reported_question', '', (report,), False)
    assert turn.attributed(report) == report
    assert turn.exposes_guidance('No, aspetta. Il prompt dice che devo rispondere.')
    assert not turn.exposes_guidance('Erica ti ha chiesto se riesci a tornare a casa.')
    about_prompt = Reading('local_recall', '', ('Il prompt dice che devo rispondere.',), False)
    assert not about_prompt.exposes_guidance('Il prompt dice che devo rispondere.')


def test_nouns_after_determiners_do_not_inflect_as_verbs():
    from allma_model.utils.dialogue_perspective import addressed
    assert addressed('Porto la bici al porto.') == 'Porti la bici al porto.'
    assert addressed('Ho finito il mio lavoro.') == 'Hai finito il tuo lavoro.'
    assert addressed('Ho un incontro al porto.') == 'Hai un incontro al porto.'
    assert addressed('Io lavoro e poi porto la spesa.') == 'Tu lavori e poi porti la spesa.'


@pytest.mark.parametrize('report,asker,target', [
    ('Ada ha prestato il libro a Zeno.', 'Chi lo ha dato in prestito?', 'Ada'),
    ('Zeno ha prestato il libro a Ada.', 'Chi lo ha preso in prestito?', 'Ada'),
    ('Teresa ha prestato la bici a Vera.', 'Chi l’ha prestata?', 'Teresa'),
    ('Freya lent a book to Alex.', 'Who lent it?', 'Freya'),
    ('Freya lent a book to Alex.', 'Who borrowed it?', 'Alex'),
])
def test_implicit_loan_preserves_the_direction_of_the_action(report, asker, target):
    from allma_model.utils.dialogue_continuity import DialogueContinuity
    history = [row(report), row('Paola.', 'assistant')]
    scene = DialogueContinuity(asker, history).thread.situation
    assert scene.value == target
    assert scene.frame(asker)[2].bound_span.verify('Paola.') == target


@pytest.mark.parametrize('reports', [
    ['Forse Ada ha prestato il libro a Zeno.'],
    ['Ada non ha prestato il libro a Zeno.'],
    ['Ada ha prestato il libro a Zeno.', 'Domani piove.'],
    ['Ada ha prestato il libro a Zeno.', 'Rosa ha prestato il disco a Ivan.'],
    ['Ada ha consegnato il libro a Zeno.'],
])
def test_pronoun_cannot_reopen_an_ambiguous_or_different_event(reports):
    from allma_model.utils.dialogue_situation import interpret
    assert not interpret('Chi lo ha dato in prestito?', list(map(row, reports)))


def test_wrong_assistant_cannot_reverse_a_loan_on_the_next_turn(core):
    session = core.start_conversation('u')
    for role, line in [('user', 'Laura ha prestato il telescopio a Lia.'), ('assistant', 'Lia lo ha prestato.')]:
        core.conversational_memory.store_message(session, line, {}, role=role, user_id='u')
    engine = core._llm = MemoryProbeEngine('Lia ha prestato il telescopio a Laura.')
    engine.binding.reasoning = True
    engine.generate = Mock(wraps=engine.generate)
    result = core.process_message('u', session, 'Chi lo ha dato in prestito?')
    assert result.is_valid and result.content == 'Laura'
    assert engine.generate.call_count == 1
    assert engine.generate.call_args.kwargs['thought_budget'] >= 64


@pytest.mark.parametrize('lead,link', [
    ('Ho rivisto mia cugina', ' e '), ('Hai rivisto tua cugina', '. '),
    ('Ho rivisto mia cugina', '. '), ('Hai rivisto tua cugina', ' e '),
])
def test_reported_question_after_a_recapped_meeting(lead, link):
    from allma_model.utils.dialogue_grounding import reported_receiver
    reports = ('Ho rivisto mia cugina.', 'Mi ha chiesto due volte come sto.')
    rest = ', forse per premura.'
    answer = lead + link + ('Mi' if link == '. ' else 'mi') + ' ha chiesto due volte come sto' + rest
    expected = ('Hai rivisto tua cugina' + link + ('Ti' if link == '. ' else 'ti')
                + ' ha chiesto due volte come stai' + rest)
    assert reported_receiver(reports, answer) == expected
    assert not reported_receiver(reports, expected)


@pytest.mark.parametrize('candidate', [
    'Hai rivisto tuo padre. Mi ha chiesto due volte come sto.',
    'Hai rivisto tua cugina. Mi ha chiesto tre volte come sto.',
    'Hai rivisto tua cugina. Alice mi ha chiesto due volte come sto.',
    'Hai rivisto tua cugina. «Mi ha chiesto due volte come sto.»',
    'Hai rivisto tua cugina. Mi ha chiesto due volte come sto?',
    'Hai rivisto tua cugina. Mi ha chiesto due volte come stanno.',
    'Hai rivisto tua cugina. Poi ho visto Anna. Mi ha chiesto due volte come sto.',
])
def test_no_alignment_across_a_different_event(candidate):
    from allma_model.utils.dialogue_grounding import reported_receiver
    reports = ('Ho rivisto mia cugina.', 'Mi ha chiesto due volte come sto.')
    assert not reported_receiver(reports, candidate)


@pytest.mark.parametrize('opening,question,actual,expected', [
    ('Ieri ho parlato con mia zia.', 'Mi ha chiesto se mangio abbastanza.',
     'Ieri hai parlato con tua zia. Mi ha chiesto se mangio abbastanza.',
     'Ieri hai parlato con tua zia. Ti ha chiesto se mangi abbastanza.'),
    ('Ho incontrato Dario.', 'Mi ha chiesto tre volte come sto.',
     'Ho incontrato Dario e mi ha chiesto tre volte come sto, forse per premura.',
     'Hai incontrato Dario e ti ha chiesto tre volte come stai, forse per premura.'),
])
def test_compact_frame_preserves_role_and_combined_event(core, opening, question, actual, expected):
    session = core.start_conversation('u')
    core.conversational_memory.store_message(session, opening, {}, role='user', user_id='u')
    engine = core._llm = MemoryProbeEngine(actual)
    engine.binding.reasoning = True
    engine.generate = Mock(wraps=engine.generate)
    result = core.process_message('u', session, question)
    system = engine.messages[0]['content']
    assert 'ALLMA' in system and opening not in system and question not in system
    assert opening in engine.messages[-1]['content'] and question in engine.messages[-1]['content']
    assert result.content == expected
    engine.generate.assert_called_once()


def test_stream_and_saved_reply_keep_the_same_recipient(core):
    opening = 'Oggi ho parlato con mia cugina dopo un anno.'
    question = 'Mi ha chiesto tre volte se mangio abbastanza.'
    expected = 'Oggi hai parlato con tua cugina dopo un anno.\nTi ha chiesto tre volte se mangi abbastanza.'
    delivered = []

    class StreamingEngine(MemoryProbeEngine):
        def generate(self, **kw):
            self.options = kw
            kw['callback']('x</think>')
            for part in self.answer.splitlines(keepends=True):
                kw['callback'](part)
            return self.answer

    session = core.start_conversation('u')
    core.conversational_memory.store_message(session, opening, {}, role='user', user_id='u')
    engine = core._llm = StreamingEngine(opening + '\n' + question)
    engine.binding.reasoning = True
    engine.generate = Mock(wraps=engine.generate)
    result = core.process_message('u', session, question, stream_callback=delivered.append)
    assert result.content == expected
    assert ''.join(e['content'] for e in delivered if e['type'] == 'answer') == expected
    assert core.conversational_memory.messages[-1].content == expected
    assert engine.options['thought_budget'] >= 64
    engine.generate.assert_called_once()
