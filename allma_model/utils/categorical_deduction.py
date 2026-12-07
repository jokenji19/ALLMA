"""Check the inference from a shared category to an existential overlap."""
import re

from .output_contract import requested_contract


_WORD = r'[a-zà-öø-ÿ]{2,28}'
_GROUP = rf'{_WORD}(?: {_WORD})?'
_PREMISES = re.compile(
    rf'tutt[ie] (?:i|gli|le) (?P<subject>{_GROUP})(?P<scope> (?:del|della|dell[a-z]+) {_WORD})? '
    rf'sono (?:i |gli |le )?(?P<category>{_GROUP})\. '
    rf'alcun[ie] (?:oggetti |elementi )?(?P<shared>{_GROUP}) sono (?:i |gli |le )?(?P<other>{_GROUP})\. '
    rf'(?:possiamo|si può) (?:concludere|dedurre) che alcun[ie] (?P<left>{_GROUP})'
    rf'(?P<left_scope> (?:del|della|dell[a-z]+) {_WORD})? sono (?:i |gli |le )?(?P<right>{_GROUP})\?'
    r'(?: rispondi (?:solo |soltanto )?sì o no(?: e spiega perché)?[.!]?)?'
)
_RESERVED = {'anche', 'ancora', 'che', 'come', 'dei', 'del', 'degli', 'delle', 'di', 'esclusi', 'meno',
             'mai', 'non', 'ogni', 'o', 'per', 'più', 'senza', 'solo', 'sono', 'tranne', 'tutte', 'tutti'}


def categorical_deduction_reply(message):
    if len(message) > 400:
        return None
    match = _PREMISES.fullmatch(' '.join(message.casefold().split()))
    if not match:
        return None
    subject, category, other = (match[key] for key in ('subject', 'category', 'other'))
    if (match['shared'] != category or match['right'] != other or match['left'] != subject
            or match['left_scope'] not in (None, match['scope'])
            or len({subject, category, other}) != 3
            or (set(f'{subject} {category} {other}'.split()) & _RESERVED)):
        return None
    contract = requested_contract(message)
    answer = ('no' if contract == 'yes_no_it' else
        f'No. Le premesse possono essere vere anche se «{subject}» e «{other}» sono gruppi disgiunti. '
        f'Basta che ci siano elementi «{category}» di entrambi i gruppi, senza alcun elemento in comune.')
    return (answer, 'verified_deduction', []), {'source': 'categorical_counterexample'}
