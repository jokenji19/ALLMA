"""Explicit requests about a linked Percorso. Only read user-confirmed amounts."""
from dataclasses import dataclass
from decimal import Decimal
import re
import json

from allma_model.utils.spoken_measurements import parse_spoken_number
from .work import SOURCES, _AMOUNT

_CHANGE = re.compile(
    r'(?:correggi|rettifica|cambia|aggiorna|imposta|porta)\s+'
    r'(?:(?:l[’\']|il |la )?(?:importo|prezzo|costo) (?:del(?:la)? )?)?'
    r'(?:(?:il|la) )?(?P<index>prim[oa]|second[oa]|terz[oa]|quart[oa]|ultim[oa]|\d{1,2})'
    r'(?: (?:preventivo|importo|prezzo|offerta|voce|nota))? (?:a|in|con) '
    r'€?\s*(?P<value>.+?)(?:\s*(?:euro|€))?')
_ORDINALS = ('prim', 'second', 'terz', 'quart')
_COMPARE = re.compile(r'(?:confronta(?:mi)? (?:i |gli |le |questi )?(?:due )?(?:preventivi|importi|prezzi|offerte)|'
                      r'quanto risparmio(?: (?:con|scegliendo) (?:il|la) (?:prim[oa]|second[oa]))?|'
                      r'qual è (?:il più economico|la differenza)|quale (?:costa meno|conviene))')
_SUM = re.compile(r'(?:quanto (?:fa|viene|costa|spendo) in totale|(?:somma|totale) (?:gli |degli )?importi)')
_RESUME = re.compile(r'(?:dove (?:siamo|eravamo) rimasti|a che punto (?:siamo|è il percorso)|'
                     r'riepiloga il percorso|riprendiamo il percorso)')
_NOTE = re.compile(r'(?:aggiungi|salva|segna) (?:nel|al) percorso\s*[:,-]?\s+(.+)', re.I)


_REVIEW = re.compile(
    r'(?:analizza|valuta|riassumi|spiegami|esamina|confronta|verifica)\b.{0,80}\b'
    r'(?:del|nel|questo|il|sul|dal) percorso\b', re.I)


@dataclass(frozen=True)
class LocalMaterial:
    """An explicit read-only attachment for one open-ended model turn."""
    text: str


def selected_notes(work, request):
    # Keep every selected observation visible or ask the user to narrow it.
    # Silently dropping offers can reverse a recommendation.
    selection = re.search(r'\b(?:voc[ei]|note?|osservazion[ei])\s+(?:n(?:umero)?\.?\s*)?'
                          r'(\d{1,2}(?:(?:,\s*|\s+e\s+)\d{1,2})*)\b', request)
    entries = list(enumerate(work['items'], start=1))
    if selection:
        indexes = {int(value) for value in re.findall(r'\d+', selection[1])}
        if not indexes <= set(range(1, len(entries)+1)):
            return 'Controlla i numeri delle osservazioni che vuoi includere.'
        entries = [(index, row) for index, row in entries if index in indexes]
    rows = [{'voce': index, 'fonte': SOURCES[item['source']], 'testo': item['text'],
             'importo_confermato': item['amount'] or None} for index, item in entries]
    if not rows:
        return 'Il percorso è ancora vuoto. Aggiungi una nota o un’osservazione per iniziare.'
    material = json.dumps({'titolo': work['title'], 'voci': rows}, ensure_ascii=False)
    if len(material) > 2000:
        return 'Ci sono molti dettagli. Indica le voci, per esempio “Analizza le voci 1 e 2 del percorso”.'
    return LocalMaterial(material)


@dataclass(frozen=True)
class Proposal:
    description: str
    event: str
    amount: str = ''
    note: str = ''
    source: str = ''


def money(value):
    return f'{value:.2f}'.replace('.', ',') + ' €'


def comparison(values, request):
    if len(values) != 2:
        return 'Per confrontarli mi servono due importi confermati. Controlla le voci in Percorsi.'
    first, second = values
    if first == second:
        return f'I due importi coincidono, {money(first)} ciascuno.'
    cheaper = 'primo' if first < second else 'secondo'
    delta = money(abs(first - second))
    for index, stem in enumerate(('prim', 'second')):
        if re.search(r'\b' + stem + r'[ao]\b', request) and values[index] > min(values):
            return f'Con questa scelta spenderesti {delta} in più.'
    return f'Il primo è di {money(first)}, il secondo di {money(second)}. Con il {cheaper} risparmi {delta}.'


def respond(work, message, voice=False):
    """Return a local answer and an optional proposal, or defer to ordinary chat."""
    original = ' '.join(message.split()).rstrip('.?!')
    request = original.casefold().replace('’', "'")
    if len(request) > 1024:
        return None, None
    change = _CHANGE.fullmatch(request)
    note = _NOTE.fullmatch(original)
    if _REVIEW.match(request):
        return selected_notes(work, request), None
    if not (change or note or _COMPARE.fullmatch(request) or _SUM.fullmatch(request) or _RESUME.fullmatch(request)):
        return None, None
    items = work['items']
    rows = [item for item in items if item['amount']]
    values = [Decimal(row['amount']) for row in rows]
    if _COMPARE.fullmatch(request):
        return comparison(values, request), None
    if _SUM.fullmatch(request):
        if not values:
            return 'Mi manca ancora un importo confermato.', None
        return f'Il totale delle {len(values)} voci con importo è {money(sum(values))}.', None
    if _RESUME.fullmatch(request):
        details = f'Eravamo a «{work["title"]}».'
        if items:
            last = items[-1]
            details += f' Ultima voce da {SOURCES[last["source"]]}: «{last["text"][:150]}».'
        if len(values) == 2:
            details += ' ' + comparison(values, request)
        return details, None
    if work['status'] not in ('raccolta', 'pronto'):
        return 'Questo percorso è in sola lettura.', None
    if note:
        text = note[1]
        if len(text) > 500:
            return 'Usa il campo Nota in Percorsi per un testo più lungo.', None
        proposal = Proposal(f'Aggiungi «{text}»', '', note=text, source='voce' if voice else 'chat')
    else:
        position = change['index']
        if position.isdigit():
            index = int(position) - 1
        elif position.startswith('ultim'):
            index = len(rows) - 1
        else:
            index = _ORDINALS.index(position[:-1])
        if not 0 <= index < len(rows):
            return 'A quale importo confermato ti riferisci?', None
        raw = change['value']
        value = parse_spoken_number(raw, 'it') if len(raw) <= 64 else None
        if value is None or not _AMOUNT.fullmatch(str(value)):
            return 'Mi serve un solo importo, per esempio 85,50 euro.', None
        if values[index] == value:
            return f'È già {money(value)}.', None
        label = f'Importo {index+1} da {money(values[index])} a {money(value)}'
        proposal = Proposal(label, rows[index]['event'], str(value))
    return proposal.description + '. Controlla e conferma in Percorsi.', proposal
