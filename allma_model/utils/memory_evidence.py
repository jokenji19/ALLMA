"""Conservative retrieval filters; no deletion of conversation history."""
import re


def delivery_visible(metadata):
    """Legacy messages remain visible; new initiative drafts await host acceptance."""
    if metadata.get('source') != 'proactive' or 'proactive_delivery' not in metadata:
        return True
    delivery = metadata['proactive_delivery']
    return (isinstance(delivery, dict) and type(delivery.get('version')) is int
            and delivery['version'] == 1 and delivery.get('state') == 'queued')


def response_disputed(metadata):
    state = metadata.get('response_feedback')
    return isinstance(state, dict) and state.get('vote') == 'down'


# Old direct chat messages have no source. Explicit sources must describe a
# first-party turn. A tool, a quotation imported as data or a model response
# cannot be promoted just by giving its envelope the role "user".
_DIRECT = frozenset((None, 'user_statement', 'user', 'user_input', 'user_report',
                     'voice', 'typed', 'chat', 'manual', 'voice_input',
                     'learning_feedback', 'personality_response_feedback'))


def usable_record(meta, role, owner=None):
    """Common trust boundary for projection, retrieval and deferred learning."""
    if not isinstance(meta, dict) or meta.get('role', role) != role:
        return False
    if owner is not None and meta.get('user_id', owner) != owner:
        return False
    if (meta.get('is_valid', True) is not True or meta.get('revoked')
            or meta.get('status') in ('revoked', 'superseded', 'disputed', 'deleted')
            or meta.get('synthetic') or meta.get('untrusted')
            or meta.get('delivery_state') in ('unresolved', 'pending', 'failed', 'cancelled')
            or not delivery_visible(meta) or response_disputed(meta)):
        return False
    source = meta.get('source')
    if source is not None and not isinstance(source, str):
        return False
    return role != 'user' or source in _DIRECT


def user_report(row, user_id=None):
    if row.role != 'user':
        return False
    meta = getattr(row, 'metadata', {})
    if not isinstance(meta, dict):
        return False
    owner = getattr(row, 'user_id', None) or meta.get('user_id')
    return (user_id is None or owner == user_id) and usable_record(meta, 'user', owner)


def _recall_only_question(text):
    """Closed recall requests contain no new location/identifier declaration.

    Restrict this to whole locational questions or the existing literal grammar.
    Mixed reports, subordinate facts and requests about past questions survive.
    """
    from allma_model.utils.literal_recall import is_literal_request
    if is_literal_request(text):
        return True
    plain=' '.join(text.casefold().split()).rstrip('?.!')
    if re.search(r'[?!.;\n]|["«»“”]',plain):
        return False
    match=re.fullmatch(r'(?:(?:(?:ti|mi) ricordi|ricordi|sai|puoi ricordarmi)\s+)?'
        r'dove\s+(?:ho\s+(?:messo|lasciato|riposto|sistemato)|tengo|conservo|'
        r'si trov(?:a|ano)|è|sono)\s+(.{1,80})',plain)
    return bool(match and not re.search(r'\b(?:che|perché|perche|quando|ma|ieri|oggi|e)\b',match[1]))


def report_key(text):
    return ' '.join(text.split())


def is_replayed_question(text, query):
    # Exclude only the same question, not questions containing useful reports
    # or a user's request to recall a different earlier question.
    if _recall_only_question(query) and _recall_only_question(text):
        return True
    if report_key(text).casefold() != report_key(query).casefold():
        return False
    if text.rstrip().endswith('?') and query.rstrip().endswith('?'):
        return True
    # A closed literal recall request may end with a formatting instruction.
    # Its parsed grammar contains no personal declaration; do not generalize
    # this to arbitrary messages containing '?' and potentially useful facts.
    from allma_model.utils.literal_recall import is_literal_request
    return is_literal_request(text) and is_literal_request(query)


def explicit_memory_request(message):
    """An attributed past communication requires lookup even if routing errs."""
    from .conversation_language import conversation_text
    text = conversation_text(message)
    return bool(re.search(
        r'\bti\s+(?:ho|avevo|abbiamo|avevamo)\s+(?:(?:già|gia|appena|mai)\s+)?'
        r'(?:detto|indicato|comunicato|raccontato|scritto|spiegato|chiesto)\b|'
        r'^secondo (?:i tuoi ricordi|quello che ti ho raccontato)\b|'
        r'^(?:(?:ti|mi)\s+)?(?:ricordi|ricordami)\s+(?:qual\w*|dove|quando|chi|come|che cosa|cosa)\b|'
        r'^(?:do you remember|can you recall|remind me)\s+(?:what|which|where|when|who|how)\b|'
        r'^¿?(?:te acuerdas de|recuerdas|recuérdame)\s+(?:cu[aá]l\w*|d[oó]nde|cu[aá]ndo|qui[eé]n|qu[eé])\b|'
        r'^(?:tu te souviens|te souviens-tu|rappelle-moi)\s+(?:de ce que|quel\w*|où|quand|comment|de qui)\b|'
        r'^(?:erinnerst du dich|erinnere mich)\s*,?\s*(?:was|welch\w*|wo|wann|wie|wer)\b',
        text.strip(), re.I))


# A conversational pronoun is not a request to search past conversations.
# Explicit recall, including personal queries without a recall verb, is
# distinct from the user profile and from the current thread's own history.
_RECALL_SUBJECT = re.compile(
    r"^(?:qual[ei]?|dov[e’']|chi|quando|che cosa|cosa|come|what|which|who|where|when|how)\b"
    r".{0,130}\b(?:mi (?:aveva|avevano|piaceva|piacciono|piace)|"
    r"(?:ho|avevo|abbiamo|avevamo) \w+(?:to|ta|ti|te|so|sa)|"
    r"did i|have i|was i|were we)\b", re.I
)
# An indirect description of a personal possession is a recall cue, too.
# Avoid treating general how-to questions as requests for the archive.
_OWN_ITEM = re.compile(
    r"^(?:dov(?:e|[’']è)|where)\b[^?!.]{0,80}\b"
    r"(?:(?:il mio|la mia|i miei|le mie|my)\s+\w+|"
    r"(?:ciò|quell[oaie]|l[’']oggetto|la cosa|le cose) che (?:uso|usavo|tengo|porto|utilizzo)|"
    r"(?:what |the (?:thing|one|item) (?:that )?)i (?:use|keep|carry))\b", re.I
)
_PRIOR_CHAT = re.compile(
    r"\b(?:nell[ae] (?:nostr[ae] )?(?:chat|conversazion[ei]) precedent[ei]|"
    r"ti ricordi|ricordi quando|ricordami|"
    r"basandoti (?:su quello che sai di me|sulle mie preferenze)|based on my preferences|"
    r"previous (?:chat|conversation)|do you remember|remind me|"
    r"i (?:told|asked|showed) you|you remember when)\b", re.I
)
_LOCAL_CHAT = re.compile(r"\b(?:in questa (?:chat|conversazione)|in this (?:chat|conversation))\b", re.I)
_QUOTED = re.compile(r'«[^»]*»|“[^”]*”|"[^"]*"|`[^`]*`')


def requests_archive(message):
    text = _QUOTED.sub(' ', message).strip()
    if not text or _LOCAL_CHAT.search(text):
        return False
    return bool(explicit_memory_request(text) or _RECALL_SUBJECT.search(text)
                or _OWN_ITEM.search(text) or _PRIOR_CHAT.search(text))


def scoped_episodes(records, conversation_id, archive):
    if archive:
        return records
    return [record for record in records if conversation_id and
            (record.get('metadata') or {}).get('conversation_id') == conversation_id]
