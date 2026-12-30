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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory',type=Path)
    parser.add_argument('--seed',type=int)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    build = root / '.allma-build'
    frozen = {name:hashlib.sha256((build/name).read_bytes()).hexdigest() for name in
              ('index.json','runtime.zip','launcher/main.py','launcher/runtime_loader.py','launcher/service.py')}
    seed = args.seed if args.seed is not None else secrets.randbits(64)
    prompts, keys = generate(seed)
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
