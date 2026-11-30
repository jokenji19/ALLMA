"""Exact one-draw deduction for three containers with two item categories."""

from dataclasses import dataclass
from itertools import permutations
import re

from .output_contract import requested_contract, requested_word_limit, word_count


@dataclass(frozen=True)
class LabelLanguage:
    opening: str
    conjunction: str
    contents: str
    wrong: str
    draw: str
    retry: str
    lead: str
    branch: str
    brief: str
    need_room: str


_LANGUAGES = {
    'it': LabelLanguage(
        r'(?:hai|ci sono|immagina di avere) (?:tre|3) (?:scatole|contenitori|sacchetti) (?:etichettat[ei]|con (?:le )?etichette|con scritto)',
        'e', r'\bsolo {a}\s*,\s*solo {b}\s*(?:,\s*)?(?:oppure|o|ed?) (?:entrambe|entrambi|tutti e due|{mix})\b',
        r'\btutte(?: e tre)? le etichette sono (?:sbagliate|errate|false)\b',
        r'\b(?:estrarre|pescare|prelevare)\s+(?:un solo|una sola|soltanto un|solo un)\s+[\w-]+\s+da (?:una sola|una|un solo|un)\b',
        r'(?:riprova|riprova a risolverlo|rifai (?:il calcolo|il ragionamento)|prova (?:di nuovo|ancora))',
        'Estrai da «{label}». L’etichetta è errata, quindi contiene un solo tipo.',
        'Se esce il tipo «{item}», la scatola estratta contiene solo quel tipo. {assignments}.',
        'Da «{label}».', 'Serve più spazio.'),
    'en': LabelLanguage(
        r'(?:you have|there are|imagine) (?:three|3) (?:boxes|containers|bags) (?:labelled|labeled|with labels)',
        'and', r'\b(?:only {a}|{a} only)\s*,\s*(?:only {b}|{b} only)\s*(?:,\s*)?(?:or|and) (?:both|{mix})\b',
        r'\b(?:all(?: three)? (?:of the |the )?labels are (?:wrong|incorrect|false|mislabelled|mislabeled)|each label is (?:wrong|incorrect))\b',
        r'\b(?:draw|take|pick)\s+(?:just one|only one|a single|one)\s+[\w-]+\s+from (?:only one|one|a single|a)\b',
        r'(?:try again|solve it again|redo the reasoning)',
        'Draw from “{label}”. Its label is wrong, so it contains only one type.',
        'If you draw “{item}”, that box contains only that type. {assignments}.',
        'Draw from “{label}”.', 'More space needed.'),
    'es': LabelLanguage(
        r'(?:tienes|hay|imagina que tienes) (?:tres|3) (?:cajas|recipientes|bolsas) (?:etiquetad[ao]s|con (?:las )?etiquetas)',
        'y', r'\bsolo {a}\s*,\s*solo {b}\s*(?:,\s*)?(?:o|y) (?:amb[ao]s|{mix})\b',
        r'\btodas(?: las tres)? las etiquetas (?:son|est[aá]n) (?:incorrectas|mal|equivocadas|err[oó]neas)\b',
        r'\b(?:sacar|extraer|tomar)\s+(?:un solo|una sola|solo un|solo una)\s+[\w-]+\s+de (?:una sola|una|un solo|un)\b',
        r'(?:int[eé]ntalo (?:de nuevo|otra vez)|vuelve a resolverlo)',
        'Extrae de «{label}». Su etiqueta es incorrecta, así que contiene un solo tipo.',
        'Si sale el tipo «{item}», esa caja contiene solo ese tipo. {assignments}.',
        'De «{label}».', 'Hace falta más espacio.'),
    'fr': LabelLanguage(
        r'(?:tu as|vous avez|il y a) (?:trois|3) (?:boîtes|boites|contenants|sacs) (?:étiqueté[es]+|avec les étiquettes)',
        'et', r'\b(?:seulement {a}|{a} seulement)\s*,\s*(?:seulement {b}|{b} seulement)\s*(?:,\s*)?(?:ou|et) (?:les deux|{mix})\b',
        r'\btoutes les étiquettes sont (?:fausses|incorrectes|erronées)\b',
        r'\b(?:tirer|prendre|sortir)\s+(?:un seul|une seule)\s+[\w-]+\s+(?:d[’\']une|dans une|d[’\']un)\b',
        r'(?:réessaie|réessayez|essaie encore)',
        'Tire dans « {label} ». Son étiquette est fausse, donc elle contient un seul type.',
        'Si tu tires le type « {item} », cette boîte ne contient que ce type. {assignments}.',
        'Dans « {label} ».', 'Il faut plus de place.'),
}
_NAME = r"[\wÀ-ÿ]+(?:[-’'][\wÀ-ÿ]+)*(?:\s+[\wÀ-ÿ]+(?:[-’'][\wÀ-ÿ]+)*)?"
_CHANGED_RULE = re.compile(
    r'\b(?:tranne|a meno che|eccetto|supponi invece|al contrario|unless|except|however|but suppose|'
    r'non è vero che|non tutte|pi[uù] frutti|pu[oò] ripetersi|anche uguali|'
    r'not all|not true that|labels are not|may contain the same|with duplicates|'
    r'salvo|excepto|a menos que|sauf|à moins que)\b', re.I)


@dataclass(frozen=True)
class LabelPuzzle:
    language: str
    labels: tuple[str, str, str]

    def solve(self):
        # Use unique content sets, independent of the wording of each label.
        contents = (frozenset({0}), frozenset({1}), frozenset({0, 1}))
        possibilities = [layout for layout in permutations(range(len(contents)))
                         if all(index != kind for index, kind in enumerate(layout))]
        for index in range(len(contents)):
            outcomes = {}
            for layout in possibilities:
                for item in contents[layout[index]]:
                    outcomes.setdefault(item, []).append(layout)
            if outcomes and all(len(plausible) == 1 for plausible in outcomes.values()):
                return index, {item: outcomes[item][0] for item in sorted(outcomes)}
        return None


def parse_label_puzzle(request):
    if len(request) > 1800 or requested_contract(request) is not None:
        return None
    plain = ' '.join(request.strip().strip('()').split())
    if _CHANGED_RULE.search(plain):
        return None
    for language, wording in _LANGUAGES.items():
        opening = re.match(wording.opening + r'\s*:?\s+', plain, re.I)
        if opening is None:
            continue
        # The named, mixed label must consist of the first two names.
        names = re.match(
            rf'(?P<a>{_NAME})\s*,\s*(?P<b>{_NAME})\s*,?\s+{wording.conjunction}\s+'
            rf'(?P<mix>(?P=a)\s+{wording.conjunction}\s+(?P=b)|(?P=b)\s+{wording.conjunction}\s+(?P=a))'
            r'\s*[.!:;]\s*(?P<rest>.+)$',
            plain[opening.end():].translate(str.maketrans('', '', '«»“”"')), re.I)
        if not names or names['a'].casefold() == names['b'].casefold():
            continue
        rest = names['rest']
        a, b, mix = (re.escape(names[key]) for key in ('a', 'b', 'mix'))
        if language == 'fr':
            a, b = r'(?:des )?' + a, r'(?:des )?' + b
        composition = wording.contents.format(a=a,b=b,mix=mix)
        if (re.search(composition, rest, re.I) and re.search(wording.wrong, rest, re.I)
                and re.search(wording.draw, rest, re.I) and '?' in rest):
            return LabelPuzzle(language, (names['a'],names['b'],names['mix']))
    return None


def _retry_request(text):
    return any(re.fullmatch(words.retry, text.strip().rstrip('!.? '), re.I)
               for words in _LANGUAGES.values())


def label_deduction_reply(request, history=()):
    puzzle = parse_label_puzzle(request)
    limit = requested_word_limit(request)
    if puzzle is None and _retry_request(request):
        for offset in range(len(history)-2, -1, -2):
            user, assistant = history[offset:offset+2]
            if user.role != 'user' or assistant.role != 'assistant':
                break
            if not _retry_request(user.content):
                puzzle = parse_label_puzzle(user.content)
                limit = requested_word_limit(user.content)
                break
    if puzzle is None or (resolved := puzzle.solve()) is None:
        return None
    index, outcomes = resolved
    labels = puzzle.labels
    wording = _LANGUAGES[puzzle.language]
    rows, terse = [], []
    for item, layout in outcomes.items():
        pairs = ', '.join(f'«{label}» → {labels[layout[box]]}'
                          for box, label in enumerate(labels) if box != index)
        rows.append(wording.branch.format(item=labels[item], assignments=pairs))
        terse.append(f'**{labels[item]}**: {pairs}.')
    answer = wording.lead.format(label=labels[index]) + '\n\n' + '\n\n'.join(rows)
    source = 'verified_deduction'
    if limit is not None and word_count(answer) > limit:
        # The shorter rendering still states the chosen box and both outcomes.
        answer = wording.brief.format(label=labels[index]) + '\n\n' + '\n\n'.join(terse)
        if word_count(answer) > limit:
            answer = wording.need_room
            if word_count(answer) > limit:
                answer = {'it':'Spazio?', 'en':'Space?', 'es':'¿Espacio?', 'fr':'Place?'}[puzzle.language]
            source = 'deduction_limit'
    decision = {'choice':'reason', 'status':'host_required', 'source':'constraint_enumeration',
                'scope':'stated_premises', 'branch_count':len(outcomes), 'word_limit':limit,
                'observed_word_count':word_count(answer)}
    return (answer, source, []), decision
