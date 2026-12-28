"""Generate ordered conversations and machine-checkable role probes, without answer text."""
import json
from pathlib import Path


def build():
    source = Path(__file__).resolve().parents[1] / 'tests/dialogue/history.json'
    groups = json.loads(source.read_text())
    checks = {}
    people = "Emma Omar Nina Paolo Iris Carlo Olga Fabio Lara Samir Mia Enzo Nora Bruno Ada Leo Mina".split()
    items = ['libro', 'casco', 'cavo', 'quaderno', 'microfono', 'caricatore']
    english = ['book', 'helmet', 'cable', 'notebook', 'microphone', 'charger']
    for i, first in enumerate(people):
        for j, item in enumerate(items):
            giver, last, corrected = [people[(i + j + k) % len(people)] for k in (1, 4, 8)]
            key = f'chain-{i:02}-{j}'
            if j % 2:
                obj = english[j]
                turns = [
                    f'I lent my {obj} to {first}.',
                    f'{giver} returned it to {last}.',
                    f'Who has the {obj} now?',
                    'Who returned it?',
                    f'Actually, {giver} returned it to {corrected}.',
                    f'Who has the {obj} now?',
                    f'Who borrowed the {obj}?',
                    ['Fantastic, I missed my appointment.', 'Great, I made it on time.',
                     'I need to record a demo in five minutes. My sister is playing loud music.'][j//2],
                ]
            else:
                turns = [
                    f'Ho prestato il {item} a {first}.',
                    f'{giver} lo ha restituito a {last}.',
                    f'Chi ha ricevuto il {item} alla fine?',
                    'E chi lo ha restituito?',
                    f'Anzi, {giver} lo ha restituito a {corrected}.',
                    f'Chi ha ricevuto il {item} alla fine?',
                    f'A chi ho prestato il {item}?',
                    ['Fantastico, ho perso la coincidenza.', 'Ottimo, sono arrivato in orario.',
                     'Fra due minuti devo registrare. Mia sorella usa il trapano.'][j//2],
                ]
            groups[key] = [(f'{key}-{k}', value) for k, value in enumerate(turns)]
            for index, person in [(2, last), (3, giver), (5, corrected), (6, first)]:
                checks[f'{key}-{index}'] = (person, sorted({first, giver, last, corrected} - {person}))
    return groups, checks


def review(rows):
    import re
    groups, expected = build()
    seen = set()
    for row in rows:
        case = row['case']
        identity = (row['group'], case)
        assert identity not in seen and (case, row['prompt']) in map(tuple, groups[row['group']])
        seen.add(identity)
        names = set(re.findall(r"\w+", row['text'].casefold()))
        if case in expected:
            target, other = expected[case]
            if target.casefold() not in names or any(x.casefold() in names for x in other):
                yield identity, 'review_role'
        if re.search(r"\b(?:nota della conversazione|la domanda è di chi|estrai dalla nota|identify just the requested person|"
                     r"the prompt (?:asks|instructs) me|il prompt mi (?:chiede|dice)|the user (?:asks|wants)|"
                     r"indica solo la persona richiesta|rispondi in italiano|you can reply to the user)\b", row['text'], re.I):
            yield identity, 'review_instruction'
        if re.search(r"\d{15,}|([^\w\s])\1{7,}", row['text']):
            yield identity, 'review_sequence'
        if not row['generation']:
            yield identity, 'no_generation_metadata'
        if row.get('artifact') or not row['text'].strip() or (row['generation'] and row['generation'].get('finish_reason') != 'stop'):
            yield identity, 'review_delivery'


if __name__ == '__main__':
    import sys
    if len(sys.argv) == 1:
        print(json.dumps(build()[0], ensure_ascii=False))
    else:
        results = [r for f in sys.argv[1:] for r in json.loads(Path(f).read_text())['tests']]
        print(json.dumps(dict(turns=len(results), flags=list(review(results))), indent=2))
