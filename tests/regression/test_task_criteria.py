import pytest

from allma_model.utils.task_criteria import order_feasible, read_task_criteria


@pytest.mark.parametrize('message, needs, wants', [
    ('Proponi una ricetta. Niente uova, al massimo 30 minuti. Preferirei qualcosa al forno.',
     ('Niente uova', 'al massimo 30 minuti'), ('Preferirei qualcosa al forno',)),
    ('Make a study plan. I must study in the evening. Ideally with practice quizzes.',
     ('I must study in the evening',), ('Ideally with practice quizzes',)),
    ('Planea un taller. Solo por la tarde. Preferiría actividades en grupo.',
     ('Solo por la tarde',), ('Preferiría actividades en grupo',)),
    ('Suggerisci una ricetta. Senza burro se possibile. Niente uova.',
     ('Niente uova',), ('Senza burro se possibile',)),
    ('Traduci «Niente uova. Preferirei al forno» in inglese.', (), ()),
])
def test_explicit_clauses_work_across_topics_and_locales(message, needs, wants):
    result = read_task_criteria(message)
    assert result.requirements == needs
    assert result.preferences == wants
    assert bool(result.guidance()) == bool(wants)


def test_order_keeps_ties_and_does_not_guess_with_missing_or_incomparable_units():
    rows = [('first', {'price': (3, 'EUR')}), ('second', {'price': (3, 'EUR')}),
            ('cheap', {'price': (2, 'EUR')})]
    assert order_feasible(rows, 'price') == ([rows[2], rows[0], rows[1]], True)
    for other in [('unknown', {}), ('currency', {'price': (1, 'USD')})]:
        incomplete = rows + [other]
        assert order_feasible(incomplete, 'price') == (incomplete, False)
