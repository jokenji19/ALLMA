"""Resolve a revision against the immediately preceding, verified user task."""

from dataclasses import replace
from fractions import Fraction
import re
import unicodedata

from .comparison_values import CLAUSES
from .output_contract import requested_contract
from .quantity_language import interpret_quantity
from .reasoning_workspace import Relation, ReasoningWorkspace


MAX_REQUEST = 1800
MAX_REVISIONS = 16
CHANGE_PREFIX = re.compile(
    r"^(?:anzi|correzione|rettifica|in realtà|volevo dire|actually|correction|i meant|"
    r"make that|en fait|rectification|je voulais dire|en realidad|corrección|quise decir)[,:]?\s+",
    re.I,
)


def clean(text):
    return ' '.join(unicodedata.normalize('NFC', text).replace('’', "'").split())


def clauses(text):
    return [part.strip().lstrip('¿') for part in CLAUSES.split(clean(text)) if part.strip()]


def integer(text, language):
    if re.fullmatch(r'[0-9]{1,6}', text):
        return int(text)
    if language in ('it', 'en', 'es'):
        quantity = interpret_quantity(text, language)
        if quantity and quantity.precision == 'exact' and quantity.value.denominator == 1:
            return int(quantity.value)
    return None


def fact(kind, subject, value, text, *, target=None, hypothetical=False):
    if isinstance(value, int):
        value = Fraction(value)
    return Relation(kind, subject, value, text, target=target, precision='exact',
                    basis='user_request' if hypothetical else 'user_statement')


def update(workspace, new, revision):
    """Replace only the identified fact, or add a new restriction to that subject."""
    new = replace(new, revision=revision)
    for old in workspace.select(new.kind):
        if (old.subject, old.target) == (new.subject, new.target):
            return workspace.revise(old, new, new.text, revision)
    return ReasoningWorkspace((*workspace.relations, new))


def task_reply(message, history=()):
    if len(message) > MAX_REQUEST or requested_contract(message) is not None:
        return None

    from .constraint_tasks import calendar, capacity, render_calendar, render_capacity, revise_calendar, revise_capacity
    from .draft_revision import draft, render_draft, revise_draft

    engines = {
        'draft_revision': (draft, revise_draft, render_draft, 'verified_text_transform'),
        'calendar_constraints': (calendar, revise_calendar, render_calendar, 'verified_deduction'),
        'capacity_cost': (capacity, revise_capacity, render_capacity, 'verified_calculation'),
    }
    request, changes = message, []
    for source, (parse, _, render, delivery) in engines.items():
        if parsed := parse(message):
            break
    else:
        if len(history) < 2 or [turn.role for turn in history[-2:]] != ['user', 'assistant']:
            return None
        previous, reply = history[-2:]
        metadata = reply.metadata or {}
        decision = metadata.get('decision') or {}
        source = decision.get('source')
        if source in engines and metadata.get('is_valid') is not False:
            parse, revise, render, delivery = engines[source]
            request, changes = decision.get('reasoning_request'), decision.get('reasoning_revisions')
            if (not isinstance(request, str) or len(request) > MAX_REQUEST or not isinstance(changes, list)
                    or len(changes) >= MAX_REVISIONS
                    or any(not isinstance(change, str) or len(change) > MAX_REQUEST for change in changes)
                    or previous.content != (changes[-1] if changes else request)):
                return None
        else:
            # Conversations saved before this verifier have no task metadata.
            # Anchor only to the last user request and reconstruct its facts.
            request = previous.content
            if (not CHANGE_PREFIX.match(clean(message)) or len(request) > MAX_REQUEST
                    or requested_contract(request) is not None):
                return None
            for source, (parse, revise, render, delivery) in engines.items():
                if parsed := parse(request):
                    break
            else:
                return None
        parsed = parse(request)
        changes = [*changes, message]
        for revision, text in enumerate(changes, 1):
            if parsed is None:
                return None
            language, workspace = parsed
            revised = revise(language, workspace, text, revision)
            parsed = (language, revised) if revised is not None else None
        if parsed is None:
            return None

    language, workspace = parsed
    answer, outcome, details = render(language, workspace)
    # Punctuation and spaces are normalized for parsing. Cite the literal
    # user turn if the normalized fragment does not occur in the input.
    quotes = (request, *changes)
    proof = tuple(
        replace(r, source=quotes[r.revision]) if (r.source or r.text) not in quotes[r.revision] else r
        for r in workspace.relations
    )
    workspace = ReasoningWorkspace(proof)
    return ((answer, delivery, list(dict.fromkeys(r.source or r.text for r in proof))), {
        'source': source, 'choice': 'reason', 'scope': 'stated_premises', 'outcome': outcome,
        'reasoning_request': request, 'reasoning_revisions': changes,
        'workspace': workspace.trace(proof), **details,
    })
