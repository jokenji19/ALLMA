import json
from types import SimpleNamespace

import pytest

from allma_model.utils.dialogue_continuity import revision_request
from allma_model.utils.relational_reasoning import relational_reasoning_reply
from allma_model.utils.revisable_tasks import task_reply


CALENDAR = (
    "Confronta tre calendari e verifica tutti i vincoli. Ada è libera lunedì e mercoledì, Sam mercoledì e venerdì. "
    "Nora è libera lunedì, mercoledì e venerdì, ma deve finire alle 17. Una riunione dura 60 minuti. "
    "Mercoledì sono disponibili le fasce 15:30 e 16:30. "
    "Spiega quale scegliere e che cosa cambierebbe se il limite di Nora fosse alle 18."
)
CALENDAR_UPDATE = (
    "Correzione: Sam mercoledì è libero solo alle 16:30 e il limite delle 17 per Nora resta valido. "
    "Che cosa possiamo concludere, senza spostare i vincoli?"
)
ROOMS = (
    "Confronta le alternative e verifica questi vincoli: 48 persone, sale da 14 o 20 posti, massimo tre sale e almeno una da 14. "
    "Una sala da 14 costa 40 euro, una da 20 ne costa 54. Quale combinazione costa meno? Cosa cambierebbe con 49 persone?"
)
EN_CALENDAR = (
    "Compare the three calendars and check all the constraints. "
    "Ada is free on Monday and Wednesday, Sam on Wednesday and Friday. Nora is free on Monday, "
    "Wednesday and Friday, but must finish by 17:00. The meeting lasts 60 minutes. "
    "On Wednesday, the available start times are 15:30 and 16:30. "
    "Explain which time to choose and what would change if Nora's deadline were 18:00."
)


def turn(history, text, *, legacy=False):
    grounded, decision = relational_reasoning_reply(text, history)
    event = ({'is_valid': True, 'decision': json.loads(json.dumps(decision))} if not legacy else {})
    history.extend([SimpleNamespace(role='user', content=text),
                    SimpleNamespace(role='assistant', metadata=event)])
    return grounded, decision


@pytest.mark.parametrize('legacy', [False, True])
def test_delay_revision_keeps_unit_and_reuses_no_generated_facts(legacy):
    history = []
    first = 'Aiutami a scrivere a un amico: arrivo dieci minuti dopo, senza fare un dramma.'
    second = 'Anzi, saranno venti. E falla ancora più breve.'
    assert turn(history, first, legacy=legacy)[1]['duration_minutes'] == 10
    (answer, source, _), decision = turn(history, second)
    assert source == 'verified_text_transform'
    assert answer == 'Arrivo con venti minuti di ritardo.'
    assert decision['duration_minutes'] == 20
    assert turn(history, 'Anzi, saranno quindici.')[0][0] == 'Arrivo con quindici minuti di ritardo.'
    assert not task_reply('Anzi, saranno venti ore.', history)
    assert not task_reply('Anzi, saranno venti. Rispondi solo in JSON.', history)
    assert not task_reply('Anzi, saranno circa venti.', history)


@pytest.mark.parametrize('first,change,answer', [
    ("Help me write to a friend: I’ll be ten minutes late.", "Actually, it’ll be twenty. Make it shorter.",
     'I’ll be twenty minutes late.'),
    ("Escribe a una amiga: llegaré dos minutos tarde.", "En realidad, serán quince. Hazlo más breve.",
     'Llegaré quince minutos tarde.'),
    ("Mon train est annulé. Écris un petit message à Léa pour lui dire que j’arriverai après le déjeuner.",
     "En fait, j’arriverai avant le déjeuner. Garde le même ton.", 'Salut Léa, j’arriverai avant le déjeuner.'),
])
def test_implicit_changes_in_other_languages(first, change, answer):
    history = []
    turn(history, first)
    assert turn(history, change)[0][0] == answer


def test_revisions_are_local_and_respect_unrecognized_constraints():
    history = []
    turn(history, 'Aiutami a scrivere a Luca: arrivo cinque minuti in ritardo.')
    assert not task_reply('Anzi, saranno quindici.', [])
    assert not task_reply('Anzi, saranno quindici. Scrivi in giapponese.', history)
    assert not task_reply('Aiutami a scrivere a Luca: arrivo cinque minuti in ritardo. Non scusarti.', history)
    history.extend([SimpleNamespace(role='user', content='Mi piacciono questi dipinti.'),
                    SimpleNamespace(role='assistant', metadata={})])
    assert not task_reply('Anzi, saranno quindici.', history)
    assert revision_request('En fait, j’arriverai avant le déjeuner.')
    assert not revision_request('Actually, I need a new laptop.')


@pytest.mark.parametrize('original,revision,day', [
    (CALENDAR, CALENDAR_UPDATE, 'mercoledì'),
    (EN_CALENDAR, "Correction: Sam is only available at 16:30 on Wednesday and Nora's 17:00 deadline still applies. "
     "What can we conclude without changing the constraints?", 'wednesday'),
])
def test_calendar_rechecks_same_slots_and_keeps_counterfactual_separate(original, revision, day):
    history = []
    (text, source, _), before = turn(history, original)
    assert source == 'verified_deduction'
    assert '15:30–16:30' in text and '16:30–17:30' in text
    assert before['valid_starts'] == [day + ' 15:30']
    assert before['scenario_valid_starts'] == [day + ' 15:30', day + ' 16:30']
    (answer, _, _), after = turn(history, revision)
    assert after['valid_starts'] == []
    assert 'scenario_valid_starts' not in after
    assert after['candidates'][0]['unavailable'] == ['Sam']
    assert after['candidates'][1]['late'] == [('Nora', 17 * 60)]
    assert '17:30' in answer
    assert any(p['relation'] == 'restricted_start' and p['provenance']['revision'] == 1
               for p in after['workspace']['premises'])


def test_finish_at_deadline_is_allowed_and_unstated_slots_are_never_invented():
    original = CALENDAR.replace('alle 17.', 'alle 16:30.')
    assert turn([], original)[1]['valid_starts'] == ['mercoledì 15:30']
    assert task_reply(CALENDAR.replace('e verifica tutti i vincoli.', '. Non si possono usare sale chiuse.')) is None
    assert task_reply(CALENDAR.replace('17.', '27:00.')) is None
    history = []
    turn(history, CALENDAR)
    assert task_reply(CALENDAR_UPDATE.replace('17 per Nora', '18 per Nora'), history) is None


def test_cost_and_seat_counts_remain_exact_across_scenarios():
    history = []
    (answer, source, _), results = turn(history, ROOMS)
    assert source == 'verified_calculation'
    assert results['solution'] == {'rooms': {14: 2, 20: 1}, 'seats': 48, 'cost': '134', 'currency': 'EUR'}
    assert results['scenario_solution'] == {'rooms': {14: 1, 20: 2}, 'seats': 54, 'cost': '148', 'currency': 'EUR'}
    assert '134 €' in answer and '148 €' in answer
    (_, _, _), revision = turn(history, 'Anzi, il massimo è due sale.')
    assert revision['solution'] is None and revision['demand'] == 48
    assert 'scenario_solution' not in revision
    assert not task_reply(ROOMS.replace('40 euro', '40 $').replace('ne costa 54', 'costa 54 euro'))


def test_fractional_cost_and_lower_capacity_option():
    prompt = (
        'Compara las alternativas y comprueba estas restricciones: 37 personas, salas de 12 o 17 plazas, '
        'máximo tres salas y al menos una de 12. Una sala de 12 cuesta 26,50 euros, una de 17 cuesta 39 euros. '
        '¿Qué combinación cuesta menos? ¿Qué cambiaría con 42 personas?'
    )
    (answer, _, _), results = turn([], prompt)
    assert results['solution']['cost'] == '92' and results['solution']['seats'] == 41
    assert results['scenario_solution']['cost'] == '104.5' and '104,5 €' in answer


def test_calendar_revisions_apply_to_the_identified_constraint_only():
    history = []
    turn(history, CALENDAR)
    turn(history, CALENDAR_UPDATE)
    _, adjusted = turn(history, 'Anzi, il limite di Nora è alle 18.')
    assert adjusted['valid_starts'] == ['mercoledì 16:30']
    assert 'scenario_valid_starts' not in adjusted
    _, changed_duration = turn(history, 'Anzi, la riunione dura 100 minuti.')
    assert changed_duration['valid_starts'] == []
    assert changed_duration['candidates'][1]['end'] == 18 * 60 + 10
    assert changed_duration['candidates'][0]['unavailable'] == ['Sam']


def test_explicit_language_switch_and_changed_meal_keep_the_direct_message():
    history = []
    first = 'Ahora cambiamos de idioma. Dile a Ana en español que llegaré antes de comer.'
    assert turn(history, first)[0][0] == 'Hola, Ana. Llegaré antes de comer.'
    assert turn(history, 'En realidad, llegaré después de cenar. Mantén el mismo tono.')[0][0] == (
        'Hola, Ana. Llegaré después de cenar.'
    )


def test_personal_anecdote_keeps_speaker_attribution_without_rerouting_requests():
    from allma_model.utils.dialogue_continuity import DialogueContinuity
    from allma_model.utils.dialogue_reasoning import TurnWorkspace

    for anecdote in ('Sono uscito di casa con le pantofole, me ne sono accorto sul tram. Vabbè.',
                     "I just found my badge in the fridge. Oh well.",
                     "Me olvidé del paraguas en el metro. En fin."):
        turn_workspace = TurnWorkspace.build(anecdote, DialogueContinuity(anecdote, []))
        assert turn_workspace.personal_report
        assert turn_workspace.purpose == 'request'
        assert anecdote in turn_workspace.model_request()
        assert 'L’esperienza è sua' in turn_workspace.instruction()

    for prompt in ('Calcola quanti minuti sono passati.',
                   'Sono uscito poco fa. Puoi aiutarmi a trovare il bus? Vabbè.',
                   'Ho bisogno di un piano per chiamare il medico. Vabbè.',
                   'Sono arrivata tardi. Scrivi un messaggio al collega. Vabbè.'):
        assert not TurnWorkspace.build(prompt, DialogueContinuity(prompt, [])).personal_report
