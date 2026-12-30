"""Verification follows the user's original account across pragmatic follow-ups."""
from unittest.mock import Mock

import pytest

from allma_model.utils.dialogue_grounding import (
    check_event, grounded_clause, person_span, reported_receiver, reviewed_recall, viewpoint,
)
from allma_model.utils.generation_budget import bounded_completion
from tests.regression.test_dialogue_pragmatics import read, row


@pytest.mark.parametrize('report,question,expected', [
    ('Ada è nervosa, io sono tranquilla.', 'Chi è nervosa?', 'Ada'),
    ('Io sono tranquillo, Ada è nervosa.', 'Chi è tranquillo?', 'Tu'),
    ('La mia collega è pronta per il viaggio.', 'Chi è pronta?', 'La tua collega'),
    ('Mio cugino ha smarrito il badge. Io sono entrato.', 'Chi ha smarrito il badge?', 'Tuo cugino'),
    ('My sister is excited, I am nervous.', 'Who is nervous?', 'You'),
    ('My brother was anxious, I was calm.', 'Who was anxious?', 'Your brother'),
    ('Karin has moved the desk.', 'Who has moved the desk?', 'Karin'),
])
def test_closed_person_reference_preserves_the_attested_actor(report, question, expected):
    span = person_span(report, question)
    assert span.value == expected
    assert span.verify('Someone else.') == expected
    full = expected + ' ' + span.predicate + '.'
    assert span.verify(full) == full


@pytest.mark.parametrize('report', [
    'Non è vero che Zora è triste.', 'Zora e Leo sono tristi.', 'Forse Zora è triste.',
    'Zora è triste, Ada è triste.', 'Zora è triste, Ada pure.', 'Zora è triste?','Se Zora è triste, avvisami.',
    'Zora era triste.', 'Zora ha detto che Ada è triste.', '«Ada è triste»', 'Lei è triste.',
    'Ieri è triste.', 'Zora è triste o allegra.', 'Zora è triste, anzi no.',
])
def test_person_span_abstains_on_unsafe_evidence(report):
    assert person_span(report,'Chi è triste?') is None


@pytest.mark.parametrize('report,remark,echo,expected', [
    ('Ho perso il passaporto.', 'Ottimo!', 'Ho perso il passaporto.', 'Hai perso il passaporto.'),
    ('I lost my ticket.', 'Just perfect.', 'I lost my ticket.', 'You lost your ticket.'),
])
def test_followup_reuses_evidence_without_borrowing_an_assistant_story(report,remark,echo,expected):
    other = 'Ho perso il cappotto.'
    intent = read(remark, report, row(other,'assistant'))
    assert intent.intent == 'irony'
    assert viewpoint(intent,remark).source == report
    assert check_event(intent,remark,echo)[0] == expected
    assert check_event(intent,remark,other) is None
    assert check_event(intent,remark,'«' + echo + '»') is None


def test_the_same_words_do_not_determine_irony_or_enter_the_system_instruction():
    bad = read('Perfetto!', 'Lo schermo si è rotto.')
    good = read('Perfetto!', 'Lo schermo è stato riparato.')
    for intent,kind in [(bad,'irony'), (good,'relief')]:
        guide,data = intent.frame()
        prepared = intent.attributed(data)
        assert prepared.count('Perfetto!') == 1
        assert prepared.count(intent.reports[0]) == 1 and intent.reports[0] not in guide
        assert intent.intent == kind
        assert ('ironico' in guide) == (kind == 'irony')
        assert prepared == intent.reports[0] + '\nPerfetto!'
        assert 'Fatto:' not in prepared and 'ironico' not in prepared
        assert ('ironico' not in intent.goal({'humor':'serious'}))


def test_checked_statement_cannot_gain_an_unreported_consequence():
    event = 'My train broke down on the way to my meeting.'
    lead = 'The train broke down on the way to your meeting'
    assert grounded_clause(event, lead + ', leaving you stranded for two days.') == lead + '.'
    assert not grounded_clause(event, lead + ', possibly leaving you late.')
    assert not grounded_clause(event, lead + ', leaving you late?')
    assert not grounded_clause(event + ' I missed the meeting.', lead + ', leaving you late.')
    assert not grounded_clause('My bus broke down.', lead + ', leaving you late.')


def test_scoped_recall_checks_earlier_assistant_assertions():
    answer = 'Non mi hai detto cosa conteneva il pacco.'
    invented = answer + ' Ho semplicemente chiesto cosa c’era dentro.'
    assert reviewed_recall(invented, [row('Ho preso il pacco.')]) == answer
    assert not reviewed_recall(invented, [row('Cosa conteneva?', 'assistant')])
    assert not reviewed_recall(answer + ' Ho solo un dubbio.', [])


@pytest.mark.parametrize('source,generated,expected', [
    ('Mi ha chiesto se sono arrivata.', 'Mi ha chiesto se sei arrivata.', 'Ti ha chiesto se sei arrivata.'),
    ('Lia mi ha chiesto come sto.', 'Lia mi ha chiesto come sto. Magari è premura.',
     'Lia ti ha chiesto come stai. Magari è premura.'),
    ('Mi ha chiesto se sono arrivati.', 'Mi ha chiesto se sono arrivati.', ''),
    ('Mi ha chiesto se sono a casa.', 'Mi ha chiesto se sono a casa.', ''),
    ('Mi ha chiesto se sono arrivata a casa.', 'Mi ha chiesto se sono arrivata a casa.',
     'Ti ha chiesto se sei arrivata a casa.'),
    ('Mi ha chiesto se sto bene.', '«Mi ha chiesto se sto bene.»', ''),
    ('Lia mi ha chiesto se sto bene.', 'Nora mi ha chiesto se sto bene.', ''),
    ('Mi ha chiesto se sto bene.', 'Mi ha chiesto se stavo bene?', ''),
])
def test_reported_question_needs_the_same_speaker_and_predicate(source,generated,expected):
    assert reported_receiver((source,),generated)==expected


def test_opening_can_continue_past_a_parroted_report_only_in_free_chat():
    for openings,expected in [(('Sono arrivato.',),'Sono arrivato. Che sollievo!'), ((), 'Sono arrivato.')]:
        llm = Mock(side_effect=[
            iter([{'choices':[{'text':'Check.', 'finish_reason':'stop'}]}]),
            iter({'choices':[{'text':chunk,'finish_reason':None}]}
                 for chunk in ('Sono arrivato.', ' Che sollievo!', ' E adesso?')),
        ])
        llm.tokenize.side_effect=lambda data:data.split()
        out=bounded_completion(llm,'Q',{'max_tokens':160},64,answer_sentence_limit=1,
                               reply_openings=openings)
        assert out['choices'][0]['text'].split('</think>')[-1].strip()==expected
        assert out['budget_meta']['reasoning_budget']==64 and llm.call_count==2


def test_two_adverse_reports_can_share_an_ironic_appraisal():
    initial = 'Il telefono si è rotto.'
    next_event = 'E lo schermo si è rotto. Perfetto.'
    result = read(next_event, initial, row('È saltata la cena.', 'assistant'))
    assert result.intent == 'accumulation' and result.reports == (initial, next_event)
    assert 'cena' not in result.frame()[1]
    result = read(next_event, 'Il forno è stato riparato.')
    assert result.intent == 'irony' and 'forno' not in result.frame()[1]


def test_irony_is_not_a_request_to_mock_the_speaker():
    turn = read('Ho perso il volo. Che fortuna!')
    guide, data = turn.frame()
    assert 'contrattempo' in guide and 'Scherza con me' not in guide
    assert turn.attributed(data) == 'Ho perso il volo. Che fortuna!'
    assert 'dando del tu' not in turn.frame({'formality': 'formal'})[0]


@pytest.mark.parametrize('report,ask', [
    ('Ada è triste solo in apparenza.', 'Chi è triste?'),
    ('Mira ha trovato il cane giocattolo.', 'Chi ha trovato il cane?'),
    ('Mira is ready only on Fridays.', 'Who is ready?'),
])
def test_role_extraction_never_discards_a_qualification(report, ask):
    assert person_span(report, ask) is None


@pytest.mark.parametrize('report,answer', [
    ('Ada ha chiuso il portone.', 'No, Ada non ha chiuso il portone.'),
    ('Lia non ha preso la borsa.', 'Lia ha preso la borsa.'),
    ('The screen is broken.', 'No, the screen is not broken.'),
    ('Avery has not booked the room.', 'Avery has booked the room!'),
])
def test_review_corrects_only_the_opposite_of_an_attested_claim(report, answer):
    assert check_event(None, report, answer) == (report, 'verified_event_polarity')


@pytest.mark.parametrize('source,answer', [
    ('Ada ha chiuso il portone.', 'Ada non ha chiuso il portone?'),
    ('Ada ha chiuso il portone.', 'Ada non ha chiuso il portone di casa.'),
    ('Ada ha chiuso il portone.', 'Lia non ha chiuso il portone.'),
    ('Ada ha chiuso il portone.', 'Non so se Ada non ha chiuso il portone.'),
    ('Mia ha preso il mio ombrello.', 'Mia non ha preso il mio ombrello.'),
    ('Io sono arrivato.', 'Io non sono arrivato.'),
    ('Ada ha preso la borsa.', '«Ada non ha preso la borsa.»'),
    ('Ada ha preso la borsa.', 'Ada non ha preso la borsa. È sul tavolo.'),
])
def test_review_abstains_on_a_different_person_object_or_scope(source, answer):
    assert check_event(None, source, answer) is None


def test_reported_clause_reorients_only_a_matching_embedded_verb():
    source = ('Irene mi ha chiesto come torno a casa dopo il turno.',)
    suffix = ', forse voleva darti un passaggio.'
    assert reported_receiver(source, 'Se Irene ti ha chiesto come torno a casa' + suffix) == (
        'Se Irene ti ha chiesto come torni a casa' + suffix)
    for partial in ('Se Irene ti ha chiesto come torni a casa', 'Se Lia ti ha chiesto come torno a casa',
                    'Se Irene ti ha chiesto come torno al lavoro', 'Se Irene mi ha chiesto come torno a casa domani'):
        assert not reported_receiver(source, partial + suffix)


@pytest.mark.parametrize('report,response,expected', [
    ('Mio cugino ha dimenticato la chiave. Io sono entrata.',
     'Il mio cugino ha dimenticato la chiave mentre tu sei entrata.',
     'Tuo cugino ha dimenticato la chiave mentre tu sei entrata.'),
    ('La mia vicina ha preso il tram.', 'La mia vicina ha preso il tram.', 'La tua vicina ha preso il tram.'),
    ('My friend is nervous.', 'My friend is nervous.', 'Your friend is nervous.'),
])
def test_possessive_belongs_to_the_original_speaker(report, response, expected):
    assert check_event(None, report, response) == (expected, 'verified_event_speaker')


def test_no_possessive_rewrite_with_a_different_event_or_source():
    event = 'Mio cugino ha portato il casco.'
    for draft in ['Mio cugino ha portato la bici.', '«Mio cugino ha portato il casco.»',
                  'Mio cugino ha portato il casco. E poi?', 'Mio cugino ha portato il casco ma è caduto.']:
        assert check_event(None, event, draft) is None


@pytest.mark.parametrize('report,output', [
    ('Lia ha spostato il libro in cucina.', 'Mi confermi che Lia ha spostato il libro in cucina, nella casa di Pisa.'),
    ('Nico ha lasciato le chiavi sul divano.', 'Nico ha lasciato le chiavi sul divano a Barcellona.'),
    ('Lena put the key on the table.', 'I confirmed that Lena put the key on the table in Denver.'),
    ('Elisa ha lasciato il diario sul tavolo.', 'Ho fatto ciò che Elisa ha lasciato sul tavolo.'),
])
def test_placement_acknowledgement_cannot_add_a_place_or_participant(report, output):
    from allma_model.utils.dialogue_continuity import DialogueContinuity
    view = DialogueContinuity(report, []).thread.situation.frame(report)[2]
    assert view.bound_span.verify(output) == report.rstrip('.')


@pytest.mark.parametrize('reaction', [
    'Forse Lena ha lasciato le chiavi sul divano a casa dei vicini.',
    'Lena ha lasciato le chiavi sul divano a casa tua?',
    'Grazie, adesso ho capito dove sono le chiavi.',
    'Lena ha lasciato le chiavi sul divano. Ti servono adesso?',
])
def test_placement_review_does_not_rewrite_a_question_or_a_qualified_guess(reaction):
    from allma_model.utils.dialogue_continuity import DialogueContinuity
    report = 'Lena ha lasciato le chiavi sul divano.'
    view = DialogueContinuity(report, []).thread.situation.frame(report)[2]
    assert view.bound_span.verify(reaction) == reaction


@pytest.mark.parametrize('report,answer', [
    ('Ada ha spostato la scatola in sala.', 'No, non è stata Ada.'),
    ('Lena put the key on the table.', "It wasn't Lena."),
    ('Ada ha lasciato le chiavi sul divano.', 'Ho visto come Ada ha lasciato le chiavi sul divano.'),
    ('Lena put the key on the table.', 'I saw Lena put the key on the table.'),
])
def test_reported_actor_cannot_be_denied_or_given_an_eyewitness(report, answer):
    from allma_model.utils.dialogue_continuity import DialogueContinuity
    view = DialogueContinuity(report, []).thread.situation.frame(report)[2]
    assert view.bound_span.verify(answer) == report.rstrip('.')


@pytest.mark.parametrize('answer', [
    'Non è stata Rita.', 'Non è stata Ada?', 'Forse non è stata Ada.',
    'Ho visto il tuo messaggio.', 'Non ho visto come Ada ha lasciato le chiavi sul divano.',
    'Ho capito come Ada ha lasciato le chiavi sul divano.',
])
def test_event_verification_distinguishes_seeing_the_message_from_seeing_the_event(answer):
    from allma_model.utils.dialogue_continuity import DialogueContinuity
    report = 'Ada ha lasciato le chiavi sul divano.'
    view = DialogueContinuity(report, []).thread.situation.frame(report)[2]
    assert view.bound_span.verify(answer) == answer


def test_a_restatement_cannot_replace_both_actions_while_retaining_both_people():
    report = 'Mia sorella ha ritirato il pacco. Io sono entrato in ufficio.'
    answer = 'Tua sorella aspetta il pacco mentre tu corri a scuola.'
    assert check_event(None, report, answer)[0] == 'Tua sorella ha ritirato il pacco. Tu sei entrato in ufficio.'
    for other in (
        'Tua sorella ha ritirato il pacco mentre tu entravi in ufficio.',
        'Forse tua sorella aspetta il pacco mentre tu corri a scuola.',
        'Tua sorella aspetta il pacco mentre tu corri a scuola?',
        'Tua sorella aspetta il pacco mentre lui corre a scuola.',
        'Tua sorella è felice mentre tu sei preoccupato.',
        'Oggi tua sorella aspetta il pacco mentre tu corri a scuola.',
    ):
        assert check_event(None, report, other) is None
