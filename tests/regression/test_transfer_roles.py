from types import SimpleNamespace
import pytest
from allma_model.utils.conversation_thread import ConversationThread, chat_focus, focus_prompt
from allma_model.utils.transfer_roles import identify


def turn(text, role="user"):
    return SimpleNamespace(content=text, role=role)


@pytest.mark.parametrize("query,expected", [
    ("Chi ha ricevuto il libro alla fine?", "tuo padre"),
    ("E chi lo ha restituito?", "sorella di Enzo"),
    ("A chi ho prestato il libro?", "Enzo"),
])
def test_distinct_roles(query, expected):
    history = [turn("Ho prestato il libro a Enzo, ma sua sorella lo ha restituito a mio padre."),
               turn("Laura lo ha restituito a Pietro.", "assistant"), turn("Chi ha ricevuto il libro?")]
    thread = ConversationThread.read(query, history)
    assert thread.transfer
    act = chat_focus(thread, query, history)
    assert act == "reference"
    _, message = focus_prompt(thread, act, query, history, [])
    assert expected in message and "Laura" not in message


def test_update_and_boundaries():
    report = "I lent my camera to Alice. Leo returned it to Sara."
    query = "Who has the camera now?"
    assert identify(query, [report, "Actually, Tim returned it to Dan."])[0].final == "Dan"
    for other in ["I lost the camera.", "Leo did not return it.", "I changed my mind."]:
        assert not identify(query, [report, other])
    assert not identify(query, ['She said: "' + report + '"'])
    assert not identify("Who has the pencil now?", [report])
    assert not identify(query, ["I lent my camera to Alice."])


@pytest.mark.parametrize("text,expected", [
    ("Fantastic, I missed the interview.", "contrast"),
    ("Great, my browser crashed but I saved my work.", "positive_outcome"),
    ("Ottimo, ho perso il tram.", "contrast"),
    ("Fantastico, sono riuscita a partire in orario.", "positive_outcome"),
    ("Ottimo, non ho perso il tram.", ""),
])
def test_opening_appraisal(text, expected):
    assert ConversationThread.read(text, []).cue == expected


def test_permanent_battery():
    from tools.dialogue_battery import build
    groups, checks = build()
    assert len({(name, key) for name, group in groups.items() for key, _ in group}) == 1000
    assert len(checks) == 408
    for group in groups.values():
        history = []
        for key, text in group:
            thread = ConversationThread.read(text, history)
            act = chat_focus(thread, text, history)
            if act:
                _, detail = focus_prompt(thread, act, text, history, [])
            if key in checks:
                assert act == "reference" and thread.transfer, (key, text)
                expected, others = checks[key]
                assert expected in detail and not any(name in detail.split() for name in others)
            history.extend([turn(text), turn("Unknown", "assistant")])


def test_markdown_emphasized_prompt_echo_is_not_an_answer():
    from allma_model.utils.dialogue_output import frame_echo
    directive = "Indica solo la persona richiesta."
    session = SimpleNamespace(generation_frame=(directive + " Conserva i nomi.", "data"))
    assert frame_echo("**Indica solo la persona richiesta.**", session) == len(directive)+4
    assert frame_echo("Indica solo la persona che ha telefonato.", session) == 0


@pytest.mark.parametrize("query", ["Who has been promoted?", "Who has my keys?", "Who received an invitation?", "Who got sick?"])
def test_other_predicates_do_not_reuse_the_last_recipient(query):
    assert not identify(query, ["I lent my pen to Ron. Bill returned it to Sarah."])


@pytest.mark.parametrize("history", [
    ["Ho prestato il libro a Lui."],
    ["Ho prestato il libro a Nora.", "Lei lo ha restituito a Marta."],
    ["Ho prestato il libro a Nora.", "Chi ha ricevuto il cavo?"],
    ["Ho prestato il libro a Nora.", "Non ho prestato il libro a Nora."],
    ["Se avessi prestato il libro a Nora."],
    ["«Ho prestato il libro a Nora.»"],
    ["Ho prestato il libro a Nora.", "Samir lo ha restituito a sua madre."],
])
def test_unresolved_or_changed_subject_is_never_certified(history):
    assert not identify("A chi ho prestato il libro?", history)


def test_closed_role_cannot_be_overwritten_by_the_generated_draft():
    from allma_model.utils.conversation_thread import plan_reply
    history = [turn('I lent the kayak to Santi.'), turn('Rob returned it to Maud.'),
               turn('Actually, Iris returned it to Lin.'), turn('Maud returned it to David.', 'assistant')]
    request = 'Who returned it?'
    thread = ConversationThread.read(request, history)
    _, _, view = plan_reply(thread, 'reference', request, history, ())
    check = view.bound_span.verify
    assert check('It was Maud, not Iris.') == 'Iris'
    assert check('Iris received it from Lin.') == 'Iris'
    assert check('Iris. The rental cost $10.') == 'Iris'
    assert check('**Iris**.') == '**Iris**.'
    assert check("It's Iris.") == "It's Iris."


def test_roles_checked_in_all_permutations_before_and_after_correction():
    from itertools import permutations
    from allma_model.utils.conversation_thread import plan_reply
    for initial, actor, old, latest in permutations(('Giada', 'Erin', 'Rosa', 'Amir')):
        facts = [turn(f'Ho prestato il dizionario a {initial}.'),
                 turn(f'{actor} lo ha restituito a {old}.'),
                 turn(f'Mi correggo, {actor} lo ha restituito a {latest}.')]
        for query, answer in [('A chi ho prestato il dizionario?', initial),
                              ('E chi lo ha restituito?', actor),
                              ('Chi ha ricevuto il dizionario?', latest)]:
            thread = ConversationThread.read(query, facts)
            _, _, view = plan_reply(thread, 'reference', query, facts, ())
            assert view.bound_span.verify(old) == answer


def test_meeting_place_is_scoped_by_person_and_condition():
    from allma_model.utils.conversation_thread import plan_reply
    prior = 'Torniamo alla festa di Parma. Dove devo incontrare Omar?'
    question = 'E in caso di pioggia?'
    history = [turn(prior)]
    thread = ConversationThread.read(question, history)
    note = 'Per la festa di Parma, se piove Omar mi aspetta sotto il ponte.'
    _, _, view = plan_reply(thread, 'recall', question, history, [note], language='it')
    assert view.bound_span.verify('Io ti aspetto alla stazione.') == 'sotto il ponte'
    for changed in [note.replace('Omar','Paolo'),note.replace('piove','nevica'),
                    note.replace('ponte','ponte o alla stazione'),note.replace('Omar','forse Omar')]:
        _, _, view = plan_reply(thread, 'recall', question, history, [changed], language='it')
        assert not view.bound_span
