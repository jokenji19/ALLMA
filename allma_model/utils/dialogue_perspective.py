"""Turn-local speaker attribution. The model generates the reply, not this module."""

from dataclasses import dataclass
import re

_QUOTE = re.compile(r'«([^»]+)»|“([^”]+)”|"([^"\n]+)"')
_ATTRIBUTION = re.compile(
    r"(?P<name>[A-ZÀ-Þ][a-zà-ÿ]{1,}(?:[-’'][A-ZÀ-Þ]?[a-zà-ÿ]+)?)\s+"
    r"(?:(?:mi|ti|ci|le|gli|ha|aveva|mi ha|mi aveva|mi sta)\s+){0,3}"
    r"(?i:dice|detto|chiede|chiesto|scrive|scritto|risponde|risposto|racconta|"
    r"said|says|wrote|told|asked|texted|replied)(?: me| to me)?\s*[:,]?\s*$"
)
_RECIPIENT = re.compile(r"\b(?:mi|a me|to me|told me|asked me|texted me)\b", re.I)
# Italian plural articles (including sentence-initial I) are not English
# speakers. Require an English predicate when there is no other marker.
_SELF = re.compile(
    r"\b(?:io|myself|yo|moi|je)\b|\bi(?=\s+(?:will|would|shall|might|can|bring|take|have|drive|book|choose|pick|make|get|wear|meet|"
    r"brought|am|was|do|need|must|buy|prepare|carry|should|handle|think|start|send|paid|pay)\b|[’'](?:m|ll|d|ve)\b)",
    re.I,
)
_PARTS = re.compile(r"(?:\s+(?:e|ma|mentre|invece|and|but|while|et|y)\s+|[,;.!]\s+)", re.I)
_FOLLOW = re.compile(
    r"^(?:(?:e|ma|quindi|allora|so|and|but|et|y)\s+)?(?:lui|lei|loro|tu|io|noi|voi|"
    r"chi|a chi|di chi|what about|who|whose|he|she|they|him|her|you|me|"
    r"elle|él|ella|eux|quien|qui)\b",
    re.I,
)
_PRONOUN = re.compile(r"\b(?:lui|lei|loro|he|she|they|him|her|them|elle|él|ella)\b", re.I)
_COORDINATED = re.compile(r"\b([A-ZÀ-Þ][a-zà-ÿ]+)\s+(?:e|and|et|y)\s+([A-ZÀ-Þ][a-zà-ÿ]+)\b")
_DIRECTIVE = re.compile(
    r"\b(?:traduci|riscrivi|ripeti|cita|analizza|translate|rewrite|quote|repeat)\b", re.I
)
# Inflections are used only on attested words from an unquoted sender. No
# first-person inference from an arbitrary word ending, name or topic.
_SECOND = dict(
    pair.split("/")
    for pair in (
        "sto/stai ho/hai sono/sei ero/eri avevo/avevi sarò/sarai avrò/avrai devo/devi posso/puoi "
        "voglio/vuoi vorrei/vorresti dovrò/dovrai faccio/fai vado/vai vengo/vieni "
        "porto/porti prendo/prendi preparo/prepari compro/compri pago/paghi tengo/tieni "
        "chiamo/chiami scrivo/scrivi leggo/leggi mando/mandi scelgo/scegli lavoro/lavori "
        "arrivo/arrivi aspetto/aspetti guido/guidi prenoto/prenoti parto/parti metto/metti "
        "trovo/trovi penso/pensi ricordo/ricordi uso/usi consegno/consegni offro/offri "
        "gestisco/gestisci sistemo/sistemi chiedo/chiedi ordino/ordini ritiro/ritiri "
        "cerco/cerchi organizzo/organizzi torno/torni lascio/lasci incontro/incontri "
        "registro/registri cucino/cucini chiudo/chiudi controllo/controlli firmo/firmi carico/carichi "
        "perdo/perdi sento/senti vedo/vedi apro/apri rispondo/rispondi mangio/mangi dormo/dormi"
    ).split()
)
_SUBJECT = re.compile(r"\b(?:io|mi (?:piace|piacciono)|" + "|".join(_SECOND) + r")\b", re.I)
_AMBIGUOUS = re.compile(r'[«»“”"\x60?]|\b(?:se|forse|lui|lei|noi|loro|if|maybe|she|he|we|they)\b', re.I)
_INFLECT = {
    **_SECOND,
    "io": "tu",
    "mi": "ti",
    "me": "te",
    "mio": "tuo",
    "mia": "tua",
    "miei": "tuoi",
    "mie": "tue",
}
_ENGLISH = re.compile(r"\b(?:i|my|me|myself|mine)\b", re.I)
_REPLY = {
    "i": "you",
    "i'm": "you're",
    "i’m": "you’re",
    "me": "you",
    "myself": "yourself",
    "my": "your",
    "mine": "yours",
}


_FUNCTION_WORDS = set(
    "chi che gli come cosa del dello della uno una dei con quale perché "
    "the who what and about will would did have may can should am are was that".split()
)


def _terms(text):
    return {
        word
        for word in re.findall(r"[^\W\d_]+", text.casefold())
        if len(word) >= 3 and word not in _FUNCTION_WORDS
    }


def attribution(text):
    """Reported first and second person are local to the quotation."""
    for quote in _QUOTE.finditer(text[:1200]):
        issuer = _ATTRIBUTION.search(text[max(0, quote.start() - 96) : quote.start()])
        if issuer and issuer["name"].lower() not in ("io", "tu", "lei", "lui", "you", "she", "non"):
            return (
                issuer["name"],
                bool(_RECIPIENT.search(issuer[0])),
                next(g for g in quote.groups() if g),
            )
    return None


# Reported conduct is kept in the user's frame until the prompt is built.
# A grammatical subject, the source of a disturbance and the person who
# needs help may all differ. Object overlap alone never transfers ownership.
@dataclass(frozen=True)
class Event:
    actor: str
    predicate: str
    original: str

    def in_reply(self, english):
        who = ("you" if english else "tu") if self.actor == "sender" else self.actor
        return who, predicate_for(who, self.predicate, english)


_ACTIVITY = re.compile(
    r"^(?:(?:tra|fra|entro|in|within) (?:\w+ |[’']\w+ ){1,2}(?:minut\w*|or[ae]|hours?|minutes?)\s*,?\s*)?"
    r"(?:(?P<speaker>(?i:io)|I)\s+|(?P<actor>(?i:(?:(?:il|la|i|le|my|the|un|una) )?"
    r"(?:(?:mio|mia|miei|mie|tuo|tua) )?(?:vicin[oaie]|fratello|sorella|coinquilin\w+|collega|"
    r"neighbor|neighbour|roommate|brother|sister))|[A-ZÀ-Þ][a-zà-ÿ]{1,})\s+)?"
    r"(?P<verb>(?i:sto usando|sta usando|stanno usando|uso|usa|usano|sta guardando|stanno facendo|"
    r"devo|deve|devi|registro|registra|faccio|fa|ho|ha|tiene|tengono|am using|is using|am playing|"
    r"need to|needs to|have to|has to|have|has|will|must|is playing))\s+(?P<body>[^.?!;]{2,130})$"
)
_SOUND = re.compile(r"\b(?:rumore|trapano|volume|musica|baccano|tv|televisione|radio|noise|drill\w*|music|loud)\b", re.I)
_SOUND_OWNER = re.compile(
    r"^(?:il |la )?(?P<item>trapano|musica|volume|rumore|baccano|tv|televisione|radio) "
    r"(?:del|della|dei|delle|di) (?P<actor>(?:mi[oa] |tu[oa] )?(?:vicin[oaie]|fratello|sorella|"
    r"coinquilin\w+)|[A-ZÀ-Þ][a-zà-ÿ]+)\b",
    re.I,
)
_NOISE_LOOKUP = re.compile(
    r"^(?:(?:e|ma|and|so) )?(?:chi (?:sta facendo rumore|(?:sta usando|usa) (?:il |la )?\w+|"
    r"(?:deve |dovrà )?(?:registrare|registra|registrerà)(?: [\w’' ]+)?)|"
    r"who (?:needs (?:quiet|silence)(?: here)?|is making (?:the )?noise|is using the \w+|needs to record))\s*\?$",
    re.I,
)


def direct_report(report):
    """Role cues and follow-up lookups must share the same evidence boundary."""
    return len(report) <= 540 and not (
        _GUARDED_PERSON.search(report) or _DIRECTIVE.search(report) or _REPORTING.search(report)
    )


def beneficiary_action(report):
    """Keep the named actor separate from the sender who benefited."""
    if not direct_report(report):
        return None
    return re.fullmatch(
        r"[A-ZÀ-Þ][a-zà-ÿ]{1,28} (?:ha [a-zà-ÿ]+(?:to|so) [^.!?;]+ (?P<it>per me)|"
        r"[a-z]+ed [^.!?;]+ (?P<en>for me))(?: [a-zà-ÿ]+){0,3}[.!]?", report)


def events_in(report):
    """Only plain affirmative reports. Quotes have a separate deictic centre."""
    if not direct_report(report):
        return ()
    events = []
    for part in _PARTS.split(report):
        clause = part.strip(" .!,")
        if not clause or clause.casefold().startswith(("non ", "not ")):
            continue
        if material := _SOUND_OWNER.match(clause):
            actor = material["actor"]
            if not _ENTITY.fullmatch(actor):
                actor = ("i " if actor.endswith("i") else "la " if actor.endswith("a") else "il ") + actor
            # The possessive marks a source, not a claim of actual use.
            events.append(Event(actor, "", clause))
            continue
        # Parse the contraction without changing the evidence used for role checks.
        expanded = re.sub(r"^I[’']m ", "I am ", clause)
        match = _ACTIVITY.fullmatch(expanded)
        if not match:
            continue
        actor, verb = match["actor"], match["verb"].lower()
        if actor in (
            "Io",
            "Tu",
            "Che",
            "Ora",
            "Poi",
            "Se",
            "Non",
            "Lui",
            "Lei",
            "Chi",
            "The",
            "You",
            "They",
        ):
            continue
        if not actor:
            if not match["speaker"] and verb not in _SECOND and verb != "sto usando":
                continue
            actor = "sender"
        if actor != "sender" and verb in _SECOND:
            continue
        if actor != "sender":
            actor = re.sub(r"^my ", "your ", actor, flags=re.I)
            actor = re.sub(r"\bmi(o|a|ei|e)\b", lambda m: "tu" + m[1], actor, flags=re.I)
        events.append(Event(actor, verb + " " + match["body"], clause))
    return tuple(events)


def _event_lookup(events, question):
    if not events or not _NOISE_LOOKUP.fullmatch(question.strip()):
        return ()
    wanted = _terms(question)
    if re.search(r"\bneeds (?:quiet|silence)\b", question, re.I):
        # Only infer the beneficiary when one other party has an attested
        # quiet-dependent activity. A third party alone is not evidence.
        emitters = [e for e in events if _SOUND.search(e.original)]
        needs = [e for e in events if re.search(
            r"\b(?:record|recording|study|meeting|interview|concentrate)\b", e.predicate, re.I)]
        if len(emitters) == len(needs) == 1 and needs[0].actor != emitters[0].actor:
            return tuple(needs)
        return ()
    if re.search(r"\bregistr\w+\b", question, re.I):
        hits = [e for e in events if re.search(r"\bregistr\w+\b", e.predicate, re.I)]
    elif _SOUND.search(question):
        hits = [e for e in events if _SOUND.search(e.original)]
    else:
        hits = [e for e in events if _terms(e.predicate) & wanted]
    if len(hits) != 1:
        return ()
    selected = hits[0]
    if re.search(r"\b(?:rumore|noise)\b", question, re.I):
        if not re.search(r"\b(?:trapano|drill\w*|rumore|noise|loud music|musica (?:alta|a tutto volume|a palla))\b", selected.original, re.I):
            return ()
    elif not (_terms(selected.predicate) & wanted or re.search(r"\bregistr\w+\b", question, re.I)):
        return ()
    return (selected,) if selected.predicate else ()


def paired_followup(history, request, evidence_text):
    """The other action is grounded by the preceding *question*, not the last reply.

    Require a contrast marker and two *independent* predicates in the same report.
    A bare pronoun in a list of names cannot meet these conditions.
    """
    if len(history) < 2 or not re.fullmatch(
        r"(?:e (?:lui|lei)|and (?:he|she|him|her))\s*\?", request.strip(), re.I
    ):
        return ()
    note, previous = history[-2:]
    if note != evidence_text or not re.match(r"^(?:chi|who)\b", previous, re.I):
        return ()
    actions = events_in(note)
    if len(actions) != 2 or not all(e.predicate and _ENTITY.fullmatch(e.actor) for e in actions):
        return ()
    if len({e.actor for e in actions}) != 2:
        return ()
    earlier = _event_lookup(actions, previous)
    if len(earlier) != 1:
        return ()
    return next(e for e in actions if e != earlier[0]).in_reply(request.lower().startswith("and "))


def person_query(request, turns):
    if not turns or _DIRECTIVE.search(request):
        return False
    if len(request.split()) > 22 or re.search(
        r"\b(?:chi (?:inventò|inventato|fondò|scoprì|scrisse)|chi (?:sei|eri) tu|"
        r"who (?:invented|founded|discovered|created|are you)|di che colore)\b",
        request,
        re.I,
    ):
        return False
    # Resolve a chain of short connected questions against the last report.
    # A previous question is neither new evidence nor a change of speaker.
    # Stop on a new topic, a task or an independent question.
    followups = []
    for turn in reversed(turns[-5:]):
        if not turn.rstrip().endswith("?"):
            topic = turn
            break
        if _DIRECTIVE.search(turn) or len(turn.split()) > 12:
            return False
        followups.append(turn)
    else:
        return False
    if _SWAPPED.fullmatch(topic) and assignments(turns, request):
        return bool(
            _FOLLOW.search(request) or re.match(r"^(?:e|and)\s+(?:ora|adesso|now|then)\b", request, re.I)
        )
    if paired_followup(turns, request, topic):
        return True
    if _NOISE_LOOKUP.fullmatch(request) and _event_lookup(events_in(topic), request):
        return all(_NOISE_LOOKUP.fullmatch(item) for item in followups)
    if not (
        actor_pair(topic)
        or attribution(topic)
        or recipient_of(topic)
        or _COORDINATED.search(topic)
        or assignments([topic], request)
    ):
        return bool(not followups and _FOLLOW.search(request) and _terms(topic) & _terms(request))
    terms = _terms(topic)
    for question in followups:
        if not (_FOLLOW.search(question) or _terms(question) & terms):
            return False
    if _FOLLOW.search(request) and ("?" in request or len(request.split()) <= 5):
        return True
    return bool("?" in request and _QUOTE.search(topic) and terms & _terms(request))


def sender_pronoun(text):
    """Distinguish a speaker from a capitalized Italian plural article."""
    return bool(_SELF.search(text))


def actor_pair(text):
    """Two linked reports are evidence of participants even before a correction."""
    return bool(
        _COORDINATED.search(text)
        or (
            _SELF.search(text)
            and _PARTS.search(text)
            and re.search(r"\b[A-ZÀ-Þ][a-zà-ÿ]{2,}\s+[a-zà-ÿ]", text)
        )
    )


def _named_actor(clause):
    # A name in a complement ("porto i disegni di Eva") is not a subject.
    return re.match(r"[A-ZÀ-Þ][a-zà-ÿ]+\s+[a-zà-ÿ]", clause)


def selected_clause(facts, request):
    """Select an action with an unambiguous owner, only inside the latest report."""
    if not facts:
        return ""
    text = facts[-1]
    if _QUOTE.search(text) or not actor_pair(text):
        return ""
    clauses = [c.strip() for c in _PARTS.split(text) if c.strip()]
    own = [c for c in clauses if _SELF.search(c)]
    others = [c for c in clauses if not _SELF.search(c) and _named_actor(c)]
    if not (len(own) == len(others) == 1 and len(clauses) == 2):
        return ""
    if _PRONOUN.search(request) and not _SELF.search(request):
        return others[0]
    if _SELF.search(request) and not _PRONOUN.search(request):
        return own[0]
    return ""


def reported_clauses(view, request, english):
    """Select the quoted predicate first, then resolve person inside its scope."""
    clauses = _PARTS.split(view.facts[0])
    matches = [piece for piece in clauses if _terms(piece) & _terms(request)]
    selected = matches if len(matches) == 1 else clauses
    notes = []
    for clause in selected:
        if _SELF.search(clause):
            owner = view.source
        elif view.recipient and re.search(r"\b(?:tu|you|toi|tú)\b", clause, re.I):
            owner = "you" if english else "tu"
        else:
            owner = None
        notes.append((owner, clause))
    return notes


def attributed_evidence(owner, clause, english):
    """A predicate fragment and its speaker, always in data and never in system."""
    if not owner:
        return {"quote": clause}
    elements = clause.split()
    if elements and elements[0].lower() in ("io", "tu", "i", "you", "yo", "toi", "je", "tú"):
        elements.pop(0)
    return {
        ("subject" if english else "persona"): owner,
        ("action" if english else "azione"): " ".join(elements),
    }


_ANSWER_CLAUSE = re.compile(
    r"(?:^|(?<=[.!?:;,])\s+|\s+(?:e|ma|mentre|invece|and|but|while|et|y)\s+)"
    # Clause boundaries must agree with the source splitter: decimals,
    # grouped figures and clock times belong to the attested predicate.
    r"(?P<phrase>(?:[^.?!:\n;,]|(?<=\d)[.,:](?=\d)){1,260}?)"
    r"(?!(?<=\d)[.,:](?=\d))(?=[.,!;:]|$|\s+(?:e|ma|mentre|invece|and|but|while|et|y)\s+)",
    re.I,
)


def addressed(clause, english=False):
    """Express a single unambiguous assertion from its listener's viewpoint."""
    if _AMBIGUOUS.search(clause) or re.search(
        r"\b(?:tu|voi|tuo|tua|you|your|lei|noi|loro)\b", clause, re.I
    ):
        return clause
    forms = _REPLY if english else _INFLECT
    if english:
        if not _ENGLISH.search(clause):
            return clause
    elif not _SUBJECT.search(clause) or (
        not _SELF.search(clause)
        and re.search(
            r"\b(?:il|lo|la|un|una|del|al)\s+$", clause[: _SUBJECT.search(clause).start()], re.I
        )
    ):
        return clause
    if not english and re.match(r"^[A-ZÀ-Þ][a-zà-ÿ]+\s+", clause):
        # "Rita ha il mio cappotto" is third person and has no tense to flip.
        start = clause.split()[0].casefold()
        if start not in forms and start not in ("il", "la", "lo", "le", "gli", "un", "una", "non"):
            return clause

    def inflect(m):
        word = m[0]
        if english and word.casefold() in ('was', 'am'):
            # A possessive is not a subject. Only agreement with the
            # first-person speaker can change the auxiliary.
            if re.search(r"\bi\s+$", clause[:m.start()], re.I):
                return 'were' if word.casefold() == 'was' else 'are'
            return word
        if word.casefold() not in forms:
            return word
        # A homograph in a noun phrase ("al porto", "il mio lavoro")
        # is not another verb governed by the speaker.
        if not english and word.casefold() in _SECOND and re.search(
            r"\b(?:il|un|una|al|allo|alla|dal|del|dello|nel|nello|sul|sullo|"
            r"mio|mia|suo|sua|questo|quel|ogni|in|a|di|da|per|con)\s+$",
            clause[max(0, m.start()-16):m.start()], re.I,
        ):
            return word
        new = forms[word.casefold()]
        return new.capitalize() if m.start() == 0 and word[0].isupper() else new

    pattern = r"\b(?:[iI]['’][mM]|[^\W\d_]+)\b" if english else r"\b[^\W\d_]+\b"
    return re.sub(pattern, inflect, clause)


def reported_predicate(clause):
    """The embedded question can refer to a future event after a time adjunct."""
    target = addressed(clause)
    if target != clause or _AMBIGUOUS.search(clause):
        return target
    matches = [m for m in re.finditer(r'\b[a-zà-ÿ]+rò\b', clause) if m[0] in _FUTURE_FORMS]
    if len(matches) != 1:
        return clause
    verb, = matches
    return clause[:verb.start()] + _FUTURE_FORMS[verb[0]] + clause[verb.end():]


# Strict subject + auxiliary + participle match. The rest of the clause
# is retained from the report so a date, cause or actor cannot migrate.
_PASSIVE_EVENT = re.compile(
    r"(?<![\w’'])(?P<subject>(?:(?:il|la|lo|i|gli|le|the) |l[’'])[a-zà-ÿ]+) "
    r"(?P<neg>non )?(?P<verb>è stat[oa]|sono stat[ie]|was|were) "
    r"(?P<not>not )?(?P<event>[a-zà-ÿ]+(?:t[oaie]|s[oaie]|ed|en))\b", re.I)
_UNCERTAIN_EVENT = re.compile(
    r'[«»“”"\x60?]|\b(?:se|forse|supponiamo|potrebbe|sarebbe|pensavo|'
    r'dice|detto|stando a|prima|dopo|invece|ieri|oggi|domani|ma|tranne|'
    r'if|perhaps|maybe|suppose|think|heard|said|yesterday|today|tomorrow|but|except)\b', re.I)


_SELF_ACCOUNT = re.compile(
    r"(?P<en>I (?:[a-z]{2,}ed|lost|broke|won|got|took|made|bought|found|forgot) "
    r"(?:the|my|a|an) [a-z]+(?: [a-z]+){0,3})|"
    r"(?P<it>ho [a-zà-ÿ]+(?:to|so|ro) (?:il|la|lo|i|gli|le|un|una) "
    r"[a-zà-ÿ]+(?: [a-zà-ÿ]+){0,3})", re.I)
_ACCOUNT_LEAD = re.compile(
    r"(?:(?:it (?:looks|sounds|seems) like|so|a quanto pare|quindi|da quel che capisco),? )?", re.I)
_ACCOUNT_JOIN = re.compile(r"\s+(?:and|e)\s+(?=I |ho )", re.I)


def reorient_account(report, answer):
    """Re-anchor an exact first-person echo without rewriting the surrounding reaction."""
    if (not answer or len(answer) > 800 or not direct_report(report)
            or _UNCERTAIN_EVENT.search(report) or '?' in answer):
        return ''
    starts = [_ACCOUNT_LEAD.match(answer).end()]
    # A reaction can introduce the speaker's action in a coordinated clause.
    # Only cross an unquoted, affirmative lead with no change of narrator.
    for join in _ACCOUNT_JOIN.finditer(answer):
        lead = answer[:join.start()]
        if direct_report(lead) and not re.search(
            r"(?<!\w)['’]|['’](?!\w)|[:;]|\b(?:said|says|wrote|told|asked|detto|disse|scrisse|riporta)\b",
            lead, re.I
        ):
            starts.append(join.end())
    for raw in _PARTS.split(report):
        part = raw.strip(' .!,')
        source = _SELF_ACCOUNT.fullmatch(part)
        if not source:
            continue
        positions = [pos for pos in starts if answer[pos:pos + len(part)].casefold() == part.casefold()]
        if len(positions) != 1:
            continue
        start = positions[0]
        end = start + len(part)
        # A sentence about another object or a quotation is not the same event.
        if not re.match(r"^(?:$|[.!;,]| (?:even though|although|anche se)\b)", answer[end:], re.I):
            continue
        if re.search(r"\b(?:you|your|me|him|her|them|tu|ti|suo|sua|mai|not|never|non)\b", part, re.I):
            continue
        target = addressed(answer[start:end], bool(source['en']))
        target = (target[0].lower() if start else target[0].upper()) + target[1:]
        return answer[:start] + target + answer[end:]
    return ''


# An affirmative and a negative assertion can be compared without
# interpreting their object only when every other word matches. Use one
# independent third-person statement with no speaker-dependent references.
_NAMED_ASSERTION = re.compile(
    r"(?P<actor>[A-ZÀ-Þ][a-zà-ÿ]{1,28}|(?i:(?:il|la|lo|i|gli|le|the) [a-zà-ÿ]+)) "
    r"(?:(?P<it>non )?(?P<it_aux>ha|hanno|è|sono|era|aveva|sta) |"
    r"(?P<en_aux>is|was|were|has|had|have|are) (?P<en>not )?)(?P<detail>[^,;:.!?\n]{2,190})")
_DEICTIC_OR_QUALIFIED = re.compile(
    r"\b(?:io|tu|voi|noi|mi|ti|ci|vi|me|te|mio|mia|tuo|tua|miei|tuoi|mie|tue|"
    r"mai|solo|anche|che|e|o|secondo|nessun\w*|niente|né|quasi|magari|"
    r"i|you|we|us|my|your|our|only|even|never|also|that|and|or|maybe|almost|nobody)\b", re.I)


_TIMING = re.compile(
    r" (?:in (?:ritardo|anticipo|orario)|in tempo|on time|"
    r"con (?:\d+|[a-z]+) (?:minut[oi]|or[ae]|giorn[oi]|settiman[ae]) di (?:ritardo|anticipo)|"
    r"(?:\d+|[a-z]+) (?:minutes?|hours?|days?|weeks?) (?:late|early))$", re.I)


def attested_action_owner(report, answer):
    """Reconcile a simple recap only if its entire action matches a single named source."""
    if not direct_report(report) or _UNCERTAIN_EVENT.search(report) or _DEICTIC_OR_QUALIFIED.search(report):
        return ''
    fact = _NAMED_ASSERTION.fullmatch(report.strip().rstrip('!.'))
    claim = _NAMED_ASSERTION.fullmatch(answer.strip().rstrip('!.'))
    if not fact or not claim or not fact['actor'].isalpha() or fact['actor'] == claim['actor']:
        return ''
    # A feeling, a common property or a different object is insufficient.
    # Require the same affirmative completed action, tense and complement.
    if not (fact['it_aux'] == 'ha' or fact['en_aux'] == 'has') or fact['it'] or fact['en']:
        return ''
    if fact.groups()[1:] != claim.groups()[1:] or not re.fullmatch(
            r"[a-zà-ÿ]+(?:to|so|ro|ed|en) [\w’' -]{4,120}", fact['detail']):
        return ''
    if any(w.casefold() in {'lei','lui','chi','che','come','quando','dove','oggi','ieri','forse',
                            'nessuno','qualcuno','who','he','she','it','someone','nobody','maybe'}
           for w in (fact['actor'], claim['actor'])):
        return ''
    return fact['actor'] + answer.strip()[claim.end('actor'):]


def _assertion_reversal(report, answer):
    source = report.strip().rstrip('!.')
    fact = _NAMED_ASSERTION.fullmatch(source)
    if not fact or _DEICTIC_OR_QUALIFIED.search(source):
        return ''
    detail = fact['detail']
    if re.search(r"\b(?:non|not)\b|[<>]", detail, re.I):
        return ''
    if fact['it_aux']:
        opposite = ('' if fact['it'] else 'non ') + fact['it_aux']
    else:
        opposite = fact['en_aux'] + ('' if fact['en'] else ' not')
    expected = f"{fact['actor']} {opposite} {detail}"
    claim = re.sub(r'^(?:no|sì|yes),\s+', '', answer.strip(), flags=re.I).rstrip('!.')
    if claim.casefold().replace('’', "'") == expected.casefold().replace('’', "'"):
        return source + '.'
    # Positive event + time entails the event. The inverse is unsafe:
    # "did not arrive on time" does not mean "did not arrive".
    if not (fact['it'] or fact['en']) and (when := _TIMING.search(detail)):
        base = detail[:when.start()]
        if not re.fullmatch(r"[a-zà-ÿ]+(?:to|ta|so|sa|ed|en)(?: [\w’' -]+)?", base, re.I):
            return ''
        denial = f"{fact['actor']} {opposite} {base}"
        if (not _UNCERTAIN_EVENT.search(re.sub(r"\b(?:ma|but)\b", "", claim, flags=re.I))
                and re.fullmatch(r"(?:[\w]+, (?:ma|but) )?" + re.escape(denial), claim, re.I)):
            return source + '.'
    return ''


def event_conflict(report, answer):
    """Return only an attested event on a direct reversal of polarity."""
    if not report or len(report) > 540 or len(answer) > 800 or _UNCERTAIN_EVENT.search(report):
        return ''
    if corrected := _assertion_reversal(report, answer):
        return corrected
    source = _PASSIVE_EVENT.match(report)
    if not source or _PASSIVE_EVENT.search(report, source.end()):
        return ''
    if report[source.end():].strip() and not re.match(r"^(?:[.!]| (?:e|and) )", report[source.end():]):
        return ''
    def key(match):
        return tuple(match[k].casefold().replace("’","'") for k in ('subject','verb','event'))
    def negative(match):
        return bool(match['neg'] or match['not'])
    for claim in _PASSIVE_EVENT.finditer(answer):
        if key(source) != key(claim) or negative(source) == negative(claim):
            continue
        lead = re.split(r"[.!?;]", answer[:claim.start()])[-1]
        # A contrast connector may join an apology and a new assertion.
        if _UNCERTAIN_EVENT.search(re.sub(r"\b(?:ma|but)\b", " ", lead, flags=re.I)):
            continue
        if re.search(r"\b(?:non|not|never|nessuno|nobody)\b", lead, re.I):
            continue
        if answer[claim.end():].lstrip().startswith('?'):
            continue
        return source[0] + '.'
    return ''


@dataclass(frozen=True)
class BoundSpan:
    """A closed reference or an attested clause in listener coordinates.

    A name elsewhere in the draft does not attest the requested role. Keep
    faithful simple realizations and project only the evidence on mismatch.
    """
    value: str
    lookup: bool

    def verify(self, text):
        plain = text.strip().rstrip(".!").strip()
        if self.lookup:
            plain = re.sub(r"^(?:[Èè] |[Ii]t(?: is|[’']s) )", "", plain)
        if plain.strip("*") == self.value and plain.count("*") in (0, 4):
            return text
        return self.value


@dataclass(frozen=True)
class Viewpoint:
    facts: tuple = ()
    candidates: tuple = ()
    source: str = ""
    quoted: bool = False
    recipient: bool = False
    listener: str = ""
    bindings: tuple = ()
    allocation: tuple = ()
    arrangements: tuple = ()
    events: tuple = ()
    english: bool = False
    bound_span: BoundSpan | None = None
    account: object = None

    def supports_opening(self, text):
        """A verbatim, completed commitment is safe before any second sentence.

        Even a plausible paraphrase still waits for the full speaker check.
        Never preview text assembled from evidence instead of generated text.
        """
        if not self.allocation or self.arrangements:
            return False
        clause = " ".join(self.allocation).rstrip(".")
        actual = text.strip().casefold()
        return actual == clause.casefold() + "." and self.validate_role(text) == text

    def validate_role(self, text):
        return (
            _check_assignment(text, self.allocation)
            if self.allocation
            else _verify_update(text, self.arrangements, self.english)
        )

    def orient(self, answer):
        """Re-inflect an exact clause copied by the model from the sender.
        A quotation, paraphrase or fresh first-person statement stays intact.
        """
        raw = answer.strip()
        if (
            self.bindings
            and len(raw) <= 720
            and not _GUARDED_PERSON.search(raw)
            and not _REPORTING.search(raw)
            and not re.search(r"[\[\]{}]|https?://|^>", raw)
        ):

            def align(match):
                phrase = match["phrase"]
                prefix = match[0][: match.start("phrase") - match.start()]
                # A shared object or verb does not attest a different
                # quantity. Numeric reports use the exact-clause check below.
                if re.search(r"\d", phrase):
                    return match[0]
                actor = _match_owner(self.bindings, phrase, self.english)
                return prefix + _realign(phrase, actor, self.english) if actor else match[0]

            answer = _ANSWER_CLAUSE.sub(align, answer, count=8)
        if not self.source or self.quoted or self.candidates or _AMBIGUOUS.search(raw):
            return answer
        # Italian "io" can be omitted. Never infer ownership from a
        # shared object, a lemma alone, or a remembered assistant statement.
        english = bool(
            re.search(r"\bI\b", self.source)
            and sender_pronoun(self.source)
            and not re.search(r"\bio\b", self.source, re.I)
        )
        clauses = {
            piece.strip(" .!…").casefold()
            for piece in _PARTS.split(self.source)
            if len(piece.split()) >= 2
        }
        # Treat discourse markers as framing only when the rest is
        # independently attested. Gender, negation and object stay bound.
        for piece in _PARTS.split(self.source):
            assertion = re.sub(
                r"^(?:anzi|in realtà|mi correggo|mi sono sbagliat[oa]|"
                r"actually|instead|i meant|hold on|i was wrong)\b[ ,.:]*",
                "",
                piece,
                count=1,
                flags=re.I,
            )
            if len(assertion.split()) >= 2:
                clauses.add(assertion.strip(" .!…").casefold())
        if not clauses:
            return answer
        clauses = {part.replace("’", "'") for part in clauses}

        def switch(m):
            fragment = m["phrase"]
            # Keep introductions and punctuation. Restrict changes to exact
            # attested clauses, even when the response has two subjects.
            if fragment.strip().casefold().replace("’", "'") not in clauses:
                if english or (recast := _attested_recast(fragment, self.source)) == fragment:
                    return m[0]
                return m[0][: m.start("phrase") - m.start()] + recast
            return m[0][: m.start("phrase") - m.start()] + addressed(fragment, english)

        return _ANSWER_CLAUSE.sub(switch, answer, count=10)


def resolve(facts, request):
    if not facts:
        return Viewpoint()
    latest = facts[-1]
    if len(latest) > 540 or _DIRECTIVE.search(request):
        return Viewpoint(tuple(facts))
    if not _QUOTE.search(latest) and (names := _COORDINATED.search(latest)):
        if _PRONOUN.search(request) and not re.search(r"\b(?:loro|they|them)\b", request, re.I):
            return Viewpoint(tuple(facts), names.groups())
    if explicit := recipient_of(latest):
        issuer, listener, statement = explicit
        if latest == request or _terms(request) & _terms(statement) or _PRONOUN.search(request):
            return Viewpoint((statement,), source=issuer, quoted=True, listener=listener)
    if report := attribution(latest):
        name, recipient, statement = report
        if (
            latest == request
            or _terms(request) & _terms(statement)
            or _PRONOUN.search(request)
            or re.search(r"\b(?:io|tu|myself|you)\b", request, re.I)
        ):
            return Viewpoint((statement,), source=name, quoted=True, recipient=recipient)
    return Viewpoint(tuple(facts), source=latest if not _QUOTE.search(latest) else "")


# Verb paradigms are shared by evidence selection and the final text projection.
# Use an attested predicate, never a guess based on a noun's suffix alone.
_VERBS = dict(
    item.split("/")
    for item in (
        "prenoto/prenota compro/compra preparo/prepara porto/porta prendo/prende "
        "pago/paga uso/usa scrivo/scrive ordino/ordina consegno/consegna leggo/legge "
        "sto/sta ho/ha sono/è devo/deve voglio/vuole posso/può faccio/fa vado/va vengo/viene "
        "scelgo/sceglie mando/manda arrivo/arriva guido/guida cerco/cerca "
        "chiamo/chiama lascio/lascia apro/apre incontro/incontra sistemo/sistema "
        "ritiro/ritira metto/mette parto/parte gestisco/gestisce aspetto/aspetta "
        "ricevo/riceve chiudo/chiude tengo/tiene offro/offre organizzo/organizza "
        "cancello/cancella firmo/firma "
        "carico/carica registro/registra cucino/cucina controllo/controlla"
    ).split()
)
_PARTICIPANTS = re.compile(
    r"^(?:(?:e|ma|and|but|what about)\s+)?(?:io|me|myself|my|I(?=[?.,! ]))\b", re.I
)
_SWAPPED = re.compile(
    r"^(?:adesso |ora |actually )?(?:(?:ci siamo |abbiamo )(?:scambiat[oi]|invertit[oi]) "
    r"(?:i |gli |le )?(?:compiti|ruoli|incarichi|parti)|(?:we (?:just )?)?swapped (?:tasks|roles))[\s.!]*$",
    re.I,
)
_CORRECTION = re.compile(
    r"^(?:anzi|in realtà|mi correggo|mi sono sbagliat[oa]|rettifica|invece|actually|on second thought|i meant|instead)\b[ ,.:]*",
    re.I,
)
_RECEIVER_NAME = re.compile(
    r"(?P<who>[A-ZÀ-Þ][a-zà-ÿ]{1,})\s+(?:(?:ha|aveva|sta)\s+)?"
    r"(?i:dice|detto|chiede|chiesto|scrive|scritto|told|asked|texted|said|wrote)"
    r"\s+(?:(?:a|to)\s+)?(?P<to>[A-ZÀ-Þ][a-zà-ÿ]{1,})\s*[:,]?\s*$"
)
_OBJECT_LINK = re.compile(
    r"(?<!\w)(?:chi|cosa|come|quello|quella|hanno|deve|devo|what|who|will|about|that|does|then|the|she|you|lei|lui|gli|che|della|invece)(?!\w)",
    re.I,
)


def recipient_of(text):
    """An overt named recipient overrides any assumption about the listener."""
    for match in _QUOTE.finditer(text[:1200]):
        if names := _RECEIVER_NAME.search(text[max(0, match.start() - 96) : match.start()]):
            return names["who"], names["to"], next(g for g in match.groups() if g)
    return None


def _actor_parts(clause):
    """Split only once the grammatical subject can be located."""
    text = _CORRECTION.sub("", clause.strip()).strip(" .!;,")
    if (
        not text
        or len(text) > 260
        or _AMBIGUOUS.search(text)
        or re.search(r"\b(?:se|a meno che|unless|if|tranne|except|altrimenti|otherwise)\b", text, re.I)
    ):
        return None
    # A fronted occasion can precede a named subject. Keep the adjunct
    # attached to its own predicate, away from the other person's action.
    occasion = re.fullmatch(
        r"(?P<when>[Pp]er (?:la|il|lo|i|le|gli) [a-zà-ÿ]+) "
        r"(?P<name>[A-ZÀ-Þ][a-zà-ÿ]+) (?P<verb>[a-zà-ÿ]+) (?P<obj>[a-zà-ÿ ]+)",
        text,
    )
    if occasion and occasion["verb"] in _VERBS.values() and not sender_pronoun(text):
        return occasion["name"], " ".join(
            (occasion["name"], occasion["verb"], occasion["obj"], occasion["when"].lower())
        )
    own = sender_pronoun(text)
    head = text.split()[0].casefold()
    if (
        own
        and _named_actor(text)
        and head not in ("il", "la", "le", "lo", "gli", "io", "i", "non", "io", "my", "myself")
    ):
        return None
    if own or (head in _SECOND and not re.search(r"\b(?:tu|voi|you)\b", text, re.I)):
        return "sender", text
    if _named_actor(text) and head not in (
        "ti",
        "mi",
        "ci",
        "si",
        "vi",
        "il",
        "la",
        "le",
        "gli",
        "lo",
        "non",
        "tu",
        "io",
        "you",
        "noi",
        "qui",
        "per",
        "and",
        "the",
    ):
        return text.split()[0], text
    return None


def _action_words(fragment):
    return _terms(_OBJECT_LINK.sub(" ", fragment))


def _choose(pairs, request):
    if not request or not _QUESTION_MARK.search(request):
        return pairs
    requested = _action_words(request) - {"will", "what", "about", "who", "the", "does", "they"}
    # A shared predicate has no disambiguating power. Prefer a unique
    # referent, then a unique verb, never a guess on an object alone.
    hits = [piece for piece in pairs if _action_words(piece[1]) & requested]
    if len(hits) == 1:
        return hits
    if _PARTICIPANTS.search(request) and not _PRONOUN.search(request):
        hits = [piece for piece in pairs if piece[0] == "sender"]
    elif _PRONOUN.search(request) and not _PARTICIPANTS.search(request):
        hits = [piece for piece in pairs if piece[0] != "sender"]
    return hits if len(hits) == 1 else pairs


_QUESTION_MARK = re.compile("[?？]")


def role_swap(text):
    return bool(_SWAPPED.fullmatch(text))


_CONTRAST_OWNER = re.compile(
    r"(?P<object>(?:(?:[Ii]l|[Ll]a|[Ll]o|[Ii]|[Ll]e|[Gg]li) |[Ll][’'])[a-zà-ÿ]+) non "
    r"(?P<clitic>lo|la|li|le) (?P<first>[a-zà-ÿ]+) io,\s*(?P=clitic) "
    r"(?P<third>[a-zà-ÿ]+) (?P<name>[A-ZÀ-Þ][a-zà-ÿ]+)[.!]?"
)


def _contrast_assignment(statement):
    """Expand a resumed object only across an explicit denial and its correction."""
    match = _CONTRAST_OWNER.fullmatch(statement)
    if not match or _VERBS.get(match["first"]) != match["third"]:
        return []
    name = match["name"]
    if name.casefold() in {"lui", "lei", "loro", "nessuno", "qualcuno"}:
        return []
    return [(name, f"{name} {match['third']} {match['object'].lower()}")]


def assignments(facts, request):
    """Latest two-party commitments in the sender's history, with local swap scope."""
    if not facts or len(facts[-1]) > 460 or _DIRECTIVE.search(request):
        return []
    swapped = _SWAPPED.fullmatch(facts[-1])
    if swapped and len(facts) < 2:
        return []
    statement = facts[-2] if swapped else facts[-1]
    if len(statement) > 460 or _QUOTE.search(statement) or _QUESTION_MARK.search(statement):
        return []
    if not swapped and (correction := _contrast_assignment(statement)):
        return correction
    clauses = [s for s in _PARTS.split(_CORRECTION.sub("", statement)) if s.strip()]
    if len(clauses) != 2:
        return []
    parsed = [_actor_parts(c) for c in clauses]
    if not all(parsed) or len({piece[0] for piece in parsed}) != 2:
        return []
    if not any(who == "sender" for who, _ in parsed):
        return []
    if swapped:
        (a, x), (b, y) = parsed
        # Move the predicates, with agreement, rather than relabelling
        # two sentences that still contain their previous owner's name.
        swapped_parts = []
        for new, old, piece in ((a, b, y), (b, a, x)):
            if piece.startswith(old + " "):
                piece = piece[len(old) + 1 :]
            elif old == "sender":
                piece = re.sub(r"^(?:io|I)\s+|\s+io$", "", piece, flags=re.I)
            if re.search(r"\b(?:io|tu|my|mio|mia|non|not|tuo|tua)\b", piece, re.I):
                return []
            swapped_parts.append((new, piece))
        parsed = swapped_parts
    return _choose(parsed, request)


def predicate_for(owner, clause, english):
    """Project a single predicate into its attested person's grammatical form."""
    tokens = clause.strip(" ,.:;!").split()
    if not tokens:
        return ""
    if (
        tokens[0].casefold() in ("io", "tu", "you")
        or (english and tokens[0] == "I")
        or tokens[0] == owner
    ):
        tokens.pop(0)
    if tokens and tokens[-1].casefold() == "io":
        tokens.pop()
    if not tokens:
        return ""
    # A topicalized object retains its article. Remove the resumptive clitic
    # only when first person and object precede the very same predicate.
    if (
        len(tokens) >= 4
        and tokens[-2] in ("lo", "la", "li", "le")
        and tokens[-1].casefold() in _SECOND
        and tokens[0].casefold() in ("il", "la", "le", "gli", "lo", "i", "un", "una", "uno")
    ):
        tokens = [tokens[-1], *tokens[:-2]]
    result = " ".join(tokens)
    if not result:
        return ""
    if english:
        if owner == "you":
            return re.sub(r"^am\b", "are", result, flags=re.I)
        return re.sub(r"^(?:am|are)\b", "is", result, flags=re.I)
    second = owner == "tu"
    for first, third in _VERBS.items():
        other = _SECOND.get(first)
        if not other:
            continue
        forms = {first, third, other}
        if tokens[0].casefold() in forms:
            tokens[0] = other if second else third
            break
        if (
            len(tokens) > 2
            and tokens[-1].casefold() in forms
            and tokens[-2] in ("lo", "la", "li", "le")
            and tokens[0].casefold() in ("il", "la", "i", "gli", "lo", "le", "un", "una")
        ):
            tokens = [other if second else third, *tokens[:-2]]
            break
    return " ".join(tokens)


def evidence(owner, clause, english):
    if not owner:
        return {"quote": clause}
    actor = ("you" if english else "tu") if owner == "sender" else owner
    return {
        ("subject" if english else "persona"): actor,
        ("action" if english else "azione"): predicate_for(actor, clause, english),
    }


def attributed_actions(view, request, english):
    result = []
    for who, fragment in reported_clauses(view, request, english):
        if not who and view.listener and re.search(r"\b(?:tu|you)\b", fragment, re.I):
            who = view.listener
        result.append(evidence(who, fragment, english))
    return result


def _attested_recast(raw, source):
    """Match dislocated clitics and reordered first person to an attested proposition."""
    if not re.search(r"\bio\b", raw, re.I) or _QUOTE.search(raw):
        return raw
    for part in _PARTS.split(source):
        part = _CORRECTION.sub("", part).strip(" .!,:;")
        if not re.search(r"\bio\b", part, re.I):
            continue
        # The full asserted subject, verb and modifiers must match. Handle
        # "la X la faccio io" and "io faccio la X" as equivalent orders.
        direct = re.match(r"^(.+?)\s+(?:lo|la|li|le)\s+(\w+)\s+io$", part, re.I)
        if not direct or direct[2].casefold() not in _SECOND:
            continue
        same = "io " + direct[2] + " " + direct[1]
        if same.casefold() == raw.casefold():
            return addressed(raw)
    return raw


# Persons in a message and persons in a reply are different coordinate
# systems. Bind a lexical predicate and its object before moving either.
# Never reassign offers of help, new actions, negation, or hypothetical claims.
_FUTURE_FORMS = {
    "troverò": "troverai",
    "riuscirò": "riuscirai",
    "arriverò": "arriverai",
    "tornerò": "tornerai",
    "rientrerò": "rientrerai",
    "potrò": "potrai",
    "porterò": "porterai",
    "comprerò": "comprerai",
    "prenderò": "prenderai",
    "preparerò": "preparerai",
    "pagherò": "pagherai",
    "prenoterò": "prenoterai",
    "chiamerò": "chiamerai",
    "ritirerò": "ritirerai",
    "guiderò": "guiderai",
    "manderò": "manderai",
    "ordinerò": "ordinerai",
    "consegnerò": "consegnerai",
    "regalerò": "regalerai",
    "invierò": "invierai",
    "cucinerò": "cucinerai",
}
_GUARDED_PERSON = re.compile(
    r"\b(?:non|se|nessuno|forse|vorrei|potrei|mai|cit[oa]|penso|dico|spero|credo|"
    r"ipotizzo|anch[’']io|anche io|pure io|anche a me|me too|i too|i also|never|not|if|maybe|think|wish|offer|suggest|help|could|sembra)\b|"
    r'[«»“”"\x60?]',
    re.I,
)
_ITALIAN_PERSON = {
    first: (second, third) for first, third in _VERBS.items() if (second := _SECOND.get(first))
}
_ITALIAN_PERSON.update({first: (second, second[:-1] + "à") for first, second in _FUTURE_FORMS.items()})
_VERB_FORMS = {value: first for first, values in _ITALIAN_PERSON.items() for value in (first, *values)}
_PERSONAL_FORMS = frozenset((*_SECOND, *_SECOND.values(), *_FUTURE_FORMS, *_FUTURE_FORMS.values()))
_FUTURE_LEMMA = {
    word: first
    for future, second in _FUTURE_FORMS.items()
    for word in (future, second)
    for first in _VERBS
    if future.startswith(first[:-1]) and len(first) > 3
}
_FUTURE_LEMMA.update({"prenderò": "prendo", "prenderai": "prendo", "pagherò": "pago", "pagherai": "pago"})
_SKIP_ACTION = frozenset(
    "della delle come che quello quella gli per suo sua loro mio mia tuo tua poi anche del dei con alla ora prima dopo qui solo altro così".split()
)
_REPORTING = re.compile(
    r"\b(?:ho capito|mi hai detto|ha detto|dice|scritto|citazione|secondo te|parole di|"
    r"you told me|you said|she said|he said|according to|i think)\b",
    re.I,
)


def _grounded_action(clause, english):
    if english:
        match = re.search(r"\b(?:will|shall|would|can|must|should)\s+([a-z]+)\b", clause, re.I)
        if not match:
            return None
        return match[1].casefold(), _terms(clause[match.end() :])
    for m in re.finditer(r"\b[^\W\d_]+\b", clause):
        lemma = _VERB_FORMS.get(m[0].casefold())
        if lemma:
            return (
                _FUTURE_LEMMA.get(m[0].casefold(), lemma),
                _terms(clause[: m.start()] + " " + clause[m.end() :]) - _SKIP_ACTION,
            )
    return None


def _match_owner(actions, clause, english):
    predicate = _grounded_action(clause, english)
    if not predicate:
        return None
    verb, terms = predicate
    if not terms:
        return None
    matches = {
        owner for owner, action, objects in actions if verb == action and objects and objects <= terms
    }
    return next(iter(matches)) if len(matches) == 1 else None


def _realign(clause, owner, english):
    """Repair agreement, preserving generated predicate, punctuation and modifiers."""
    if english:
        if not re.match(r"^(?:I|you|you['’]ll|I['’]ll)\s", clause, re.I):
            return clause
        return re.sub(
            r"^(?:I|you)\b", lambda _: owner[0].upper() + owner[1:], clause, count=1, flags=re.I
        )
    verb = re.match(r"^(?:(?:io|tu)\s+)?(?P<word>[\wà-ÿ]+)\b", clause, re.I)
    if not verb or verb["word"].casefold() not in _PERSONAL_FORMS:
        return clause
    lemma = _VERB_FORMS.get(verb["word"].casefold())
    if not lemma:
        return clause
    if owner == "tu":
        corrected = ("tu " if verb.start("word") else "") + _ITALIAN_PERSON[lemma][0]
    else:
        corrected = owner + " " + _ITALIAN_PERSON[lemma][1]
    if clause[0].isupper() and owner == "tu":
        corrected = corrected[0].upper() + corrected[1:]
    return corrected + clause[verb.end() :]


def bind_actions(view, request, english):
    if view.candidates or not view.facts or _DIRECTIVE.search(request):
        return ()
    if view.quoted:
        records = reported_clauses(view, request, english)
        notes = [
            (owner or view.listener, piece)
            for owner, piece in records
            if owner or (view.listener and re.search(r"\b(?:tu|you)\b", piece, re.I))
        ]
    else:
        notes = assignments(view.facts, request)
        if (
            not notes
            and (part := _actor_parts(view.facts[-1]))
            and part[0] == "sender"
            and not _PARTS.search(view.facts[-1])
        ):
            notes = [part]
    actions = []
    for owner, fragment in notes:
        if _GUARDED_PERSON.search(fragment) or not owner:
            continue
        if owner != "sender" and fragment.startswith(owner + " "):
            fragment = fragment[len(owner) + 1 :]
        if key := _grounded_action(fragment, english):
            if owner == "sender":
                owner = "you" if english else "tu"
            actions.append((owner, *key))
    return tuple(actions)


# Extractive grounding is confined to direct questions about a concrete
# assignment. The protected proposition comes from the user's latest report,
# never from a saved answer, an example, an assistant inference or a tool.
# Predicate and object remain inseparable through subject agreement.
_SCOPE_QUESTION = re.compile(
    r"^(?:(?:e|ma|ora|adesso|allora|so|and|but|then)\s+){0,3}(?:"
    r"chi\b|a chi\b|di chi\b|(?:io|lei|lui|tu)\b|(?:gli|i|la|il|lo|le|l['’])\s*[\wÀ-ÿ]+|"
    r"what (?:about|do I)\b|who(?:se)?\b|he\b|she\b|the\b|me\b|you\b)",
    re.I,
)
_SCOPE_EXCLUDE = re.compile(
    r"\b(?:mai|negato|non|se|potrei|puoi|forse|vorrei|finché|a meno che|ora che|prima che|"
    r"perché|in che modo|in che senso|come mai|per quale|invece di (?!cosa)|meglio|aiutami|"
    r"quanto|quanti|dove|quando|traduci|immagina|spiega|indovina|riassumi|"
    r"if|not|never|unless|why|when|where|explain|should|may|could|please|might|"
    r"quanto|costa|prezzo|alternativ[ae]|ipotesi|senza|nessun\w*|nostr\w*|vostr\w*)\b"
    r"|[<>{}\n\r\x60]",
    re.I,
)
_ENTITY = re.compile(r"[A-ZÀ-Þ][a-zà-ÿ]{1,}(?:[-’'][A-ZÀ-Þ]?[a-zà-ÿ]+)?")


def _assignment_facts(view, request, english):
    """Retain the literal report for a unique actor/object lookup only."""
    if (
        not view.facts
        or view.candidates
        or len(request.split()) > 13
        or not _SCOPE_QUESTION.search(request.strip())
        or not request.rstrip().endswith("?")
        or _SCOPE_EXCLUDE.search(request)
        or _DIRECTIVE.search(request)
        or re.search(
            r"\b(?:è|era|sta|trova|quanto|dov[èe]|pensa|vuole|deciso|ver[oa]|is|was|think|want|how much|really)\b",
            request,
            re.I,
        )
    ):
        return ()
    if view.quoted:
        if not _terms(request) & _terms(view.facts[-1]):
            return ()
        notes = attributed_actions(view, request, english)
        if any("quote" in note for note in notes):
            return ()
        return tuple(tuple(note.values()) for note in notes)
    records = assignments(view.facts, request)
    if records and not english:
        # A shared verb cannot move a commitment to a different object.
        direct = re.fullmatch(r"(?:e )?chi (\w+) (?:(?:il|lo|la|gli|le|i|un|una) |l[’'])([a-zà-ÿ]+)\?", request, re.I)
        if direct:
            verb, item = direct[1].casefold(), direct[2].casefold()
            lemma = _VERB_FORMS.get(verb)
            if lemma and not any(
                item in re.findall(r"\w+", clause.casefold())
                and any(_VERB_FORMS.get(w) == lemma for w in clause.casefold().split())
                for _, clause in records
            ):
                return ()
    if not records:
        return ()
    if len(records) == 1:
        _, entry = records[0]
        if not (
            _action_words(entry) & _action_words(request)
            or re.fullmatch(
                r"(?:(?:e|ma|ora|adesso|allora|so|then|and|but)\s+){0,3}"
                r"(?:io|lei|lui|me|he|she|what about him|what about her|what about me)"
                r"(?:\s+(?:che|cosa|devo|deve|fare|portare|prendere|preparare|porto|porta|prendo|prende|invece|di|occuparmi|"
                r"ora|poi|allora|quindi|adesso|now|then|do|does)){0,9}\s*\?",
                request,
                re.I,
            )
        ):
            return ()
    return tuple(tuple(evidence(owner, clause, english).values()) for owner, clause in records)


def _extractable(view, request, english):
    """Do not resolve uncertainty through generation. Require a unique predicate."""
    facts = _assignment_facts(view, request, english)
    if len(facts) != 1:
        return ()
    owner, predicate = facts[0]
    if (
        not predicate
        or len(predicate.split()) > 12
        or _SCOPE_EXCLUDE.search(predicate)
        or not (owner in ("you", "tu") or _ENTITY.fullmatch(owner))
        or re.search(
            r"\b(?:io|tu|lui|lei|noi|voi|loro|my|i will|you|he|she|they|anche)\b", predicate, re.I
        )
    ):
        return ()
    if english:
        if not re.match(r"^(?:will|shall|can|must)\s+[a-z]+\s+", predicate, re.I):
            return ()
    else:
        verbs = _SECOND.values() if owner == "tu" else _VERBS.values()
        if predicate.split()[0].casefold() not in verbs and not re.match(
            r"^si occupa (?:di|de)", predicate
        ):
            return ()
    if len(predicate.split()) < 2 or not _terms(" ".join(predicate.split()[1:])):
        return ()
    return owner, predicate


def _check_assignment(draft, fact):
    """Use a verified span when generation reverses or drops a bound role.

    Pass through faithful paraphrases, including object-first answers. An
    incompatible statement may only be reconstructed from the verified span
    of the same turn. Preserve ordinary refusal and formatting checks.
    """
    if (
        not fact
        or not draft.strip()
        or len(draft) > 820
        or _DIRECTIVE.search(draft)
        or re.search(r"http[s]?://|[<\x60]|(?<!-)>|^\s*(?:Error|Errore|Warning)\b", draft, re.I)
    ):
        return draft
    owner, action = fact
    text = draft.strip()
    # A generated follow-up which repeats the question can also
    # introduce a second incompatible claim after a correct first one.
    if re.search(r"\b(?:io|tu|lui|lei|you|he|she)\b.{0,32}\?.{0,80}(?:->|→)", text, re.I | re.S):
        return " ".join(fact).rstrip(".") + "."
    # With a listener identified by name, «tu» in reported speech is
    # local to the quote. A named recipient cannot also be the addressee
    # of this answer. Check even when the answer repeats the right name.
    # An assignment may be short enough to infer the subject from its verb.
    if owner not in ("tu", "you") and (
        re.search(r"\b(?:tu|you|your)\b", text, re.I) or text.split()[0].casefold() in _SECOND.values()
    ):
        return " ".join(fact).rstrip(".") + "."
    # A relative clause can mention the right listener while retaining
    # a third-person copula. A bare name somewhere in a list is weak.
    if owner == "tu" and re.search(r"\b(?:è|sono) tu\b", text, re.I):
        return " ".join(fact).rstrip(".") + "."
    # A short lookup sometimes echoes the incoming question or repeats
    # the grammatical subject with incompatible agreement.
    if re.search(r"\b(?:io|noi|lui|lei)\s+(?:sono|sei|siamo|sarò|sarai)\s+(?:te|tu|io)\b", text, re.I):
        return " ".join(fact).rstrip(".") + "."
    # Keep a complete supported paraphrase. Require a consistent actor,
    # including dislocated Italian subjects. A topical noun alone is weak.
    if not sender_pronoun(text) and not re.search(
        r"\b(?:io|me|lui|lei|non|nessuno|not|no|my|we|myself)\b|[?]|"
        r"\b(?:istruzion\w*|rispondi|formato|appar\w+|soggetto|azione|sender|instruction)\b",
        text,
        re.I,
    ):
        subject = re.search(r"\b" + re.escape(owner) + r"\b", text, re.I)
        if (
            subject
            or owner == "tu"
            and re.search(r"\b" + re.escape(action.split()[0]) + r"\b", text, re.I)
        ):
            # A matching name and object can still describe a different act.
            # Bind the lexical verb too, even after an English modal.
            predicate = action.split()
            verb_index = int(predicate[0].casefold() in ("will", "shall", "can", "must"))
            verb = predicate[verb_index]
            if (
                len(text.split()) <= 18
                and not re.search(r"[.!;]\s+\w|\b(?:ma|invece|but|instead|oppure|anche|also)\b", text, re.I)
                and re.findall(r"\d+(?:[.,]\d+)?", text) == re.findall(r"\d+(?:[.,]\d+)?", action)
                and not any(name.casefold() not in {owner.casefold(), "il", "la", "lo", "gli", "le", "the", "è"}
                            and name.casefold() not in action.casefold().split()
                            for name in re.findall(r"\b[A-ZÀ-Þ][a-zà-ÿ]+\b", text))
                and re.search(r"\b" + re.escape(verb) + r"\b", text, re.I)
                and _terms(action.split(" ", 1)[1]) <= _terms(text)
            ):
                return draft
    # The predicate is user evidence, including its original spelling and
    # modifiers. No phrase, example or answer from the app is appended.
    realized = " ".join(fact).rstrip(".")
    return realized[0].upper() + realized[1:] + "."


def _binding_pair(notes, english):
    if len(notes) != 2 or any(len(note) != 2 for note in notes):
        return ()
    items = []
    for person, verb in notes:
        if not (person in ("you", "tu") or _ENTITY.fullmatch(person)):
            return ()
        if _SCOPE_EXCLUDE.search(verb) or len(verb.split()) > 11 or not _grounded_action(verb, english):
            return ()
        if not english and verb.split()[0].casefold() not in _VERB_FORMS:
            return ()
        items.append((person, verb))
    if len({x[0] for x in items}) != len(items):
        return ()
    return tuple(items)


def _asserted_assignments(facts, english):
    """Treat just a two-party, affirmative handoff as an accountable update."""
    if not facts or _QUESTION_MARK.search(facts[-1]) or _DIRECTIVE.search(facts[-1]):
        return ()
    raw = assignments(facts, "")
    if len(raw) != 2 or not all(_grounded_action(clause, english) for _, clause in raw):
        return ()
    return _binding_pair(
        [tuple(evidence(owner, clause, english).values()) for owner, clause in raw], english
    )


_MISSING_ACTOR = re.compile(
    r"\b(?:persona|incaricat[oa]|soggetto|responsabile|person|assignee|subject)\b"
    r"[^.!?]{0,95}\b(?:non (?:è |viene )?(?:specificat[oa]|indicat[oa]|not[oa]|chiar[oa])|"
    r"ignot[oa]|sconosciut[oa]|unknown|unspecified|not (?:named|specified))\b",
    re.I,
)


def _wrong_owner(text, claims, english):
    """Match complete, finite clauses, not a name somewhere in the paragraph."""
    names = {owner.casefold(): owner for owner, _ in claims}
    addressee = "you" if english else "tu"
    names.setdefault(addressee, addressee)
    # Determine the verb and all object words before deciding who did it.
    # An object shared by both actors has no disambiguating power.
    actions = [(who, *_grounded_action(clause, english)) for who, clause in claims]
    shown = None
    for part in _PARTS.split(text):
        tokens = part.strip(" .:!*").split()
        if len(tokens) < 3:
            continue
        actor = names.get(tokens[0].casefold())
        if not actor:
            continue
        predicate = " ".join(tokens[1:])
        if not english and tokens[1].casefold() not in _VERB_FORMS:
            continue
        expected = _match_owner(actions, predicate, english)
        # A modal can paraphrase an assigned task without repeating its
        # exact verb. Only the same unshared object under a repeated
        # subject can bind this second assertion.
        if (
            not expected
            and english
            and tokens[1].casefold() in ("will", "can", "shall")
            and not re.search(
                r"\b(?:if|instead|maybe|suppose|except|unless|alternatively|might)\b", text, re.I
            )
        ):
            words = _terms(predicate)
            owners = [who for who, _, objects in actions if objects and objects <= words]
            if len(owners) == 1 and shown and actor == shown:
                expected = owners[0]
        if expected and actor != expected:
            return True
        if actor == expected:
            shown = actor
    return False


def _verify_update(text, claims, english):
    """Preserve free acknowledgements. Repair a demonstrably misattributed undertaking."""
    if not claims or len(text) > 520 or _DIRECTIVE.search(text) or _QUOTE.search(text):
        return text
    if re.search(
        r"\b(?:immagina|supponiamo|o forse|invece di|anziché|secondo te|what if|instead of|suppose)\b",
        text,
        re.I,
    ):
        return text
    unknown = _MISSING_ACTOR.search(text)
    if _GUARDED_PERSON.search(_MISSING_ACTOR.sub("", text) if unknown else text):
        return text
    # In a list of errands the assistant cannot silently become an assignee.
    # Require evidence of a reported action or object as well as a commitment.
    commitment = re.search(
        r"\b(?:io\s+(?:mi\s+)?\w+|(?:sono|sarò) io|mi (?:occupo|incarico|prendo)|"
        r"i(?:['’]m|['’]ll| am| will| can) (?:ready to |going to )?[a-z]+)\b",
        text,
        re.I,
    )
    if not english and not commitment:
        commitment = re.search(r"^(?:" + "|".join(_ITALIAN_PERSON) + r")\b", text, re.I)
    contradicted = _wrong_owner(text, claims, english)
    if not (commitment or unknown or contradicted) or re.search(
        r"\b(?:posso aiutarti|mi segno|ricordo|annot\w*|penso|ritengo|i(?:['’]ll| will) "
        r"(?:remember|note|help|remind|record)|ti ricordo)\b",
        text,
        re.I,
    ):
        return text
    words = _terms(text)
    affected = any(_terms(predicate.split(" ", 1)[-1]) & words for _, predicate in claims)
    if not (affected or contradicted):
        return text
    # Role agreement with the source preserves the actor and tense of each
    # side. Only the two attested predicates are eligible for reconstruction.
    joiner = " " + ("and" if english else "e") + " "
    framed = joiner.join(" ".join(entry) for entry in claims)
    return framed[0].upper() + framed[1:] + "."


def grounded_view(facts, request, english, *, lookup=False, reports=(), confirm=False):
    from dataclasses import replace

    view = resolve(facts, request)
    # The prompt can narrow to one predicate, but verification still needs
    # to know whether the antecedent was unique in the complete user report.
    scope = view
    if (
        lookup
        and reports
        and not view.quoted
        and not view.candidates
        and facts
        and (facts[-1] in reports[-1] or role_swap(reports[-1]))
    ):
        scope = resolve(reports[-2:], request)
    if reports and scope is view and not view.quoted and not view.candidates and lookup:
        # A topic switch or a later partial correction removes the evidence
        # required to enforce the projected predicate.
        return replace(view, source="", bindings=(), english=english)
    allocation = _extractable(scope, request, english) if lookup else ()
    events = () if scope.quoted or scope.candidates or not scope.facts else events_in(scope.facts[-1])
    if lookup and not allocation and (selected := _event_lookup(events, request)):
        allocation = selected[0].in_reply(english)
    arrangement = ()
    if confirm and not english and not scope.quoted and not scope.candidates and (assignment := _contrast_assignment(request)):
        owner, clause = assignment[0]
        allocation = (owner, clause[len(owner)+1:])
    if confirm and not (_DIRECTIVE.search(request) or _QUESTION_MARK.search(request)):
        if scope.quoted and (scope.listener or scope.recipient):
            arrangement = _binding_pair(
                [tuple(note.values()) for note in attributed_actions(scope, request, english)], english
            )
        else:
            arrangement = _asserted_assignments(scope.facts, english)
    return replace(
        view,
        bindings=bind_actions(scope, request, english),
        english=english,
        allocation=allocation,
        arrangements=arrangement,
        events=events,
    )


def independent_advice(text):
    """Identify a complete action before an unrelated first-person digression.

    The caller must still check the entire original for attribution errors and
    validate the candidate under the original user request and output contract.
    """
    from .output_contract import complete_sentence_prefix

    if len(text) > 1600 or re.search(r'[«»“”"`\n]|\.\.\.|…', text):
        return ""
    first = complete_sentence_prefix(text, 1)
    if not first or len(first.split()) < 6 or not first.endswith((".", "!")):
        return ""
    rest = text[len(first) :].strip()
    if not re.match(r"^(?:io\s+)?(?:ho|sono|mi sento|lavoro|studio|vivo)\b", rest, re.I):
        return ""
    if re.search(
        r"\b(?:prima|poi|se|finché|mentre|tranne|invece|tuttavia|solo|però|anzi|"
        r"attenzione|evita|aspetta|rischio|non|mai|bisogna|io|noi|mi|mio|mia)\b",
        text,
        re.I,
    ):
        return ""
    if not rest.endswith((".", "!")) or re.search(r"[.!?]\s", rest):
        return ""
    if not re.search(r"\b(?:puoi|potresti|prova|ti|tuo|tua|tuoi|tue|hai|devi)\b", first, re.I):
        return ""
    return first
