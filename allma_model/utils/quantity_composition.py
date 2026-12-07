"""Compile repeated groups and quantities with units into the same arithmetic workspace."""

from dataclasses import dataclass
from fractions import Fraction
from math import ceil, floor
import re

from .exact_calculation import terminating_decimal
from .exact_request import split_exact_request
from .quantitative_reasoning import _calculate
from .quantity_semantics import _DELIMIT, _WORD, _quantity_prefix, _same_item
from .reasoning_workspace import ReasoningWorkspace, Relation


@dataclass(frozen=True)
class Amount:
    value: Fraction
    unit: str
    source: str


_DISTANCE = {'m': Fraction(1), 'metri': Fraction(1), 'km': Fraction(1000), 'chilometri': Fraction(1000)}
_MOVE = re.compile(r'(?:ne )?(regalo|tolgo|rimuovo|aggiungo|aggiungiamo) (.+)', re.I)
_START = re.compile(r'(?:ho|ci sono|devo spedire|occorre spedire|devo trasportare) (.+)',re.I)
_EACH = r'(?:ciascun[oa]|ognun[oa])'
_RATE = re.compile(rf'(?:in ogni (?P<inside>{_WORD}) (?:entrano|ci stanno)|'
                   rf'(?:un[ao]?|lo) (?P<container>{_WORD}) (?:contiene|porta)) '
                   r'(?:al massimo |esattamente )?(?P<amount>.+?)'
                   rf'(?: e posso spedire anche un[ao]? (?P<partial>{_WORD}) non pien[oa])?',re.I)
_CAPACITY_GOAL = re.compile(rf'quant[ei] (?P<unit>{_WORD}) (?:'
                            rf'(?P<full>inter[ei]) posso riempire|(?:mi )?servono(?: per sistemarli tutti|'
                            rf' se posso usarne un[oa] non pien[oa]| se uso un[ao]? (?P<per_trip>{_WORD}) per spedizione)?)',re.I)
_DISTANCE_GOAL = re.compile(r'(?:quant[ei]) (km|chilometri|m|metri) (?:percorro|ho percorso|faccio) '
                            r'(?:in totale|complessivamente)',re.I)
_COUNT_GOAL = re.compile(rf'quant[ei] (?P<unit>{_WORD}) (?:rimangono|restano|ci sono|ci sono in tutto)',re.I)


def _amount(text, source, allow_one=False):
    quantity, remainder=_quantity_prefix(text,'it')
    if quantity is None and allow_one and (one:=re.fullmatch(rf'un[ao]? ({_WORD})(?: sfus[oa])?',text,re.I)):
        return Amount(Fraction(1),one[1],source)
    if quantity is None or quantity.precision!='exact' or quantity.value<0:
        return None
    if unit:=re.fullmatch(rf'({_WORD})(?: inter[ei]| sfus[ei]| ciascun[oa])?',remainder,re.I):
        return Amount(quantity.value,unit[1],source)
    return None


class Calculation:
    def __init__(self):
        self.relations=[]

    def input(self,name,amount, *, kind='quantity', target=None):
        self.relations.append(Relation(kind,name,amount.value,amount.source,source=amount.source,
                                       target=target or amount.unit,precision='exact'))
        return amount.value

    def apply(self,operation,left,right,source,target,values):
        a,b=values[left],values.get(right)
        result=(Fraction(ceil(a) if operation=='round_up' else floor(a)) if b is None
                else _calculate(operation,a,b))
        self.relations.append(Relation(operation,left,right,source,source=source,target=target,precision='exact',
                                       basis='derived_operation'))
        values[target]=result
        return result

    def reply(self,value,unit,question,number_only):
        proof=tuple(self.relations)+(Relation('quantity_goal','answer',unit,question,source=question,
                                              basis='user_request'),)
        workspace=ReasoningWorkspace(proof)
        formatted=terminating_decimal(value) or str(value)
        answer=formatted if number_only else f'Il risultato è {formatted} {unit}.'
        decision={'source':'quantity_composition','status':'host_required','scope':'stated_premises',
                  'choice':'reason','outcome':'entailed','precision':'exact','solution':str(value),
                  'unit':unit,'workspace':workspace.trace(proof)}
        return (answer,'verified_calculation',list(dict.fromkeys(r.source for r in proof))),decision


def _capacity(clauses,question,goal,number_only):
    amount=capacity=None
    container=None
    for clause in clauses:
        if cap:=_RATE.fullmatch(clause):
            if capacity is not None:
                return None
            container=cap['inside'] or cap['container']
            if cap['partial'] and not _same_item(container,cap['partial'],'it'):
                return None
            capacity=_amount(cap['amount'],clause)
        elif start:=_START.fullmatch(clause):
            if amount is not None:
                return None
            amount=_amount(start[1],clause)
        else:
            return None
    if goal['per_trip'] and goal['unit'].casefold()!='spedizioni':
        return None
    expected_container=goal['per_trip'] or goal['unit']
    if (not amount or not capacity or not capacity.value or not _same_item(container,expected_container,'it')
            or not _same_item(capacity.unit,amount.unit,'it')
            or amount.value.denominator!=1 or capacity.value.denominator!=1):
        return None
    calc=Calculation()
    v={'total':calc.input('total',amount,kind='quantity_total'),
       'capacity':calc.input('capacity',capacity,kind='quantity_rate')}
    calc.apply('divide','total','capacity',question,'quotient',v)
    result=calc.apply('round_down' if goal['full'] else 'round_up','quotient','',question,'answer',v)
    return calc.reply(result,goal['unit'],question,number_only)


def _distance(clauses,question,goal,number_only):
    if len(clauses)<2:
        return None
    first=re.fullmatch(r'(?:percorro|faccio) (.+?) tratte (?:di|da) (.+?) ciascuna',clauses[0],re.I)
    if first is None:
        return None
    count, remainder=_quantity_prefix(first[1],'it')
    per_leg=_amount(first[2],clauses[0])
    if (not count or count.precision!='exact' or remainder or count.value<0 or count.value.denominator!=1
            or not per_leg or per_leg.unit.casefold() not in _DISTANCE):
        return None
    calc=Calculation()
    v={'legs':calc.input('legs',Amount(count.value,'tratte',clauses[0])),
       'distance':calc.input('distance',per_leg,kind='quantity_rate')}
    calc.apply('multiply','legs','distance',clauses[0],'initial',v)
    distances=[(per_leg,'initial')]
    for i,clause in enumerate(clauses[1:],1):
        extra=re.fullmatch(r'(?:(?:e )?(?:poi|alla fine) )?(?:percorro|cammino per) altri (.+)',clause,re.I)
        amount=_amount(extra[1],clause) if extra else None
        if not amount or amount.unit.casefold() not in _DISTANCE:
            return None
        key=f'leg_{i}'
        v[key]=calc.input(key,amount)
        distances.append((amount,key))
    accumulated=None
    for i,(amount,key) in enumerate(distances):
        ratio=_DISTANCE[amount.unit.casefold()]/_DISTANCE[goal[1].casefold()]
        if ratio!=1:
            scale=f'conversion_{i}'
            calc.relations.append(Relation('unit_conversion',amount.unit,ratio,question,source=question,
                                           target=goal[1],precision='exact',basis='unit_definition'))
            v[scale]=ratio
            calc.apply('multiply',key,scale,question,scale+'_value',v)
            key=scale+'_value'
        if accumulated is not None:
            destination=f'total_{i}'
            calc.apply('add',accumulated,key,question,destination,v)
            key=destination
        accumulated=key
    return calc.reply(v[accumulated],goal[1],question,number_only)


def _groups(clauses,question,goal,number_only):
    first=_START.fullmatch(clauses[0])
    if first is None or len(clauses)<2:
        return None
    groups_text=re.split(rf'\s+da\s+|\s+{_EACH} con\s+',first[1],maxsplit=1,flags=re.I)
    base=_amount(groups_text[0],clauses[0])
    if not base or base.value.denominator!=1:
        return None
    tail=clauses[1:]
    if len(groups_text)==2:
        amounts=groups_text[1]
        source=clauses[0]
    elif nesting:=re.fullmatch(rf'{_EACH} con (.+)',tail[0],re.I):
        amounts=nesting[1]
        source,tail=tail[0],tail[1:]
    else:
        return None
    units=[base]
    for fragment in re.split(r' da ',amounts,flags=re.I):
        each=_amount(fragment,source)
        if (not each or each.value.denominator!=1 or each.value<1
                or any(_same_item(each.unit,previous.unit,'it') for previous in units)):
            return None
        units.append(each)
    if len(units)>4 or not _same_item(units[-1].unit,goal['unit'],'it'):
        return None
    calc=Calculation()
    v={}
    for i,entry in enumerate(units):
        key=f'group_{i}'
        v[key]=calc.input(key,entry,kind='quantity_rate' if i else 'quantity_total',
                          target=units[i-1].unit if i else None)
    v['one']=Fraction(1)
    per_unit=['']*len(units)
    accumulated='one'
    for i in range(len(units)-1,-1,-1):
        per_unit[i]=accumulated
        destination=f'contained_{i}'
        calc.apply('multiply',f'group_{i}',accumulated,units[i].source,destination,v)
        accumulated=destination
    moved=False
    for i,clause in enumerate(tail):
        move=_MOVE.fullmatch(clause)
        if not move:
            return None
        for k,change in enumerate(re.split(r' e ',move[2],flags=re.I)):
            item=_amount(change,clause,allow_one=True)
            if not item or item.value.denominator!=1:
                return None
            assoc=next((j for j,entry in enumerate(units) if _same_item(item.unit,entry.unit,'it')),None)
            packed=assoc is not None and assoc<len(units)-1
            if assoc is None or packed and (moved or not re.search(r'\binter[ei]\b',change,re.I)):
                return None
            if packed and not move[1].casefold().startswith('aggiung'):
                # The stock can contain enough loose items without containing
                # the requested number of complete groups.
                available=Fraction(1)
                for entry in units[:assoc+1]:
                    available*=entry.value
                if item.value>available:
                    return None
            key=f'move_{i}_{k}'
            v[key]=calc.input(key,item)
            calc.apply('multiply',key,per_unit[assoc],clause,key+'_items',v)
            calc.apply('add' if move[1].casefold().startswith('aggiung') else 'subtract',
                       accumulated,key+'_items',clause,key+'_total',v)
            accumulated=key+'_total'
            moved=True
            if v[accumulated]<0:
                return None
    return calc.reply(v[accumulated],goal['unit'],question,number_only)


def quantity_composition_reply(message):
    if len(message)>1600:
        return None
    envelope=split_exact_request(message)
    if not envelope or envelope[1] not in ('number','prose'):
        return None
    text,contract=envelope
    if contract=='prose' and not text.endswith('?'):
        return None
    parts=[]
    for sentence in _DELIMIT.split(text.rstrip('? ')):
        parts.extend(part.strip() for part in re.split(
            r'\s+(?:e\s+)?(?=(?:poi|alla fine) (?:percorro|cammino per) altri )',sentence,flags=re.I)
                     if part.strip())
    if not 3<=len(parts)<=12:
        return None
    question=parts.pop()
    modes=((_CAPACITY_GOAL,_capacity),(_DISTANCE_GOAL,_distance),(_COUNT_GOAL,_groups))
    for pattern,compile_problem in modes:
        if goal:=pattern.fullmatch(question):
            try:
                return compile_problem(parts,question,goal,contract=='number')
            except (ValueError,ZeroDivisionError):
                return None
    return None
