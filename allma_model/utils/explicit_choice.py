"""Resolve a closed choice from explicit requirements and named option facts."""

import re

from .comparison_values import CLAUSES
from .output_contract import requested_contract
from .task_criteria import read_task_criteria

_WORD = r"[^\W\d_][\w’'-]*"
_FEATURE = rf'{_WORD}(?: {_WORD}){{0,3}}'
_NAME = r"[^\W_][\w’'-]{0,47}"
_MIXED = re.compile(r'\b(?:ma|però|e|o|se|tranne|but|and|or|if|unless|except|pero|y|o|si|salvo)\b', re.I)

_SCHEMAS = (
    {
        'article': r'(?:(?:il|lo|la) |l[’\'])?',
        'join': r',\s+|\s+(?:ma|e)\s+',
        'present': r'(?:è |e )?con|contiene|usa|fornisce|include',
        'absent': r'(?:è |e )?senza|non (?:contiene|usa|fornisce|include)',
        'session': r'(?:si svolge|è disponibile|si tiene) (?:di |la |il )?',
        'other': r'si cuoce (?:al forno|in padella|al vapore|alla griglia)',
        'periods': {'mattina': 'mattina', 'pomeriggio': 'pomeriggio', 'sera': 'sera', 'notte': 'notte'},
        'required_absence': r'niente|senza|non posso usare',
        'required_time': r'(?:soltanto|solo) (?:di |la |il )?',
        'query': r'qual[ei](?: (?P<kind>[^\W\d_]+))? (?:sceglieresti|mi consigli|va bene|rientra|è adatta|è adatto)',
        'one_sentence': r'rispondi in (?:una|1) frase',
        'choice': 'Scegli',
        'without': 'senza',
        'session_label': 'di',
        'and': 'e',
        'none': 'Nessuna opzione rispetta tutti i requisiti indicati.',
    },
    {
        'article': r'(?:the )?',
        'join': r',\s+|\s+(?:but|and)\s+',
        'present': r'is with|with|contains|uses|provides|includes',
        'absent': r'is without|without|does not (?:contain|use|provide|include)',
        'session': r'(?:takes place|runs|is available) (?:in the |at )?',
        'other': r'is cooked (?:in the oven|in a pan|on the grill)',
        'periods': {'morning': 'morning', 'afternoon': 'afternoon', 'evening': 'evening', 'night': 'night'},
        'required_absence': r'no|without|i cannot use',
        'required_time': r'only (?:in the |at )?',
        'query': r'which(?: (?P<kind>[^\W\d_]+))? (?:would you choose|do you recommend|fits)',
        'one_sentence': r'(?:answer|respond) in (?:one|1) sentence',
        'choice': 'Choose',
        'without': 'without',
        'session_label': 'in the',
        'and': 'and',
        'none': 'No option meets all the stated requirements.',
    },
    {
        'article': r'(?:(?:el|la) )?',
        'join': r',\s+|\s+(?:pero|y)\s+',
        'present': r'(?:es )?con|contiene|usa|proporciona|incluye',
        'absent': r'(?:es )?sin|no (?:contiene|usa|proporciona|incluye)',
        'session': r'(?:se imparte|se realiza|est[aá] disponible) (?:por la |de )?',
        'other': r'se cocina (?:al horno|en sart[eé]n|al vapor|a la parrilla)',
        'periods': {'mañana': 'mañana', 'tarde': 'tarde', 'noche': 'noche'},
        'required_absence': r'sin|no puedo usar',
        'required_time': r'(?:solo|solamente) (?:por la |de )?',
        'query': r'qu[eé](?: (?P<kind>[^\W\d_]+))? (?:elegir[ií]as|recomiendas|cumple)',
        'one_sentence': r'responde en (?:una|1) frase',
        'choice': 'Elige',
        'without': 'sin',
        'session_label': 'por la',
        'and': 'y',
        'none': 'Ninguna opción cumple todos los requisitos indicados.',
    },
)


def _feature_clause(clause, verbs):
    return re.fullmatch(r'(?:' + verbs + rf')\s+(?P<feature>{_FEATURE})', clause, re.I)


def _feature_key(text):
    return re.sub(r'^(?:un|una|a|an) ', '', text.casefold())


def _period(clause, prefix, periods):
    match = re.fullmatch(prefix + r'(' + '|'.join(periods) + ')', clause, re.I)
    return periods[match[1].casefold()] if match else None


def _named_option(clause, schema):
    match = re.fullmatch(schema['article'] + rf'(?P<kind>{_WORD})\s+(?P<name>{_NAME})\s+(?P<details>.+)',
                         clause, re.I)
    if not match or not match['name'][0].isupper():
        return None
    facts = {}
    for detail in re.split(schema['join'], match['details'], flags=re.I):
        if absence := _feature_clause(detail, schema['absent']):
            field, value = ('feature', _feature_key(absence['feature'])), False
        elif presence := _feature_clause(detail, schema['present']):
            field, value = ('feature', _feature_key(presence['feature'])), True
        elif period := _period(detail, schema['session'], schema['periods']):
            field, value = ('session', ''), period
        elif re.fullmatch(schema['other'], detail, re.I):
            continue
        else:
            return None
        if field in facts and facts[field] != value:
            return None
        facts[field] = value
    return match['kind'].casefold(), match['name'], facts


def _evaluate(message, schema):
    options, required = {}, {}
    question = None
    has_preference = False
    for clause in CLAUSES.split(message):
        clause = ' '.join(clause.strip().lstrip('¿').split())
        if not clause:
            continue
        if match := re.fullmatch(schema['query'], clause, re.I):
            if question is not None:
                return None
            question = (match['kind'] or '').casefold()
        elif match := _feature_clause(clause, schema['required_absence']):
            required['feature', _feature_key(match['feature'])] = False
        elif period := _period(clause, schema['required_time'], schema['periods']):
            if ('session', '') in required and required['session', ''] != period:
                return None
            required['session', ''] = period
        elif option := _named_option(clause, schema):
            kind, name, facts = option
            key = name.casefold()
            if key in options and options[key] != option:
                return None
            options[key] = kind, name, facts
        elif re.fullmatch(schema['one_sentence'], clause, re.I):
            continue
        elif not _MIXED.search(clause) and read_task_criteria(clause).preferences:
            has_preference = True
        else:
            return None
    if question is None or not has_preference or not required or not 2 <= len(options) <= 8:
        return None
    kinds = {kind for kind, _, _ in options.values()}
    if len(kinds) != 1 or (question and question not in kinds):
        return None
    eligible = []
    for _, name, facts in options.values():
        if any(field in facts and facts[field] != value for field, value in required.items()):
            continue
        if not required.keys() <= facts.keys():
            return None  # Missing data is not proof of compliance or exclusion.
        eligible.append(name)
    if len(eligible) > 1:
        return None
    evidence = [f"{schema['without']} {feature}" if field == 'feature' else f"{schema['session_label']} {value}"
                for (field, feature), value in required.items()]
    reasons = (' ' + schema['and'] + ' ').join(evidence)
    answer = f"{schema['choice']} {eligible[0]}: {reasons}." if eligible else schema['none']
    return (answer, 'verified_deduction', []), {
        'choice': 'reason', 'status': 'host_required', 'source': 'explicit_choice',
        'option_count': len(options), 'requirement_count': len(required),
    }


def explicit_choice_reply(message):
    if len(message) > 3000 or requested_contract(message) is not None:
        return None
    for schema in _SCHEMAS:
        result = _evaluate(message, schema)
        if result is not None:
            return result
    return None
