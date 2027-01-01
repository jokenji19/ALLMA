"""Free conversation uses attributed evidence without generating a second reply."""
from unittest.mock import Mock

import pytest

from allma_model.utils.conversation_thread import ConversationThread, chat_focus
from allma_model.utils.dialogue_grounding import Account
from allma_model.utils.dialogue_continuity import DialogueContinuity
from allma_model.utils.dialogue_pragmatics import continuing_story, local_dialogue_route
from tests.regression.test_core_response import MemoryProbeEngine, core
from tests.regression.test_dialogue_meaning import row


@pytest.mark.parametrize('lang,lines', [
    ('it', ('Ho preso i biglietti per mia sorella.', 'Era la sua prima volta.',
            'Poi hanno aperto le porte.', 'Lei ha fatto un salto.', 'Non so se fosse paura.')),
    ('en', ('My grandfather carved a tiny fox.', 'The tail was crooked.',
            'He hid it in a drawer.', 'Then he gave it away.', 'She still has it.')),
])
def test_fragments_bridge_to_the_narrator_only(lang, lines):
    history = [item for line in lines[:-1] for item in (row(line), row('Guido invented it.', 'assistant'))]
    r = continuing_story(lines[-1], history, lang)
    assert r.reports == lines and r.english == (lang == 'en')
    guide, payload = r.frame()
    assert 'Guido' not in guide + payload
    before, live = payload.split('\n\n')
    assert live.endswith('\n' + lines[-1]) and all(line in before for line in lines[:-1])
    assert lines[-1] not in before and lines[0] not in live
    assert all(line not in guide for line in lines)


@pytest.mark.parametrize('gap', [
    row('Dimentica quello che ho detto.'), row('I found the book.'),
    row('La prossima volta?', 'tool'), row('Poi è arrivata.', status='revoked'),
    row('Poi è arrivata.', synthetic=True), row('Lei ha aperto.', source='weather_data'),
    row('Poi è arrivata.', delivery_state='pending'), row('Poi è arrivata.', user_id='other'),
    row('Lei dice «ho visto tutto».'), row('Poi ho cambiato argomento?'),
    row('Mi scrivi una poesia.'), row('Calcola il tempo rimasto.'),
])
def test_no_bridge_across_a_boundary(gap):
    assert continuing_story('Lui non era solo.', [row('Ho portato i fiori.'), gap], 'it') is None


@pytest.mark.parametrize('key', [{'owner': 'other'}, {'chat': 'other'}])
def test_no_scope_mixing(key):
    prior = [row('Ho regalato un disco.', **key), row('Poi si è messo a suonare.')]
    assert continuing_story('Era una melodia lenta.', prior, 'it') is None


def test_articles_do_not_become_a_speaker_or_change_language():
    assert continuing_story('Poi sono andati via.', [row('I lampioni sono spenti.')], 'it') is None
    assert continuing_story('Then they went home.', [row('I robot si sono spenti.')], 'en') is None
    lines = ('Ho piegato i tovaglioli.', 'Poi li ho messi via.')
    assert not continuing_story(lines[1], [row(lines[0])], 'it').english


def test_new_action_breaks_the_link_even_on_the_following_turn():
    old, new = 'Ho montato un tavolo.', 'Ho adottato un cucciolo.'
    assert continuing_story(new, [row(old)], 'it') is None
    next_line = 'Poi si è addormentato.'
    assert continuing_story(next_line, [row(old), row(new)], 'it').reports == (new, next_line)


def test_review_corrects_only_attested_claims_preserving_generated_reaction():
    past, now = 'I missed the last bus.', 'My cousin walked home with me.'
    reading = continuing_story(now, [row(past)], 'en')
    account = Account.select(reading, now, True)
    assert account.align(past + ' Was it far?') == 'You missed the last bus. Was it far?'
    for reply in ('I missed the last bus too.', 'I missed a train.', 'You said “I missed the last bus.”'):
        assert account.align(reply) == reply
    reading = continuing_story('Poi è tornata a casa.', [row('Ho visto mia zia.')], 'it')
    account = Account.select(reading, reading.reports[-1], False)
    assert account.align('Chissà come sta mia zia.') == 'Chissà come sta tua zia.'
    for reply in ('Mi ha detto «mia zia».', 'Se fosse mia zia.', 'Mi incuriosisce mia cugina.'):
        assert account.align(reply) == reply


def test_completion_is_distinct_from_a_deadline():
    def focus(text):
        return chat_focus(ConversationThread.read(text, []), text, [])
    assert focus('Ho appena aggiustato il cancello.') == 'story'
    assert focus('Ho appena dieci minuti per arrivare.') == 'need'
    assert focus('Ho appena finito e devo uscire tra dieci minuti.') == 'need'


def test_first_report_and_followup_share_a_single_generation_per_turn(core):
    session = core.start_conversation('u')
    for line, reply in [('My neighbor painted a mural.', 'What colors did they use?'),
                        ('He chose a deep blue.', 'That must stand out!')]:
        engine = core._llm = MemoryProbeEngine(reply)
        engine.binding.reasoning = True
        engine.generate = Mock(wraps=engine.generate)
        saved = core.process_message('u', session, line)
        assert saved.content == reply and engine.generate.call_count == 1
        assert engine.generate.call_args.kwargs['thought_budget'] >= 64
        assert engine.messages[-1]['content'].endswith(line)
    assert 'mural' in engine.messages[-1]['content']


def test_host_selection_needs_a_trusted_narrative_and_no_second_task():
    line = 'Lei ha scelto un altro colore.'
    past = row('Ho accompagnato mia sorella dal pittore.')
    assert local_dialogue_route(line, [past], narrative=True)
    assert not local_dialogue_route(line, [past])
    assert not local_dialogue_route(line, [row(past.content, revoked=True)], narrative=True)
    assert not local_dialogue_route(line, [past], narrative=True, language='fr')
    for msg in ('Lei ha cambiato idea. Chiama Marco.', 'Poi cerca i miei documenti.',
                'Lei ha scelto il blu, scrivi una mail.', 'Poi ricordami di uscire.',
                'Poi dammi un consiglio.', 'Poi mi fai un riassunto?', 'Then send my invitation.'):
        assert not local_dialogue_route(msg, [past], narrative=True)


def test_short_answers_and_compound_questions_still_get_their_question():
    past = row('Ho preso una bicicletta per mio nipote.')
    for question, reply in [('Quando gliela dai?', 'Domani mattina.'),
                            ('Quale modello? Chi ha scelto il colore?', 'Lui ha scelto il colore.')]:
        turn = DialogueContinuity(reply, [past, row(question, 'assistant')])
        assert turn.question_task is not None


def test_subject_pronoun_is_not_by_itself_a_request_for_identification():
    history = [row('Ho comprato un quadro per mia sorella.')]
    for line, expected in [('Lei ha scelto la cornice.', 'story'), ('E lei?', 'reference'),
                           ('Lei ha scelto cosa', 'reference'), ('Lei ha scelto la cornice?', 'reference')]:
        assert chat_focus(ConversationThread.read(line, history), line, history) == expected


def test_recently_completed_event_can_only_be_reoriented_on_a_complete_match():
    start = 'Ho appena ricevuto la lettera.'
    end = 'Era di mia nonna.'
    story = continuing_story(end, [row(start)], 'it')
    a = Account.select(story, end, False)
    assert a.align(start + ' Come stai?') == 'Hai appena ricevuto la lettera. Come stai?'
    assert a.align('Ho appena ricevuto la lettera di Paolo.') == 'Ho appena ricevuto la lettera di Paolo.'


def test_multiple_event_echoes_only_change_the_attested_speaker():
    first = 'Ho portato a mia cugina la tazza che cercava.'
    second = 'L’ho comprata alla fiera.'
    latest = 'Lei ha sorriso appena.'
    r = continuing_story(latest, [row(first), row(second)], 'it')
    a = Account.select(r, latest, False)
    reaction = 'È stato difficile trovarla?'
    assert a.align(f'{first} {second} {reaction}') == (
        'Hai portato a tua cugina la tazza che cercava. L’hai comprata alla fiera. ' + reaction)
    for different in ('L’ho comprata alla fiera di Verona.', 'Non l’ho comprata alla fiera.',
                      '«L’ho comprata alla fiera.»', 'Io invece ho comprato una tazza.'):
        assert a.align(different) == different


def test_no_ownership_inferred_from_an_adjective_or_a_similar_noun():
    first, last = 'I made my first sculpture.', 'It was made of clay.'
    r = continuing_story(last, [row(first)], 'en')
    a = Account.select(r, last, True)
    assert a.align('My first question is about the clay.') == 'My first question is about the clay.'
    assert a.align(first) == 'You made your first sculpture.'


def test_story_and_explicit_question_keep_the_same_evidence_boundary():
    from allma_model.utils.dialogue_pragmatics import Reading
    facts = ('My friend gave me a jar.', 'It had a red lid.')
    query = 'What do we know about her feelings?'
    reading = Reading('assessment', 'Answer directly.', facts, True, question=query)
    instruction, data = reading.frame()
    before, last = data.split('\n\n')
    assert all(fact in before and fact not in instruction for fact in facts)
    assert last.endswith('\n' + query) and query not in before
    assert query not in instruction
