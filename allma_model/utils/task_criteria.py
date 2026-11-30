"""Read explicit task requirements and preferences from user text."""

from dataclasses import dataclass
import re

_PREFER = {
    'it': r'(?:(?:lo|la) )?prefer(?:irei|isco)|idealmente|possibilmente|se possibile|meglio se|meglio',
    'en': r'i (?:prefer|would prefer)|i[’\']d prefer|ideally|preferably|if possible',
    'es': r'preferir[ií]a|prefiero|idealmente|si es posible|a ser posible',
}
_REQUIRED = {
    'it': r'requisiti?|vincoli?|obbligatorio|indispensabile|deve|devono|non posso|non voglio|niente|senza|soltanto|solo|al massimo|almeno|massimo|minimo',
    'en': r'requirements?|constraints?|required|(?:(?:i|we|it) )?must|(?:i|we) cannot|only|without|no|at most|at least|maximum|minimum',
    'es': r'requisitos?|restricciones?|obligatorio|debe|deben|no puedo|no quiero|solo|solamente|sin|no m[aá]s de|al menos|como m[aá]ximo',
}
_PREFERENCE_LABEL = r'preferen(?:z[ae]|ces?|cias?)\s*:'
_QUOTED = re.compile(r'```[\s\S]*?(?:```|$)|`[^`]*(?:`|$)|"[^"\n]*"|«[^»]*»|“[^”]*”')
_CLAUSE = re.compile(r'[;!?\n]+|\.(?=\s|$)|,\s+')
_UPDATE = r'(?:anzi|invece|ora|actually|instead|now|en realidad|ahora)[,:]?\s+'
_NEGATED_REQUIREMENT = re.compile(
    r'\b(?:non (?:è|e) (?:obbligatorio|indispensabile)|(?:is|are) not (?:required|mandatory)|no es obligatorio)\b',
    re.I,
)


@dataclass(frozen=True)
class TaskCriteria:
    requirements: tuple[str, ...] = ()
    preferences: tuple[str, ...] = ()

    def guidance(self):
        if not self.preferences:
            return ''
        return ('\nNel compito attuale rispetta i requisiti espliciti dell’utente. '
                'Usa le preferenze per scegliere fra risultati conformi. '
                'Se una preferenza non è realizzabile, dillo e conserva i requisiti. '
                'Applica una correzione chiara al solo punto indicato.')


def read_task_criteria(text):
    """Keep original clause text. Ambiguous, quoted and hypothetical phrases stay in dialogue."""
    if not text or len(text) > 3000:
        return TaskCriteria()
    plain = _QUOTED.sub(lambda match: ' ' * len(match[0]), text)
    mandatory, preferred = [], []
    required = '|'.join(_REQUIRED.values())
    preference = '|'.join(_PREFER.values())
    for part in _CLAUSE.split(plain):
        clause = re.sub(r'^(?:' + _UPDATE + r')', '', part.strip(), flags=re.I)
        if not clause or len(clause) > 220:
            continue
        if (re.match(r'^(?:' + preference + r')\b\s*\S', clause, re.I)
                or re.match(_PREFERENCE_LABEL, clause, re.I)):
            preferred.append(clause)
        elif re.match(r'^(?:' + required + r')\b[ :]+\S', clause, re.I):
            # A qualifier like "if possible" makes a requirement-shaped
            # clause optional. An explicit negation is left uninterpreted.
            if _NEGATED_REQUIREMENT.search(clause):
                continue
            target = preferred if re.search(r'\b(?:' + preference + r')\b', clause, re.I) else mandatory
            target.append(clause)
    return TaskCriteria(tuple(dict.fromkeys(mandatory)), tuple(dict.fromkeys(preferred)))


_RANK_TERMS = {
    'it': {
        'price': r'spendere meno|(?:il|la) pi[uù] economic[oa]|un prezzo pi[uù] basso',
        'weight': r'legger[oa]|pi[uù] legger[oa]|(?:il|la) pi[uù] legger[oa]|un peso minore',
        'ram': r'pi[uù] RAM|(?:il|la) con pi[uù] RAM',
        'arrival': r'arrivare prima|l[’\']arrivo pi[uù] presto',
    },
    'en': {
        'price': r'to spend less|the cheapest|a lower price',
        'weight': r'lightweight|lighter|the lightest|lower weight',
        'ram': r'more RAM|the most RAM',
        'arrival': r'to arrive earlier|the earliest arrival|an earlier arrival',
    },
    'es': {
        'price': r'gastar menos|(?:el|la) m[aá]s barat[oa]|un precio menor',
        'weight': r'l[ií]ger[oa]|m[aá]s liger[oa]|(?:el|la) m[aá]s liger[oa]|un peso menor',
        'ram': r'm[aá]s RAM|(?:el|la) que tenga m[aá]s RAM',
        'arrival': r'llegar antes|una llegada m[aá]s temprana',
    },
}


def rank_field(clause, language, allowed):
    """A complete, explicit request to rank by one comparable attribute."""
    marker = r'(?:(?:' + _UPDATE + r'))?(?:' + _PREFER[language] + r')[,:]?\s+'
    for field, text in _RANK_TERMS[language].items():
        if field in allowed and re.fullmatch(marker + r'(?:' + text + r')', clause, re.I):
            return field
    return None


def order_feasible(rows, field):
    """Sort only with complete comparable values. Keep ties and missing data stable."""
    if not field or len(rows) < 2:
        return rows, False
    values = [measurements.get(field) for _, measurements in rows]
    if any(value is None for value in values) or len({value[1] for value in values}) != 1:
        return rows, False
    return sorted(rows, key=lambda row: row[1][field][0], reverse=field == 'ram'), True



def split_rank(parts, language, allowed):
    """Extract one unambiguous ranking preference from a conjunction."""
    rest, preference = [], None
    for part in parts:
        field = rank_field(part, language, allowed)
        if field is None:
            rest.append(part)
        elif preference is not None and preference != field:
            return None
        else:
            preference = field
    return rest, preference
