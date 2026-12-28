"""Novel participants and objects. Assert what is known, never an answer bank."""

from types import SimpleNamespace
import pytest

from allma_model.utils.dialogue_continuity import DialogueContinuity
from allma_model.utils.dialogue_output import project_answer
from allma_model.utils.answer_stream import AnswerStream
from allma_model.utils.dialogue_perspective import (
    addressed,
    attribution,
    reported_clauses,
    resolve,
    selected_clause,
)
from allma_model.utils.conversation_thread import ConversationThread, chat_focus, focus_prompt


def row(text, role="user"):
    return SimpleNamespace(content=text, role=role, metadata={})


@pytest.mark.parametrize(
    "clause,reading,english",
    [
        ("Io porto il metro.", "Tu porti il metro.", False),
        ("La tenda la apro io", "La tenda la apri tu", False),
        ("Ho preso la mia giacca.", "Hai preso la tua giacca.", False),
        ("Mi sono perso.", "Ti sei perso.", False),
        ("I will ride my bicycle.", "You will ride your bicycle.", True),
        ("I am late.", "You are late.", True),
        ("«Io porto il metro.»", "«Io porto il metro.»", False),
        ("Il porto è vicino.", "Il porto è vicino.", False),
        ("Se io porto il metro?", "Se io porto il metro?", False),
        ("I ragazzi hanno un cane.", "I ragazzi hanno un cane.", False),
        ("Io leggo e tu scrivi.", "Io leggo e tu scrivi.", False),
    ],
)
def test_speaker_inflection_requires_support(clause, reading, english):
    assert addressed(clause, english) == reading


@pytest.mark.parametrize(
    "text,source",
    [
        ("Ines mi ha detto: «Io preparo le mappe e tu porti i pennarelli».", "Ines"),
        ("Janet told me: “I will prepare the maps and you will bring the pencils.”", "Janet"),
        ('Omar mi scrive: "Io prendo la bici e tu apri il cancello".', "Omar"),
    ],
)
def test_quotes_have_their_own_speaker_and_recipient(text, source):
    name, direct, words = attribution(text)
    assert name == source and direct
    request = "Who will bring the pencils?" if source == "Janet" else "Chi porta i pennarelli?"
    view = resolve([text], request if source != "Omar" else "Chi apre il cancello?")
    assert view.quoted and view.recipient
    pairs = reported_clauses(
        view, request if source != "Omar" else "Chi apre il cancello?", source == "Janet"
    )
    assert len(pairs) == 1 and pairs[0][0] in ("tu", "you")
    assert view.orient(words) == words


def test_a_quote_without_an_explicit_recipient_does_not_bind_you_to_the_reader():
    note = "Carlo dice: «Io apro la porta e tu chiudi la finestra»."
    view = resolve([note], "Chi chiude la finestra?")
    assert view.quoted and not view.recipient
    assert reported_clauses(view, "Chi chiude la finestra?", False)[0][0] is None


def test_a_fresh_claim_is_never_rewritten_as_the_senders_own_experience():
    view = resolve(["Io organizzo la visita e Paola prepara la sala."], "Chi organizza la visita?")
    assert view.orient("Io organizzo la visita.") == "Tu organizzi la visita."
    for fresh in (
        "Io organizzo una cena.",
        "«Io organizzo la visita.»",
        "Io organizzo la visita?",
        "Paola organizza la visita.",
    ):
        assert view.orient(fresh) == fresh


def test_reproduction_and_roleplay_are_excluded_from_perspective_repair():
    ctx = DialogueContinuity("Io preparo i disegni.", [])
    ctx.viewpoint = resolve([ctx.message], ctx.message)
    assert project_answer(ctx.message, ctx.message, ctx).text == "Tu prepari i disegni."
    assert project_answer(ctx.message, "Traduci questa frase.", ctx).text == ctx.message
    assert project_answer(ctx.message, ctx.message, ctx, draft=True).text == ctx.message


@pytest.mark.parametrize(
    "ask,keep,exclude",
    [
        ("E io?", "guidi la bici", "Mara"),
        ("E lei?", "Mara", "guidi la bici"),
        ("E la bici?", "guidi la bici", "Mara"),
    ],
)
def test_role_selection_uses_the_correction_even_after_an_assistant_mistake(ask, keep, exclude):
    history = [
        row("Mara guida la bici e io prendo il furgone."),
        row("No, tu prendi sempre il furgone.", "assistant"),
        row("Mi correggo, io guido la bici e Mara prende il furgone."),
    ]
    reading = ConversationThread.read(ask, history)
    act = chat_focus(reading, ask, history)
    assert act == "reference"
    system, payload = focus_prompt(reading, act, ask, history, (), language="it")
    assert keep in payload and exclude not in payload and "sempre" not in payload
    assert history[0].content.startswith("Mara guida") and keep not in system


def test_non_unique_she_never_selects_the_first_name():
    note = "Rita e Viola discutono della riunione."
    question = "Lei cosa propone?"
    thread = ConversationThread.read(question, [row(note)])
    assert resolve([note], question).candidates == ("Rita", "Viola")
    guide, data = focus_prompt(thread, "reference", question, [row(note)], (), language="it")
    assert "Rita" in data and "Viola" in data and "chiarimento" in guide
    assert not resolve([note], "E loro?").candidates


def test_implicit_need_requires_both_obstacle_and_goal():
    direct = "Il vicino tiene la musica altissima. Fra pochi minuti devo registrare un provino."
    neutral = "Il vicino ama la musica. Siamo amici da tanti anni."
    cue = ConversationThread.read(direct, [])
    assert chat_focus(cue, direct, []) == "need"
    assert chat_focus(ConversationThread.read(neutral, []), neutral, []) != "need"


def test_literal_and_ironic_outcomes_require_distinct_evidence():
    negative = "Ho perso la prenotazione. Splendido."
    relief = "Ho salvato la prenotazione. Splendido."
    assert ConversationThread.read(negative, []).cue == "contrast"
    assert ConversationThread.read(relief, []).cue != "contrast"
    assert ConversationThread.read("Traduci «Ho perso la prenotazione. Splendido.»", []).cue == ""
    assert not resolve([], "E lei?").source


def test_only_the_senders_contribution_in_a_multi_clause_update_changes_viewpoint():
    fact = "La spesa la pago io e Viola prepara la lista."
    view = resolve([fact], "E le spese?")
    assert view.orient("Confermo: la spesa la pago io e Viola prepara la lista.") == (
        "Confermo: la spesa la paghi tu e Viola prepara la lista."
    )
    for candidate in ("Io pago per tutti.", "«La spesa la pago io».", "Prima leggo. Poi decido."):
        assert view.orient(candidate) == candidate


def test_a_stream_never_commits_the_misattributed_clause():
    msg = "Io preparo le mappe."
    continuity = DialogueContinuity(msg, [])
    continuity.viewpoint = resolve([msg], msg)
    for cut in range(1, len(msg)):
        events = []
        preview = AnswerStream(msg, events.append, continuity=continuity)
        preview.feed(msg[:cut])
        preview.feed(msg[cut:])
        preview.feed("", final=True)
        assert not events
    assert project_answer(msg, msg, continuity).text == "Tu prepari le mappe."


def test_plural_italian_article_does_not_change_the_speaker():
    request = "I vicini fanno rumore e fra cinque minuti devo registrare un messaggio."
    thread = ConversationThread.read(request, [])
    assert chat_focus(thread, request, []) == "need"
    assert not selected_clause([request], "E io?")


def test_object_pronoun_selects_another_participant_after_a_change():
    first = "Simon will bring the tripod and I will bring the camera."
    latest = "I will bring the tripod and Simon will bring the camera."
    assert selected_clause([first, latest], "What about him?") == "Simon will bring the camera."
    assert selected_clause([first, latest], "What about myself?") == "I will bring the tripod"
    assert not selected_clause([latest], "What about him and myself?")


def test_actor_notes_keep_the_original_data_and_do_not_change_named_actors():
    message = "Dario compra la farina e io porto il pane."
    thread = ConversationThread.read(message, [])
    guide, data = focus_prompt(thread, "story", message, [], (), language="it")
    assert "Dario compra la farina" in data and "porti il pane" in data
    assert "io porto" not in data and "tu porti" in data
    assert "Dario" not in guide and "pane" not in guide
    assert "tu compri la farina" not in data


def test_independent_advice_requires_an_autonomous_safe_first_sentence():
    from allma_model.utils.dialogue_perspective import independent_advice
    from allma_model.utils.output_contract import borrowed_user_experience

    message = "Ho il provino stasera e il mio vicino ha la radio accesa."
    first = "Potresti chiedere al vicino di abbassare il volume."
    aside = "Ho il provino stasera."
    assert borrowed_user_experience(first + " " + aside, message)
    assert independent_advice(first + " " + aside) == first
    assert not borrowed_user_experience(first, message)
    for response in (
        first,
        aside,
        first + " " + aside + " Attenzione!",
        first + " Ho una riunione. Porta anche il microfono.",
        first + " Ho un dubbio, non farlo.",
        first + " «" + aside + "»",
        "Se hai tempo, puoi provare in cortile. " + aside,
        "Puoi farlo. " + aside,
        first + " " + aside[:-1],
    ):
        assert not independent_advice(response)


def test_an_italian_plural_in_a_swap_is_not_english_first_person():
    history = [
        row("Rita compra la merenda e io porto i quaderni."),
        row("Mi correggo: i quaderni li porta Rita e io compro la merenda."),
    ]
    ask = "E lei?"
    thread = ConversationThread.read(ask, history)
    _, payload = focus_prompt(thread, "reference", ask, history, (), language="it")
    assert "Rita" in payload and "merenda" not in payload


def test_connected_questions_keep_the_last_statement_as_speaker_evidence():
    from allma_model.utils.dialogue_perspective import person_query

    fact = "Miriam sistema il borsone e io preparo i documenti."
    history = [
        row(fact),
        row("E lei?"),
        row("Tu prepari il borsone.", "assistant"),
        row("E i documenti?"),
    ]
    ask = "Io invece cosa preparo?"
    reading = ConversationThread.read(ask, history)
    action = chat_focus(reading, ask, history)
    assert action == "reference"
    _, evidence = focus_prompt(reading, action, ask, history, (), language="it")
    assert (
        "prepari i documenti" in evidence and "io preparo" not in evidence and "borsone" not in evidence
    )
    assert not person_query(ask, [fact, "Quanto costa il gasolio?"])
    assert not person_query(ask, [fact, "Ora parliamo del concerto."])


def test_quote_remains_local_through_a_second_speaker_query():
    note = "Irene mi ha scritto: «Io porto le corde e tu prendi i ganci»."
    history = [row(note), row("Chi porta le corde?"), row("Tu.", "assistant")]
    query = "E chi prende i ganci?"
    thread = ConversationThread.read(query, history)
    action = chat_focus(thread, query, history)
    assert action == "reference"
    _, payload = focus_prompt(thread, action, query, history, (), language="it")
    assert "ganci" in payload and "tu" in payload and "corde" not in payload


def test_a_personal_update_preserves_sender_scope_without_moving_user_text_into_instructions():
    note = "Ho comprato una lampada per il mio terrazzo."
    thread = ConversationThread.read(note, [])
    guide, data = focus_prompt(thread, "story", note, [], (), language="it")
    import json
    assert json.loads(data) == "Hai comprato una lampada per il tuo terrazzo."
    assert note not in data
    assert "terrazzo" not in guide
    assert "Hai comprato" not in guide


def test_a_social_aside_about_an_obstacle_carries_the_users_report():
    event = "Il volume è altissimo. Fra tre minuti devo registrare un annuncio."
    aside = "Meraviglioso, così partecipa anche il quartiere."
    context = DialogueContinuity(aside, [row(event), row("Vuoi un consiglio?", "assistant")])
    assert context.chat_focus == "tone"
    system, data = focus_prompt(context.thread, "tone", aside, [row(event)], (), language="it")
    assert "volume" in data and "quartiere" in data and "volume" not in system
    assert "quartiere" not in system


def test_actor_notes_do_not_expose_grammar_labels_to_the_model_as_events():
    note = "Irene prende il cavalletto e io preparo i disegni."
    history = [row(note)]
    request = "E io?"
    thread = ConversationThread.read(request, history)
    action = chat_focus(thread, request, history)
    _, payload = focus_prompt(thread, action, request, history, (), language="it")
    lines = payload.splitlines()
    assert request == lines[-1]
    assert "Seconda persona" not in payload and "Irene" not in payload
    assert len(lines) == 2
    assert "tu prepari i disegni" in lines[0].lower() and "azione" not in lines[0]
    assert "io preparo" not in payload


@pytest.mark.parametrize(
    "topic,ask,english,expected",
    [
        (
            "Ada ha detto a Max: «Io prendo i guanti e tu porti i pattini».",
            "Chi porta i pattini?",
            False,
            ("Max", "porti", "porta"),
        ),
        (
            "Lena mi ha scritto: “Io preparo le dispense e tu porti gli ombrelli”.",
            "E chi prepara le dispense?",
            False,
            ("Lena", "preparo", "prepara"),
        ),
        (
            "Jason told Kim: “I will sign the form and you will pack the box.”",
            "Who will pack the box?",
            True,
            ("Kim", "you will", "will pack"),
        ),
    ],
)
def test_pronouns_are_bound_to_the_actual_recipient_and_issuer(topic, ask, english, expected):
    from allma_model.utils.dialogue_perspective import attributed_actions

    who, old, inflected = expected
    view = resolve([topic], ask)
    assert view.quoted
    rows = attributed_actions(view, ask, english)
    assert len(rows) == 1
    assert list(rows[0].values())[0] == who
    predicate = list(rows[0].values())[1]
    assert old not in predicate and inflected in predicate


def test_recast_cannot_override_the_new_role_or_misattribute_a_negation():
    from allma_model.utils.dialogue_perspective import grounded_view

    first = "Io preparo la valigia e Alex compra le carte."
    updated = "Mi correggo: io compro le carte e Alex prepara la valigia."
    roles = grounded_view([first, updated], "E io?", False)
    assert roles.orient("Io compro le carte.") == "Tu compri le carte."
    assert roles.orient("Comprerò le carte subito.") == "Comprerai le carte subito."
    for fresh in [
        "Io compro il gelato.",
        "Non compro le carte.",
        "Se compro le carte aumenta il costo.",
        "Io preparo la valigia.",
        "«Io compro le carte.»",
        "Io compro le carte?",
        "Io posso aiutarti.",
    ]:
        assert roles.orient(fresh) == fresh


def test_a_swap_moves_the_action_to_the_other_owner_only_once():
    from allma_model.utils.dialogue_perspective import assignments, evidence

    prior = "Io ordino i fiori e Irene prepara il vassoio."
    changed = "Ci siamo scambiati i ruoli."
    for query, desired in [
        ("Chi prepara il vassoio?", ("tu", "prepari il vassoio")),
        ("Chi ordina i fiori?", ("Irene", "ordina i fiori")),
    ]:
        selected = assignments([prior, changed], query)
        assert len(selected) == 1
        assert tuple(evidence(*selected[0], False).values()) == desired
    assert not assignments([prior, "Da domani è tutto diverso.", changed], "E io?")
    assert not assignments(["Irene ordina il vino e io porto la torta se riesco."], "E lei?")


def test_similar_objects_do_not_identify_a_new_speaker_or_change_the_topic():
    from allma_model.utils.dialogue_perspective import grounded_view

    view = grounded_view(["Io prendo il libro e Ines prende il libro."], "Chi prende il libro?", False)
    assert view.orient("Io prendo il libro di fisica.") == "Io prendo il libro di fisica."
    assert not grounded_view(["Mira chiede: «Tu paghi la cena»."], "Chi paga la cena?", False).bindings


def test_evaluations_change_with_the_outcome_in_both_directions():
    evaluation = "Che tempismo!"
    miss = "Ho perso la visita. "
    success = "Sono riuscita a entrare in tempo. "
    assert ConversationThread.read(miss + evaluation, []).cue == "contrast"
    assert ConversationThread.read(success + evaluation, []).cue != "contrast"
    assert ConversationThread.read(evaluation, [row(miss)]).cue == "contrast"
    assert ConversationThread.read(evaluation, [row(success)]).cue != "contrast"
    assert ConversationThread.read("Traduci «" + miss + evaluation + "»", []).cue == ""
    assert ConversationThread.read("Ho evitato di perdere il treno. Ottimo!", []).cue != "contrast"


@pytest.mark.parametrize(
    "report,question,wrong,owner,event",
    [
        (
            "Io ordino i manuali e Carlo prepara le targhe.",
            "E lui?",
            "Io preparo le targhe.",
            "Carlo",
            "prepara le targhe",
        ),
        (
            "Rita porta i cavi e io compro le luci.",
            "E io?",
            "No, non compri le luci.",
            "tu",
            "compri le luci",
        ),
        (
            "Teo mi ha detto: «Io firmo il modulo e tu ritiri la borsa».",
            "Chi ritira la borsa?",
            "Ritiro la borsa!",
            "tu",
            "ritiri la borsa",
        ),
        (
            "Enzo ha detto a Ada: «Io scelgo i colori e tu compri la carta».",
            "Chi sceglie i colori?",
            "Tu scegli i colori.",
            "Enzo",
            "sceglie i colori",
        ),
        (
            "Joan told me: “I will send the link and you will book the room.”",
            "Who will book the room?",
            "I will book the room.",
            "you",
            "will book the room",
        ),
    ],
)
def test_correction_keeps_the_bound_predicate_in_the_listener_frame(
    report, question, wrong, owner, event
):
    from allma_model.utils.dialogue_perspective import grounded_view

    frame = grounded_view([report], question, owner == "you", lookup=True)
    assert frame.allocation == (owner, event)
    output = frame.validate_role(wrong)
    assert owner.casefold() in output.casefold() and event in output.casefold()
    assert frame.validate_role(output) == output
    assert frame.validate_role("") == ""
    assert frame.validate_role("Error: model unavailable") == "Error: model unavailable"


@pytest.mark.parametrize(
    "query",
    [
        "Chi ha scritto la fiaba?",
        "Come organizzo una cena?",
        "E se non piovesse?",
        "E lei deve pagare anche il taxi?",
        "Chi compra il cavo o il proiettore?",
        "Dove mettiamo il cavo?",
        "Io quando arrivo?",
        "Translate it into Russian.",
    ],
)
def test_unrelated_or_ambiguous_request_cannot_be_projected(query):
    from allma_model.utils.dialogue_perspective import grounded_view

    fact = "Eva compra il cavo e io compro il proiettore."
    view = grounded_view([fact], query, False, lookup=True)
    assert not view.allocation


def test_a_role_swap_is_not_triggered_by_a_personal_price_update():
    from allma_model.utils.dialogue_perspective import grounded_view

    note = "Elia porta la sedia e io porto il tavolo."
    draft = "Ti direi di prendere prima il tavolo."
    for report in [
        "Il tuo arrivo è previsto domani.",
        "Il tavolo costa 120 euro.",
        "Ci vediamo al mare.",
    ]:
        view = grounded_view([note], "E io?", False, lookup=True, reports=[note, report])
        assert not view.allocation and view.validate_role(draft) == draft


def test_mixed_report_cannot_turn_a_quoted_you_into_a_new_assignment():
    from allma_model.utils.dialogue_perspective import grounded_view

    statement = "Lucia ha scritto: «Tu compri le etichette»."
    view = grounded_view([statement], "Chi compra le etichette?", False, lookup=True)
    assert not view.allocation
    assert view.validate_role("A chi era rivolto il messaggio?") == "A chi era rivolto il messaggio?"


def test_valid_paraphrase_and_stream_are_checked_together():
    from allma_model.utils.dialogue_perspective import grounded_view

    fact = "Io scrivo le note e Mara prepara i pennelli."
    question = "E lei?"
    ctx = DialogueContinuity(question, [row(fact)])
    ctx.viewpoint = grounded_view([fact], question, False, lookup=True)
    fresh = "I pennelli li prepara Mara."
    assert ctx.viewpoint.validate_role(fresh) == fresh
    for cut in range(1, len(fresh)):
        sent = []
        live = AnswerStream(question, sent.append, continuity=ctx)
        live.feed(fresh[:cut])
        live.feed(fresh[cut:])
        live.feed("", final=True)
        assert not sent


def test_contrast_requires_the_same_predicate_and_a_named_replacement():
    from allma_model.utils.dialogue_perspective import grounded_view

    message = "La mappa non la preparo io, la prepara Flavia."
    query = "Chi prepara la mappa?"
    assert grounded_view([message], query, False, lookup=True).allocation == (
        "Flavia",
        "prepara la mappa",
    )
    for change in ["la ritira Flavia.", "la prepara lei.", "forse la prepara Flavia."]:
        ambiguous = message.split(",")[0] + ", " + change
        assert not grounded_view([ambiguous], query, False, lookup=True).allocation


def test_correction_checks_a_commitment_without_replacing_a_personal_acknowledgement():
    from allma_model.utils.dialogue_perspective import grounded_view

    note = "Anzi, io sistemo la libreria e Pia prepara le sedie."
    view = grounded_view([note], note, False, confirm=True)
    for wrong in ("Io preparo le sedie.", "Sistemo la libreria."):
        corrected = view.validate_role(wrong)
        assert "Tu sistemi la libreria" in corrected and "Pia prepara le sedie" in corrected
    for correct in (
        "Me lo segno.",
        "Posso aiutarti a sistemare le sedie?",
        "Io preparo la cena.",
        "Pia prepara le sedie.",
    ):
        assert view.validate_role(correct) == correct


def test_referred_commitment_in_english_is_not_the_assistants():
    from allma_model.utils.dialogue_perspective import grounded_view

    note = "I will bring the maps and Eva will bring the bags."
    view = grounded_view([note], note, True, confirm=True)
    assert (
        view.validate_role("I am ready to bring the maps.")
        == "You will bring the maps and Eva will bring the bags."
    )
    assert view.validate_role("I will remember the maps.") == "I will remember the maps."


def test_an_attested_role_survives_fronted_context_and_a_false_claim_of_uncertainty():
    from allma_model.utils.dialogue_perspective import grounded_view

    statement = "Per la mostra Nora prepara i pannelli e io porto i cavalletti."
    view = grounded_view([statement], statement, False, confirm=True)
    assert view.arrangements == (
        ("Nora", "prepara i pannelli per la mostra"),
        ("tu", "porti i cavalletti"),
    )
    assert (
        view.validate_role("Hai detto che io porto i cavalletti.")
        == "Nora prepara i pannelli per la mostra e tu porti i cavalletti."
    )
    assert view.validate_role(
        "La persona che porta i cavalletti non è specificata."
    ) == view.validate_role("Io porto i cavalletti.")
    for reply in (
        "La persona che porta le borse non è specificata.",
        "La persona non è nota?",
        "Bel programma!",
    ):
        assert view.validate_role(reply) == reply


def test_full_correction_keeps_only_the_latest_report_from_the_actual_speaker():
    first = "Rita compra la cornice e io porto la stampa."
    update = "Mi correggo: io compro la cornice e Rita porta la stampa."
    conversation = [row(first)]
    thread = ConversationThread.read(update, conversation)
    act = chat_focus(thread, update, conversation)
    assert act == "revision"
    _, facts = focus_prompt(thread, act, update, conversation, (), language="it")
    assert update == facts and first not in facts
    assert "Rita compra" not in facts and "io porto" not in facts


def test_swap_confirmation_and_next_lookup_share_the_same_predicates():
    fact = "Riccardo porta i colori e io compro i pennelli."
    swap = "Ci siamo scambiati i ruoli."
    previous = [row(fact), row("Io porto i pennelli.", "assistant")]
    thread = ConversationThread.read(swap, previous)
    _, data = focus_prompt(thread, "revision", swap, previous, (), language="it")
    assert "Riccardo compra i pennelli" in data and "tu porti i colori" in data
    assert "Io porto i pennelli" not in data and "Riccardo porta" not in data


def test_low_power_infers_a_time_constraint_only_while_a_task_is_active():
    statement = "Mi serve il documento sul telefono. La batteria è al 4%."
    thread = ConversationThread.read(statement, [])
    assert chat_focus(thread, statement, []) == "need"
    _, data = focus_prompt(thread, "need", statement, [], (), language="it")
    assert "accesso" in data and statement in data
    for other in (
        statement.replace("4%", "84%"),
        "Puoi tradurre la frase sul telefono con batteria al 7%?",
        "Il telefono di Marta è al 4%. Devo comprare le mele?",
    ):
        assert chat_focus(ConversationThread.read(other, []), other, []) != "need"


@pytest.mark.parametrize(
    "report,subject,action",
    [
        (
            "Il vicino usa il trapano. Io devo registrare un filmato fra dieci minuti.",
            "tu",
            "devi registrare",
        ),
        (
            "Uso il trapano. Il mio vicino deve registrare un filmato fra dieci minuti.",
            "il tuo vicino",
            "deve registrare",
        ),
        ("Marika registra la voce e Loris usa il trapano.", "marika", "registra la voce"),
    ],
)
def test_action_owner_is_shared_by_the_planner_and_the_final_check(report, subject, action):
    from allma_model.utils.conversation_thread import plan_reply

    log = [row(report), row("Tu.", "assistant"), row("Chi usa il trapano?"), row("Io.", "assistant")]
    ask = "Chi deve registrare?"
    thread = ConversationThread.read(ask, log)
    focus = chat_focus(thread, ask, log)
    assert focus == "reference"
    system, data, view = plan_reply(thread, focus, ask, log, (), language="it")
    assert view.allocation[0].lower() == subject
    assert view.allocation[1].startswith(action)
    assert action in data and ask in data and "trapano" not in data
    assert "Marika" not in system
    answer = view.validate_role("Io devo registrare il filmato.")
    assert answer.lower().startswith(subject + " " + action)


@pytest.mark.parametrize(
    "report",
    [
        "Il trapano di Tommaso è sullo scaffale.",
        "Se uso il trapano, Susanna registra la lezione.",
        "Non uso il trapano.",
        "Anna usa il trapano e Marta usa il trapano.",
        "«Io uso il trapano»",
        "Forse Carla usa il trapano.",
    ],
)
def test_an_event_needs_a_single_real_actor_not_a_possession_or_a_hypothesis(report):
    from allma_model.utils.dialogue_perspective import grounded_view

    view = grounded_view([report], "Chi usa il trapano?", False, lookup=True)
    assert not view.allocation


def test_a_named_addressee_stays_local_to_the_quotation_in_the_first_reply():
    from allma_model.utils.conversation_thread import plan_reply

    message = "Lidia ha detto a Davide: «Io prendo i dischi e tu compri le pile»."
    thread = ConversationThread.read(message, [])
    focus = chat_focus(thread, message, [])
    system, data, view = plan_reply(thread, focus, message, [], (), language="it")
    assert view.quoted and view.listener == "Davide"
    assert "Lidia prende i dischi" in data and "Davide compra le pile" in data
    assert "tu compri" not in data and "Lidia" not in system


def test_implicit_goal_depends_on_who_controls_the_interference():
    other = "La mia vicina ha la musica a tutto volume. Tra dieci minuti devo registrare un podcast."
    mine = "Ho la musica a tutto volume. Tra dieci minuti la mia vicina deve registrare un podcast."
    frames = []
    for statement in (other, mine):
        thread = ConversationThread.read(statement, [])
        act = chat_focus(thread, statement, [])
        assert act == "need"
        guide, data = focus_prompt(thread, act, statement, [], (), language="it")
        assert statement in data and statement not in guide
        frames.append(guide)
    assert frames[0] != frames[1]


def test_two_turn_appraisals_depend_on_the_latest_speakers_actual_outcome():
    from allma_model.utils.conversation_thread import plan_reply

    aside = "Che tempismo!"
    for event, expected in [
        ("Il volo è partito con due ore di ritardo.", "contrast"),
        ("Il volo è partito in orario.", "positive_outcome"),
    ]:
        history = [row(event), row("Ho perso la coincidenza.", "assistant")]
        thread = ConversationThread.read(aside, history)
        act = chat_focus(thread, aside, history)
        assert act == expected
        system, text, view = plan_reply(thread, act, aside, history, (), language="it")
        assert event not in system and text.count(event) == 1
        assert "coincidenza" not in text and view.facts[-1] == aside


@pytest.mark.parametrize(
    "opening,preview",
    [
        ("Mara prepara i pennelli.", True),
        ("Tu prepari i pennelli.", False),
        ("Io preparo i pennelli.", False),
        ("Mara non prepara i pennelli.", False),
        ("Mara prepara i pennelli?", False),
        ("Mara prepara le valigie.", False),
        ("Mara prepara i pennelli per Giorgio.", False),
        ("«Mara prepara i pennelli»", False),
    ],
)
def test_role_preview_requires_a_whole_entailed_first_clause_at_every_split(opening, preview):
    from allma_model.utils.dialogue_perspective import grounded_view

    report = "Io preparo i colori e Mara prepara i pennelli."
    question = "E lei?"
    ctx = DialogueContinuity(question, [row(report)])
    ctx.viewpoint = grounded_view([report], question, False, lookup=True)
    for n in range(1, len(opening) + 1):
        output = []
        stream = AnswerStream(question, output.append, continuity=ctx)
        stream.feed(opening[:n])
        assert not output
        stream.feed(opening[n:] + " ")
        stream.feed("Io mi occupo dei pennelli. ")
        stream.feed("", final=True)
        assert "".join(e["content"] for e in output).strip() == (opening if preview else "")
        assert stream.confirmed_head == (opening if preview else "")


def test_one_turn_plan_cannot_treat_a_checkin_as_two_different_people():
    message = "Ti ho già risposto, sto bene"
    thread = ConversationThread.read(message, [])
    assert chat_focus(thread, message, []) != "story"


def test_two_finite_clauses_cannot_assign_both_actors_actions_to_one_name():
    from allma_model.utils.dialogue_perspective import grounded_view

    statement = "Actually, Ren will bring the coats and I will bring the scarves."
    frame = grounded_view([statement], statement, True, confirm=True)
    assert frame.arrangements
    assert (
        frame.validate_role("Ren will bring the coats and Ren will bring the scarves.")
        == "Ren will bring the coats and you will bring the scarves."
    )
    for other in (
        "Ren will bring the coats and you will bring the scarves.",
        "You and Ren both seem ready.",
        "Maybe Ren will bring the scarves?",
        "Ren will not bring the scarves.",
    ):
        assert frame.validate_role(other) == other


def test_a_named_recipient_is_not_the_sender_in_a_summary():
    from allma_model.utils.dialogue_perspective import grounded_view

    statement = "Sara ha scritto a Nicola: «Io pago il conto e tu compri i fiori»."
    view = grounded_view([statement], statement, False, confirm=True)
    assert view.arrangements == (("Sara", "paga il conto"), ("Nicola", "compra i fiori"))
    assert (
        view.validate_role("Sara paga il conto e tu compri i fiori.")
        == "Sara paga il conto e Nicola compra i fiori."
    )
    note = "Sara ha scritto: «Io pago il conto e tu compri i fiori»."
    assert not grounded_view([note], note, False, confirm=True).arrangements


@pytest.mark.parametrize(
    "uncertain",
    [
        "Invece di preparare la cena, Gaia compra il pane?",
        "«Gaia compra il pane e tu prepari la cena».",
        "Non è detto che Gaia compri il pane.",
        "Forse Gaia compra il pane.",
        "Se Gaia compra il pane va bene.",
    ],
)
def test_role_contradictions_exclude_doubts_and_new_quoted_voices(uncertain):
    from allma_model.utils.dialogue_perspective import grounded_view

    report = "Gaia prepara la cena e io compro il pane."
    ctx = grounded_view([report], report, False, confirm=True)
    assert ctx.arrangements and ctx.validate_role(uncertain) == uncertain


def test_a_contrast_pronoun_needs_two_independent_actions_and_an_explicit_previous_lookup():
    from allma_model.utils.conversation_thread import plan_reply

    fact = "Elena usa il trapano e Paolo registra il pezzo."
    ask = "E lui?"
    rows = [row(fact), row("Chi usa il trapano?"), row("Daniele.", "assistant")]
    info = ConversationThread.read(ask, rows)
    act = chat_focus(info, ask, rows)
    assert act == "reference"
    _, facts, view = plan_reply(info, act, ask, rows, (), language="it")
    assert view.allocation == ("Paolo", "registra il pezzo")
    assert "Paolo" in facts and "Elena" not in facts and "Daniele" not in facts
    for recent in ([row(fact)], [row(fact), row("Chi abita qui?")]):
        _, _, view = plan_reply(info, act, ask, recent, (), language="it")
        assert not view.allocation


def test_a_second_object_under_modal_paraphrase_does_not_transfer_both_assignments():
    from allma_model.utils.dialogue_perspective import grounded_view

    note = "I will bring the trophies and Hugo will bring the medals."
    view = grounded_view([note], note, True, confirm=True)
    assert (
        view.validate_role("You will bring the trophies and you can handle the medals.")
        == "You will bring the trophies and Hugo will bring the medals."
    )
    alternate = "You will bring the trophies and you can handle the medals if Hugo wants."
    assert view.validate_role(alternate) == alternate


def test_a_named_quote_keeps_the_quoted_second_person_out_of_the_listeners_reply():
    from allma_model.utils.dialogue_perspective import grounded_view

    statement = "Iris ha scritto a Flavio: «Io pago il conto e tu compri le luci»."
    query = "Chi compra le luci?"
    view = grounded_view([statement], query, False, lookup=True, reports=[statement])
    assert view.allocation == ("Flavio", "compra le luci")
    for role in ["Tu compri le luci.", "Flavio compra le luci, e tu compri le luci."]:
        assert view.validate_role(role) == "Flavio compra le luci."
    assert view.validate_role("Le luci le compra Flavio.") == "Le luci le compra Flavio."


def test_a_question_echo_does_not_reverse_the_subject_after_a_valid_stream_opening():
    from allma_model.utils.dialogue_perspective import grounded_view

    report = "Carlo prepara il cestino e io compro le mele."
    view = grounded_view([report], "E lui?", False, lookup=True)
    draft = "Carlo prepara il cestino. E lui? **E lui?** (Lei?) -> Lei prepara il cestino."
    assert view.validate_role(draft) == "Carlo prepara il cestino."
    assert (
        view.validate_role("Carlo prepara il cestino. <div>Altre note</div>")
        == "Carlo prepara il cestino. <div>Altre note</div>"
    )


def test_recognizing_the_subject_and_object_is_insufficient_when_the_action_changes():
    from allma_model.utils.dialogue_perspective import grounded_view

    statement = "Mario ha scritto a Sabrina: «Io pago il conto e tu compri i biglietti»."
    view = grounded_view([statement], "Chi compra i biglietti?", False, lookup=True)
    assert view.validate_role("Sabrina stampa i biglietti.") == "Sabrina compra i biglietti."
    assert view.validate_role("I biglietti li compra Sabrina.") == "I biglietti li compra Sabrina."


@pytest.mark.parametrize("record", [
    '| data_dichiarazione: 2020-03-15 | testo: "Un esempio. Altra frase." |',
    '[{"data_dichiarazione": "2021-08-03", "testo": "Test. Un dettaglio."}]',
    '| stato_emozionale: sereno | testo: Un saluto. Ecco un seguito.',
])
def test_unrequested_memory_record_never_reaches_a_preview_or_the_chat(record):
    question = "Domani porto la cartellina."
    result = project_answer(record, question)
    assert not result.text and result.reason == "memory_record"
    assert record not in str(result.audit())
    for cut in range(1, len(record)):
        emitted = []
        preview = AnswerStream(question, emitted.append)
        preview.feed(record[:cut])
        preview.feed(record[cut:], final=True)
        assert not emitted
    prompt = "Ripeti questa riga esatta: " + record
    assert project_answer(record, prompt).text == record


def test_a_record_after_a_valid_sentence_leaves_the_valid_sentence_alone():
    assert project_answer("La cena è alle otto.\n| data_dichiarazione: 2021-06-02", "Quando?").text == "La cena è alle otto."
    table = "| Evento | Luogo |\n| --- | --- |\n| Concerto | Napoli |"
    assert project_answer(table, "Mostra il programma").text == table


@pytest.mark.parametrize("msg, actor_note", [
    ("Il motore del cortile fa rumore. Fra sette minuti comincia il mio colloquio.", ""),
    ("Mia sorella ha il volume alto e fra dieci minuti devo incidere una traccia.", "\nFonte del rumore: tua sorella"),
    ("My roommate is playing loud music. I need to record vocals in six minutes.", "\nNoise source: your roommate"),
])
def test_one_live_obstacle_is_evidence_for_advice_and_not_a_request_to_draft(msg, actor_note):
    from allma_model.utils.conversation_thread import short_exchange
    thread = ConversationThread.read(msg, [])
    act = chat_focus(thread, msg, [])
    assert act == "need" and short_exchange(act, msg)
    guide, data = focus_prompt(thread, act, msg, [], (), language="en" if "roommate" in msg else "it")
    assert msg in data and msg not in guide
    assert data == msg + actor_note
    assert ("one" in guide or "una" in guide)
    assert "messaggio" not in guide


def test_a_current_disruption_only_carries_irony_from_the_last_user_turn():
    problem = "La musica è altissima. Tra due minuti devo studiare."
    aside = "Ottimo, almeno il professore potrà sentire tutto."
    for prior, expected in [(problem, "contrast"), ("La musica è finita, finalmente silenzio.", ""),
                            ("Oggi ho comprato una sedia.", "")]:
        recent = [row(prior), row("Che inconveniente, tra poco devi studiare.", "assistant")]
        thread = ConversationThread.read(aside, recent)
        assert (chat_focus(thread, aside, recent) == "contrast") == bool(expected)
    literal = "Mi hanno aiutato e ho evitato la fila. Ottimo."
    assert ConversationThread.read(literal, []).cue == 'positive_outcome'


def test_explicit_work_does_not_inherit_the_spontaneous_reply_boundary():
    from allma_model.utils.conversation_thread import short_exchange
    for task in ("Dammi due alternative.", "Descrivimi il procedimento dall'inizio alla fine.",
                 "Write down six ways to make my voice clearer.", "Spiegami perché ci vuole tempo.",
                 "Elenca tre esempi diversi.", "Puoi farlo in JSON?"):
        assert not short_exchange("story", task)
    assert not short_exchange("", "Cosa dovrei fare?")
    assert not short_exchange("recall", "Come avevamo deciso di fare?")
    assert not short_exchange("need", "Ho bisogno di silenzio. Cosa suggerisci?")


def test_claim_attribution_requires_the_authors_actual_preference_in_a_draft():
    from allma_model.core.autobiographical_identity import unsupported_personal_claim
    request = "Scrivi un messaggio a Eva per dirle che preferisco martedì."
    assert not unsupported_personal_claim("Ciao Eva, preferisco martedì!", request)
    assert unsupported_personal_claim("Preferisco lunedì.", request)
    assert unsupported_personal_claim("Preferisco martedì. Mi piace la birra.", request)
    assert unsupported_personal_claim("Preferisco martedì.", "Luca scrive che preferisco martedì.")
    assert unsupported_personal_claim("Preferisco martedì.", "ALLMA, preferisci martedì?")
    assert unsupported_personal_claim("Preferisco martedì.", "Scrivi un messaggio per dirgli che non preferisco martedì.")


def test_a_reaction_must_be_self_contained_and_must_preserve_contrast_and_negation():
    from allma_model.utils.conversation_thread import independent_reaction
    good = "Sarai davvero soddisfatta del tuo risultato."
    aside = "Ho sempre amato le partite di calcio."
    for text in [good + " " + aside, aside + " " + good]:
        assert list(independent_reaction(text, "story")) == [good]
        assert not list(independent_reaction(text, "reference"))
    for text in (good+" "+aside[:-1], aside, aside+" Ma tu hai avuto più fortuna.",
                 good+" Ho visto un film. "+aside, '"'+aside+'" '+good,
                 "Ho sempre amato la musica. Anche tu dovresti fare così.",
                 "Ho un esame. Prova solo se sei in un posto sicuro."):
        assert not list(independent_reaction(text, "story"))


@pytest.mark.parametrize("msg,lang,source", [
    ("Uso il trapano. Mio fratello deve registrare una traccia tra due minuti.", "it", "tu usi il trapano"),
    ("Sto usando il trapano e tra cinque minuti la mia collega deve registrare la voce.", "it", "tu stai usando il trapano"),
    ("I’m playing loud music. My sister has to record a song in five minutes.", "en", "you are playing loud music"),
])
def test_advice_and_followup_share_the_actor_responsible_for_the_obstacle(msg,lang,source):
    from allma_model.utils.conversation_thread import plan_reply
    thread = ConversationThread.read(msg, [])
    guide, data, view = plan_reply(thread, "need", msg, [], (), language=lang)
    assert source in data and msg in data and msg not in guide
    assert view.events[0].actor == "sender" and " ".join(view.events[0].in_reply(lang=="en")) == source
    assert "user controls" in guide or "dipende da chi ti parla" in guide


def test_a_different_persons_activity_and_unasserted_claims_are_not_the_senders():
    from allma_model.utils.dialogue_perspective import events_in
    msg = "My brother is playing loud music. I need to record vocals in six minutes."
    assert events_in(msg)[0].actor == "your brother"
    for statement in ("I'm not playing loud music.", "«I’m playing loud music.»", "If I'm playing loud music."):
        assert not events_in(statement)


@pytest.mark.parametrize("report", [
    "Se sto usando il trapano. Il collega deve registrare la sua voce.",
    "Paolo dice: «Sto usando il trapano». Devo registrare la mia voce.",
    "Uso il trapano e Anna usa il trapano. Rita deve registrare.",
    "My colleague wrote: “I'm playing loud music.” I need to record.",
])
def test_ambiguous_advice_does_not_assign_a_source_to_the_user(report):
    frame = ConversationThread.read(report, [])
    guide, data = focus_prompt(frame, "need", report, [], ())
    assert "Fonte del rumore:" not in data and "Noise source:" not in data
    assert "sospendere" not in guide and "pause their own" not in guide


@pytest.mark.parametrize("msg, expected", [
    ("Ho la musica a palla. Mio fratello deve studiare.", "need"),
    ("Ascolto la musica. Mia sorella studia.", ""),
])
def test_distinct_goals_and_loudness_matter_even_without_a_number(msg, expected):
    frame = ConversationThread.read(msg, [])
    assert chat_focus(frame, msg, []) == expected


def test_a_quiet_task_is_independent_of_the_person_playing_music():
    from allma_model.utils.dialogue_perspective import grounded_view
    ask = "Who needs quiet here?"
    for text, actor in [
        ("My sister is playing loud music. I have a meeting soon.", "you"),
        ("I’m playing loud music. My brother has to record a song.", "your brother"),
        ("My brother has to record a song. My sister has a meeting shortly.", None),
        ("I have a meeting soon. My brother has to record a song. Leo is playing loud music.", None),
    ]:
        view = grounded_view([text], ask, True, lookup=True)
        assert (view.allocation[0] if view.allocation else None) == actor


def test_a_failure_and_a_subsequent_recovery_set_the_tone_separately():
    from allma_model.utils.conversation_thread import _outcome
    failure = "Il registratore ha smesso di funzionare."
    assert _outcome(failure) == -1
    assert _outcome(failure + " Ora ha ripreso a funzionare.") == 1
    assert _outcome("La radio non ha smesso di funzionare.") == 0


def test_an_attested_assignment_keeps_its_own_frame():
    for message in (
        "La spesa non la faccio io, la fa Irene.",
        "I will bring the badges and Oscar will bring the paper.",
    ):
        thread = ConversationThread.read(message, [])
        guide, data = focus_prompt(thread, "story", message, [], ())
        assert "Irene" in data or "Oscar" in data
        assert "esperienze personali" not in guide and "experience" not in guide
        assert "anecdotes" not in guide and "second person" not in guide


def test_an_unsolicited_state_change_is_a_report_even_without_first_person():
    for message in (
        "Il climatizzatore ha smesso di rispondere durante il pranzo.",
        "La radio ha ripreso a funzionare.",
        "The machine stopped working during lunch.",
    ):
        thread = ConversationThread.read(message, [])
        assert chat_focus(thread, message, []) == "story"
    for message in (
        "La radio non ha smesso di funzionare.",
        "Se la radio ha smesso di funzionare.",
        "Spiegami perché ha smesso di funzionare.",
        "Ha smesso di funzionare?",
    ):
        assert chat_focus(ConversationThread.read(message, []), message, []) != "story"


def test_local_preference_is_not_overwritten_by_a_choice_for_today():
    from allma_model.utils.conversation_thread import _personal_preference
    ask = "A me che cosa piace?"
    msg = "Mi piace il jazz, ma stamattina ho preferito la radio."
    first = ConversationThread.read(msg, [])
    _, first_data = focus_prompt(first, "story", msg, [], (), language="it")
    assert "Ti piace il jazz" in first_data and "Mi piace il jazz" not in first_data
    previous = [row(msg), row("Ti piace la radio.", "assistant")]
    thread = ConversationThread.read(ask, previous)
    assert chat_focus(thread, ask, previous) == "reference"
    guide, data = focus_prompt(thread, "reference", ask, previous, (), language="it")
    assert "Ti piace il jazz" in data and "radio" not in data and ask in data
    assert "jazz" not in guide
    for other in ("Marta mi dice: «Mi piace il jazz».", "Mi piace il jazz?", "Se mi piace il jazz.",
                  "Mi piace il jazz, ma mi piace anche il tango."):
        assert not _personal_preference(other, ask)


def test_a_report_uses_one_actor_frame_for_multiple_objects_and_does_not_change_storage():
    from allma_model.utils.conversation_thread import plan_reply
    for msg, lang, second in (
        ("Ho ordinato l’abbonamento per 24,50 euro e il manuale per altri 8 euro.", "it", "Hai ordinato"),
        ("I lost my hearing aid and my wallet.", "en", "You lost"),
    ):
        thread = ConversationThread.read(msg, [])
        guide, data, view = plan_reply(thread, "story", msg, [], (), language=lang)
        assert second in data and msg not in guide and msg not in data
        assert msg in view.facts
        assert ("24,50" if lang == "it" else "your wallet") in data


def test_an_action_in_a_lookup_question_is_not_a_command_to_perform_the_action():
    request = "Chi prepara il pannello?"
    for statement in (
        "Vera mi scrive: «Io preparo il pannello e tu controlli la facciata».",
        "Riccardo scrive a Dino: «Io preparo il pannello e tu controlli la facciata».",
    ):
        thread = ConversationThread.read(request, [row(statement)])
        assert chat_focus(thread, request, [row(statement)]) == "reference"
        guide, data = focus_prompt(thread, "reference", request, [row(statement)], (), language="it")
        assert "prepara il pannello" in data and "facciata" not in data
        assert request not in guide
    assert chat_focus(ConversationThread.read("Prepara una relazione in quattro parti.", []),
                      "Prepara una relazione in quattro parti.", []) == ""


@pytest.mark.parametrize("event", [
    "Ho prenotato il biglietto da 11,45 euro e la cena alle 19:45.",
    "Ho pagato la fattura di 1.450,20 euro.",
    "Ho prenotato un volo alle 08:15.",
])
def test_internal_numeric_separators_keep_the_subject_with_its_entire_predicate(event):
    from allma_model.utils.dialogue_perspective import grounded_view
    view = grounded_view([event], event, False)
    assert view.orient(event) == "Hai" + event[2:]
    assert view.orient(event.replace("1.450,20", "2.450,20").replace("08:15","08:25").replace("11,45","11,46")).startswith("Ho ")
    assert view.orient("«" + event + "»") == "«" + event + "»"


@pytest.mark.parametrize("quote", ["'", "’"])
def test_corrected_payer_preserves_action_and_elided_object(quote):
    from allma_model.utils.dialogue_perspective import grounded_view
    fact = f"L{quote}abbonamento non lo pago io, lo paga Elena."
    frame = grounded_view([fact], "Chi paga l'abbonamento?", False, lookup=True)
    assert frame.allocation == ('Elena', f'paga l{quote}abbonamento')
    for draft in ["Lo pago io.", "Elena prepara e Anna paga l’abbonamento.",
                  "Elena paga l’abbonamento da 27 euro.", "Elena paga l’abbonamento. Poi paga Anna."]:
        assert frame.validate_role(draft) == f"Elena paga l{quote}abbonamento."
    assert not grounded_view([fact], 'Chi paga il taxi?', False, lookup=True).allocation
    assert not grounded_view([fact], 'Chi compra l’abbonamento?', False, lookup=True).allocation


def test_polarity_requires_same_subject_action_and_assertion():
    from allma_model.utils.dialogue_perspective import event_conflict
    report = 'Il treno è stato soppresso e ho perso anche l’ultimo autobus. Che fortuna.'
    assert event_conflict(report, 'Mi dispiace, ma la fortuna è che il treno non è stato soppresso.') == 'Il treno è stato soppresso.'
    assert event_conflict('The meeting was not cancelled.', 'The meeting was cancelled!') == 'The meeting was not cancelled.'
    for reply in ['Il treno è stato soppresso.', "L’autobus non è stato soppresso.",
                  'Se il treno non è stato soppresso...', 'Il treno non è stato soppresso?',
                  'Il treno non è stato riparato.', 'Non credo che il treno non è stato soppresso.']:
        assert not event_conflict(report, reply)


@pytest.mark.parametrize('message, generated, expected', [
    ('The printer jammed again and I missed the deadline. Just perfect.',
     'It sounds like I missed the deadline even though it was supposed to be "just perfect."',
     'It sounds like you missed the deadline even though it was supposed to be "just perfect."'),
    ('Great, I lost my wallet.', 'So I lost my wallet.', 'So you lost your wallet.'),
    ('The printer jammed again and I missed the deadline. Just perfect.',
     'The irony is that I thought the printer would be perfect, but it jammed again and I missed the deadline.',
     'The irony is that I thought the printer would be perfect, but it jammed again and you missed the deadline.'),
    ('Ho perso la borsa.', 'È tardi e ho perso la borsa.', 'È tardi e hai perso la borsa.'),
    ('I lost my keys.', 'She said it was late and I lost my keys.', ''),
    ('I lost my keys.', 'If the door jammed and I lost my keys.', ''),
    ('I lost my keys.', 'You said “It was late and I lost my keys.”', ''),
    ('Splendido, ho rotto il bicchiere.', 'Ho rotto il bicchiere!', 'Hai rotto il bicchiere!'),
    ('I lost my keys.', 'I lost my keys yesterday.', ''),
    ('I lost my keys.', 'I lost my keys again?', ''),
    ('I lost my keys.', 'You lost your keys.', ''),
    ('I lost my keys.', 'You said “I lost my keys.”', ''),
    ('John said “I lost my keys.”', 'I lost my keys.', ''),
    ('Repeat: I lost my keys.', 'I lost my keys.', ''),
    ('Ho perso la borsa.', 'Ho perso la borsa blu.', ''),
])
def test_exact_self_report_echo_keeps_generated_reaction(message, generated, expected):
    from allma_model.utils.dialogue_perspective import reorient_account
    assert reorient_account(message, generated) == expected
