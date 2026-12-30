"""Test attributed evidence and intent, never prescribe the wording of a reply."""

from types import SimpleNamespace
import pytest

from allma_model.utils.dialogue_continuity import DialogueContinuity
from allma_model.utils.dialogue_pragmatics import interpret
from allma_model.emotional_system.emotion_analysis import analyze


def row(text, role='user', valid=True):
    return SimpleNamespace(role=role, content=text, metadata={'is_valid': valid})


def read(message, *earlier):
    history = [row(s) if isinstance(s, str) else s for s in earlier]
    c = DialogueContinuity(message, history)
    emotions = analyze(message)
    evidence = {
        'current_labels': list(emotions['nuances']),
        'denied_labels': [r['label'] for r in emotions['analysis']['negated']],
    }
    return interpret(message, history, c.thread, c.chat_focus, evidence, emotions=emotions['analysis'])


@pytest.mark.parametrize('evaluation', ['Ottimo.', 'Perfetto!', 'Che fortuna.', 'Fantastico!'])
@pytest.mark.parametrize(
    'failure,recovery',
    [
        ('Ho perso il volo.', 'Sono arrivata in tempo.'),
        ('Il proiettore si è rotto.', 'Finalmente l’ho riparato.'),
        ('Il mio autobus è in ritardo.', 'Ho evitato il ritardo.'),
    ],
)
def test_same_words_can_celebrate_or_complain(evaluation, failure, recovery):
    negative = read(evaluation, failure, row('Hai risolto!', 'assistant'))
    assert negative.intent == 'irony' and negative.reports == (failure,)
    good = read(evaluation, failure, recovery)
    assert good.intent == 'relief' and good.reports == (recovery,)
    assert read(evaluation) is None


def test_visibility_needs_a_goal():
    assert (
        read('Sono salito per ammirare le stelle ma ho trovato nebbia densa. Ne è valsa la pena.').intent
        == 'irony'
    )
    other = read('Sono salito per fotografare la nebbia densa. Ne è valsa la pena.')
    assert not other or other.intent != 'irony'


@pytest.mark.parametrize(
    'm',
    [
        'Traduci «Sono delusa. Che fortuna».',
        'Spiegami perché non voglio consigli.',
        'Racconta in JSON che ho perso il tram. Ottimo!',
        'Mio fratello è stanco.',
        'Non mi sento affatto sola.',
        'Non voglio sfogarmi.',
        'Non sono felice, sono stanco.',
        'Non sono orgoglioso di come ho agito.',
        'Non ho voglia di parlare.',
        'Elisa ha lasciato la tazza sulla mensola.',
        'Devo calcolare il prezzo totale.',
        'Mi piace quando piove.',
        'Che cosa significa ironia?',
        'Sono preoccupata per un farmaco.',
        'I do not want to vent. What should I do?',
        'Ho bisogno di silenzio. Mi dai dei consigli?',
    ],
)
def test_no_unsupported_mental_state_or_interference(m):
    assert read(m) is None


@pytest.mark.parametrize(
    'm,kind',
    [
        ('Mi sento sola. Mi fai compagnia?', 'company'),
        ('I need to vent, no advice please.', 'listening'),
        ('Domani ho la finale e mi tremano le gambe.', 'tension'),
        ('I have a meeting soon and my flatmate is blasting music.', 'quiet'),
        ('Sono contenta per lui ma mi pesa il distacco.', 'mixed'),
        ("I'm glad for my cousin but I'll miss her.", 'mixed'),
        ('Oggi ho rivisto mia zia.', 'reconnection'),
        ('Ho vinto il torneo e sono fiero di me.', 'joy'),
        ('Mi hanno scartato alla selezione.', 'setback'),
    ],
)
def test_intent_does_not_render_a_response(m, kind):
    frame = read(m)
    assert frame.intent == kind
    guide, data = frame.frame()
    assert m in data and m not in guide and not hasattr(frame, 'answer')


def test_listening_after_a_disappointment_uses_only_recent_user_evidence():
    source = 'Mi hanno scartato dopo tre prove.'
    msg = 'Volevo solo sfogarmi.'
    assert read(msg, source, row('Hai perso il posto.', 'assistant')).reports == (source, msg)
    assert read(msg, source, 'Cambiamo argomento.').reports == (msg,)
    assert read(msg, row(source, 'assistant')).reports == (msg,)


@pytest.mark.parametrize(
    'report',
    [
        'Mauro mi ha chiesto se riuscirò a rientrare.',
        'Mi ha chiesto due volte come sto.',
        'Mi ha detto che sarebbe passato.',
    ],
)
def test_motives_preserve_the_source_and_mark_the_inference(report):
    question = 'Cosa voleva dirmi?'
    view = read(question, report, row('Vuole comprare una moto.', 'assistant'))
    assert view.intent == 'motive'
    guide, data = view.frame()
    assert data == report + '\n' + question and 'moto' not in guide
    assert read(question, report, 'Altra storia.') is None


@pytest.mark.parametrize('report,expected', [
    ("I'm proud of my family.", "You're proud of your family."),
    ("My sister was late and I was worried.", "Your sister was late and you were worried."),
    ("My car was ready.", "Your car was ready."),
    ("I’m proud of my colleague.", "You’re proud of your colleague."),
])
def test_english_auxiliary_keeps_its_subject(report, expected):
    from allma_model.utils.dialogue_perspective import addressed
    assert addressed(report, True)==expected


def test_preference_has_priority_over_inferred_tone():
    reaction=read('Ho perso il volo. Che fortuna.')
    prompt,_=reaction.frame({'humor':'serious','formality':'formal'})
    assert 'serio' in prompt and 'battuta' not in prompt and 'dando del tu' not in prompt


@pytest.mark.parametrize('msg', [
    'I do not want to vent.',
    'I do not just want to vent.',
    'I never need to vent.',
    "I don't want to vent.",
])
def test_negated_support_request_is_not_consent_to_a_listening_frame(msg):
    assert read(msg) is None


def test_invalid_earlier_meeting_is_not_a_source_for_a_speakers_identity():
    assert read('Cosa voleva dirmi?', row('Ho incontrato Teresa.', valid=False),
                'Mi ha chiesto due volte come sto.') is None


@pytest.mark.parametrize('msg', ['Ho perso il treno. Perfetto!', 'Ottimo, ho perso il treno.'])
def test_tone_remains_verbatim_and_separate_from_facts(msg):
    reaction = read(msg)
    assert reaction.intent == 'irony'
    guide, data = reaction.frame()
    assert data == msg and msg not in guide
    assert all('ottimo' not in fact.lower() and 'perfetto' not in fact.lower() for fact in reaction.reports)


def test_same_appraisal_is_kept_with_the_latest_eligible_user_report():
    text = 'Che fortuna.'
    report = 'Mi hanno annullato il volo.'
    reaction = read(text, report, row('È in orario.', 'assistant'))
    assert reaction.frame()[1] == report + '\n' + text
    assert reaction.reports == (report,)


def test_condition_of_an_object_can_explain_praise_without_a_first_person_verb():
    assert read('La cornice è intatta. Che meraviglia!').intent == 'relief'
    assert read('La cornice è danneggiata. Che meraviglia!').intent == 'irony'
    other = read('La cornice non è intatta. Che meraviglia!')
    assert not other or other.intent != 'relief'


def test_short_english_followup_can_inherit_the_language_of_the_report():
    assert read('Great.', 'My train was cancelled.').english


def test_boundary_can_redirect_an_unanswered_assistant_question():
    history = [row('Mi hanno respinta.'), row('Quando hai fatto la prova?', 'assistant')]
    msg = 'Non voglio consigli, volevo solo sfogarmi.'
    assert DialogueContinuity(msg, history).question_task is None
    assert read(msg, *history).reports == (history[0].content, msg)
    assert DialogueContinuity('Martedì.', history).question_task is not None


def test_a_correction_is_better_evidence_than_the_previous_emotion():
    msg = 'Anzi, non sono preoccupata, mi sento sollevata. Non cerco soluzioni.'
    assert read(msg, 'Sono preoccupata.').reports == (msg,)


@pytest.mark.parametrize('msg', [
    'They just want to vent.', 'You just need to vent.', 'He told me I just need to vent.',
    'Mi ha detto che volevo solo sfogarmi.',
])
def test_reported_request_to_vent_does_not_change_the_speakers_goal(msg):
    assert read(msg) is None


@pytest.mark.parametrize('msg', [
    'Mia sorella è preoccupata, io invece sono tranquilla.',
    'My cousin is angry but I am relieved.',
])
def test_distinct_feelings_use_local_evidence_from_both_speakers(msg):
    view = read(msg, 'Ieri ero arrabbiato.')
    assert view.intent == 'distinct_feelings'
    assert view.frame()[1] == msg
    assert not read(msg.split(',')[0].split(' but ')[0])


@pytest.mark.parametrize('reports,who', [
    (('Ida mi ha chiesto se sto bene.',), 'Ida'),
    (('Luca asked me how I felt.',), 'Luca'),
    (('Ho parlato con mia nonna dopo un anno.', 'Mi ha chiesto se sto bene.'), 'mia nonna'),
    (('Ho incontrato Sara e Ada.', 'Mi ha detto che sta bene.'), ''),
    (('Ieri mi ha scritto due volte.',), ''),
    (('Lunedì mi ha chiesto di venire.',), ''),
    (('Mi ha detto di parlare con Lea.',), ''),
])
def test_attribution_uses_only_an_unambiguous_source(reports, who):
    from allma_model.utils.dialogue_pragmatics import _speaker
    assert _speaker(reports) == who


def test_attribution_is_data_only_and_preserves_question():
    report = 'Nora mi ha chiesto se riuscirò a rientrare.'
    text = 'Cosa voleva dirmi?'
    view = read(text, report, row('È stato Aldo.', 'assistant'))
    guide, data = view.frame()
    assert view.attributed(data) == 'Nora → utente\n' + report + '\n' + text
    assert 'Nora' not in guide and 'Aldo' not in view.attributed(data)


def test_perspective_contains_role_information_but_no_user_content():
    source = 'Davide mi ha chiesto se riuscirò a rientrare.'
    intent = read('Cosa voleva dirmi?', source)
    assert 'terza persona' in intent.perspective()
    assert 'Davide' not in intent.perspective()
    assert source in intent.frame()[1]
    assert read('Mi hanno scartato alla selezione.').perspective() is None
    assert read('Ho perso il volo. Che fortuna!').perspective() is None


@pytest.mark.parametrize('report,expected', [
    ('Lo scanner si è rotto nel pomeriggio.', 'irony'),
    ('Lo scanner è stato riparato in mattinata.', 'relief'),
    ('Il pullman è arrivato con venti minuti di ritardo.', 'irony'),
])
def test_event_polarity_survives_the_next_turn(report, expected):
    assert DialogueContinuity(report, []).chat_focus == 'story'
    assert read('Perfetto.', report).intent == expected


def test_new_recall_question_is_not_an_answer_or_evidence():
    source = 'Ho ritirato una borsa.'
    ask = 'Che cosa ti ho detto sul contenuto della borsa in questa chat?'
    history = [row(source),row('Hai comprato dei libri?', 'assistant')]
    assert DialogueContinuity(ask, history).question_task is None
    meaning = read(ask, *history)
    assert meaning.intent == 'local_recall'
    assert meaning.reports == (source,) and meaning.question == ask
    assert meaning.frame()[1] == source + '\n' + ask
    assert read(ask, row(source, valid=False)) is None


def test_person_question_about_user_evidence_outweighs_pending_prompt():
    history = [row('Il mio amico è agitato, io sono tranquillo.'),row('Ne vuoi parlare?', 'assistant')]
    assert DialogueContinuity('Chi è agitato?', history).question_task is None
    assert DialogueContinuity('Al lavoro è successo qualcosa.', history).question_task is not None


def test_empty_local_recall_does_not_promote_the_question_into_a_fact():
    text = 'Dove ti ho detto di aver riposto il quaderno in questa chat?'
    view = read(text)
    assert view.intent == 'local_recall' and view.reports == ()
    assert view.frame()[1] == text and text not in view.frame()[0]
