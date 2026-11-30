import pytest

from allma_model.utils.spoken_measurements import normalize_measurements


@pytest.mark.parametrize('language, expression, expected', [
    ('it', 'uno virgola zero cinque chili', '1.05 kg'),
    ('it', 'duemiladuecentottanta grammi', '2280 g'),
    ('it', 'mezzo chilo', '0.5 kg'),
    ('en', 'half a kilo', '0.5 kg'),
    ('en', 'one point two five kilograms', '1.25 kg'),
    ('en', 'a thousand five hundred grams', '1500 g'),
    ('es', 'uno coma veinticinco kilos', '1.25 kg'),
    ('es', 'un kilo y medio', '1.5 kg'),
    ('es', 'treinta y dos gigabytes de RAM', '32 GB de RAM'),
    ('it', 'sedici giga di RAM e 1kg e mezzo', '16 GB di RAM e 1.5 kg'),
    ('en', 'under eight hundred euros and at least thirty-two GB RAM', 'under 800 euros and at least 32 GB RAM'),
    ('it', 'meno di -1,5 kg', 'meno di -1,5 kg'),
])
def test_exact_quantities_normalize_without_removing_other_words(language, expression, expected):
    assert normalize_measurements(expression, language) == expected
