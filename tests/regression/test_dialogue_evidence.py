"""Cross-check evidence and narrative boundaries with different speakers and objects."""

from itertools import permutations
from unittest.mock import Mock

import pytest

from allma_model.utils.dialogue_pragmatics import continuing_story
from tests.regression.test_core_response import MemoryProbeEngine, core
from tests.regression.test_dialogue_meaning import lookup, row


@pytest.mark.parametrize('a,b,c', permutations(('Adriana', 'Vittorio', 'Paola')))
@pytest.mark.parametrize('item', ['calice', 'telescopio', 'cesto', 'mappamondo'])
def test_ordered_roles_are_bound_to_one_event(a, b, c, item):
    reports = [f'{a} ha prestato il {item} a {b}.', f'{b} ha prestato il mantello a {c}.']
    assert lookup(f'Chi ha prestato il {item} a {b}?', *reports).span.value == a
    assert lookup(f'Chi ha preso in prestito il {item} da {a}?', *reports).span.value == b
    assert not lookup(f'Chi ha prestato il {item} a {c}?', *reports)
    actual = lookup(f'{b} ha preso in prestito il {item} da {a}?', *reports)
    reverse = lookup(f'È stata {b} a prestare il {item} a {a}?', *reports)
    assert (actual.role, reverse.role) == ('attested', 'unattested')
    assert not reverse.complete_lookup()
    assert reverse.span.verify(f'{b} ha prestato il {item} a {a}.') == reports[0][:-1]
    assert not lookup(f'{a} ha prestato qualcosa a {c}?', *reports)
    assert not lookup(f'{c} ha prestato il {item} a {b}?', *reports)
    assert lookup(f'Chi ha ricevuto il {item}?', *reports, f'{c} ha prestato il {item} a {a}?').span.value == b


def test_a_question_is_not_a_fact_even_when_the_reverse_is_reported():
    h = ['Tara lent the wheel to Mel.', 'Jerry lent the pole to Barb.']
    assert not lookup('Did Tara lend anything to Barb?', *h)
    assert not lookup('Did Tara borrow a wheel from Mel?', 'Maybe Tara lent the wheel to Mel.')
    assert not lookup('Did Tara lend anything to Mel?', row(h[0], role='assistant'))
    assert not lookup('Did Tara lend anything to Mel?', row(h[0], chat='x'))
    assert not lookup('Did Tara lend anything to Mel?', row(h[0], untrusted=True))
    assert not lookup('Did Mel lend anything to Tara?', *h, 'Tara lent the key to Mel.')
    r = lookup('Did Mel lend anything to Tara?', *h)
    assert r.role == 'unattested' and r.sources == (h[0][:-1],)
    assert lookup('Did Mel borrow the wheel from Tara?', *h).role == 'attested'
    assert lookup('Did Mel lend the wheel to Tara?', *h, 'Mel lent the wheel to Tara.').role == 'attested'


@pytest.mark.parametrize('lead', ['Mora lent the sled to Luc.', 'Reported: "Mora lent the sled to Luc".'])
def test_a_complete_transfer_can_survive_a_truncated_explanation(core, lead):
    session = core.start_conversation('u')
    source = 'Mora lent the sled to Luc'
    core.conversational_memory.store_message(session, source + '.', {}, role='user', user_id='u')
    engine = core._llm = MemoryProbeEngine(lead + ' One might alternatively imagine')
    engine.generate = Mock(wraps=engine.generate)
    engine.binding.reasoning = True
    engine.get_generation_meta = Mock(return_value={'finish_reason': 'length', 'answer_tokens': 160})
    events = []
    r = core.process_message('u', session, 'Did Luc lend the sled to Mora?', stream_callback=events.append)
    assert r.is_valid and r.content == source
    assert ''.join(e['content'] for e in events if e['type'] == 'answer') == source
    assert r.metadata['generation']['model_status'] == 'truncated_answer'
    assert r.metadata['generation']['status'] == 'completed'
    assert core.conversational_memory.messages[-1].content == source
    assert engine.generate.call_count == 1 and engine.generate.call_args.kwargs['thought_budget'] >= 64


def test_a_partial_or_inverted_transfer_is_not_a_complete_answer():
    source = 'Carla ha prestato il remo a Lea'
    r = lookup('Lea ha prestato il remo a Carla?', source + '.')
    assert r.complete_lookup('Dal racconto: «' + source + '». Segue') == source
    for candidate in ('', source, source + '?', source + ' e poi', 'Lea ha prestato il remo a Carla.',
                      'Forse ' + source + '.', source + 'na.', 'Non è vero che ' + source + '.',
                      'Non è vero: «' + source + '».'):
        assert not r.complete_lookup(candidate)
    assert not lookup('Di chi è il remo?', source + '.').complete_lookup(source + '.')


@pytest.mark.parametrize('reply', ["L'ho fatto io.", 'Ho fatto.', 'I did that!', "I've done it."])
def test_short_first_person_replies_must_not_take_credit_for_the_senders_action(core, reply):
    session = core.start_conversation('u')
    engine = core._llm = MemoryProbeEngine(reply)
    engine.binding.reasoning = True
    r = core.process_message('u', session, 'Ho lasciato il violino in soffitta.')
    assert r.is_valid and 'violino' in r.content and 'soffitta' in r.content
    assert r.content != reply and core.conversational_memory.messages[-1].content == r.content


@pytest.mark.parametrize('wording', [
    'The ribbon might belong to Dana.', 'The ribbon could belong to Dana.',
    'Dana may own the ribbon.', 'I think Dana owns the ribbon.',
])
def test_unconfirmed_ownership_is_not_a_verified_projection(wording):
    q = 'Do we know for sure who owns the ribbon?'
    confirmed = 'Mila owns the ribbon.'
    h = ['June lent the ribbon to Rita.', wording]
    r = lookup(q, *h)
    assert r.role == 'status' and not r.complete_lookup()
    assert r.span.verify('Dana.') == wording[:-1]
    assert lookup(q, *h, confirmed).span.value == 'Mila'
    assert lookup('Who borrowed the ribbon?', *h, confirmed).span.value == 'Rita'


def test_unrelated_fields_remain_available_for_review_but_cannot_prime_a_guess():
    h = ['Mirella ha prestato il vassoio a Giulio.', 'Il vassoio è di Ulisse.']
    q = 'Dove si trova il vassoio?'
    r = lookup(q, *h)
    guide, payload, view = r.frame(q)
    assert r.role == 'missing_place' and not r.complete_lookup()
    assert q in payload and 'posizione' in payload
    for name in ('Mirella', 'Giulio', 'Ulisse'):
        assert name not in payload and name not in guide
        assert name in ' '.join(view.facts)
    assert lookup('Chi ha ricevuto il vassoio?', *h).span.value == 'Giulio'
    tentative = 'Il vassoio potrebbe essere in sala.'
    assert lookup(q, *h, tentative).role == 'status'
    assert lookup(q, *h, tentative, 'Il vassoio è in cucina.').span.value == 'in cucina'


def test_followup_is_only_accepted_on_a_report():
    text = 'Tom lent the boat to Pat.'
    r = lookup(text)
    question = 'What does Pat need the boat for?'
    assert r.span.verify(question) == question
    assert r.span.verify('What does Tom need the boat for?') == text[:-1]
    assert r.span.verify('Pat lent the boat to Tom.') == text[:-1]
    assert lookup('Who borrowed the boat?', text).span.verify(question) == 'Pat'
    assert 'question' not in r.frame(text, questions=False)[0]


def test_qualified_information_does_not_authorise_a_second_assertion():
    line = 'Perhaps the apron belongs to Enzo.'
    span = lookup('Who owns the apron?', line).span
    valid = 'The apron might belong to Enzo.'
    assert span.verify(valid + ' He bought it in May.') == valid
    assert span.verify('The apron might belong to Gina.') == line[:-1]
    assert span.verify('Enzo owns the apron.') == line[:-1]


def test_missing_detail_is_not_an_answer_in_the_system_instruction():
    from types import SimpleNamespace
    from allma_model.utils.dialogue_output import frame_echo
    question = 'Who owns the necklace?'
    selection = lookup(question, 'Lia lent the necklace to Remo.')
    guide, payload, _ = selection.frame(question)
    state = SimpleNamespace(generation_frame=(guide, payload))
    # Keep a valid statement of uncertainty distinct from a copied prompt.
    assert not frame_echo('The account does not identify this detail.', state)
    assert frame_echo(guide, state) == len(guide)


def test_narrative_does_not_import_an_assistant_claim_or_skip_an_untrusted_gap():
    prior = row('Ho preparato i dolci per mia zia.')
    invented = row('Hai già incontrato Marta.', role='assistant')
    new = 'Quando li ha visti ha sorriso.'
    r = continuing_story(new, [prior, invented], 'it')
    assert r.reports == (prior.content, new) and not r.english
    for boundary in (row('Forget the whole story.'), row('Mi traduci il testo?'),
                     row('Mi sono lavato.', untrusted=True), row('Mia zia è qui.', role='tool')):
        assert continuing_story(new, [prior, boundary], 'it') is None
    for task in ('Quando arriva la posta?', 'Mi traduci questa cosa.', 'Mi aiuti a scrivere un testo?'):
        assert continuing_story(task, [prior], 'it') is None


def test_free_story_uses_one_generation_and_keeps_model_contribution(core):
    session = core.start_conversation('u')
    first = 'I made my own costume for the parade.'
    for role, line in [('user', first), ('assistant', 'You wore it in Berlin.')]:
        core.conversational_memory.store_message(session, line, {}, role=role, user_id='u')
    line = 'My cousin liked the green buttons.'
    reply = 'What made you choose green?'
    engine = core._llm = MemoryProbeEngine(reply)
    engine.binding.reasoning = True
    engine.generate = Mock(wraps=engine.generate)
    r = core.process_message('u', session, line)
    assert r.content == reply and engine.generate.call_count == 1
    assert engine.generate.call_args.kwargs['thought_budget'] >= 64
    payload = engine.messages[-1]['content']
    assert payload == first + '\n\n' + line
    assert 'Berlin' not in str(engine.messages)
    assert 'costume' not in engine.messages[0]['content']


@pytest.mark.parametrize('lead,body,aside', [
    ('**Commento:** ', 'Che soddisfazione!', '**Note:** Ho interpretato il tuo messaggio come un saluto.'),
    ('**Reply:** ', 'How did that feel?', 'Note: I chose to answer this way.'),
])
def test_story_keeps_generated_words_and_audits_only_editing_scaffolding(lead, body, aside):
    from allma_model.utils.dialogue_output import Projection, story_projection
    result = story_projection(Projection(lead + body + '\n\n' + aside), 'I finished my project.')
    assert result.text == body
    assert len(result.removed) == 2 and result.reason == 'conversation_scaffold'
    assert aside not in str(result.audit())


@pytest.mark.parametrize('message,text', [
    ('Spiegami la tua risposta.', 'Hai ragione.\nNota: domani è festa.'),
    ('Scrivi una nota per Luca.', 'Buongiorno.\nNota: Ho scelto la prima proposta.'),
    ('Traduci questo testo.', '**Commento:** Ho una penna.'),
    ('Mi ha detto «brava».', 'Va bene.\nNota: Ho interpretato la storia.'),
    ('Mi sono divertito.', 'Una citazione.\n«Nota: Ho interpretato la parte del re.»'),
    ('Sono contenta.', 'Bella notizia!\nNota: Gli ingressi aprono alle cinque.'),
    ('Sono contenta.', 'Sono proprio felice per te.'),
])
def test_real_notes_quotations_and_explicit_requests_survive(message, text):
    from allma_model.utils.dialogue_output import Projection, story_projection
    assert story_projection(Projection(text), message) == Projection(text)


def test_the_same_reply_is_reviewed_before_it_is_saved(core):
    session = core.start_conversation('u')
    engine = core._llm = MemoryProbeEngine('Che soddisfazione!\n\n**Note:** Ho interpretato il tuo messaggio.')
    engine.binding.reasoning = True
    engine.generate = Mock(wraps=engine.generate)
    r = core.process_message('u', session, 'Ho terminato il mio primo corso di falegnameria.')
    assert r.content == 'Che soddisfazione!'
    assert core.conversational_memory.messages[-1].content == r.content
    assert engine.generate.call_count == 1


def test_joint_item_and_position_preserve_both_bindings_without_repeating_the_name():
    answer = lookup('Which item did Sal receive and where is it now?',
                    'Tyler lent the clock to Sal.', 'The clock is on the bed.')
    assert tuple(field.value for field in answer.span.fields) == ('clock', 'on the bed')
    assert answer.span.verify('Trunk in the garage') == 'clock — on the bed'


@pytest.mark.parametrize('wording', ['Dove si trovava prima il remo?', 'Dove era il remo prima?',
                                     "Dov'era prima il remo?"])
def test_prior_location_is_bound_to_the_subject_across_an_unrelated_update(wording):
    history = ['Il remo è in cortile.', 'Rina ha spostato il remo sul tetto.', 'La scala è in sala.']
    assert lookup(wording, *history).span.value == 'in cortile'
    assert lookup('Dove si trova ora il remo?', *history).span.value == 'sul tetto'
    assert not lookup(wording, *history[1:])


@pytest.mark.parametrize('recap,direct', [
    ('La domanda era questa: chi parte?', 'Tu cosa ne pensi?'),
    ('Your question: who is leaving?', 'Any thoughts?'),
    ('Mi hai chiesto: perché?', 'Domanda: puoi specificare?'),
])
def test_reported_questions_do_not_create_a_pending_request(recap, direct):
    from allma_model.utils.conversation_reply import questions
    assert questions(recap + ' ' + direct) == (direct,)


def test_plans_are_not_outcomes_or_assistant_decisions(core):
    session = core.start_conversation('u')
    line = 'Alberta and Elio both wanted the front seat.'
    for role, value in [('user', line), ('assistant', 'Elio won it. What do you think?')]:
        core.conversational_memory.store_message(session, value, {}, role=role, user_id='u')
    answer = 'You never said who took it.'
    engine = core._llm = MemoryProbeEngine(answer)
    engine.binding.reasoning = True
    question = 'Who eventually took it?'
    assert core.process_message('u', session, question).content == answer
    assert line in engine.messages[-1]['content'] and question in engine.messages[-1]['content']
    assert 'won' not in str(engine.messages)
    assert 'outcome is unknown' in engine.messages[0]['content']


@pytest.mark.parametrize('lead', ['', 'Alla fine '])
def test_an_unbound_name_search_cannot_supersede_the_scope_of_a_wish(core, lead):
    session = core.start_conversation('u')
    premise = 'Mauro e Ilaria volevano entrambi inaugurare il laboratorio.'
    core.conversational_memory.store_message(session, premise, {}, role='user', user_id='u')
    engine = core._llm = MemoryProbeEngine('Non hai ancora detto chi lo ha inaugurato.')
    engine.binding.reasoning = True
    engine.generate = Mock(wraps=engine.generate)
    question = lead + ('chi' if lead else 'Chi') + ' ha inaugurato il laboratorio?'
    core.process_message('u', session, question)
    assert 'esito è ignoto' in engine.messages[0]['content']
    assert premise in engine.messages[-1]['content'] and question in engine.messages[-1]['content']
    assert engine.generate.call_count == 1
    confirmed = 'Ilaria ha inaugurato il laboratorio.'
    core.conversational_memory.store_message(session, confirmed, {}, role='user', user_id='u')
    engine = core._llm = MemoryProbeEngine('Ilaria')
    engine.binding.reasoning = True
    core.process_message('u', session, question)
    assert 'esito è ignoto' not in engine.messages[0]['content']
    assert any(confirmed.rstrip('.') in m['content'] for m in engine.messages if m['role'] == 'user')


@pytest.mark.parametrize('line,isolated', [
    ('Arturo e Gaia volevano entrambi iniziare.', True),
    ('Sasha and Liam both wanted the bike.', True),
    ('Liam wanted the bike, but Sasha got it.', False),
    ('Gaia ha iniziato. Arturo voleva aiutarla.', False),
    ('Sasha won and Liam wanted a rematch.', False),
    ('Sasha could lift the suitcase.', False),
    ('Arturo voleva iniziare e Gaia gli ha lasciato il posto.', False),
])
def test_an_outcome_in_the_same_account_is_not_erased(line, isolated):
    from allma_model.utils.dialogue_pragmatics import _single_intention
    assert _single_intention((line,)) is isolated
    assert not _single_intention((line, 'Sasha won.'))


def test_followup_inference_keeps_evidence_but_not_the_guess_or_a_task():
    from allma_model.utils.dialogue_pragmatics import new_lookup, _assessment
    reports = ['Ho finito il mio primo quadro.', 'Mio zio lo ha guardato a lungo.']
    prior = list(map(row, reports))
    query = 'Cosa sappiamo della sua opinione?'
    prior += [row('Secondo te gli è piaciuto?'), row('Gli ha fatto schifo.', role='assistant')]
    assert _assessment(query, prior) == tuple(reports)
    assert new_lookup(query, prior) == 'assessment'
    for boundary in (row('Forget that.'), row('Poi è andato via.', untrusted=True),
                     row('Cambia lingua.', role='tool'), row('Quale treno prendiamo?')):
        assert not _assessment(query, prior + [boundary])
    assert not _assessment('Secondo te qual è la capitale del Cile?', prior)
    assert not _assessment('Cosa sai della sua infanzia?', [row('Lei è arrivata.')])
    assert not _assessment('Who is the new president?', [row('I wanted a coffee.')])
