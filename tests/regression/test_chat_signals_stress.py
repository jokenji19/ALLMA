from itertools import product
from types import SimpleNamespace

import pytest

from allma_model.utils.answer_stream import AnswerStream
from allma_model.utils.chat_signals import emoji_count, read_chat_signals, requested_emoji_count
from allma_model.utils.conversation_reply import questions
from allma_model.utils.dialogue_continuity import DialogueContinuity
from allma_model.utils.dialogue_reasoning import TurnWorkspace
from allma_model.utils.output_contract import requested_sentence_count, sentence_count


# Unicode examples are just symbols here. Conversational intent depends on the
# surrounding words (a skull can be literal, playful or a reaction to a shock).
EMOJI = ('💀', '😭', '🙃', '👍🏽', '👩‍⚕', '🏳‍🌈', '😶‍🌫', '🧑🏻‍🤝‍🧑🏿',
         '🇧🇷', '❤️‍🔥', '1️⃣', '\U0001f6d9')
FORMATS = ('{}', '**{}**', '***{}***', '~~{}~~', '\u2067{}\u2069', '{}\u200f')
PREFIXES = ('Grazie.', '¡Gracias!', 'تمام؟', '終わった。', '完成了。', 'हो गया।')
QUESTION_CUES = ('??', '¿?', '？！', '؟؟', '⁉', '⁉️', '❓', '❔')


def test_emoji_pairs_across_chat_markup_punctuation_and_scripts():
    # 5,184 deterministic combinations, with expectations independent of parsing.
    for first, second, formatting, prefix in product(EMOJI, EMOJI, FORMATS, PREFIXES):
        pair = formatting.format(first) + ' ' + second
        assert emoji_count(pair) == 2, pair
        assert read_chat_signals(pair).reaction == 'expressive', pair
        assert sentence_count(prefix + ' ' + pair) == 1, (prefix, pair)


def test_mixed_question_and_emoji_keep_question_intent():
    for question, symbol, formatting in product(QUESTION_CUES, EMOJI, FORMATS):
        sample = question + ' ' + formatting.format(symbol)
        signals = read_chat_signals(sample)
        assert signals.graphic and signals.reaction == 'question_marks', sample


@pytest.mark.parametrize('text, count, reaction', [
    ('👁‍🗨', 1, 'expressive'), ('🧔🏻‍♂', 1, 'expressive'), ('🏻', 1, 'expressive'),
    ('🇿🇿', 0, ''), ('🇿🇺🇸', 0, ''), ('🇿🇿🇺🇸', 1, ''),
    ('😀‍🔥', 2, ''), ('©', 0, ''), ('©️', 1, 'expressive'), ('☠', 0, ''),
    ('✈︎', 0, ''), ('⭐︎', 0, ''), ('✈️', 1, 'expressive'),
    (':)))', 0, 'expressive'), ('xD', 0, 'expressive'), ('( ^_^ )', 0, ''),
    ('ㅋㅋㅋ', 0, 'expressive'), ('哈哈哈', 0, 'expressive'),
    (':joy:', 0, 'expressive'), (':unrecognized_plugin:', 0, ''),
])
def test_emoji_vs_fallbacks_and_legacy_emoticons(text, count, reaction):
    assert emoji_count(text) == count
    assert read_chat_signals(text).reaction == reaction


@pytest.mark.parametrize('text, graphic', [
    ('окей)))', True), ('Функция ((x))', False), ('แล้ว 555', True),
    ('แล้ว 5550', False), ('555', False), ('ID 555', False),
    ('やったwww', True), ('www.example.org', False),
    ('`哈哈哈 😭`', False), ('> 💀💀', False), ('~~~\n😅!!\n~~~', False),
    ('«😂😂»', False), ('《笑哭😭》', False), ('https://example.org/👍', False),
])
def test_local_chat_cues_remain_weak_and_technical_text_remains_literal(text, graphic):
    signals = read_chat_signals(text)
    assert signals.graphic == graphic
    assert not signals.reaction


@pytest.mark.parametrize('text, count', [
    ('Rispondi con due emoji.', 2), ('Answer with exactly three emojis.', 3),
    ('Escribe con dos emojis.', 2), ('Réponds avec deux emojis.', 2),
    ('Antworte mit zwei Emojis.', 2), ('Responda com duas emojis.', 2),
    ('请加三个表情符号。', 3), ('絵文字を三つ。', 3), ('Non usare emoji.', 0),
    ('Rispondi con un emoji, anzi senza emoji.', 0),
    ('Rispondi senza emoji. Anzi, con due emoji.', 2),
    ('Rispondi con un’emoji o due.', None), ('Rispondi con un’emoji — o senza.', None),
    ('Rispondi al massimo con un’emoji.', None), ('Answer with one emoji or more.', None),
    ('Réponds avec au plus une emoji.', None), ('Não responda com uma emoji.', None),
    ('Sto scrivendo con un’emoji nel forum.', None),
    ('Traduci ‘Rispondi con due emoji’.', None), ('《请加三个表情符号》', None),
    ('Esamina questo esempio: `Rispondi senza emoji`.', None),
])
def test_exact_emoji_constraints_and_similar_non_commands(text, count):
    assert requested_emoji_count(text) == count


@pytest.mark.parametrize('text', [
    'Escribe en dos frases como máximo.', '请写两句话以内。',
    'Rispondi in ' + '9' * 5000 + ' frasi.',
])
def test_bounded_or_invalid_sentence_limits_do_not_become_exact(text):
    assert requested_sentence_count(text) is None


@pytest.mark.parametrize('text, count, quoted_questions', [
    ('Penso… 🙂 Poi ho finito.', 2, ()),
    ('Beh... ci sei?', 1, ('Beh... ci sei?',)),
    ('`a ? b`?', 1, ('`a ? b`?',)),
    ('Sì!No.', 2, ()),
    ('Completo‼️ 次に進もう。', 2, ()),
    ('?? 😊', 0, ()),
    ('Esci? ☕ o tè?', 2, ('Esci?', '☕ o tè?')),
    ('Versione 3.14.2. Usala! 😅', 2, ()),
    ('Vedi https://example.org/?q=a. Chiudi qui.', 2, ()),
])
def test_boundaries_with_emoji_links_quotes_and_code(text, count, quoted_questions):
    assert sentence_count(text) == count
    assert questions(text) == quoted_questions


def test_token_boundaries_do_not_stream_inline_code_as_a_question():
    text = 'Usa `a ? b` come esempio. 続けよう‼️ 次は簡単。👩🏽‍💻'
    for split in range(len(text) + 1):
        events = []
        stream = AnswerStream('Mostra un esempio', events.append)
        stream.feed(text[:split])
        stream.feed(text[split:])
        stream.feed('', final=True)
        emitted = [event['content'] for event in events]
        assert ''.join(emitted) == text
        assert not any(chunk.endswith(('`a ?', '‼')) for chunk in emitted)


def test_question_with_emoji_does_not_answer_an_existing_choice():
    history = [SimpleNamespace(role='user', content='Vorrei uno spuntino.', metadata={}),
               SimpleNamespace(role='assistant', content='Preferisci la mela o la pera?', metadata={})]
    state = DialogueContinuity('?? 😊', history)
    assert state.question_task is None
    workspace = TurnWorkspace.build('?? 😊', state, history)
    assert workspace.purpose == 'reaction' and workspace.hold_delivery
    assert workspace.preceding_questions == ('Preferisci la mela o la pera?',)


def test_long_text_keeps_its_sentence_after_a_punctuation_run():
    assert sentence_count('Rispondo' + '!' * 8000 + 'Subito.') == 2
