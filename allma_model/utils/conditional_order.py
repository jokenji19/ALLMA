"""Possible orderings under explicit necessary and sufficient conditions."""

from dataclasses import replace
from itertools import product
import re

from .order_deduction import parse_order_clause, solve_order
from .reasoning_workspace import Relation


_NAME = r"[^\W_][\w’-]{0,47}"
_CONNECTIVES = {
    'it': ('se', 'solo se', 'se e solo se'),
    'en': ('if', 'only if', 'if and only if'),
    'es': ('si', 'solo si', 'si y solo si'),
}
_NECESSARY_ALIASES = {'it': 'soltanto se', 'en': 'just if', 'es': 'únicamente si'}
_WEATHER = {
    'it': ('non piove', 'piove'),
    'en': ('it does not rain', 'it rains'),
    'es': ('no llueve', 'llueve'),
}
_NAMED_CONDITION = {
    'it': (rf'(?:la )?condizione ({_NAME}) (?:è )?(vera|falsa)', 'vera'),
    'en': (rf'(?:the )?condition ({_NAME}) is (true|false)', 'true'),
    'es': (rf'(?:la )?condición ({_NAME}) es (verdadera|falsa)', 'verdadera'),
}


def condition_literal(text, code):
    value = ' '.join(text.casefold().split())
    if value in _WEATHER[code]:
        return 'rain', value == _WEATHER[code][1]
    syntax, true_value = _NAMED_CONDITION[code]
    if match := re.fullmatch(syntax, value):
        return 'condition:' + match[1], match[2] == true_value
    return None


def parse_condition_clause(text, code):
    normalized = ' '.join(text.split())
    if condition := condition_literal(normalized, code):
        return Relation('condition_assertion', condition[0], condition[1], normalized, source=text)
    sufficient, necessary, equivalent = _CONNECTIVES[code]
    alternate = _NECESSARY_ALIASES[code]
    modes = {sufficient: 'sufficient', necessary: 'necessary', equivalent: 'equivalent', alternate: 'necessary'}
    connector_pattern = rf'{equivalent}|{necessary}|{alternate}|{sufficient}'
    if prefix := re.fullmatch(rf'({connector_pattern}) (.+?), (.+)', normalized, re.I):
        condition_text, relation_text, mode = prefix[2], prefix[3], modes[prefix[1].casefold()]
    elif infix := re.fullmatch(rf'(.+?) ({connector_pattern}) (.+)', normalized, re.I):
        relation_text, connector, condition_text = infix.groups()
        mode = modes[connector.casefold()]
    else:
        return None
    condition = condition_literal(condition_text, code)
    if condition is None:
        return None
    if consequence := condition_literal(relation_text, code):
        return Relation('conditional_fact', consequence[0], consequence[1], normalized, source=text,
                        condition=condition, implication=mode)
    order = parse_order_clause(relation_text, code)
    if len(order) != 1 or order[0].labels:
        return None
    relation = order[0].relation()
    return replace(relation, kind='conditional_precedes', text=normalized, source=text,
                   condition=condition, implication=mode)


def order_question(text, code):
    if code == 'en' and (match := re.fullmatch(rf'does ({_NAME}) (precede|follow|come) (.+)', text, re.I)):
        text = f'{match[1]} {match[2]}s {match[3]}'
    order = parse_order_clause(text, code)
    return (order[0].before, order[0].after) if len(order) == 1 and not order[0].labels else None


def possible_orders(orders, rules, assertions):
    known = {}
    for observation in assertions:
        if known.setdefault(observation.subject, observation.value) != observation.value:
            return []
    atoms = {rule.condition[0] for rule in rules}
    atoms.update(rule.subject for rule in rules if rule.kind == 'conditional_fact')
    unknown = sorted(atoms - known.keys())
    if len(unknown) > 6:
        return None
    participants = tuple(name for rule in rules if rule.kind == 'conditional_precedes'
                         for name in (rule.subject, rule.value))
    worlds = []
    for option in product((False, True), repeat=len(unknown)):
        assignment = {**known, **dict(zip(unknown, option))}
        active = list(orders)
        for rule in rules:
            condition, value = rule.condition
            valid = assignment[condition] == value
            if rule.kind == 'conditional_fact':
                consequence = assignment[rule.subject] == rule.value
                if rule.implication in ('sufficient', 'equivalent') and valid and not consequence:
                    break
                if rule.implication in ('necessary', 'equivalent') and consequence and not valid:
                    break
                continue
            if valid and rule.implication in ('sufficient', 'equivalent'):
                active.append(rule)
            elif not valid and rule.implication in ('necessary', 'equivalent'):
                if rule.subject.casefold() == rule.value.casefold():
                    continue  # Irreflexivity already excludes this precedence.
                # This ordering constraint excludes A before B from total
                # sequences. It is not stored as a user-asserted B before A.
                active.append(replace(rule, subject=rule.value, value=rule.subject))
        else:
            graph = solve_order(active, participants)
            if not graph.cycle:
                worlds.append((graph, assignment))
    return worlds
