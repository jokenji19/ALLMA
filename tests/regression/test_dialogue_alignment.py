"""Role and event invariants at routing, generation and delivery boundaries."""
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from allma_model.utils.dialogue_grounding import Account, reported_receiver
from allma_model.utils.dialogue_pragmatics import local_dialogue_route
from tests.regression.test_core_response import MemoryProbeEngine, core
from tests.regression.test_dialogue_pragmatics import read, row


@pytest.mark.parametrize('lead, message', [
    ('Ho rivisto mia cugina.', 'Mi ha chiesto due volte come sto.'),
    ('Irene mi ha scritto «Io sono nervosa». Io sto bene.', 'Chi si sente nervosa?'),
    ('', 'Mara mi ha chiesto come torno a casa dopo il turno.'),
    ('', 'Dove ti ho detto di aver messo il cappello in questa chat?'),
    ('', 'Lea told me “I feel sad.” I feel calm.'),
    ('', 'Non voglio consigli, volevo solo sfogarmi.'),
])
def test_scoped_conversation_has_its_own_route(lead, message):
    assert local_dialogue_route(message, [row(lead)] if lead else [])


@pytest.mark.parametrize('message', [
    'Ti ricordi cosa ti avevo detto in un’altra chat?',
    'Mi ha chiesto se sto bene. Scrivi una risposta.',
    'Sono triste. Riscrivilo in prima persona.',
    'Non mi hanno scelta. Ordina un taxi.',
    'Irene mi ha chiesto come sto. Cerca i miei appunti.',
    'Irene mi ha chiesto come sto. Hai un consiglio?',
    'Perché lui era così preoccupato?',
    'Chi ha lasciato il libro?', 'Chi è stanca?',
    '«Io sono nervosa»', 'Mara mi ha scritto «Io sono nervosa». No, era Lisa.',
    'Chi è stanca? Perché?',
    'Raccontami ciò che sai su di me.',
])
def test_unknown_source_or_additional_task_keeps_route(message):
    assert not local_dialogue_route(message, [])


@pytest.mark.parametrize('meta', [{'revoked': True}, {'is_valid': False}, {'source': 'document'},
                                  {'synthetic': True}, {'status': 'superseded'}])
def test_routing_cannot_unseal_an_earlier_claim(meta):
    old = row('Ana è preoccupata, io sono tranquilla.')
    new = row(old.content)
    new.metadata.update(meta)
    assert local_dialogue_route('Chi è preoccupata?', [old])
    assert not local_dialogue_route('Chi è preoccupata?', [old, new])
    assert not local_dialogue_route('Chi è preoccupata?', [row(old.content, 'assistant')])


@pytest.mark.parametrize('lead, prompt, raw, expected', [
    ('Ho incontrato mia zia.', 'Mi ha chiesto tre volte come sto.',
     'Tua zia mi ha chiesto come sto, forse per premura.',
     'Tua zia ti ha chiesto come stai, forse per premura.'),
    ('Ho rivisto Stefano.', 'Mi ha chiesto due volte se dormo abbastanza.',
     'Stefano mi ha chiesto se dormo abbastanza.', 'Stefano ti ha chiesto se dormi abbastanza.'),
    ('', 'Eva mi ha chiesto due volte come sto.',
     'Mi ha chiesto come stai. Forse era in pensiero.', 'Ti ha chiesto come stai. Forse era in pensiero.'),
])
def test_only_correct_the_receiver_of_the_same_question(lead, prompt, raw, expected):
    view = read(prompt, *([lead] if lead else []))
    assert view.speaker and view.speaker not in view.frame()[0]
    assert reported_receiver(view.reports, raw, speaker=view.speaker) == expected
    assert not reported_receiver(view.reports, expected, speaker=view.speaker)


@pytest.mark.parametrize('answer', [
    'Ada mi ha chiesto come sto.', 'Rita mi ha chiesto come stanno.',
    'Rita mi ha chiesto quattro volte come sto.', 'Rita mi ha chiesto come sto oggi.',
    'Rita non mi ha chiesto come sto.', 'Rita mi ha chiesto come sto?',
    'Rita ha detto «Mi ha chiesto come sto».', 'Forse Rita mi ha chiesto come sto.',
])
def test_partial_or_divergent_predicates_are_not_rewritten(answer):
    view = read('Mi ha chiesto due volte come sto.', 'Ho rivisto Rita.')
    assert not reported_receiver(view.reports, answer, speaker=view.speaker)


@pytest.mark.parametrize('source, reply, expected', [
    ('Ho sentito mio zio dopo un anno.', 'Ho sentito tuo zio dopo un anno. Come è andata?',
     'Hai sentito tuo zio dopo un anno. Come è andata?'),
    ('I met my colleague.', 'I met your colleague. How was it?', 'You met your colleague. How was it?'),
    ('Mara ha smarrito il portafoglio.', 'Il collega ha smarrito il portafoglio.', 'Mara ha smarrito il portafoglio.'),
    ('Kim has painted the door.', 'Nora has painted the door!', 'Kim has painted the door!'),
])
def test_matching_predicate_does_not_transfer_to_another_actor(source, reply, expected):
    item = Account.select(None, source, source.startswith(('I ', 'Kim ')))
    assert item.align(reply) == expected
    assert item.align(expected) == expected


@pytest.mark.parametrize('draft', [
    'Lara ha smarrito la borsa.', 'Lara non ha smarrito il portafoglio.',
    'Lara ha smarrito il portafoglio?', 'Qualcuno ha smarrito il portafoglio.',
    'Lara ha smarrito il portafoglio in aeroporto.', '«Lara ha smarrito il portafoglio.»',
    'Lara ha smarrito il portafoglio. Lo cerchi?', 'Forse Lara ha smarrito il portafoglio.',
])
def test_entire_event_must_be_supported(draft):
    assert Account.select(None, 'Mara ha smarrito il portafoglio.', False).align(draft) == draft


@pytest.mark.parametrize('source, wrong, aligned', [
    ('Mia zia è felice per il viaggio, io invece sono triste.', 'Tua zia è triste mentre tu sei felice.',
     'Tua zia è felice mentre tu sei triste.'),
    ('Maya is nervous about the flight, I am calm.', 'Maya is calm while you are nervous.',
     'Maya is nervous while you are calm.'),
])
def test_state_scope_preserves_the_original_account(source, wrong, aligned):
    en = ' is ' in source
    view = SimpleNamespace(intent='distinct_feelings', reports=(source,))
    item = Account.select(view, source, en)
    assert item.source == source and len(item.states) == 2
    assert item.align(wrong) == aligned


def test_no_extra_inference_or_rewrite_of_user_history(core):
    session = core.start_conversation('u')
    opening = 'Ho rivisto Viola.'
    message = 'Mi ha chiesto tre volte come sto.'
    core.conversational_memory.store_message(session, opening, {}, role='user', user_id='u')
    core.decision_runtime.route = Mock(side_effect=AssertionError('The current chat holds the evidence'))
    engine = core._llm = MemoryProbeEngine('Viola mi ha chiesto come sto, forse per premura.')
    engine.binding.reasoning = True
    engine.generate = Mock(wraps=engine.generate)
    events = []
    result = core.process_message('u', session, message, stream_callback=events.append)
    assert result.content == 'Viola ti ha chiesto come stai, forse per premura.'
    assert ''.join(e['content'] for e in events if e['type'] == 'answer') == result.content
    assert core.conversational_memory.messages[-1].content == result.content
    assert core.conversational_memory.messages[-2].content == message
    assert 'Viola' not in engine.messages[0]['content']
    assert opening in engine.messages[-1]['content'] and message in engine.messages[-1]['content']
    assert engine.generate.call_args.kwargs['thought_budget'] >= 64
    engine.generate.assert_called_once()
    core.decision_runtime.route.assert_not_called()


def test_reorient_a_partially_correct_quoted_exchange():
    src = 'Giada mi ha scritto «Io sono esausta». Io sto bene.'
    acct = Account.select(None, src, False)
    raw = 'Giada ti ha scritto «Io sono esausta», ma io sto bene.'
    assert acct.align(raw) == 'Giada ti ha scritto «Io sono esausta», ma tu stai bene.'
    for changed in (raw.replace('Giada','Laura'), raw.replace('esausta','tranquilla'), raw.replace('bene','male')):
        assert acct.align(changed) == changed


def test_new_paragraph_does_not_invalidate_a_confirmed_predicate():
    msg = 'Mi ha chiesto se dormo abbastanza.'
    suffix = '\n\nForse ci tiene a te.'
    assert reported_receiver((msg,), msg + suffix) == 'Ti ha chiesto se dormi abbastanza.' + suffix
    assert not reported_receiver((msg,), msg.replace('dormo ', 'dormo\n') + suffix)


def _memory(text, **changes):
    return {'content': text, 'metadata': dict(
        {'source':'user_statement','role':'user','user_id':'u','conversation_id':'old'}, **changes)}


@pytest.mark.parametrize('statement, what, where', [
    ('La mia pinza per tagliare i fili è nel mobile nero.', 'Dove si trova quella che uso per tagliare i fili?', 'nel mobile nero'),
    ('My compass for reading maps is in the cupboard.', 'Where is what I use for reading maps?', 'in the cupboard'),
    ('Il mio tappeto per fare yoga è sul terrazzo.', 'Dov’è quello che uso per fare yoga?', 'sul terrazzo'),
])
def test_archive_keeps_ownership_and_place_separate(statement, what, where):
    from allma_model.utils.dialogue_situation import recalled_position
    record = _memory(statement)
    guide, payload, view = recalled_position(what, [record], 'u', 'now')
    assert view.bound_span.value == where
    assert statement in payload and what in payload and statement not in guide
    assert recalled_position(what, [record, record], 'u', 'now') is None
    assert recalled_position(what, [record], 'u', 'old') is None
    assert recalled_position(what, [record], 'another', 'now') is None
    assert recalled_position(what[:-1] + ' domani?', [record], 'u', 'now') is None


@pytest.mark.parametrize('meta', [{'role':'assistant'}, {'source':'document'}, {'revoked':True},
    {'untrusted':True}, {'synthetic':True}, {'status':'superseded'}, {'user_id':None}, {'conversation_id':None}])
def test_never_bind_an_uncertain_recalled_location(meta):
    from allma_model.utils.dialogue_situation import recalled_position
    record = _memory('La mia pinza per tagliare i fili è nel mobile nero.', **meta)
    assert recalled_position('Dove si trova quella che uso per tagliare i fili?', [record], 'u', 'now') is None


def test_archive_recall_uses_generated_answer_and_only_attested_place(core):
    session = core.start_conversation('u')
    statement = 'Il mio pennello per dipingere le pareti è nel cassetto rosso.'
    core.conversational_memory.store_message(session, statement, {}, role='user', user_id='u')
    engine = core._llm = MemoryProbeEngine('Il mio pennello è nel mobile verde.')
    engine.binding.reasoning = True
    engine.generate = Mock(wraps=engine.generate)
    result = core.process_message('u', core.start_conversation('u'), 'Dove si trova quello che uso per dipingere le pareti?')
    assert result.content == 'nel cassetto rosso'
    assert statement in engine.messages[-1]['content'] and statement not in engine.messages[0]['content']
    assert result.metadata['decision']['action_cycle']['status'] == 'observed'
    assert engine.generate.call_args.kwargs['thought_budget'] >= 64
    engine.generate.assert_called_once()
