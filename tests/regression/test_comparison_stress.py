import json
import random
import re
from types import SimpleNamespace

import pytest

from allma_model.utils.arrival_comparison import arrival_comparison_reply
from allma_model.utils.explicit_choice import explicit_choice_reply
from allma_model.utils.spec_comparison import spec_comparison_reply

_NAMES = ('Aster', 'Rame', 'Cobalto', 'Dalia', 'Elianto', 'Filo', 'Ginestra', 'Helio')
_LANGUAGES = {
    'it': ('Portatile {name} costa {price} euro e ha {ram} GB di RAM. ',
           'Quale portatile costa {lower} {lo} euro e costa {upper} {hi} euro e ha almeno 16 GB di RAM?',
           ('più di', 'almeno'), ('meno di', 'al massimo'), 'E con {ceiling} euro?',
           'Rispettano i vincoli:', 'I vincoli sono incompatibili'),
    'en': ('Laptop {name} costs {price} euros and has {ram} GB RAM. ',
           'Which laptop costs {lower} {lo} euros and costs {upper} {hi} euros and has at least 16 GB RAM?',
           ('more than', 'at least'), ('less than', 'at most'), 'What about {ceiling} euros?',
           'Meet the requirements:', 'The limits are incompatible'),
    'es': ('Portátil {name} cuesta {price} euros y tiene {ram} GB de RAM. ',
           '¿Qué portátil cuesta {lower} {lo} euros y cuesta {upper} {hi} euros y tiene al menos 16 GB de RAM?',
           ('más de', 'al menos'), ('menos de', 'como máximo'), '¿Y con {ceiling} euros?',
           'Cumplen los requisitos:', 'Los límites son incompatibles'),
}


def _history(result):
    (answer, source, _), decision = result
    return [SimpleNamespace(role='assistant', content=answer, metadata=json.loads(json.dumps(
        {'source': source, 'decision': decision}, ensure_ascii=False)))]


def _eligible(result, accepted, incompatible):
    assert result is not None and result[0][1] == 'verified_calculation'
    answer = result[0][0]
    if answer.startswith(incompatible):
        return ()
    assert answer.startswith(accepted)
    return tuple(re.findall(r'\b([A-Z][a-z]+) \(', answer.split('. ', 1)[0]))


@pytest.mark.parametrize('locale', _LANGUAGES)
def test_range_and_budget_revisions_against_independent_oracle(locale):
    facts, request, low_words, high_words, revise, accepted, incompatible = _LANGUAGES[locale]
    rng = random.Random(64291)
    for _ in range(100):
        lo, hi, new_hi = (rng.randrange(4, 9) * 100 for _ in range(3))
        includes_low, includes_high = (rng.randrange(2) for _ in range(2))
        prices = [lo, hi, new_hi] + [rng.randrange(4, 9) * 100 for _ in _NAMES[3:]]
        rows = [(name, price, rng.choice((8, 16, 24))) for name, price in zip(_NAMES, prices)]
        context = ''.join(facts.format(name=name, price=price, ram=ram) for name, price, ram in rows)
        question = request.format(lo=lo, hi=hi, lower=low_words[includes_low], upper=high_words[includes_high])

        def oracle(ceiling):
            return tuple(name for name, price, ram in rows
                         if ram >= 16
                         and (price > lo or (includes_low and price == lo))
                         and (price < ceiling or (includes_high and price == ceiling)))

        initial = spec_comparison_reply(context + question)
        assert _eligible(initial, accepted, incompatible) == oracle(hi)
        revised = spec_comparison_reply(revise.format(ceiling=new_hi), _history(initial))
        assert _eligible(revised, accepted, incompatible) == oracle(new_hi)


def test_mixed_units_are_only_blocking_when_they_could_change_eligibility():
    options = ('Portatile Verde costa 400 USD e ha {ram} GB di RAM. '
               'Portatile Luna costa 700 euro e ha 16 GB di RAM. '
               'Quale portatile costa meno di 800 euro e ha almeno 16 GB di RAM?')
    (answer, source, _), _ = spec_comparison_reply(options.format(ram=8))
    assert source == 'verified_calculation'
    assert 'Luna (prezzo 700 €' in answer and 'Esclusi: Verde (RAM 8 GB)' in answer
    (answer, source, _), _ = spec_comparison_reply(options.format(ram=16))
    assert source == 'spec_comparison_clarification' and 'Verde (prezzo)' in answer


def test_open_and_closed_bounds_tighten_and_conflicting_intervals_can_be_repaired():
    options = ('Portatile Aster costa 600 euro e ha 16 GB di RAM. '
               'Portatile Rame costa 750 euro e ha 24 GB di RAM. '
               'Portatile Cobalto costa 800 euro e ha 32 GB di RAM. ')
    result = spec_comparison_reply(options + 'Quale portatile costa meno di 800 euro e costa al massimo 750 euro e ha almeno 16 GB di RAM?')
    assert 'Rame (prezzo 750 €' in result[0][0] and 'Esclusi: Cobalto' in result[0][0]
    conflict = spec_comparison_reply(options + 'Quale portatile costa almeno 800 euro e costa meno di 800 euro?')
    assert 'vincoli sono incompatibili' in conflict[0][0]
    fixed = spec_comparison_reply('E con al massimo 800 euro?', _history(conflict))
    assert 'Rispettano i vincoli: Cobalto' in fixed[0][0]
    assert 'Esclusi: Aster' in fixed[0][0]


def test_previous_single_floor_is_not_replaced_by_another_floor():
    original = ('Portatile Aster costa 600 euro e ha 16 GB di RAM. '
                'Portatile Rame costa 750 euro e ha 24 GB di RAM. '
                'Quale portatile costa più di 500 euro e ha almeno 16 GB di RAM?')
    result = spec_comparison_reply(original)
    corrected = spec_comparison_reply('E con 650 euro?', _history(result))
    assert corrected[1]['spec_comparison']['criteria']['price'] == [
        ['500', 'EUR', False, True], ['650', 'EUR', True, False],
    ]
    assert _eligible(corrected, 'Rispettano i vincoli:', 'I vincoli sono incompatibili') == ('Aster',)


@pytest.mark.parametrize('message', [
    'Portatile Aster costa 600 euro e ha 16 GB di RAM. Quale portatile costa meno di 800 euro oppure ha almeno 16 GB di RAM?',
    'Portatile Aster costa 600 euro e ha 16 GB di RAM. Quale portatile costa meno di 800 euro e ha almeno 16 GB di RAM? Cerca online.',
    'Portatile Aster costa 600 euro e ha 16 GB di RAM. Quale portatile costa al massimo circa 800 euro e ha almeno 16 GB di RAM?',
    'Portatile Aster costa 600 euro e ha 16 GB di RAM. Quale portatile costa meno di 800 euro e ha almeno 16 GB di RAM? Rispondi solo in JSON.',
])
def test_unsupported_inputs_do_not_get_the_verified_label(message):
    assert spec_comparison_reply(message) is None


def test_unrelated_turn_stops_revisions_and_dates_outside_scope_fall_through():
    old = SimpleNamespace(role='assistant', content='Un’altra risposta.', metadata={})
    assert spec_comparison_reply('E con 650 euro?', [old]) is None
    assert arrival_comparison_reply(
        'Treno A costa 34 euro e arriva alle 00:10 del giorno dopo. Quale treno costa meno di 40 euro e arriva prima delle 18?'
    ) is None
    assert explicit_choice_reply(
        'Il corso Luna si svolge di sera. Il corso Sole fornisce schemi. Soltanto la sera. '
        'Preferirei gli schemi. Quale corso sceglieresti?'
    ) is None


def test_explicit_inclusive_natural_range_does_not_guess_unstated_endpoints():
    options = ('Portatile Aster costa 600 euro. Portatile Cobalto costa 800 euro. '
               'Portatile Elianto costa 850 euro. ')
    result = spec_comparison_reply(options + 'Quale portatile costa tra 600 e 800 euro, estremi inclusi?')
    assert _eligible(result, 'Rispettano i vincoli:', 'I vincoli sono incompatibili') == ('Aster', 'Cobalto')
    assert spec_comparison_reply(options + 'Quale portatile costa tra 600 e 800 euro?') is None


@pytest.mark.parametrize('language', ('it', 'en'))
def test_arrival_limits_against_independent_oracle(language):
    rng = random.Random(91275)
    for _ in range(80):
        ceiling, next_ceiling = (rng.randrange(25, 41) for _ in range(2))
        deadline = rng.randrange(30, 56)
        price_inclusive, time_inclusive = (rng.choice((False, True)) for _ in range(2))
        rows = [('Aster', ceiling, deadline), ('Rame', next_ceiling, deadline)] + [
            (name, rng.randrange(25, 41), rng.randrange(30, 56)) for name in _NAMES[2:5]]
        if language == 'it':
            facts = ''.join(f'Treno {name} costa {price} euro e arriva alle 17:{time:02}. ' for name, price, time in rows)
            price_text = 'al massimo' if price_inclusive else 'meno di'
            time_text = 'entro le' if time_inclusive else 'prima delle'
            request, change = f'Quale treno costa {price_text} {ceiling} euro e arriva {time_text} 17:{deadline:02}?', f'E con {next_ceiling} euro?'
            heading = 'Rispettano entrambi i vincoli:'
        else:
            facts = ''.join(f'Train {name} costs {price} euros and arrives at 17:{time:02}. ' for name, price, time in rows)
            price_text = 'at most' if price_inclusive else 'less than'
            time_text = 'by' if time_inclusive else 'before'
            request, change = f'Which train costs {price_text} {ceiling} euros and arrives {time_text} 17:{deadline:02}?', f'What about {next_ceiling} euros?'
            heading = 'Meet both limits:'

        def oracle(cap):
            return tuple(name for name, price, time in rows
                         if (price < cap or (price_inclusive and price == cap))
                         and (time < deadline or (time_inclusive and time == deadline)))

        initial = arrival_comparison_reply(facts + request)
        assert _eligible(initial, heading, 'unused') == oracle(ceiling)
        revised = arrival_comparison_reply(change, _history(initial))
        assert _eligible(revised, heading, 'unused') == oracle(next_ceiling)
