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
    assert first in payload and line in payload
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
