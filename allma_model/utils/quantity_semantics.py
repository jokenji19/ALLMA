"""Compose quantity facts from clauses, preserving their roles and wording."""

from dataclasses import dataclass
from fractions import Fraction
import json
import re

from .exact_calculation import terminating_decimal
from .exact_request import split_exact_request
from .quantity_language import Quantity, interpret_quantity
from .reasoning_workspace import ReasoningWorkspace, Relation


_WORD = r"[^\W\d_]+(?:[’'\-][^\W\d_]+)*"
_TERM = rf'{_WORD}(?: {_WORD})??'
_TOKEN = re.compile(r"[+−-]?[0-9]+(?:[.,][0-9]+|/[1-9][0-9]*)?|[^\W\d_]+(?:[’'\-][^\W\d_]+)*")
_DELIMIT = re.compile(r'(?<!\d)[.,;]|[.,;](?!\d)|[;\n]+')
_SUFFIX = re.compile(r'\?\s*(answer with only a number|responde solo con un número)[.!]?$',re.I)
_CATEGORY = {
    'it': r'verd[ei]|ross[oaie]|blu|giall[oaie]|bianch[ei]|bianc[oa]|ner[oaie]|scur[oaie]|chiar[oaie]',
    'en': r'blue|red|green|yellow|white|black|dark|light',
    'es': r'azul(?:es)?|roj[oa]s?|verd[es]+|amarill[oa]s?|blanc[oa]s?|negr[oa]s?',
}


@dataclass(frozen=True)
class Language:
    initial: str
    subset: str
    positive: str
    negative: str
    negation: str
    join: str
    total: str
    question: tuple[str, ...]


_LANG = {
    'it': Language(
        rf"(?:(?:all['’]inizio|in [^,.;]{{1,35}}?|nel (?:mio )?{_WORD}|nella {_WORD}) )?"
        r'(?:ho|abbiamo|ci sono|ce ne sono|parto da|partiamo da)',
        r'di cui|fra cui|tra cui',
        r'(?:[nN]e )?(?:aggiungo|aggiungiamo|aggiungono|metto|ricevo(?: un rimborso di)?|riceviamo|entrano)|mi rimborsano',
        r'(?:ne )?(?:tolgo|tolgono|rimuovo|regalo|consegno|consegniamo|buttano|escono|spendo|pago)',
        r'non ',r'(?:e )?poi |quindi |e ',r'in tutto|in totale|complessivamente',
        (r'quant[ei] (?:(?:ce ne|ci) sono|ne (?:ho|abbiamo|restano|rimangono)|sono|rimangono|restano)'
         r'(?: in tutto| in totale| ora| adesso| ancora| alla fine| complessivamente)?',
         rf'quant[ei] (?P<term>{_TERM}) (?:(?:ci )?sono|rimangono|restano|ho|abbiamo)'
         r'(?: in tutto| in totale| ora| adesso| alla fine| complessivamente)?',
         r'quanto denaro mi resta', r'quanti euro mi restano')),
    'en': Language(
        rf'(?:(?:initially|at first|in the {_WORD}) )?(?:i have|we have|there are|i start with)',
        r'of which|including',r'(?:i |we )?(?:add|receive)',r'(?:i |we )?(?:take away|remove|give away|spend)',
        r'i (?:do not|don[’\']t) ',r'and then |then |and ',r'in total|altogether',
        (rf'how many (?P<term>{_TERM}) (?:are there|remain|are left|do i have)(?: in total| now| altogether)?',)),
    'es': Language(
        rf'(?:(?:al principio|en (?:el |la )?{_WORD}) )?(?:tengo|tenemos|hay|parto de)',
        r'de las cuales|de los cuales|de ellas|incluidos',r'(?:añado|agrego|recibo)',r'(?:quito|retiro|regalo|gasto)',
        r'no ',r'(?:y )?luego |y |después ',r'en total',
        (rf'cu[aá]nt[oa]s (?P<term>{_TERM}) (?:quedan|hay|tengo)(?: en total| ahora| al final)?',)),
}


@dataclass(frozen=True)
class Fact:
    role: str
    amount: Quantity
    item: str
    category: str
    text: str


@dataclass(frozen=True)
class AnswerShape:
    language: str
    request: str
    noun: str
    category: str
    number_only: bool
    unlisted: bool = False


@dataclass(frozen=True)
class InformationGap:
    kind: str
    subject: str
    text: str
    prompt: str


_UNLISTED = {
    'it': (r' (?:contando|includendo|considerando) anche (?:quell[ei]|gli elementi|gli oggetti) '
           r'(?:che non (?:ti )?ho (?:elencato|indicato|menzionato)|non (?:elencati|indicati|menzionati))$',
           'Per includere anche ciò che non hai elencato, quale quantità di {items} devo aggiungere?'),
    'en': (r' (?:including|counting) (?:even )?(?:the )?(?:ones|items) '
           r'(?:i (?:(?:did not|didn[’\']t) (?:list|mention)|(?:haven[’\']t|have not) (?:listed|mentioned))'
           r'|not listed)$',
           'How many unlisted {items} should I include?'),
    'es': (r' (?:incluyendo|contando) (?:también )?(?:los|las|los elementos) '
           r'(?:que no (?:te )?(?:he )?(?:enumerado|indicado|mencionado|enumeré|indiqué|mencioné)|no enumerados)$',
           '¿Qué cantidad de {items} hay que sumar por lo que queda sin enumerar?'),
}

_CONTAINED = {
    'it': (r' e ', rf'(?P<group>.+?) che (?:contengono|contiene) '
           rf'(?:alcun[ei] (?:delle|degli|dei) altr[ei]|alcun[ei]) (?P<items>{_WORD})',
           'Mi serve il numero totale di {items} dentro {group}. Me lo puoi indicare?'),
    'en': (r' and ', rf'(?P<group>.+?) that (?:contain|contains) some(?: of the other)? (?P<items>{_WORD})',
           'How many {items} are inside {group} altogether?'),
    'es': (r' y ', rf'(?P<group>.+?) que (?:contienen|contiene) '
           rf'algun[oa]s(?: de l[oa]s otr[oa]s)? (?P<items>{_WORD})',
           '¿Qué cantidad de {items} hay en total dentro de {group}?'),
}


def _same_item(a, b, language):
    a, b = a.casefold(), b.casefold()
    if a == b:
        return True
    if language == 'it':
        singular, plural = sorted((a,b), key=lambda word: word[-1:] not in 'oa')
        return ((singular[-1:] in 'aoe' and plural[-1:] in 'ie' and singular[:-1] == plural[:-1])
                or (singular.endswith('io') and singular[:-1] == plural))
    return any(long == short+ending for long,short in ((a,b),(b,a)) for ending in ('s','es'))


def _quantity_prefix(text, language):
    # Consume the longest complete quantity prefix. A failed parse never
    # removes unknown words, directions, conditions or punctuation.
    candidates = []
    end = 0
    for _ in range(8):
        token = _TOKEN.match(text,end)
        if token is None:
            break
        end = token.end()
        if measure := interpret_quantity(text[:end],language):
            candidates.append((measure,text[end:].strip()))
        if end == len(text) or not text[end].isspace():
            break
        end += 1
    return candidates[-1] if candidates else (None,text)


def _term(piece):
    words = piece.split()
    return (words[0], words[1] if len(words)==2 else '') if re.fullmatch(_TERM,piece,re.I) else None


def _value_and_term(piece, language, *, default=''):
    quantity, remaining = _quantity_prefix(piece,language)
    if quantity is None:
        return None
    if remaining:
        name = _term(remaining)
        if default and re.fullmatch(_CATEGORY[language],remaining,re.I):
            name=(default,remaining)
    else:
        name = (default,'') if default else None
    if name is None:
        return None
    return quantity,*name


def _question(message):
    if not isinstance(message,str) or len(message)>1600:
        return None
    explicit = _SUFFIX.search(message)
    numeric = bool(explicit)
    if explicit:
        body = ' '.join(message[:explicit.start()+1].split())
    else:
        envelope = split_exact_request(message)
        if not envelope or envelope[1] not in ('number','prose'):
            return None
        body, output = envelope
        numeric = output=='number'
        if not numeric and not body.endswith('?'):
            return None
    body = body.rstrip('? ')
    # The final question carries an entity and sometimes a category of its own.
    separators = list(_DELIMIT.finditer(body))
    if not separators:
        return None
    last = separators[-1]
    query = body[last.end():].strip().removeprefix('¿')
    raw_query = query
    if location:=re.fullmatch(r'(quanti euro .+?) (nel (?:borsello|portafoglio))',query,re.I):
        if re.search(r'\b'+re.escape(location[2])+r'\b',body[:last.start()],re.I):
            query=location[1]
    for code, syntax in _LANG.items():
        omission = re.search(_UNLISTED[code][0],query,re.I)
        question = query[:omission.start()] if omission else query
        for pattern in syntax.question:
            if match := re.fullmatch(pattern,question,re.I):
                name = (match.groupdict().get('term') or '').strip()
                if question.casefold() in ('quanto denaro mi resta','quanti euro mi restano'):
                    name = 'euro'
                return body[:last.start()],AnswerShape(
                    code,raw_query,*(_term(name) or ('','')),numeric,bool(omission)
                )
    return None


def _move_prefix(syntax):
    # The negated movement is a separate role. Test it before the affirmation.
    negation = syntax.negation + ('(?:add|receive|take away|remove|give away|spend)' if syntax.negation.startswith('i ') else
                                  rf'(?:{syntax.positive}|{syntax.negative})')
    return rf'(?P<negated>{negation})|(?P<positive>{syntax.positive})|(?P<negative>{syntax.negative})'


def _clauses(body, syntax):
    moves = _move_prefix(syntax)
    connector = re.compile(rf'\s+(?:{syntax.join})(?=(?:{moves}) )',re.I)
    # Strip connective punctuation from the clause boundary. Preserve the words
    # actually expressing a quantity, including "di cui" and "non".
    for sentence in _DELIMIT.split(body):
        sentence = sentence.strip()
        if not sentence:
            continue
        start = 0
        for boundary in connector.finditer(sentence):
            yield sentence[start:boundary.start()].strip()
            start = boundary.end()
        yield sentence[start:].strip()


def _initial(text, code, syntax):
    prefix = re.match(rf'(?:{syntax.initial}) ',text,re.I)
    if prefix is None:
        return None
    body = text[prefix.end():]
    # Preserve the distinction between part of a total and an added group.
    sub = re.search(rf'\s+(?P<marker>{syntax.subset})\s+',body,re.I)
    extra = re.search(r'\s+(?:più|plus|más)\s+(?=[0-9A-Za-zàéí])',body,re.I)
    marker = sub or extra
    chunk = body[:marker.start()] if marker else body
    chunk = re.sub(rf'\s+(?:{syntax.total})$','',chunk,flags=re.I)
    if code=='it':
        chunk = re.sub(r'(?<= euro) nel (?:mio )?(?:portafoglio|borsello)$','',chunk,flags=re.I)
    got = _value_and_term(chunk,code)
    if got is None:
        return None
    quantity,item,category = got
    if category:
        # A scoped set (e.g. "24 matite verdi") is not a total plus a subset.
        # Keep that scope; mixed-category input can ask for more evidence.
        item = item+' '+category
    facts = [Fact('total',quantity,item,'',text[:len(text)-len(body)+len(chunk)])]
    if sub:
        if not (part := _subset(body[sub.end():],code,item)):
            return None
        facts.append(Fact('subset',part.amount,part.item,part.category,body[sub.start('marker'):]))
    elif extra:
        add = _value_and_term(body[extra.end():],code,default=item)
        if add is None:
            return None
        facts.append(Fact('add',*add,body[extra.start():].strip()))
    return facts


def _subset(text, code, anchor):
    q, remainder = _quantity_prefix(text,code)
    if q is None or ' ' in anchor:
        return None
    remainder = re.sub(r'^(?:sono|are|son) ','',remainder,flags=re.I)
    names = _term(remainder)
    if not names:
        return None
    a,b = names
    if b and _same_item(a,anchor,code):
        category=b
    elif not b:
        category=a
    else:
        return None
    return Fact('subset',q,anchor,category,text)


def _moves(clause, code, syntax, anchor):
    text = re.sub(rf'^(?:{syntax.join})','',clause,count=1,flags=re.I)
    match = re.match(rf'(?:{_move_prefix(syntax)}) ',text,re.I)
    if not match:
        return None
    role = ('unchanged' if match['negated'] else 'add' if match['positive'] else 'subtract')
    body = re.sub(r'^(?:altre|altri|other|otras|otros) ','',text[match.end():],flags=re.I)
    parts = re.split(r'\s+(?:(?:e|and|y) )(?=[0-9]|'+_WORD+r')',body,flags=re.I)
    # Numeric words join with "and" or "y". Prefer to consume a complete
    # operand before trying a coordination of two explicit operands.
    default = anchor if (re.search(r'\b(?:ne|spendo|pago|rimborsano|gasto)\b',match[0],re.I)
                         or re.search(rf'\b(?:{_CATEGORY[code]})$',body,re.I)) else ''
    if item := _value_and_term(body,code,default=default):
        return [Fact(role,*item,clause)]
    if len(parts)==2:
        entries=[_value_and_term(piece,code,default=default) for piece in parts]
        if all(entries):
            return [Fact(role,*entry,clause) for entry in entries]
    return None


def _container_gap(clause, code, syntax, anchor):
    join, contents, prompt = _CONTAINED[code]
    segments = re.split(join,clause,flags=re.I)
    if len(segments)==1:
        removal = re.match(rf'(?:{syntax.negative}) ',clause,re.I)
        if not removal:
            return None
        moves, group_text = [], clause[removal.end():]
    elif len(segments)==2:
        moves = _moves(segments[0],code,syntax,anchor)
        if not moves or any(m.role!='subtract' or not _same_item(m.item,anchor,code) for m in moves):
            return None
        group_text = segments[1]
    else:
        return None
    if not (container := re.fullmatch(contents,group_text,re.I)):
        return None
    group = _value_and_term(container['group'],code)
    items = container['items']
    if (group is None or group[0].precision!='exact' or group[0].value<=0
            or not _same_item(items,anchor,code)):
        return None
    return moves,InformationGap(
        'contained_count',items,clause,prompt.format(items=items,group=container['group'])
    )


_NOTHING = Quantity(Fraction(0),'exact')
_SIGNS = {'add':1,'subtract':-1,'unchanged':0}
_LABELS = {
    'it': ('Il totale è {value}.','Circa {value}.','Con questi dati il risultato è tra {lo} e {hi}.',
           'Le quantità entrano in conflitto in questo passaggio. «{clause}».',
           'Per ricavare il risultato mi serve un chiarimento su «{clause}».',
           'Quanti elementi {category} c’erano all’inizio?'),
    'en': ('The total is {value}.','About {value}.','The result is between {lo} and {hi}.',
           'The quantities conflict at this step. “{clause}”.',
           'To work out the total, could you clarify “{clause}”?',
           'How many {category} items were there at the start?'),
    'es': ('El total es {value}.','Aproximadamente {value}.','El resultado es entre {lo} y {hi}.',
           'Las cantidades se contradicen en este paso. «{clause}».',
           'Para calcular el resultado, ¿puedes aclarar «{clause}»?',
           '¿Cuántos elementos {category} había al principio?'),
}


def _shift(base, change, sign):
    if not sign:
        return base
    lower, upper = [q.value if q.precision=='interval' else (q.value,q.value) for q in (base,change)]
    if base.precision=='approximate' or change.precision=='approximate':
        if base.precision=='interval' or change.precision=='interval':
            return None  # The approximation has no specified bounds.
        return Quantity(base.value+sign*change.value,'approximate')
    if sign<0:
        upper=(-upper[1],-upper[0])
    bounds=(lower[0]+upper[0],lower[1]+upper[1])
    return Quantity(bounds,'interval') if 'interval' in (base.precision,change.precision) else Quantity(bounds[0],'exact')


def _under(a,b):
    """Only establish an inequality when the stated ranges are disjoint."""
    if 'approximate' in (a.precision,b.precision):
        return False
    top = a.value[1] if a.precision=='interval' else a.value
    bottom = b.value[0] if b.precision=='interval' else b.value
    return top < bottom


def verbatim_quantity_clause(text, original):
    pattern = r'\s+'.join(re.escape(word) for word in text.split())
    return match[0] if (match := re.search(pattern, original)) else text


def _render(facts, shape, original, unparsed=None, gap=None):
    relations = tuple(
        Relation(f'quantity_{f.role}',f.item,f.amount.value,f.text,source=verbatim_quantity_clause(f.text,original),
                 precision=f.amount.precision,target=f.category or None) for f in facts)
    goal_noun = shape.noun or facts[0].item
    goal = Relation('quantity_goal',goal_noun,shape.category or 'total',shape.request,
                    source=verbatim_quantity_clause(shape.request,original),basis='user_request')
    relations = (*relations,goal)
    if gap:
        relations = (*relations,Relation('information_gap',gap.subject,gap.kind,gap.text,
                                         source=verbatim_quantity_clause(gap.text,original),
                                         basis='user_request' if shape.unlisted else 'user_statement'))
    workspace = ReasoningWorkspace(relations)
    _,approx,interval,conflict,clarify,category_prompt = wording = _LABELS[shape.language]
    subsets = {}
    total = None
    answer, outcome, precision, value = '', 'entailed', None, None
    scopes = {f.category.casefold() for f in facts if f.category and f.role=='subset'}
    for f in facts:
        if f.role=='total':
            if total and (_under(total,f.amount) or _under(f.amount,total)):
                answer=conflict.format(clause=f.text)
                break
            if total is None or total.precision!='exact' and f.amount.precision=='exact':
                total=f.amount
        elif f.role=='subset':
            key=f.category.casefold()
            existing=subsets.get(key)
            if _under(total,f.amount) or existing and (_under(existing,f.amount) or _under(f.amount,existing)):
                answer=conflict.format(clause=f.text)
                break
            subsets[key]=f.amount
        else:
            sign=_SIGNS[f.role]
            total=_shift(total,f.amount,sign)
            if total is None:
                unparsed=f.text
                break
            if _under(total,_NOTHING):
                answer=conflict.format(clause=f.text)
                break
            key=f.category.casefold()
            if subsets.get(key) is not None:
                subsets[key]=_shift(subsets[key],f.amount,sign)
                if subsets[key] is not None and _under(subsets[key],_NOTHING):
                    answer=conflict.format(clause=f.text)
                    break
            if sign:
                for name in scopes-{key}:
                    subsets[name]=None
            if sign and total.precision=='exact' and total.value==0:
                subsets={name:_NOTHING for name in scopes}
            if any(part is not None and _under(total,part) for part in subsets.values()):
                # Other categories are not known to be disjoint; after a
                # move of an unspecified kind their counts are uncertain.
                subsets={name:None for name in scopes}
    if gap and not answer:
        answer, outcome=gap.prompt,'missing_data'
    elif unparsed:
        answer, outcome=clarify.format(clause=unparsed[:130]),'missing_data'
        if shape.language=='it':
            if re.search(r'\b(?:aggiung\w*|tolg\w*|rimuov\w*) (?:alcun[ei]|qualcun[oa])\b',unparsed,re.I):
                action='aggiungi' if re.search(r'\baggiung',unparsed,re.I) else 'togli'
                answer=f'Qual è la quantità di {facts[0].item} che {action}?'
            elif (condition:=re.match(r'se (.+?) (?=(?:ne )?(?:regalo|tolgo|aggiungo|rimuovo) )',unparsed,re.I)):
                answer=f'Per stabilire il totale devo sapere se succede questo. «{condition[1]}». Si verifica?'
    elif answer:
        outcome='inconsistent'
    elif shape.category and not subsets.get(shape.category.casefold()):
        answer, outcome=category_prompt.format(category=shape.category),'missing_data'
    else:
        result=subsets[shape.category.casefold()] if shape.category else total
        precision, value=result.precision,result.value
        fmt=lambda f:terminating_decimal(f) or str(f)
        if precision=='interval':
            answer=interval.format(lo=fmt(value[0]),hi=fmt(value[1]))
            outcome='interval'
        elif precision=='approximate':
            answer=approx.format(value=fmt(value))
            outcome='approximate'
        else:
            answer=fmt(value) if shape.number_only else wording[0].format(value=fmt(value))
    decision={'source':'quantity_semantics','choice':'reason','scope':'stated_premises','outcome':outcome,
              'status':'host_required','workspace':workspace.trace(workspace.relations),
              'roles':[f.role for f in facts]}
    if precision:
        decision['precision']=precision
        decision[{'exact':'solution','approximate':'estimate','interval':'interval'}[precision]]= (
            [str(x) for x in value] if precision=='interval' else str(value))
    if unparsed:
        decision['unresolved_clause']=unparsed
    if gap and outcome=='missing_data':
        decision['missing_quantity']=gap.kind
    source=('reasoning_clarification' if outcome=='missing_data' else
            'verified_deduction' if outcome in ('inconsistent','approximate','interval') else 'verified_calculation')
    return (answer,source,list(dict.fromkeys(f.text for f in facts))),decision


def quantity_semantic_reply(message):
    parsed = _question(message)
    if parsed is None:
        return None
    body,shape=parsed
    code=shape.language
    language=_LANG[code]
    facts=[]
    anchor=''
    unparsed=None
    gap=None
    for clause in _clauses(body,language):
        if start := _initial(clause,code,language):
            if not anchor:
                anchor=start[0].item
            elif any(f.role in _SIGNS for f in facts):
                # A later assertion could be a snapshot or a new task.
                unparsed=clause;break
            pieces=start
        elif anchor and (marker:=re.match(rf'(?:{language.subset}) ',clause,re.I)):
            part=_subset(clause[marker.end():],code,anchor)
            pieces=[Fact(part.role,part.amount,part.item,part.category,clause)] if part else None
        elif anchor and (move:=_moves(clause,code,language,anchor)):
            pieces=move
        elif anchor and (contained:=_container_gap(clause,code,language,anchor)):
            pieces,gap=contained
            facts.extend(pieces)
            break
        elif anchor and re.search(r'\b(?:sono|are|son)\b',clause,re.I) and (part:=_subset(clause,code,anchor)):
            pieces=[part]
        else:
            unparsed=clause;break
        if not pieces or any(not _same_item(piece.item,anchor,code) for piece in pieces):
            unparsed=clause;break
        facts.extend(pieces)
    if not facts:
        return None
    if shape.unlisted:
        subject=' '.join(filter(None,(shape.noun,shape.category))) or anchor
        prompt=_UNLISTED[code][1].format(items=subject)
        gap=InformationGap('unlisted_count',subject,shape.request,prompt)
    elif shape.noun and not _same_item(shape.noun,anchor,code) and not unparsed:
        return None
    if gap and gap.kind=='contained_count' and shape.category:
        return None
    if len(facts)>38:
        return None
    if any(f.amount.precision=='exact' and f.amount.value<0 for f in facts):
        return None
    return _render(facts,shape,message,unparsed,gap)


def verified_numeric_json(body, key):
    """Serialize an exact quantity result when the request identifies its goal."""
    if not body:
        return None
    explicit_question = body.endswith('?')
    if not explicit_question:
        if key.casefold() not in {'rimaste', 'rimasti', 'rimanenti', 'restanti'}:
            return None
        body = body.rstrip('.; ') + '. Quante ne rimangono?'
    result = quantity_semantic_reply(body + ' Rispondi solo con un numero.')
    if result is None:
        return None
    (value, source, _), proof = result
    if source != 'verified_calculation' or proof.get('precision') != 'exact':
        return None
    if not explicit_question and not {'add', 'subtract'} & set(proof['roles']):
        return None
    if not re.fullmatch(r'-?(?:0|[1-9]\d*)(?:\.\d+)?', value):
        return None
    return '{' + json.dumps(key, ensure_ascii=False) + ':' + value + '}', proof
