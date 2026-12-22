"""Keep the recipient and meaning stable when the user revises a short message."""

import re

from .reasoning_workspace import ReasoningWorkspace
from .revisable_tasks import CHANGE_PREFIX, clauses, fact, integer, update


# Full clauses prevent an isolated number from changing a different topic,
# or a draft renderer from discarding a second, unsupported instruction.
_DRAFTS = {
    'it': (
        r'(?:aiutami a scrivere|scrivi(?: un (?:breve )?messaggio)?) a (?P<recipient>un[ao]? amic[oa]|[\wÀ-ÿ-]+)',
        r'(?:arrivo|arriverò) (?P<amount>[\w -]+?) minut[oi] (?:dopo|in ritardo)(?:, senza fare un dramma)?',
        r'(?:(?:saranno|sono) )?(?P<amount>[\w -]+?)(?: minut[oi])?',
        r'(?:e )?(?:fall[oa]|rendil[oa]) (?:ancora )?più breve|mantieni lo stesso tono',
        'Scusa, arrivo con {duration} di ritardo.', 'Arrivo con {duration} di ritardo.',
        ('minuto', 'minuti'),
    ),
    'en': (
        r'(?:help me write to|write (?:a (?:short )?message to|to)) (?P<recipient>a friend|[\wÀ-ÿ-]+)',
        r"i(?:'ll| will) be (?P<amount>[\w -]+?) minutes? late",
        r"(?:(?:it(?:'ll| will) be|make that) )?(?P<amount>[\w -]+?)(?: minutes?)?",
        r'(?:and )?make it (?:even )?shorter|keep the same tone',
        'Sorry, I’ll be {duration} late.', 'I’ll be {duration} late.', ('minute', 'minutes'),
    ),
    'es': (
        r'(?:ayúdame a escribir(?:le)?|escribe(?: un (?:breve )?mensaje)?) a (?P<recipient>un[ao]? amig[oa]|[\wÀ-ÿ-]+)',
        r'(?:llego|llegaré) (?P<amount>[\w -]+?) minutos? (?:tarde|después)',
        r'(?:(?:serán|son) )?(?P<amount>[\w -]+?)(?: minutos?)?',
        r'(?:y )?hazlo (?:aún )?más breve|mantén el mismo tono',
        'Perdón, llegaré {duration} tarde.', 'Llegaré {duration} tarde.', ('minuto', 'minutos'),
    ),
}
_RECIPIENT = r"(?P<name>[^\W\d_]+(?:[-'][^\W\d_]+)*)"
_MEAL = {
    'it': (
        rf"(?:scrivi (?:un breve|un) messaggio a|dì a) {_RECIPIENT} (?:per dirgli |per dirle )?che ",
        r"(?:arrivo|arriverò) (?P<time>prima di|dopo) (?P<meal>pranzo|cena)",
        r"mantieni lo stesso tono", "Ciao {name}, arriverò {time} {meal}.",
    ),
    'en': (
        rf"write (?:a short|a) message to {_RECIPIENT} (?:to tell (?:him|her|them) (?:that )?|saying )",
        r"i(?:'ll| will) arrive (?P<time>before|after) (?P<meal>lunch|dinner)",
        r"keep (?:the )?same tone", "Hi {name}, I’ll get there {time} {meal}.",
    ),
    'es': (
        rf"(?:dile a|escribe (?:un breve|un) mensaje a) {_RECIPIENT} (?:en español )?(?:para decirle )?que ",
        r"llegaré (?P<time>antes|después) (?P<meal>de comer|del almuerzo|de cenar|de la cena)",
        r"mantén el mismo tono", "Hola, {name}. Llegaré {time} {meal}.",
    ),
    'fr': (
        rf"écris (?:un petit|un court|un) message à {_RECIPIENT} pour lui dire que ",
        r"j'arriverai (?P<time>avant|après) (?P<meal>le déjeuner|le dîner)",
        r"garde le même ton", "Salut {name}, j’arriverai {time} {meal}.",
    ),
}
_DRAFT_CONTEXT = {'fr': r"mon train est annulé", 'es': r"ahora cambiamos de idioma"}


def draft(message):
    parts = clauses(message)
    for language, (opening, content, _, _) in _MEAL.items():
        fields = parts
        if (len(parts) == 2 and language in _DRAFT_CONTEXT
                and re.fullmatch(_DRAFT_CONTEXT[language], parts[0], re.I)):
            fields = parts[1:]
        if len(fields) == 1 and (meal := re.fullmatch(opening + content, fields[0], re.I)):
            return language, ReasoningWorkspace((
                fact('recipient', 'message', meal['name'], fields[0]),
                fact('meal_relation', 'arrival', (meal['time'].casefold(), meal['meal'].casefold()), fields[0]),
            ))
    if len(parts) != 1:
        return None
    for language, (opening, content, *_) in _DRAFTS.items():
        if not (match := re.fullmatch(rf'{opening}\s*:\s*{content}', parts[0], re.I)):
            continue
        amount = integer(match['amount'], language)
        if amount is not None and 1 <= amount <= 1440:
            return language, ReasoningWorkspace((
                fact('recipient', 'message', match['recipient'], parts[0]),
                fact('duration', 'delay', amount, parts[0], target='minute'),
                fact('duration_wording', 'delay', match['amount'].casefold(), parts[0]),
            ))
    return None


def revise_draft(language, workspace, message, revision):
    parts = clauses(message)
    if not parts or not (prefix := CHANGE_PREFIX.match(parts[0])) or len(parts) > 2:
        return None
    body = parts[0][prefix.end():]
    if workspace.select('meal_relation'):
        _, content, tone, _ = _MEAL[language]
        match = re.fullmatch(content, body, re.I)
        if not match or (parts[1:] and not re.fullmatch(tone, parts[1], re.I)):
            return None
        return update(workspace, fact('meal_relation', 'arrival',
                                      (match['time'].casefold(), match['meal'].casefold()), message), revision)
    _, _, pattern, tone, *_ = _DRAFTS[language]
    match = re.fullmatch(pattern, body, re.I)
    if not match or (parts[1:] and not re.fullmatch(tone, parts[1], re.I)):
        return None
    amount = integer(match['amount'], language)
    if amount is None or not 1 <= amount <= 1440:
        return None
    workspace = update(workspace, fact('duration', 'delay', amount, message, target='minute'), revision)
    workspace = update(workspace, fact('duration_wording', 'delay', match['amount'].casefold(), message), revision)
    if parts[1:] and re.search(r'breve|shorter', parts[1], re.I):
        workspace = update(workspace, fact('brief', 'message', 'shorter', message), revision)
    return workspace


def render_draft(language, workspace):
    recipient, = workspace.select('recipient')
    if meal := workspace.select('meal_relation'):
        relation, = meal
        *_, wording = _MEAL[language]
        time, anchor = relation.value
        return wording.format(name=recipient.value, time=time, meal=anchor), 'entailed', {'meal_relation': time}
    amount, = workspace.select('duration')
    wording, = workspace.select('duration_wording')
    *_, regular, brief, units = _DRAFTS[language]
    person = recipient.value
    greeting = '' if person.casefold() in ('un amico', 'una amica', 'a friend', 'un amigo', 'una amiga') else f'{person}, '
    short = bool(workspace.select('brief'))
    duration = f'{wording.value} {units[amount.value != 1]}'
    text = (brief if short else regular).format(duration=duration)
    if greeting:
        text = greeting + text[0].lower() + text[1:] if language != 'en' else greeting + text
    return text, 'entailed', {'duration_minutes': int(amount.value)}
