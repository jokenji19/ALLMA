from types import SimpleNamespace

import pytest

from allma_model.utils.answer_stream import AnswerStream
from allma_model.utils.chat_signals import emoji_count, read_chat_signals, requested_emoji_count
from allma_model.utils.conversation_reply import questions
from allma_model.utils.dialogue_continuity import DialogueContinuity
from allma_model.utils.dialogue_reasoning import TurnWorkspace
from allma_model.utils.output_contract import requested_sentence_count, sentence_count


@pytest.mark.parametrize('text', [
    '👍🏽', '👩🏽‍💻', '🧑‍🧑‍🧒', '❤️‍🔥', '❤', '🫩', '🫪', '🧑🏻‍🤝‍🧑🏿',
    '1️⃣', '🇧🇷', '🏴\U000e0067\U000e0062\U000e0073\U000e0063\U000e0074\U000e007f',
    '（笑）', '¯\\_(ツ)_/¯', 'T_T', ':-)', '😊 🎉',
])
def test_whole_unicode_emoji_and_emoticons_are_usable_as_reactions(text):
    signals = read_chat_signals(text)
    assert signals.graphic and signals.reaction == 'expressive'
    assert 'non confermano fatti' in signals.interpretation()
    assert sentence_count(f'Ho finito. {text}') == 1


def test_emoji_count_keeps_joined_sequences_and_flags_whole():
    assert emoji_count('👩🏽‍💻 1️⃣ ❤️‍🔥 🇧🇷 1 ©') == 4


@pytest.mark.parametrize('text, sentences, emoji', [
    ('Rispondi in una frase, con un’emoji alla fine.', 1, 1),
    ('¿Puedes felicitarme? Una frase y un emoji, por favor.', 1, 1),
    ('太好了！请用中文写两句简短的祝贺话，加一个表情符号。', 2, 1),
    ('Rispondi senza emoji.', None, 0),
    ('Mi hai risposto senza emoji.', None, None),
    ('Perché un testo con un emoji è ambiguo?', None, None),
    ('Traduci «Rispondi senza emoji».', None, None),
    ('No escribas todo en una frase.', None, None),
    ('不要写两句。', None, None),
])
def test_explicit_multilingual_format_is_distinct_from_an_emoji_mention(text, sentences, emoji):
    assert requested_sentence_count(text) == sentences
    assert requested_emoji_count(text) == emoji


@pytest.mark.parametrize('text', [
    '1', 'Marchio™', '3.14', 'def f():\n  return 1', '⭐︎', 'Il simbolo «😂»',
    '「😅！」', '`x = "😊!!!"`', '```txt\n?! 🎉\n```', '> 🎉',
    'https://example.org/?x=😊', 'Ok.', 'طيب؟', '¿Vienes?', '真的？',
])
def test_ordinary_punctuation_and_literals_do_not_assign_a_tone(text):
    assert not read_chat_signals(text).interpretation()


@pytest.mark.parametrize('text, expected', [
    ('??', 'question_marks'), ('؟؟', 'question_marks'), ('¿?', 'question_marks'),
    ('？！', 'question_marks'), ('…', 'expressive'), ('...', 'expressive'),
    ('えっ！？', ''), ('تمام…', ''), ('bueno... no sé', ''), ('Meinst du das?!', ''),
])
def test_expressive_punctuation_preserves_the_difference_between_content_and_reaction(text, expected):
    signals = read_chat_signals(text)
    assert signals.punctuation and signals.reaction == expected


@pytest.mark.parametrize('text, count, expected_questions', [
    ('Ottima notizia. 🎉', 1, ()),
    ('Beh... forse funziona.', 1, ()),
    ('Forse… Poi vediamo.', 2, ()),
    ('Feito! O que você acha? 😊', 2, ('O que você acha?',)),
    ('¿Quieres ver el valor 3.14?!', 1, ('¿Quieres ver el valor 3.14?!',)),
    ('完成了。接下来怎么办？', 2, ('接下来怎么办？',)),
    ('終わった。次はどうする！？', 2, ('次はどうする！？',)),
    ('تمّ. هل تريد مثالًا؟', 2, ('هل تريد مثالًا؟',)),
    ('हो गया। आगे क्या करें?', 2, ('आगे क्या करें?',)),
    ('Visita https://example.org/?id=2', 1, ()),
    ('A dit «Pourquoi?» et attend.', 1, ()),
])
def test_natural_sentence_and_question_boundaries(text, count, expected_questions):
    assert sentence_count(text) == count
    assert questions(text) == expected_questions


def test_emoji_and_punctuation_do_not_collapse_into_the_same_request():
    first = SimpleNamespace(role='user', content='👍🏽', metadata={})
    second = SimpleNamespace(role='assistant', content='Una precisazione è utile.', metadata={})
    history = [first, second]
    reaction = DialogueContinuity('👎🏽', history)
    assert not reaction.same_request
    assert DialogueContinuity(first.content, history).same_request
    assert TurnWorkspace.build('👎🏽', reaction, history).purpose == 'reaction'
    assert TurnWorkspace.build('؟؟', DialogueContinuity('؟؟', history), history).purpose == 'reaction'


def test_reaction_after_withheld_answer_retains_user_report_without_the_failed_draft():
    report = SimpleNamespace(role='user', content='Ho finito il plastico.', metadata={})
    state = DialogueContinuity('👍', [report])
    workspace = TurnWorkspace.build('👍', state, [report])
    assert workspace.purpose == 'reaction' and workspace.hold_delivery
    assert workspace.anchor == report.content
    assert state.chat_signals.commentary('Il tuo messaggio contiene un emoji.')
    assert state.chat_signals.commentary('Il tuo messaggio è stato accettato con soddisfazione.')
    assert not state.chat_signals.commentary('Il plastico è finito, bel lavoro!')
    questions = read_chat_signals('？？')
    assert questions.commentary('La risposta precedente è corretta e completa.')
    assert questions.commentary('Ho capito la tua richiesta: mi chiedi di rispondere a chi ha scritto.')
    assert not questions.commentary('Mi riferivo al plastico che hai appena finito.')


def test_stream_releases_japanese_sentence_before_final_without_splitting_emoji():
    events = []
    stream = AnswerStream('続けて', events.append)
    stream.feed('完了した‼')
    assert not events
    stream.feed('\ufe0f次に進もう。')
    assert events == [{'type': 'answer', 'content': '完了した‼️'}]
    stream.feed('👩🏽‍💻', final=True)
    assert ''.join(event['content'] for event in events) == '完了した‼️次に進もう。👩🏽‍💻'
