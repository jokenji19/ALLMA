import pytest

from allma_model.utils.explicit_choice import explicit_choice_reply


@pytest.mark.parametrize('question, expected', [
    ('La ricetta Cedro si cuoce al forno ma contiene uova. La ricetta Salvia è senza uova e si cuoce in padella. '
     'Niente uova. Preferirei la cottura al forno. Quale ricetta sceglieresti? Rispondi in una frase.',
     'Scegli Salvia: senza uova.'),
    ('Il corso Luna si svolge di sera e non fornisce schemi. Il corso Sole si svolge di mattina e fornisce schemi. '
     'Soltanto la sera. Preferirei gli schemi già pronti. Quale corso sceglieresti?',
     'Scegli Luna: di sera.'),
    ('The service Gold includes a subscription. The service Leaf is without a subscription. '
     'No subscription. I prefer Gold. Which service would you choose?',
     'Choose Leaf: without subscription.'),
    ('El taller Sol se imparte por la mañana. El taller Luna se imparte por la tarde. '
     'Solo por la tarde. Preferiría el curso Sol. ¿Qué taller elegirías?',
     'Elige Luna: por la tarde.'),
    ('Il servizio Aqua è senza abbonamento. Il servizio Lumen include abbonamento. '
     'Niente abbonamento. Preferirei un colore verde. Quale servizio mi consigli?',
     'Scegli Aqua: senza abbonamento.'),
])
def test_unique_choice_follows_requirements_across_topics(question, expected):
    (answer, source, _), decision = explicit_choice_reply(question)
    assert source == 'verified_deduction'
    assert answer == expected
    assert decision['source'] == 'explicit_choice'


@pytest.mark.parametrize('message', [
    'La ricetta Cedro si cuoce al forno. La ricetta Salvia è senza uova. Niente uova. '
    'Preferirei la cottura al forno. Quale ricetta sceglieresti?',
    'La ricetta Cedro è senza uova. La ricetta Salvia è senza uova. Niente uova. '
    'Preferirei il forno. Quale ricetta sceglieresti?',
    'La ricetta Cedro contiene uova. La ricetta Salvia è senza uova. Niente uova. '
    'Preferirei il forno ma deve essere vegana. Quale ricetta sceglieresti?',
    'Il corso Luna si svolge di sera. Il corso Sole si svolge di mattina. Soltanto la sera. '
    'Preferirei gli schemi. Quale corso sceglieresti? Cerca online.',
    'Il corso Luna si svolge di sera. Il corso Sole si svolge di mattina. Soltanto la sera. '
    'Preferirei gli schemi. Quale corso sceglieresti? Rispondi solo in JSON.',
])
def test_unknown_criteria_alternatives_and_unsupported_requests_do_not_claim_proof(message):
    assert explicit_choice_reply(message) is None
