"""Translate bounded word problems into exact, turn-scoped quantity relations."""

from dataclasses import dataclass
from fractions import Fraction
from math import ceil, floor
import re

from .exact_calculation import terminating_decimal
from .exact_request import split_exact_request
from .quantity_language import interpret_quantity
from .quantitative_reasoning import _calculate
from .reasoning_workspace import ReasoningWorkspace, Relation


_WORD = r'[^\W\d_]+(?:[-’\'][^\W\d_]+)*'
_Q = r'[^.!?;,]{1,36}?'
_FRACTIONS = {'un mezzo': Fraction(1, 2), 'metà': Fraction(1, 2), 'la metà': Fraction(1, 2),
              'un terzo': Fraction(1, 3), 'un quarto': Fraction(1, 4), 'un quinto': Fraction(1, 5)}


@dataclass(frozen=True)
class QuantityForm:
    pattern: str
    operations: tuple[tuple[str, str, str, str], ...]
    unit: str
    whole: tuple[str, ...] = ()
    ordered: tuple[tuple[str, str], ...] = ()

    def __post_init__(self):
        object.__setattr__(self, 'pattern', re.compile(self.pattern, re.I))


def _n(name):
    return rf'(?P<{name}>{_Q})'


_COUNT_QUESTION = r'quant[ei] (?:ne )?(?:ho in tutto|sono in tutto|ce ne sono in tutto|tengo|rimangono|restano)'
_FORMS = (
    QuantityForm(rf'su {_n("total")} {_WORD}, {_n("subset")} sono (?P<label>{_WORD})\. '
                 rf'(?:se )?aggiungo (?:altr[ei] )?{_n("added")} (?P=label)'
                 rf'(?: (?:e )?poi tolgo {_n("removed")} (?P=label))?, {_COUNT_QUESTION}',
                 (('add','total','added','subtotal'), ('subtract','subtotal','removed','answer')),
                 '', ('total','subset','added','removed'), (('subset','total'),('removed','subtotal'))),
    QuantityForm(rf'un[ao]? {_WORD} (?:ha|contiene) {_n("total")} {_WORD}\. '
                 rf'ne (?:rimuovo|tolgo) {_n("removed")} (?:e )?poi ne aggiungo {_n("added")}'
                 rf'(?:, ma scarto {_n("discarded")} di quell[ei] aggiunt[ei])?\. {_COUNT_QUESTION}',
                 (('subtract','total','removed','remaining'), ('add','remaining','added','with_additions'),
                  ('subtract','with_additions','discarded','answer')), '',
                 ('total','removed','added','discarded'), (('removed','total'),('discarded','added'))),
    QuantityForm(rf'un[ao]? {_WORD} (?:porta|trasporta) {_n("capacity")} {_WORD} per viaggio\. '
                 rf'quanti viaggi servono per (?:portarne|trasportarne|spostarne) {_n("total")}',
                 (('divide','total','capacity','quotient'), ('round_up','quotient','','answer')),
                 'viaggi', ('capacity','total')),
    QuantityForm(rf'ogni (?P<item>{_WORD}) (?:pien[oa] )?contiene {_n("capacity")} (?P<unit>ml|litri)\. '
                 rf'devo riempire {_n("total")} (?P<items>{_WORD}) e ne ho già riempit[ei] {_n("filled")}\. '
                 r'quanti (?P=unit) servono ancora',
                 (('subtract','total','filled','remaining'), ('multiply','remaining','capacity','answer')),
                 '{unit}', ('total','filled'), (('filled','total'),)),
    QuantityForm(rf'un[ao]? {_WORD} (?:compie|percorre|fa) {_n("total")} tratte di {_n("distance")} km\. '
                 rf'le prime {_n("off")} tratte (?:avvengono|sono percorse) a motore spento\. '
                 r'quanti km (?:fa|percorre) a motore acceso',
                 (('subtract','total','off','active'), ('multiply','active','distance','answer')),
                 'km', ('total','off'), (('off','total'),)),
    QuantityForm(rf'un[ao]? {_WORD} (?:ha|contiene) {_n("total")} {_WORD}\. {_n("fraction")} sono (?P<subset>{_WORD}), '
                 rf'e {_n("part")} de(?:i|gli|lle) (?P=subset) è in (?P<language>{_WORD})\. '
                 r'quant[ei] (?P=subset) sono in (?P=language)',
                 (('multiply','total','fraction','selection'), ('multiply','selection','part','answer')),
                 '{subset}', ('total','selection','answer'), (('fraction','one'),('part','one'))),
    QuantityForm(rf'(?:in (?:un|una) {_WORD} )?un ascensore parte dal piano {_n("start")}, '
                 rf'sale di {_n("up")} piani, scende di {_n("down")} e sale di {_n("again")}\. a che piano arriva',
                 (('add','start','up','upper'), ('subtract','upper','down','lower'), ('add','lower','again','answer')),
                 '', ('start','up','down','again')),
    QuantityForm(rf'{_n("workers")} {_WORD} producono (?:un|una) (?P<item>{_WORD}) ciascun[oa] ogni {_n("period")} minuti\. '
                 rf'dopo {_n("elapsed")} minuti quant[ei] (?P<items>{_WORD}) hanno prodotto',
                 (('divide','elapsed','period','cycles'), ('round_down','cycles','','completed'),
                  ('multiply','workers','completed','answer')), '', ('workers','period','elapsed')),
    QuantityForm(rf'ci sono {_n("workers")} (?P<items>{_WORD}) e ogni (?P<item>{_WORD}) riempie un {_WORD} ogni {_n("period")} minuti\. '
                 rf'dopo {_n("elapsed")} minuti quante unità sono state riempite',
                 (('divide','elapsed','period','cycles'), ('round_down','cycles','','completed'),
                  ('multiply','workers','completed','answer')), '', ('workers','period','elapsed')),
    QuantityForm(rf'ho {_n("total")} euro, ne spendo {_n("spent")}, poi ricevo {_n("pay")} euro per ciascuno di {_n("jobs")} {_WORD}\. '
                 r'quanti euro mi restano',
                 (('subtract','total','spent','remaining'), ('multiply','jobs','pay','earnings'),
                  ('add','remaining','earnings','answer')), 'euro', ('jobs',), (('spent','total'),)),
    QuantityForm(rf'un[ao]? {_WORD} taglia solo pezzi interi da {_n("size")} cm\. quanti pezzi escono da {_n("total")} cm',
                 (('divide','total','size','quotient'), ('round_down','quotient','','answer')), 'pezzi'),
    QuantityForm(rf'un[ao]? {_WORD} costa {_n("total")} euro\. pago {_n("first")} oggi e {_n("second")} del residuo domani\. '
                 r'quanto resta da pagare in euro',
                 (('multiply','total','first','payment'), ('subtract','total','payment','balance'),
                  ('multiply','balance','second','next'), ('subtract','balance','next','answer')),
                 'euro', (), (('first','one'),('second','one'))),
    QuantityForm(rf'un [^.!?;,]{{1,32}} ha {_n("limit")} posti\. fanno {_n("stops")} fermate e a ognuna scendono {_n("out")} '
                 rf'{_WORD} e ne salgono {_n("in")}\. con {_n("total")} {_WORD} iniziali quant[ei] {_WORD} sono a bordo alla fine',
                 (('subtract','in','out','per_stop'), ('multiply','per_stop','stops','delta'), ('add','total','delta','answer')),
                 '', ('limit','stops','out','in','total'),
                 (('total','limit'),('out','total'),('answer','limit'),('in','answer'))),
    QuantityForm(rf'(?:il regolamento fittizio dice che |un foglio fittizio dice che )?'
                 rf'(?:il|la) (?P<first_type>{_WORD}) (?P<first_name>{_WORD}) (?:vale|dura) {_n("left")} (?P<unit>giorni|ore|minuti) '
                 rf'e (?:quell[oa] (?P<alias>{_WORD})|(?:il|la) (?P<second_type>{_WORD}) (?P<second_name>{_WORD})) '
                 rf'(?:vale |dura )?{_n("right")}(?: (?P=unit))?\. '
                 rf'di quant[ei] (?P=unit) (?:è più lung[oa]|(?:dura|vale) di più) (?:il|la) (?P<target>{_WORD}(?: {_WORD})?)',
                 (('subtract','right','left','answer'),), '{unit}', ('left','right')),
)


def _value(raw):
    if raw.casefold() in _FRACTIONS:
        return _FRACTIONS[raw.casefold()]
    quantity = interpret_quantity(raw, 'it')
    return quantity.value if quantity and quantity.precision == 'exact' else None


def _same_unit(singular, plural):
    singular, plural = singular.casefold(), plural.casefold()
    return singular == plural or singular[:-1] == plural[:-1] or singular.endswith('io') and singular[:-1] == plural


def _build(form, match, question):
    values = {'one': Fraction(1)}
    relations = []
    groups = match.groupdict()
    if 'item' in groups and not _same_unit(groups['item'], groups['items']):
        return None
    if 'target' in groups:
        # The target must be the second named quantity, not merely a noun
        # that happens to occur in an instruction or in the first item.
        name = (groups['second_name'] or groups['alias']).casefold()
        category = (groups['second_type'] or groups['first_type']).casefold()
        if groups['first_name'].casefold() == name or groups['target'].casefold() not in (name, f'{category} {name}'):
            return None
    operands = {name for _, left, right, _ in form.operations for name in (left,right) if name}
    operands.update(form.whole)
    operands.update(value for constraint in form.ordered for value in constraint)
    for key, raw in groups.items():
        if key not in operands:
            continue
        if raw is None:
            values[key] = Fraction(0)  # Optional move omitted by the user.
            continue
        value = _value(raw)
        if value is None or value < 0 and key != 'start':
            return None
        values[key] = value
        relations.append(Relation('quantity', key, value, raw, match[0], precision='exact'))
    example = []
    for name, left, right, target in form.operations:
        if left not in values or right and right not in values:
            return None
        a, b = values[left], values.get(right)
        value = (Fraction(ceil(a) if name == 'round_up' else floor(a)) if b is None
                 else _calculate(name, a, b))
        values[target] = value
        relations.append(Relation(name, left, right, question, match[0], target=target, precision='exact'))
        if b is None:
            detail = f'{"arrotondo all’insù" if name == "round_up" else "conto solo i cicli interi"}: {value}'
        else:
            symbol = {'add':'+','subtract':'−','multiply':'×','divide':'÷'}[name]
            detail = f'{a} {symbol} {b} = {value}'
        example.append(detail)
    if (any(values[key].denominator != 1 for key in form.whole)
            or any(values[a] > values[b] for a,b in form.ordered)
            or values['answer'] < 0 and 'start' not in values):
        return None
    unit = form.unit.format(**groups)
    relations.append(Relation('quantity_goal','answer',unit,question,question))
    return ReasoningWorkspace(tuple(relations)), values['answer'], unit, example


def quantity_problem_reply(message):
    envelope = split_exact_request(message)
    if envelope is None:
        return None
    text, contract = envelope
    if contract not in ('number', 'prose') or len(text) > 1600 or not text.endswith('?') and contract != 'number':
        return None
    body = text.rstrip('? ')
    for form in _FORMS:
        match = form.pattern.fullmatch(body)
        if match is None:
            continue
        try:
            result = _build(form, match, body.rsplit('. ',1)[-1])
        except (ValueError, ZeroDivisionError):
            return None
        if result is None:
            return None
        workspace, value, unit, steps = result
        number = terminating_decimal(value) or str(value)
        formatted = f'{number} {unit}'.rstrip()
        answer = number if contract == 'number' else f'Il risultato è {formatted}. {". ".join(steps)}.'
        decision = {'source': 'quantity_relations', 'scope':'stated_premises', 'choice':'reason',
                    'status':'host_required', 'outcome':'entailed', 'precision':'exact',
                    'solution':str(value), 'unit':unit, 'workspace':workspace.trace(workspace.relations),
                    'premise_coverage':'complete_for_this_interpretation'}
        return (answer, 'verified_calculation', [message.strip()]), decision
    return None
