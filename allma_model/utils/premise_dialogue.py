"""Recognize explicit missing inputs and ask for the relevant evidence."""

import re

from .quantity_language import interpret_quantity
from .reasoning_workspace import ReasoningWorkspace, Relation


_ASK = re.compile(r'\b(?:qual[ei]?|quant[oaie]|chi|quando|dove|che (?:colore|giorno|ora)|citami|mi dai|mi dici|'
                  r'what|which|when|who|how (?:many|much|long)|cu[aá]l|qu[eé] (?:color|d[ií]a|hora))\b', re.I)
_PHOTO = r'foto(?:grafia)?|immagine'
_DOCUMENT = r'scheda|modulo|registro|ricevuta|file|documento|biglietto'
_ABSENT = r'non (?:te l[’\']ho|ti ho|ho|ti abbia) (?:inviat\w*|mandat\w*|allegat\w*|mostrat\w*|dat\w*|riportat\w*|condivis\w*)'
_NO_CONTENT = r'(?:non ho riportato il testo|non ti ho dato (?:né )?il contenuto|senza indicarti (?:data|orario))'
_LONGER = re.compile(r'\b(?:più breve|più lung[oa]|prima dell[’\']altr[oa])\b', re.I)
_UNKNOWN_TIMING = re.compile(r'\b(?:senza (?:indicare |specificare )?(?:tempi|orari|altre indicazioni)|'
                             r'non (?:ho|hai) (?:indicato|specificato) (?:tempi|orari))\b', re.I)
_GRAIN = re.compile(r'\bmanciat[ae]\b[^?]{0,132}\bnon (?:[\wàèéìòù]+ ){0,4}pesat\w*\b', re.I)
_SPLIT = re.compile(
    r'(?:il conto|il documento|la stima|il volume|il totale) (?:indica|indicato è|è) '
    r'(?:un totale )?(?P<value>[^.!?;]{1,70}) (?P<unit>euro|litri|chili|kg)\. '
    r'si può (?:affermare|dire) che le singole (?P<count>[^ ]+) quote siano esattamente '
    r'(?P<share>[^.!?;]{1,40}) (?P=unit) senza (?:sapere|conoscere) come viene divis[oa]\?', re.I,
)


def _ask_for_document(noun):
    if noun == 'biglietto':
        return 'Mi serve il biglietto per verificarlo. Puoi riportare la riga con i dati della partenza?'
    if noun == 'file':
        return 'Puoi incollare l’inizio del file? Mi serve il testo per citare la prima riga.'
    article = 'della' if noun in ('scheda', 'ricevuta') else 'del'
    return f'Puoi incollare la parte {article} {noun} che contiene quel dato?'


def _identify_gap(message):
    if re.search(r'\b(?:photo|image|picture)\b[^.!?]{0,55}\b(?:have not|haven[’\']t|did not|didn[’\']t) '
                 r'(?:attached?|attach|sent|send|shared?|share|shown|show)\b', message, re.I):
        return 'photo', 'Could you attach the photo? I need to see it to identify that detail.'
    if re.search(r'\b(?:foto|imagen)\b[^.!?]{0,55}\bno (?:he|te he) (?:adjuntado|enviado|mostrado|compartido)\b', message, re.I):
        return 'photo', '¿Puedes adjuntar la foto? Así podré comprobar ese detalle.'
    if match := re.search(r'\b(receipt|form|document|file)\b[^.!?]{0,55}\b(?:have not|haven[’\']t|did not|didn[’\']t) '
                          r'(?:attached?|attach|sent|send|shared?|share|shown|show)\b', message, re.I):
        noun = match[1].casefold()
        return noun, f'Could you share the relevant part of the {noun}? The detail has to come from that text.'
    photo = re.search(rf'\b(?:{_PHOTO})\b', message, re.I)
    if photo and (re.search(_ABSENT, message, re.I) or re.search(r'\brimast[ae] sul mio (?:telefono|dispositivo)\b', message, re.I)):
        return 'photo', 'Puoi allegare la foto? Guardandola potrò verificare quel dettaglio.'
    if doc := re.search(rf'\b({_DOCUMENT})\b', message, re.I):
        if re.search(rf'{_ABSENT}|{_NO_CONTENT}', message, re.I):
            noun = doc[1].casefold()
            return noun, _ask_for_document(noun)
    if _LONGER.search(message) and _UNKNOWN_TIMING.search(message) and re.search(r'\b(?:durata|ora esatta|quanto dur)', message, re.I):
        return 'timing', 'Per ricavare l’ora o la durata esatta mi serve il tempo registrato. Quale orario o durata hai a disposizione?'
    if _GRAIN.search(message) and re.search(r'\bgrammi\b', message, re.I):
        return 'weight', 'Il peso preciso si può ricavare pesando quella manciata. Hai modo di pesarla?'
    return None


def premise_reply(message):
    text = ' '.join(message.split())
    if len(text) > 540 or not text.endswith(('?', '.')):
        return None
    if text.startswith(('«','“','"','`')) or re.search(r'\b(?:traduci|riscrivi|correggi il testo)\b', text, re.I):
        return None
    if split := _SPLIT.fullmatch(text):
        value = re.sub(r'^(?:approssimativ[oa]|stimat[oa]) (?:di|a) ', 'circa ', split['value'], flags=re.I)
        total = interpret_quantity(value, 'it')
        if total is None:
            return None
        scope = ('Il totale è una stima e manca la regola di ripartizione.' if total.precision != 'exact' else
                 'Per ricavare le singole quote serve anche la regola di ripartizione.')
        answer, datum = f'No. {scope}', 'allocation'
    else:
        if not (text.endswith('?') or re.search(r'\bcitami\b', text, re.I)):
            return None
        if not _ASK.search(text) or not (gap := _identify_gap(text)):
            return None
        datum, answer = gap
    premise = Relation('information_gap', 'requested_detail', datum, text, message.strip())
    decision = {'source':'premise_availability', 'choice':'clarify', 'outcome':'missing_data',
                'scope':'stated_premises', 'missing':datum,
                'workspace':ReasoningWorkspace((premise,)).trace((premise,))}
    return (answer, 'reasoning_clarification', []), decision
