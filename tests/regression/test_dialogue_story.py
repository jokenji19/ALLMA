"""Free conversation uses attributed evidence without generating a second reply."""
from unittest.mock import Mock

import pytest

from allma_model.utils.conversation_thread import ConversationThread, chat_focus
from allma_model.utils.dialogue_grounding import Account
from allma_model.utils.dialogue_pragmatics import continuing_story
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
    assert payload.endswith('\n\n' + lines[-1]) and lines[0] in payload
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
    lines = ('Ho piegato i tovaglioli.', 'Poi li ho messi via.')
    assert not continuing_story(lines[1], [row(lines[0])], 'it').english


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
