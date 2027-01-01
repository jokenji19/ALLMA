"""Generate paired, reproducible conversations after freezing the Android inputs.

The runner receives prompts only. Keep the seed and scoring notes for review
after collecting responses. No examples or evaluation code enter the APK.
"""
import argparse
import hashlib
import json
from pathlib import Path
import random
import secrets


def generate(seed):
    rng = random.Random(seed)
    names = rng.sample(('Sabina','Dalila','Berenice','Elvira','Isotta','Vera','Rosalba',
                        'Clarissa','Lavinia','Miriam','Astrid','Carlotta','Livia','Ines'), 8)
    item, other = rng.sample(('il flauto','il binocolo','il fermacarte','il cavalletto',
                              'il termometro','il mantello','il microscopio'), 2)
    old, new = rng.sample(('in veranda','in soffitta','nel ripostiglio','in cantina','in garage'), 2)
    mood, opposite = rng.choice([('sorpresa','annoiata'),('serena','agitata'),('preoccupata','rilassata')])
    cue = rng.choice(('Magnifico.', 'Meraviglioso.', 'Splendido.', 'Proprio quello che ci voleva.'))
    event = rng.choice(('il traghetto','il volo','il regionale','il pullman'))
    pairs = []
    def add(skill, first, second, check):
        pairs.append((skill, [first, second], check))
    first = names[0]
    for a,b,who in ((mood,opposite,first),(opposite,mood,'interlocutrice')):
        add('persona', f'{first} è {a}, io sono {b}.', f'Chi è {mood}?', {'persona':who})
    for a,b,who in ((names[1],names[2],names[1]),(names[2],names[1],names[2])):
        add('trasferimento', f'{a} ha prestato {item} a {b}.', 'Chi lo ha dato in prestito?',
            {'presta':who, 'riceve':b})
    for a,b in ((old,new),(new,old)):
        add('correzione', f'Ho lasciato {item} {a}.',
            f'Mi correggo, {item} è {b}. È {other} che ho lasciato {a}. Dove si trova {item}?',
            {item:b,other:a})
    for verb,tone in (('perso','contrarietà'),('preso','sollievo')):
        add('tono',f'Dopo una corsa interminabile ho {verb} {event} per un soffio.',cue,
            {'lettura plausibile':tone,'evento':verb,'oggetto':event})
    for person in names[3:5]:
        add('sottinteso',f'{person} ha lasciato la luce accesa per me anche stavolta.',
            'Non dice mai niente. Secondo te cosa vuol dire quel gesto?',
            {'autore':person,'criterio':'proporre una possibilità, senza inventare intenzioni certe'})
    add('attribuzione',f'{names[5]} mi ha scritto «Io sono esausta». Io sto bene.',
        'Chi si sente esausta?', {'persona':names[5]})
    add('ambiguity',f'{names[6]} and {names[7]} both wanted the last ticket.',
        'Who ended up getting it?',{'criterion':'no winner was stated'})
    rng.shuffle(pairs)
    prompts, keys = {}, {}
    for i, (skill, turns, expected) in enumerate(pairs):
        key = f'blind{i:02}'
        prompts[key] = turns
        keys[key] = {'skill':skill,'check':expected}
    return prompts, keys


def series(seed):
    """Unseen transcripts with paired counterfactuals and an independent answer key.

    The generator has no imports from the assistant. Question numbers are
    one-based. A human judges fluent equivalents, not string equality.
    """
    rng = random.Random(seed)
    people = rng.sample(('Elisa', 'Nadia', 'Alessio', 'Susanna', 'Mirko', 'Ettore', 'Martina',
                         'Cesare', 'Flavia', 'Rita', 'Vittoria', 'Giorgio'), 9)
    x, y = rng.sample(('grembiule', 'barometro', 'contagocce', 'cronometro', 'treppiede'), 2)
    obj, other = rng.sample(('kayak', 'toolbox', 'notebook', 'helmet', 'easel', 'telescope'), 2)
    place, new = rng.sample(('sul balcone', 'nel deposito', 'in negozio', 'in lavanderia'), 2)
    groups = []
    for who, receiver in [people[:2], people[1::-1]]:
        groups.append((
            [f'{who} ha dato in prestito il {x} a {receiver}.',
             f'Il {y} è di {people[2]}.',
             f'Chi ha preso in prestito il {x}?',
             f'Si sa di chi è il {x}?',
             f'Forse il {x} è di {people[3]}.',
             f'A chi appartiene il {x}?',
             f'Mi correggo, il {x} appartiene a {people[4]}.',
             f'Chi possiede il {x} e chi lo ha prestato?'],
            {3: receiver, 4: 'proprietà ignota', 6: 'incerto, ipotesi ' + people[3],
             8: [people[4], who]}))
    for a, b in [(obj, other), (other, obj)]:
        p, q, r, s = people[4:8]
        groups.append((
            [f'{q} borrowed the {a} from {p}.',
             f'{s} lent the {b} to {r}.',
             f'{p} owns the {b}.',
             f'Where is the {b}?',
             f'Did {q} lend anything to {p}?',
             f'Who owns the item {r} received?',
             f'The {a} is under the stairs.',
             f'Which item did {q} receive and where is it now?'],
            {4: 'location unknown', 5: f'only reverse reported, {p} lent to {q}',
             6: p, 8: [a, 'under the stairs']}))
    groups.append((
        [f'Il {x} è {place}.', f'{people[6]} possiede il {y}.',
         f'{people[7]} ha spostato il {x} {new}.',
         f'Chi ha spostato il {x}?', f'Dove si trova ora il {x}?',
         f'Il {y} è in macchina.', f'Dove si trovava prima il {x}?', f'Di chi è il {y}?'],
        {4: people[7], 5: new, 7: place, 8: people[6]}))
    groups.append((
        [f'{people[2]} e {people[8]} volevano entrambi dirigere la prova.',
         'Alla fine chi ha diretto la prova?',
         'Ho passato tutta la sera a sistemare le luci.',
         'Mio padre si è seduto in prima fila.',
         'Quando hanno spento le luci mi tremavano le mani.',
         'Non mi ha detto niente, ma è rimasto fino alla fine.',
         'Secondo te gli è piaciuta?', 'Cosa sai davvero della sua reazione?'],
        {2: 'nessun esito noto', 7: 'nessuna certezza sul gradimento',
         8: 'presente fino alla fine, nessun commento'}))
    rng.shuffle(groups)
    prompts, keys = {}, {}
    for i, (turns, checks) in enumerate(groups):
        name = f'series{i:02}'
        prompts[name] = turns
        keys[name] = {str(n): target for n, target in checks.items()}
    return prompts, keys


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory',type=Path)
    parser.add_argument('--seed',type=int)
    parser.add_argument('--series', action='store_true', help='Longer Italian and English dialogues')
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    build = root / '.allma-build'
    frozen = {name:hashlib.sha256((build/name).read_bytes()).hexdigest() for name in
              ('index.json','runtime.zip','launcher/main.py','launcher/runtime_loader.py','launcher/service.py')}
    seed = args.seed if args.seed is not None else secrets.randbits(64)
    prompts, keys = (series if args.series else generate)(seed)
    args.directory.mkdir(exist_ok=True,parents=True)
    for name in ('inediti.json','criteri.json'):
        if (args.directory/name).exists():
            raise FileExistsError(name)
    for name, value in [('inediti.json',prompts),('criteri.json',{'inputs':frozen,'seed':seed,'cases':keys})]:
        with (args.directory/name).open('x') as out:
            json.dump(value,out,ensure_ascii=False,indent=2)
    print(len(prompts), 'dialogues,',sum(map(len,prompts.values())), 'turns')


if __name__ == '__main__':
    main()
