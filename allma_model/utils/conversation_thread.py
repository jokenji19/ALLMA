"""Supply bounded, attributed conversation evidence to the ordinary model turn."""
from dataclasses import dataclass
import hashlib
import json
import re
from .memory_evidence import user_report
import unicodedata

from . import dialogue_situation, transfer_roles

from .dialogue_perspective import role_swap, assignments, evidence, recipient_of, attributed_actions, addressed, attribution, person_query, resolve, sender_pronoun
from .dialogue_perspective import actor_pair, selected_clause, events_in, direct_report, beneficiary_action


_RESUME = re.compile(
    r"^(?:(?P<it>riprendiamo|ritorniamo|torniamo (?:a|al|alla|alle|sul|sulla))|"
    r"(?P<en>let['’]s (?:get back to|come back to|pick up)|back to)|"
    r"(?P<es>volvamos (?:a|al)|retomemos)|(?P<fr>revenons (?:à|au)|reprenons))\s+"
    r"(?P<topic>[^.!?;:\n]{2,100})(?=$|[.!?;:\n])",
    re.I,
)
_TOPIC_FRAME = re.compile(
    r'^(?:(?P<it>sul|sulla|sui|riguardo (?:a|al|alla)|per (?:il|la|i|le))|'
    r'(?P<en>about|regarding)|(?P<es>acerca de|sobre)|(?P<fr>au sujet de|à propos de))\s+'
    r'(?P<topic>[^,;:.!?\n]{2,90})[,;:]', re.I,
)
_LOOKUP = re.compile(
    r'(?:^|[,.!?:]\s*)[¿]?(?:(?:mi ricordi|ricordi) )?(?:qual[ei]|dove|quando|chi|che|what|which|where|when|who|'
    r'qué|cu[aá]l|dónde|cuándo|qui[eé]n|quel(?:le)?|où|quand|qui)\b', re.I,
)
_CASE = re.compile(r'\b(?:in caso (?:di|che)|(?:e|and|et|y) (?:se|if|si)|en caso de|si llueve)\b', re.I)
_CONDITION = re.compile(r'(?:^|[,.]\s*)(?:se|if|si|in caso di|en caso de|en cas de)\s+', re.I)
_UPDATE = re.compile(
    r'\b(?:aggiornament[oi]|correzione|rettifica|rettifico|update|correction|instead|'
    r'actualizaci[oó]n|rectificaci[oó]n|mise à jour|rectification)\b|'
    r",\s*(?:non|not|no|pas)\s+(?:al|all[’']|in|a\b|at|the|en|au|à)", re.I,
)
_ELLIPSIS = re.compile(
    r'^(?:(?:e|and|y|et)\s+(?:se|in caso|per|invece|how|what|if|for|si|en caso|pour)|'
    r'(?:in caso (?:di|che)|what (?:about|if)|qu[eé] (?:pasa si|tal)|et si|si invece))\b',
    re.I,
)
_WORDS = re.compile(r"[^\W\d_]+")
_STOP = frozenset(
    'allora anche ancora and are about alla alle allo al che cosa come con cosa dai dal dalla dagli '
    'del della delle dello di dove due gli hai ho il in l la le lo loro me mi nel nella non per '
    'poi prima qua quale quello questa questo qui riprendiamo reso sarà sono sul sulla sua suo the '
    'that what which where when would should with can could were this there your un una uno '
    'volta vamos para por una uno los las del que qua une des dans par pour aux chez avec sur'
    .split()
)
_POSITIVE = re.compile(
    r"(?:^|[.!?;,—…]\s*|\n)(?:che fortuna|che meraviglia|fantastico|proprio perfetto|perfetto|"
    r"splendid[oa]|ottimo|magnifico|bellissimo|meraviglios[oa]|sì,? certo|just perfect|how lucky|that's great|how wonderful|"
    r"great|wonderful|brilliant|qué suerte|qué maravilla|genial|fantástico|quelle chance|super|génial)"
    r"\s*[.!…]*$",
    re.I,
)
_NEGATIVE_EVENT = re.compile(
    r"\b(?:soppress[oaie]|annullat[oaie]|(?:ho|abbiamo) perso|in ritardo|si è rott[oa]|è saltat[oa]|è andat[oa] stort[oa]|"
    r"(?:si è |è )(?:guastat[oa]|rott[oa])|(?:ho|abbiamo) (?:buttato|sprecato)|guast[oaie]|blocc[oa]|si è inceppat[oa]|piove|pioggia|non funziona|"
    r"cancell?ed|missed|broke|broken|jammed|crashed|failed|stuck|late again|"
    r"cancelad[oa]s?|perdí|avería|roto|no funciona|annul[ée]e?s?|en panne|raté|"
    r"not working|on m'a refusé)\b",
    re.I,
)
_RELIEF = re.compile(
    r"\b(?:per fortuna|meno male|finalmente risolt[oa]|at last|fortunately|saved|for once|"
    r"por suerte|por fin|heureusement|enfin résolu|multa|ammenda|fine (?:was )?cancelled)\b", re.I,
)
_ADDITIVE_ADVERSE = re.compile(
    r"\b(?:(?:mi|ci) mancava (?:solo|proprio|anche)|just what i needed|lo que me faltaba|"
    r"il ne manquait plus que)\b", re.I,
)
_EXPOSURE = re.compile(r"\b(?:vento|freddo|gel[oa]|sto gelando|cold|freezing|draught|draft|wind|viento|frío|froid|vent)\b", re.I)
_AIR_OBJECT = r'\b(?:(?P<window>finestr[ae]|windows?|ventanas?|fenêtres?)|(?P<door>port[ae]|doors?|puertas?|portes?))\b'
_AIR_TARGET = re.compile(_AIR_OBJECT, re.I)
_OPENING = re.compile(
    _AIR_OBJECT + r'.{0,70}\b(?:spalancat[oaie]|apert[oaie]|open|abiert[oa]|ouvert[e]?)\b', re.I)
_AIR_PRONOUN = re.compile(r'\b(?:(?:soc)?chiud(?:er|i)l[ae]|'
                          r'(?:shut|close) it|cerrarl[ao]|ciérral[ao]|l[ae] fermer|fermez?-l[ae])\b', re.I)
_DISTRACTION = re.compile(
    r"\b(?:music|musica|música|musique|volume|rumore|noise|bruit|ruido)\b.{0,90}"
    r"\b(?:loud|alto|forte|fort)\b.{0,75}\b(?:concentr\w*|focus|dormi\w*|sleep\w*)\b", re.I,
)
_SIGNED_REQUEST = re.compile(
    r"^[¿¡]?(?:scrivi|spiega|calcola|dammi|crea|write|explain|calculate|generate|"
    r"escribe|explica|calcula|écris|explique|calcule)\b", re.I,
)
_OWN_EVENT = re.compile(
    r"\b(?:sono (?:uscit[oa]|andat[oa]|tornat[oa]|arrivat[oa]|salit[oa]|cadut[oa])|"
    r"ho (?:perso|trovato|dimenticato|lasciato|preso|fatto|scoperto|notato|visto|finito|cambiato|aperto|rotto|traslocato)|"
    r"me ne sono (?:accort[oa]|res[oa] conto)|"
    r"i(?:'ve|’ve)? (?:just|finally|went|got|came|left|forgot|realized|missed|finished)|"
    r"je suis (?:sorti|rentré|parti|tombé)\w*|j['’]ai (?:oublié|vu|trouvé|perdu)|"
    r"he (?:salido|llegado|vuelto|perdido)|me (?:olvidé|di cuenta|pasó))\b",
    re.I,
)
_BORROWED_VOICE = re.compile(
    r"\b(?:ho (?:avut[oa]|preso|sbagliato|perso|incontrato|dovuto)|mi (?:sono|è) (?:accort[oa]|success[oa])|"
    r"sono (?:stat[oa]|rimast[oa])|i(?:['’]ve)? (?:had|lost|took|missed|was|noticed|found|got)|"
    r"je (?:me suis|viens de)|he (?:tenido|perdido))\b", re.I)
_MISREAD_TONE = re.compile(
    r"\b(?:you(?:['’]re| are) (?:such |the |an? |so )*(?:ultimate |real )?(?:idiot|loser|procrastinator|failure)|"
    r"you (?:deserve|asked for) (?:this|it)|te la sei cercata|è colpa tua|sei (?:proprio |un[ao]? )*(?:incapace|idiota)|"
    r"(?:(?:really|actually|absolutely) (?:perfect|great|wonderful)|congratulations|complimenti|bravo davvero))\b", re.I)
_FALSE_SENSE = re.compile(
    r"\b(?:i (?:can(?:not|['’]t)? |could )?(?:hear|see|feel) (?:it|the (?:wind|music|noise))|"
    r"(?:non )?(?:lo|la) (?:sento|vedo)|(?:ho|i have) (?:chiuso|abbassato|closed|turned down))\b", re.I)
_IMPOSSIBLE_ACT = re.compile(
    r"\b(?:i (?:can|will|could)|i['’]ll|let me|let['’]s|posso|ci penso io a|ora ti|je vais|voy a)"
    r"\s+(?:try to |provare a )?(?:close|shut|turn (?:it|the volume|the music) down|lower the|"
    r"chiud\w*|abbass\w*|cerrar|bajar|fermer|baisser)\b", re.I)
_AFTERTHOUGHT = re.compile(
    r"(?:^|\n\s*\n)(?:se (?:hai bisogno|ti serve|vuoi (?:sapere|altri))|"
    r"if you (?:need|want)|let me know if|si necesitas|si tu as besoin)\b", re.I)
_SOLIDARITY = re.compile(
    r"\b(?:mi spiace|mi dispiace|ti capisco|dev['’]essere|che (?:nervi|rabbia|disastro)|"
    r"che sfortuna|che guaio|un disastro|disdetta|peccato|frustrant\w+|snervant\w+|"
    r"i(?:'m| am) sorry|that sounds|what a mess|annoying|so sorry)\b",re.I)
_ACKNOWLEDGEMENT = re.compile(
    r"^(?:ah|eh|uff|accidenti|mannaggia|che (?:seccatura|sfortuna|tempismo)|"
    r"oh|oof|ouch|that's rough|that[’']s rough|what (?:a pain|rotten timing)|of course|"
    r"vaya|uf|menudo|qué faena|ah mince|mince|zut|pas de chance)\b", re.I,
)
_REMEDY = {
    'air': re.compile(r'\b(?:chiud\w*|socchiud\w*|shut|clos\w+|cerr\w+|ferm\w+)\b', re.I),
    'noise': re.compile(r'\b(?:abbass\w*|riduc\w*|cuffi\w*|headphones|earplugs|'
                        r'lower|less loud|turn\w* (?:it |the volume )?down|quieter|'
                        r'baj\w+|auriculares|baiss\w+|casque)\b', re.I),
}
_NEGATED_REMEDY = re.compile(
    r"\b(?:non|senza|never|not|don['’]t|without|nunca|sin|ne|pas|sans)\b"
    r"(?:\s+[^\W_]+){0,3}\s*$", re.I,
)
_REASK_IRONY = re.compile(
    r"\b(?:hai detto che|sei davvero|cosa intendi per|did you say|are you really|what do you mean by|"
    r"has dicho que|qué quieres decir con|tu as dit que|que veux-tu dire par)\b[^.!?]*[?？]", re.I,
)
_REACTION_META = re.compile(
    r"\b(?:il mio (?:compito|ruolo) (?:è|consiste)|la mia funzione (?:è|principale)|"
    r"se (?:mi )?hai detto che|(?:posso|devo) raccontarl[oa] come se|come se fosse mi[oa]|"
    r"l[’']utente (?:dice|ha (?:detto|chiesto)|sta)|the user (?:said|wants|is)|"
    r"sono un modello linguistico|(?:as|i am) a language model|my (?:job|role|purpose) is|"
    r"soy un modelo de lenguaje|mi (?:función|tarea) es|"
    r"je suis un modèle de langage|mon (?:rôle|but) (?:est|consiste)|"
    r"ho (?:verificato|controllato) che|i (?:verified|checked) that|"
    r"he (?:verificado|comprobado) que|j['’]ai vérifié que)\b", re.I)
_REACTION_HEADING = re.compile(r'^\s*(?:#{1,6}\s+|\*{1,2}[^\n*]+:\*{1,2}\s*$)', re.M)
_REACTION_PAUSE = re.compile(r'(?<=[.!?。！？])\s+|\n\s*\n')
_LITERAL = re.compile(r'```[\s\S]*?(?:```|$)|`[^`\n]*`|"[^"\n]*"|«[^»\n]*»|“[^”\n]*”|「[^」\n]*」')
_QUESTION = re.compile(r'[?？¿؟]')
_MAX_FACTS = 3
_MAX_SPAN = 230
_MAX_THREAD_TEXT = 480
_MAX_HISTORY_FOR_CARRY = 8


def _words(text):
    folded = unicodedata.normalize('NFKD', text.casefold())
    plain = ''.join(char for char in folded if not unicodedata.combining(char))
    return frozenset(word for word in _WORDS.findall(plain) if len(word) >= 3 and word not in _STOP)


def _topic(text):
    match = _RESUME.match(text) or _TOPIC_FRAME.match(text)
    if not match:
        # A reminder can give the scope after the requested detail.
        match = re.fullmatch(r'(?P<it>(?:mi ricordi|ricordi) (?:che|quale|dove|quando|chi) '
                             r"[\w'’ -]{1,60} per (?:il|la|i|le) )(?P<topic>[\w'’ -]{2,70})\?", text, re.I)
    topic = match['topic'].strip() if match else ''
    if not _words(topic):
        return '', ''
    return topic, next(key for key in ('it','en','es','fr') if match[key])


def _span(text, wanted):
    # Return the original statement when small. For a long report use adjacent
    # whole sentences so a reason, exception or correction can stay attached.
    sentences = re.split(r'(?<=[.!?])\s+|\n+', text.strip())
    if not sentences or len(text.strip()) <= _MAX_SPAN:
        return text.strip()[:_MAX_SPAN]
    best = max(range(len(sentences)), key=lambda index: len(wanted & _words(sentences[index])))
    result = sentences[best].strip()
    if len(result) > _MAX_SPAN:
        return ''
    for other in (best+1, best-1):
        if 0 <= other < len(sentences) and len(result) + len(sentences[other]) + 1 <= _MAX_SPAN:
            side = sentences[other].strip()
            result = f'{side} {result}' if other < best else f'{result} {side}'
    return result


def reported_event(text):
    visible = _LITERAL.sub(' ', text[:1200]).strip()
    return bool(not _QUESTION.search(visible) and not _SIGNED_REQUEST.match(visible)
                and _OWN_EVENT.search(visible))


# A conversational cue selects evidence and communicative intent. The generator
# owns the wording. User history is never promoted to a system instruction.
_AMEND = re.compile(
    r"^(?:anzi|in realtà|aspetta(?: un attimo)?(?=[,.:])|mi (?:correggo|sono sbagliat[oa])|"
    r"volevo dire|intendevo|rettifica|correzione|ho sbagliato|a dire il vero|"
    r"actually|wait(?=[,.:])|on second thought|i meant|i got that wrong|scratch that|"
    r"en fait|je corrige|me corrijo|en realidad)\b", re.I)
_REFERENCE = re.compile(
    r"^(?:(?:e|ma|dunque|allora|and|so|but|et|y)\s+)?(?:lui|lei|quell[oaie]|quind[i]|"
    r"di chi|a chi|chi (?:lo|la|li|le|è|era)|quale dei|da quale|l[’']altr[oa]|"
    r"that one|the other|what about|who(?:se)?|which one|and the|e (?:il|la|le|gli)|"
    r"et (?:lui|elle)|y (?:él|ella))\b", re.I)
_PRONOUN_EVENT = re.compile(
    r"^(?:lui|lei|loro) (?:(?:non|si|mi|lo|la) ){0,2}(?:ha|hanno|è|sono|aveva|avevano) \w+|"
    r"^(?:he|she|they) (?:[a-z]+ed|said|was|were|had|has|did|took|made|sent)\b", re.I)
_PERSONAL = re.compile(r"\b(?:ho|sono|mi|io|mio|mia|abbiamo|miei|mie|i|my|we|our|mon|ma|j['’]ai|me|he)\b",re.I)
_CONSEQUENCE = re.compile(
    r"\b(?:ancora|apert[ao]|troppo|fra|tra|scad[ae]|ormai|soltanto|appena(?! [a-zà-ÿ]+(?:to|so|ro)\b)|quasi|dovrei|devo|"
    r"prima di|rimast[ao](?! (?:fino\b|con\b|a (?:guardare|sentire|vedere|ascoltare)\b))|"
    r"only|almost|at home|still|about to|in a few|too|trying to|need to|late)\b",re.I)
_PRACTICAL_CONFLICT = re.compile(
    r"\b(?:rumore|volume|musica|noise|music|loud|bruit|ruido)\b.{0,130}"
    r"\b(?:tra|fra|entro|in|within|dans|en|devo|dovrò|need to|trying to)\b.{0,72}"
    r"\b(?:minut\w*|or[ae]|hours?|colloquio|registr\w+|concentr\w+|interview|focus|record\w*)\b", re.I)
_STANCE = re.compile(
    r"^(?:direi|gran(?:de)?|complimenti|come sempre|alla faccia|perfett[oa]|"
    r"stupend[oa]|meraviglios[oa]|ottim[oa]|splendid[oa]|fantastic[oa]|perfett[oa]|un genio|impeccabile|"
    r"immagino|certo|yeah|just|how|what a|excellent|wonderful|brilliant|lovely|five stars?)\b|"
    r"\b(?:proprio un[ao]?|che (?:servizio|tempismo|bravura|organizzazione)|stelle|stars?)\b", re.I)
_LINKED = re.compile(
    r"\b(?:quell[oaie]|quind[i]|adesso|ora|allora|ne|tra (?:i|le)|(?:what|how) about|"
    r"it|that one|the other|now|then|still|again|lui|lei|loro|l[’']altr[oa])\b", re.I)


_ASKS_FOR_HELP = re.compile(
    r"\b(?:potresti|puoi|vorrei|aiutami|mostrami|mi serve|mi dai|dimmi|mi spieghi|consigliami|"
    r"could you|please|can you|help me|i want|tell me|would you)\b", re.I)
_TASK_VERB = re.compile(
    r"\b(?:codice|traduci|riscrivi|elenca|riassumi|risolvi|analizza|programma|redigi|creami|"
    r"translate|rewrite|list|summarize|solve|analyze|debug|script|json)\b", re.I)


def _speaker_turns(history):
    """The speaker's own reports, never an assistant inference or a tool result."""
    return [row.content.strip() for row in history[-10:]
            if user_report(row) and row.content.strip()]


_LINKED_NEED = re.compile(r"\b(?:ancora|sempre|tuttora|still|again)\b",re.I)


# A scene can be described by a speaker who is acting, affected, or
# merely reporting. Only infer an intervention from a live constraint.
_RESOLVED = re.compile(
    r"\b(?:ormai|ora|adesso|già|finalmente|already|finally|now)\b.{0,32}"
    r"\b(?:silenzio|spento|spenta|chiusa|bene|risolt\w+|quiet|fine|closed|off)\b|"
    r"\b(?:non (?:ho|c[’']è) più|no longer|not anymore|si sente bene)\b", re.I)
_LOUD = re.compile(r"\b(?:troppo|a (?:palla|tutto volume)|altissim\w+|assordant\w*|loud|blaring)\b", re.I)
_OBLIGATION = re.compile(r"^(?:dev[oe]|need(?:s)? to|ha(?:ve|s) to|must)\b", re.I)
_MAKING_SOUND = re.compile(
    r"\b(?:sto (?:usando|facendo|suonando|ascoltando)|uso|faccio|tengo|ho|suono|ascolto|"
    r"i(?:['’]m| am) (?:playing|using|drilling|making)|i (?:play|use|make))\b"
    r"[^.!?;]{0,40}$",re.I)
_PERSONAL_LOCATION = re.compile(
    r"^(?:sono (?:stat[oa]|andat[oa]|tornat[oa]) (?:in|al|alla|a|dal|dalla) |"
    r"(?:(?:il |la )?mi[oa] [\w’' -]{2,68} è (?:in |nel |nella |sul |sulla |dietro |sotto )|"
    r"my [\w’' -]{2,68} is (?:in |on |under |behind ))|i (?:went to|was at) )", re.I)
_TIMED_REPORT = re.compile(
    r"\b(?:con )?\w+ (?:minuti?|or[ae]|giorn[oi]|settimane?|mes[ei]) di (?:ritardo|anticipo)\b|"
    r"\b\w+ (?:minutes?|hours?|days?|weeks?|months?) (?:late|early)\b|"
    r"\b(?:in ritardo (?:da|di)|ritard[oa] di|in anticipo di|"
    r"late by|delayed by|overdue by)\s+\w+\s+(?:minut\w*|or[ae]|giorn\w*|settimane?|mes[ei]|"
    r"seconds?|hours?|days?|weeks?|months?)\b",re.I)
_EXTENDED_TASK = re.compile(
    r"\b(?:spiega\w*|descrivi\w*|scrivi\w*|prepara(?:mi)?|elenc\w+|analizza|riassumi|"
    r"approfondisci|sviluppa|passaggi|passo per passo|dettagliat\w+|opzioni|alternative|"
    r"explain|write|draft|describe|outline|step by step|in detail|alternatives|options|"
    r"compare|confronta|esempi|examples)\b",re.I)


_DELAYED_GOAL = re.compile(
    r"\b(?:non (?:è |sono |mi è |mi hanno )?(?:ancora )?(?:arrivat\w+|consegnat\w+|ricevut\w+)|"
    r"still (?:waiting|missing)|hasn['’]t arrived)\b[^!?;]{0,40}\b(?:da|dopo|after|for)\s+"
    r"(?:\d+|[a-z]+)\s+(?:minut\w*|or[ae]|giorn\w*|settimane?|mes[ei]|hours?|days?|weeks?|months?)\b", re.I)


def _noise_actor(message, sound):
    """Use only the clause governing the obstruction, not the next deadline."""
    before = re.split(r"[,.;!?]|\s+(?:e|ma|mentre|and|while|but)\s+",message[:sound.start()],flags=re.I)[-1]
    if re.search(r"\b(?:non|not)\b",before,re.I):
        return ''
    if _MAKING_SOUND.search(before):
        return 'sender'
    if re.search(r"\b(?:stanno|ascolta|ascoltano|tengono|they (?:are|play))\s+[^,;.!?]{0,20}$", before, re.I):
        return 'other'
    if re.search(r"\b(?:vicin\w*|fratello|sorella|coinquilin\w+|collega|tecnico|operai\w*|vicinato|"
                 r"neighbor|neighbour|roommate|brother|sister)\b",before,re.I):
        return 'other'
    return ''


def independent_reaction(text, act):
    """Offer one intact, self-contained adjacent unit to the *full* reviewer.

    This is deliberately not a sentence filter. Do not join surviving pieces,
    change pronouns, infer missing verbs or drop a condition/exception.
    """
    if act not in ('story','tone','contrast','need','possible_request','anecdote','positive_outcome'):
        return
    if len(text)>960 or re.search(r'[<>{}\[\]"«»“”\x60*#|]|\n\s*\n|\.\.\.|…|https?://',text):
        return
    from .output_contract import complete_sentence_prefix, valid_sentence_count
    first = complete_sentence_prefix(text, 1)
    if not first or not valid_sentence_count(text, 2):
        return
    last = text[len(first):].strip()
    if not last.endswith(('.', '!', '?')) or re.search(
            r"\b(?:però|ma|eppure|tranne|senza|oppure|anzi|solo|se|quando|perché|quindi|infatti|"
            r"non|mai|devi|attenzione|evita|rischi\w*|pericolo|because|unless|but|except|never|"
            r"only|if|instead|warning|avoid|danger|must|don't|cannot)\b",text,re.I):
        return
    # Positive evidence of an autonomous reaction, away from self-report.
    # A prefix cannot be used to salvage a multistep instruction.
    for own, peer in ((first,last),(last,first)):
        if not re.match(r"^(?:(?:io|personalmente)[, ]+)?(?:mi piace|preferisco|ho|sono|mi ricordo|"
                        r"ricordo quando|i (?:have|am|prefer|like)|i['’]ve)\b",own,re.I):
            continue
        if not (4<=len(peer.split())<=32 and re.search(
                r"\b(?:tu|ti|tuo|tua|tuoi|tue|hai|avrai|sarai|puoi|potresti|chiedi|prova|"
                r"you|your|you['’]ve|you['’]re)\b",peer,re.I)):
            continue
        if re.search(r"\b(?:io|me|questo|quello|così|poi|anche|invece|quindi|lo stesso|"
                     r"i|me|also|that too|then|same|instead|so)\b",peer,re.I):
            continue
        yield peer


def short_exchange(act, request):
    """Eligible spontaneous replies. A task or an explicit format takes priority."""
    if act not in ('story','need','contrast','tone','positive_outcome','anecdote','possible_request','revision','reference'):
        return False
    if (len(request) > 540 or _EXTENDED_TASK.search(request) or _TASK_VERB.search(request)
            or _ASKS_FOR_HELP.search(request) or _SIGNED_REQUEST.match(request) or request.count('?') > 1):
        return False
    if _QUESTION.search(request) and act != 'reference':
        return False
    return True


_PREFERENCE_REPORT = re.compile(
    r"^(?:a me\s+)?(?P<verb>mi piacciono|mi piace|preferisco|i like|i prefer)\s+"
    r"(?P<object>[\w ’'\-]{1,90}?)(?=[.!]?$|,?\s+(?:ma|però|but|although)\s+)", re.I)
_PREFERENCE_QUERY = re.compile(
    r"^(?:(?:e|ma|and|so) )?(?:(?:a me )?(?:cosa|che cosa) (?:mi )?(?:piace|piacciono|preferisco)"
    r"|what do i (?:like|prefer))\s*\?$", re.I)


def _personal_preference(report, query):
    """Use a current self-report, independently of a one-off decision."""
    if not direct_report(report) or not _PREFERENCE_QUERY.fullmatch(query.strip()):
        return ''
    match = _PREFERENCE_REPORT.match(report)
    if not match or re.search(
            r"\b(?:preferisco|mi piace|mi piacciono|I prefer|I like)\b", report[match.end():], re.I):
        return ''
    verb = match['verb'].lower()
    if ('prefer' in verb) != ('prefer' in query.lower()):
        return ''
    return match[0].strip()


def chat_focus(thread, request, history, reports=()):
    """Bounded, per-turn pragmatic hints, never a reply or a second inference."""
    text = _LITERAL.sub(' ', request[:1200]).strip()
    if (not text or len(request) > 540 or _SIGNED_REQUEST.match(text) or _TASK_VERB.search(text)):
        return ''
    # A stated need for an existing item is distinct from asking ALLMA to
    # issue, draft, or fetch it. Keep explicit tasks in their usual route.
    help_marker = _ASKS_FOR_HELP.search(text)
    if help_marker and not (thread.situation and thread.situation.focus == 'need') and not (
                            help_marker[0].lower() == 'mi serve' and _low_power_task(text)
                            and not _ASKS_FOR_HELP.search(text, help_marker.end())):
        return ''
    if _PREFERENCE_QUERY.fullmatch(text):
        prior = _speaker_turns(history)
        if prior and _personal_preference(prior[-1], text):
            return 'reference'
    if thread.topic:
        return 'recall' if thread.recall_evidence(request, reports) else ''
    if _EXTENDED_TASK.search(text):
        # A verb such as "prepara" can be an imperative or a predicate
        # inside a who-question. Require a matching report, not a verb alone.
        if (re.match(r"^(?:(?:e|ma|and|but) )?(?:chi|who)\b", text, re.I)
                and _QUESTION.search(text) and person_query(text, _speaker_turns(history))):
            return 'reference'
        return ''
    if thread.cue:
        return thread.cue
    if not _QUESTION.search(text) and not _RESOLVED.search(text) and _LINKED_NEED.search(text):
        prior = _speaker_turns(history)
        if prior and _NOISE_SOURCE.search(prior[-1]) and _GOAL.search(text):
            return 'need'
    # A turn can combine a courtesy marker with a complaint or a deadline.
    # An obstacle plus an imminent event takes priority over an anecdote.
    if not _QUESTION.search(text) and _conflict(text):
        return 'need'
    if _appraisal(text) and _outcome(text) > 0 and not _QUESTION.search(text):
        return 'positive_outcome'
    if not _QUESTION.search(text) and not _AMEND.search(text):
        # A report about two named people can be the antecedent of “who”
        # even if neither is the sender.
        observed = events_in(text) if _NOISE_SOURCE.search(text) else ()
        if len(observed) == 2 and len({event.actor for event in observed}) == 2:
            # A live obstacle can be urgent without a numerical deadline.
            # Two actions alone (e.g. a concert report) do not imply a request.
            if _LOUD.search(text) and any(
                    _OBLIGATION.search(e.predicate) and not _NOISE_SOURCE.search(e.original)
                    for e in observed):
                return 'need'
            return 'story'
    if not _QUESTION.search(text) and (actor_pair(text) or assignments([text], '')) and not _AMEND.search(text):
        return 'story'
    recent = _speaker_turns(history)
    if (attribution(request) or recipient_of(request)) and not _QUESTION.search(text):
        return 'story'
    if _AMEND.search(text) or (recent and role_swap(text) and assignments([recent[-1],text],text)):
        return 'revision' if recent else ''
    if recent and len(text.split()) <= 35:
        amendments = [item for item in recent[-2:] if _AMEND.search(item)]
        linked = _LINKED.search(text) or _words(text) & _words(' '.join(amendments))
        if (_REFERENCE.search(text) or (amendments and linked and _QUESTION.search(text))
                or person_query(text, recent)
                or (_QUESTION.search(text) and assignments([recent[-1]],text)
                    and re.search(r"^(?:(?:e|ma|allora|so|and)\s+)?(?:chi|who|whose|what about|what do I|e (?:il|la))\b",text,re.I))):
            # A pronoun can introduce a new event. Preserve short references
            # and questions, including those with no final question mark.
            if (_PRONOUN_EVENT.match(text) and not _QUESTION.search(text)
                    and not re.search(r'\b(?:chi|cosa|dove|quando|quale|who|what|where|when|which)\b', text, re.I)):
                return 'story'
            return 'reference'
        # Enthusiastic appraisal after an obstacle can be the second
        # half of a joke. This remains a hypothesis, never a user's fact.
        if (len(text.split()) <= 25 and _STANCE.search(text) and not _QUESTION.search(text)
                and _conflict(recent[-1])):
            return 'tone'
        if (len(text.split()) <= 18 and _STANCE.search(text) and not _QUESTION.search(text)
                and (not _QUESTION.search(recent[-1]) or _CONSEQUENCE.search(recent[-1]))):
            return 'tone'
    # Impersonal follow-ups can still describe a time-sensitive obstacle.
    # Require both a deadline and a persistent state before carrying a speaker.
    ongoing = (recent and re.search(r"\b(?:ancora|sempre|still|todavía|encore)\b", text, re.I)
               and re.search(r"\b(?:fra|tra|entro|in|within|dans|en)\s+\w+\s+"
                             r"(?:minut\w*|or[ae]|hours?|heures?|horas?)\b", text, re.I))
    # Impersonal reports of a change in availability are observations.
    # Preserve the event for a later appraisal without soliciting a task.
    if (len(text.split()) <= 24 and not _QUESTION.search(text) and not _EXTENDED_TASK.search(text)
            and (_TIMED_REPORT.search(text) or _DELAYED_GOAL.search(text)
                 or (not _AMEND.search(text) and beneficiary_action(request))
                 or (not recent and direct_report(request) and _PERSONAL_LOCATION.match(text)
                     and not re.search(r'\b(?:se|if|forse|maybe|vorrei|please)\b', text, re.I))
                 or (direct_report(request) and _STATE_CHANGE.search(text) and _outcome(text)))):
        return 'story'
    if (thread.owns_event or _PERSONAL.search(text) or ongoing) and not _QUESTION.search(text):
        if ongoing or _CONSEQUENCE.search(text) or re.search(r"\d+\s*%", text):
            return 'need'
        if thread.owns_event:
            return 'story'
        if len(text.split()) <= 32 and re.search(
                r"\b(?:ho|abbiamo|i|we|he|hemos|j[’']ai)\s+(?:\w+[toaie]|\w+ed|\w+en)\b", text, re.I):
            return 'story'
    return ''


# Private instructions for the generator. No response strings are selected
# here and the transcript contains the original user message only.
_INTENT = {
    'contrast': ('Il commento è ironico. Reagisci con empatia al fatto spiacevole che mi è capitato.',
                 'The remark is ironic. Respond with empathy to the actual setback I experienced.'),
    'positive_outcome': ('Il mio sollievo è sincero. Condividi il buonumore.', 'Share my genuine relief.'),
    'possible_request': ('Ti sto chiedendo aiuto indirettamente. Suggeriscimi una soluzione pratica e immediata.',
                         'This is an indirect request. Suggest a practical action that addresses the source.'),
    'anecdote': ('Ho raccontato una mia disavventura buffa. Stai al gioco.',
                 'I am sharing a funny mishap. Play along.'),
    'story': ('Reagisci a un dettaglio concreto di quello che ti racconto.',
              'React to one specific detail of my story.'),
    'tone': ('Interpreta la mia battuta in base agli eventi precedenti. Rispondi con lo stesso tono.',
             'Interpret my remark in context. Match the tone.'),
    'need': ('Considera il mio obiettivo implicito e i vincoli. Proponimi una prima mossa fattibile.',
             'Infer my goal and constraints. Suggest a practical first step.'),
    'revision': ('Conferma la modifica con parole tue.', 'Acknowledge my correction in your own words.'),
    'reference': ('Usa solo i fatti pertinenti alla domanda.', 'Give only the detail I asked for.'),
    'recall': ('Recupera solo il dato pertinente alla domanda, rispettando la condizione.',
               'Give only the exact detail matching the question and its condition.'),
}


_THIRD_PERSON = re.compile(r"\b(?:lui|lei|he|she|him|her|él|ella|elle)\b", re.I)
_TURN_LINK = re.compile(r"\s+(?:e|ma|mentre|invece|and|but|while|et|y|pero)\s+|[;,]\s+")
_PROPER_START = re.compile(r"^(?P<name>[A-ZÀ-Þ][a-zà-ÿ]{2,})\s+[a-zà-ÿ]",re.UNICODE)
_PROPER_END = re.compile(r"\s+(?P<name>[A-ZÀ-Þ][a-zà-ÿ]{2,})[.!]?$")
_DEPENDENT_CORRECTION = re.compile(
    r"\b(?:quell[oaie]|that one|the rest|il resto|"
    r"se|in caso|if|unless|sinon|si (?=je |tu |il |elle |on |vous |nous |yo |tú |él |ella )|tranne|except|restano|anche|ancora|pure|still|also)\b", re.I)


def _replacement_scope(current, previous, request):
    """Narrow a revised allocation only when the latest turn stands alone.

    This edits the set of facts, never the answer. Keep earlier data on a
    partial edit or an ambiguous name. In particular a number alone is not a
    replacement for a complete price list.
    """
    if not _AMEND.search(current) or _QUESTION.search(current) or _DEPENDENT_CORRECTION.search(current):
        return ''
    changed = _words(current)
    if len(changed & _words(previous)) < 3:
        return ''
    clauses = [piece.strip() for piece in _TURN_LINK.split(_AMEND.sub('', current).lstrip(' ,.:'))]
    if len(clauses) != 2 or not all(len(part.split()) > 2 for part in clauses):
        return ''
    personal = [part for part in clauses if sender_pronoun(part)]
    other = []
    for part in clauses:
        if sender_pronoun(part):
            continue
        # A name may follow its verb. Require corroboration by the previous
        # allocation before treating a capitalized word as a participant.
        name = _PROPER_START.search(part) or _PROPER_END.search(part)
        if name and re.search(r"\b" + re.escape(name['name']) + r"\b", previous):
            other.append(part)
    if not (len(personal) == len(other) == 1):
        return ''
    # A third-person reference after a two-actor swap targets the other
    # participant. Do not apply a gender guess to multiple named actors.
    if re.match(r"^(?:(?:e|and|ma|but)\s+)?(?:io|me|myself|yo|je|I)\b", request, re.I):
        return personal[0]
    if _THIRD_PERSON.search(request) and not re.search(r"\b(?:io|tu|you|we|us|noi)\b", request, re.I):
        return other[0]
    # Do not lose independent facts if a follow-up asks about something
    # outside the swap, e.g. a date mentioned only in the original plan.
    if request and _words(request) & (_words(previous) - changed):
        return ''
    if not request:
        return current
    subjects = _words(request)
    hits = [part for part in clauses if subjects & _words(part)]
    if len(hits) == 1:
        return hits[0]
    return ''


def _context_facts(thread, act, request, turns, reports):
    if act == 'recall':
        return list(thread._active_reports(request, reports))
    if thread.incident:
        return [thread.incident]
    if act not in ('reference', 'revision', 'tone', 'need'):
        return []
    if act == 'reference' and turns and (attribution(turns[-1]) or recipient_of(turns[-1])):
        return turns[-1:]
    if act == 'tone':
        return turns[-1:]
    if act == 'need':
        if not turns:
            return []
        # An evaluative aside may intervene between an obstacle and its
        # consequence. Keep its grounding event, never a speculative reply.
        prior = turns[-1]
        if len(turns) > 1 and _STANCE.search(prior) and _outcome(turns[-2])<0:
            prior = turns[-2]
        linked = _LINKED.search(request) or re.search(
            r"\b(?:ancora|sempre|ormai|still|again|todavía|encore)\b", request, re.I)
        return [prior] if linked or _words(request) & _words(prior) else []
    statements = [fact for fact in turns if _AMEND.search(fact) or not _QUESTION.search(fact)]
    if act == 'revision' and statements and _replacement_scope(request, statements[-1], ''):
        return []
    if act == 'reference' and len(statements) > 1:
        if active := _replacement_scope(statements[-1], statements[-2], request):
            return [active]
    if act == 'reference' and statements:
        if len(statements)>1 and _AMEND.search(statements[-1]) and _DEPENDENT_CORRECTION.search(statements[-1]):
            return statements[-4:]
        if len(statements)>1 and role_swap(statements[-1]):
            return statements[-2:]
        if part := selected_clause(statements, request):
            return [part]
    return statements[-4:]


def focus_prompt(thread, act, request, recent, reports, *, language=None):
    """Legacy two-field interface renders evidence from the listener’s viewpoint."""
    return plan_reply(thread, act, request, recent, reports, language=language)[:2]


_MEETING_PERSON = re.compile(
    r"(?i:\b(?:dove (?:devo |dovrò )?incontr(?:are|o)|where (?:do i |should i |will i )?meet)) "
    r"([A-ZÀ-Þ][a-zà-ÿ]{1,28})\?$"
)
_MEETING_PLACE = re.compile(
    r"\b(?P<who>[A-ZÀ-Þ][a-zà-ÿ]{1,28}) "
    r"(?:mi aspetta|mi attende|will meet me|is waiting for me) "
    r"(?P<where>(?:sotto |davanti |vicino |all[’']|al |alla |nel |nella |in |at |under |near |outside )"
    r"[\w’' -]{2,80})[.!]?$"
)


def _meeting_location(question, evidence):
    """Only a named, affirmative, uniquely scoped location can answer where."""
    person = _MEETING_PERSON.search(question.strip())
    place = _MEETING_PLACE.search(evidence.strip())
    if not person or not place or place['who'] != person[1]:
        return ''
    if re.search(r"\b(?:non|forse|oppure|anche|o|not|or|maybe|instead|se|if|ma|e|and|my|mio|mia)\b",
                 place['where'], re.I):
        return ''
    if re.search(r"\b(?:non|not|mai|forse|maybe|dice|says|suppongo|credo)\b|[«»“”\u0022]", evidence, re.I):
        return ''
    return place['where']


def plan_reply(thread, act, request, recent, reports, *, language=None, listener_view=True):
    """Quote bounded user evidence separately from the new turn and its intent."""
    if thread.situation and act == thread.situation.focus:
        if isinstance(thread.situation, dialogue_situation.Situation):
            return thread.situation.frame(request, listener_view=listener_view)
        return thread.situation.frame(request)
    if language not in ('es','fr') and re.search(
            r"\b(?:the|and|my|you|about|that|just|what|could|meant|we|really|actually|i will|i[’']m|"
            r"him|them|she|whose|who|their)\b", request, re.I):
        language = 'en'
    english = language == 'en'
    if thread.transfer and act in ('story', 'reference', 'revision'):
        state, field = thread.transfer
        if not english and re.search(r"\b(?:I lent|returned it|handed it|gave it)\b", request):
            english = True
        from .dialogue_perspective import BoundSpan, Viewpoint
        lookup = act == 'reference'
        value = transfer_roles.person(state, field) if lookup else transfer_roles.report_span(state)
        view = Viewpoint(facts=(state.clause,), english=english, bound_span=BoundSpan(value, lookup))
        if lookup:
            detail = transfer_roles.evidence(state, field, english)
            prompt = ('Answer with the person in the record.' if english else
                      'Indica la persona citata nel dato.')
            return prompt, request + '\n' + detail, view
        prompt = ('Confirm the event in second person, preserving the roles.' if english else
                  'Conferma il fatto mantenendo le persone indicate.')
        return prompt, value if listener_view else request, view
    if act == 'reference' and not thread.topic:
        from .dialogue_grounding import person_span
        from .dialogue_pragmatics import _recent
        from .dialogue_perspective import Viewpoint
        # The same span goes to the generator and to the final verifier.
        if (source := _recent(recent)) and (span := person_span(source, request)):
            view = Viewpoint(facts=(source,), english=english, bound_span=span)
            prompt = ('Identify the person from the statement.' if english else
                      'Indica chi compie l’azione o prova lo stato descritto.')
            return prompt, source + '\n' + request, view
    intent = _INTENT[act][int(english)]
    turns = _speaker_turns(recent) if act in ('reference', 'revision', 'tone', 'need') else []
    facts = _context_facts(thread, act, request, turns, reports)
    from .dialogue_perspective import grounded_view

    lookup = act == 'reference'
    note = ''
    if lookup and _PREFERENCE_QUERY.fullmatch(request.strip()):
        prior = turns
        if prior and (note := _personal_preference(prior[-1],request)):
            facts = [note]
    records = [turn for turn in turns
               if not turn.endswith(('?', '？'))] if lookup else []
    # Retain this exact attribution through prompt construction and delivery.
    # A model's answer is never used as a new assertion by the speaker.
    basis = facts if lookup else [*facts[-1:], request]
    view = grounded_view(basis, request, english, lookup=lookup, reports=records,
                         confirm=act in ('story','revision'))
    if note:
        prompt = ('Recall only the other speaker’s stated preference. Use second person in English.'
                  if english else 'Ricorda la preferenza di chi ti parla. Rispondi in italiano in seconda persona.')
        evidence_text = json.dumps(addressed(note, english), ensure_ascii=False)
        return prompt, evidence_text + '\n' + request, view
    if thread.prior_question and (act != 'recall' or len(facts) != 1):
        # If a condition already picked a unique report, an old question
        # can become a tempting but incorrect target for verbatim retrieval.
        facts.append(thread.prior_question[:_MAX_SPAN])
    if english:
        context = 'My previous messages'
        changes = 'Latest update'
        prompt = 'Chat with me in English.'
    else:
        lang = {'it': 'italiano', 'es': 'spagnolo', 'fr': 'francese'}.get(language, 'lingua originale')
        context = 'Messaggi precedenti'
        changes = 'Aggiornamento'
        prompt = f'Conversazione in {lang} tra amici. Parla in modo spontaneo e concreto.'
    if act == 'recall' and len(facts) == 1 and thread.prior_question and thread._condition_report(request, facts):
        # A condition changes the scope, not the original question's target.
        prompt = ('Answer the original question under this condition using the note.' if english else
                  f'Rispondi in {lang} alla domanda iniziale nella condizione indicata. Usa solo il dato pertinente.')
        if location := _meeting_location(thread.prior_question, facts[0]):
            from dataclasses import replace
            from .dialogue_perspective import BoundSpan
            view = replace(view, bound_span=BoundSpan(location, False))
        detail = json.dumps(facts[0], ensure_ascii=False)
        return prompt, (detail + '\n' + thread.prior_question + '\n' + request).replace('<|', '').replace('|>', ''), view
    if act == 'recall':
        # The question is last. A resolved condition is the only evidence for
        # that case, even if a different plan was active in the preceding turn.
        if len(facts) == 1 and not thread.prior_question and thread.recall_evidence(request, facts):
            from .dialogue_links import updated_item
            if value := updated_item(request, facts[0]):
                from dataclasses import replace
                from .dialogue_perspective import BoundSpan
                view = replace(view, bound_span=BoundSpan(value, True))
        prompt = ('Use only my notes. Give the exact detail in English.' if english else
                  f'Rispondi in {lang} in base agli appunti. Indica solo il dato richiesto.')
    elif act in ('revision', 'reference'):
        prompt = ('Use the latest information and answer in English.' if english else
                  f'Rispondi in {lang} usando i dati aggiornati.')
        if act == 'revision' and _QUESTION.search(request):
            intent = ('Answer the question with the corrected facts.' if english else
                      'Rispondi alla domanda usando la rettifica.')
    # A short follow-up can name just the object and omit both the actor
    # and the verb. Preserve the active relationship, not merely its noun.
    # Only a single selected clause from a verified two-actor swap qualifies.
    allocation = False
    personal_note = ''
    if act in ('revision', 'story') and not _QUESTION.search(request) and not attribution(request):
        clauses = _TURN_LINK.split(_AMEND.sub('', request).lstrip(' ,.:'))
        if len(clauses) == 2 and actor_pair(request) and sum(map(sender_pronoun, clauses)) == 1:
            first = sender_pronoun(clauses[0])
            personal_note = clauses[0] if first else clauses[1]
            intent = ('State the updated roles, addressing me as you and keeping names.'
                      if english else 'Indica chi fa cosa dopo la correzione. Dammi del tu e mantieni i nomi.')
    if act == 'reference' and len(facts) == 1 and _QUESTION.search(request):
        prior = [turn for turn in turns
                 if _AMEND.search(turn) or not _QUESTION.search(turn)]
        allocation = ((len(prior) > 1 and _replacement_scope(
            prior[-1], prior[-2], request) == facts[0])
            or selected_clause(prior, request) == facts[0])
        if allocation:
            intent = ('Reply only with the action and the person based on my latest note.'
                      if english else 'Indica chi fa cosa.')
    prompt += ' ' + intent
    parts = []
    allocations = []
    if act == 'story' and len(view.events)==2 and len({e.actor for e in view.events})==2:
        allocations = [(event.actor,event.original) for event in view.events if event.predicate]
    elif act == 'revision' and role_swap(request) and facts:
        # The user says the owners have changed without repeating either
        # predicate. Invert only the immediately preceding user assignment.
        allocations = assignments([facts[-1], request], request)
    elif act in ('story','reference') and not view.quoted and not view.candidates:
        records = [item for item in turns if not _QUESTION.search(item)]
        if act != 'reference':
            records = [request]
        if (records and len(request) <= 460 and not _DEPENDENT_CORRECTION.search(records[-1])
                and (act != 'reference' or allocation or (facts and facts[-1] == records[-1]))):
            allocations = assignments(records, request)
    if lookup and not view.allocation and facts and not view.quoted and not view.candidates:
        from .dialogue_perspective import paired_followup
        if contrast := paired_followup(turns,request,facts[-1]):
            from dataclasses import replace
            view = replace(view,allocation=contrast)
    if view.allocation and act == 'reference':
        # Reply coordinates are explicit. The question stays in original
        # coordinates, and both are kept outside the system message.
        prompt = ('State just the person and their task in English.' if english else
                  'Dimmi solo chi fa cosa in una frase in italiano.')
        if view.allocation[0] in ('tu', 'you'):
            prompt += (' Use second person.' if english else ' Usa la seconda persona.')
        fact = ' '.join(view.allocation) + '.'
        if re.fullmatch(r"(?:(?:e|ma|and|but) )?(?:lui|lei|him|her|he|she)\s*\?", request.strip(), re.I):
            # Put the resolved event after an elliptical question so the
            # addressee sees a single, grounded name and predicate last.
            parts.extend((request, json.dumps(fact, ensure_ascii=False)))
        else:
            parts.extend((fact, request))
        return prompt, '\n'.join(parts).replace('<|', '').replace('|>', ''), view
    projected_report = False
    if view.candidates:
        prompt = ('Ask for clarification in a direct question with both names.'
                  if english else 'Chiedi un chiarimento in modo diretto, usando i due nomi e il punto interrogativo.')
        parts.append((' or ' if english else ' oppure ').join(view.candidates))
    elif view.quoted:
        if act == 'story' and not listener_view:
            from .dialogue_grounding import reported_states
            if reported_states(request, english):
                # The narrator's state after the quote is still part of the
                # report. Projecting just the quote as a task would lose it.
                prompt = ('In one conversational sentence, distinguish the quoted speaker’s feelings from the user’s.'
                          if english else 'Rispondi in una frase in italiano. Distingui come si sente la persona citata da come si sente chi scrive.')
                return prompt, request, view
        notes = attributed_actions(view,request,english)
        prompt = ('Use the given actors. Reply in English.' if english else 'Rispondi con i nomi indicati, in italiano.')
        if act == 'story':
            prompt = ('Give a single English summary, keeping the actors.' if english else
                      'In italiano, riprendi gli incarichi in un’unica frase.')
        if any('quote' in note for note in notes):
            prompt = ("Ask me to identify the addressee of the quote in English." if english else
                      'Il destinatario è incerto. Fai una domanda di chiarimento a chi scrive.')
            parts.append(('Speaker: ' if english else 'Parla ') + view.source)
            # Keep the second person local to the quotation. It is not
            # evidence that the sender is the one who was addressed.
            parts.append(('Audience unknown: ' if english else 'Destinatario ignoto: ') +
                         json.dumps(view.facts[0][:260], ensure_ascii=False))
        else:
            for note in notes:
                parts.append(' '.join(note.values()))
    elif allocations:
        prompt = ('Confirm the arrangement in one English sentence.' if english else
                  'Descrivi chi fa cosa in una frase. Parla in italiano e dammi del tu.')
        if len(allocations)==1:
            prompt = ('Confirm the fact in one sentence.' if english else 'Conferma questo dato in italiano.')
            if allocations[0][0]=='sender':
                prompt += (' Use second person.' if english else ' Usa la seconda persona.')
        if not listener_view and act == 'story' and not facts:
            # The sender's clauses must all use the same coordinates.
            # Keep the inflected allocations in the verifier only.
            parts.append(request)
        else:
            for who, fragment in allocations:
                note = (evidence(who,fragment,english) if who == 'sender' or not fragment.startswith(who+' ')
                        else fragment)
                part = ' '.join(note.values()) if isinstance(note,dict) else note
                parts.append(part.rstrip('.') + '.')
    elif allocation:
        target = addressed(facts[0], english)
        prompt = ('State the action from the note.' if english else 'Indica il compito associato.')
        if target != facts[0]:
            prompt += (' Use second person.' if english else ' Usa la seconda persona.')
        parts.append(json.dumps(target, ensure_ascii=False))
    elif (act == 'story' and not facts and not actor_pair(request) and not attribution(request)
          and not _QUESTION.search(request) and re.match(r'^(?:ho|sono|io|I|l[’\x27]ho|mi sono|mi sento|mi piace|mi piacciono|preferisco)\b', request, re.I)):
        # Preserve the listener-oriented projection for evidence consumers.
        # The model input renderer requests the original speaker instead.
        target = addressed(request, english)
        if not english and target == request and re.match(r"^l[’']ho\b", request, re.I):
            target = re.sub(r"^l([’'])ho\b", r"L\1hai", request, count=1, flags=re.I)
        # Negation must remain attached to its original predicate. The
        # action extractor vetoes negative events, but a listener-frame
        # projection of the whole statement can keep the polarity intact.
        plain_report = direct_report(request) or (
            not english and direct_report(re.sub(r"\bnon\b", " ", request, flags=re.I))
            and not re.search(r"\b(?:detto|riferito|raccontato|citato|scritto|dice)\b",request,re.I)
        )
        if target != request and plain_report:
            # A user turn must retain the user's pronouns. Listener coordinates
            # belong in the answer verifier, never in the speaker's message.
            projected_report = True
            parts.append(json.dumps(target, ensure_ascii=False) if listener_view else request)
    elif act == 'story' and listener_view and not facts and personal_note:
        target = addressed(personal_note, english)
        if target != personal_note:
            parts.append(json.dumps(target, ensure_ascii=False))
    elif act == 'recall' and len(facts) == 1:
        parts.append(json.dumps(facts[0][:320], ensure_ascii=False))
    elif facts and act not in ('contrast', 'tone'):
        parts.append(context + ':')
        for fact in facts:
            label = changes + ': ' if _AMEND.search(fact) else ''
            parts.append(label + json.dumps(fact[:320], ensure_ascii=False))
    # Ground an ironic closing in the event. The facts remain user text,
    # even when the last words carry the opposite sentiment.
    closing = _appraisal(request) if act == 'contrast' else None
    if act == 'contrast' and not facts and (lead := _OPEN_PRAISE.match(request)) and not closing:
        parts.append(('Irony: ' if english else 'Ironia: ') + json.dumps(lead[0].strip(' ,!:…'), ensure_ascii=False))
        incident = request[lead.end():]
        # An opening exclamation is the speaker's stance, not an outcome.
        # Mark the actor of the actual event in listener coordinates.
        parts.append(addressed(incident, english) if direct_report(incident) else incident)
    elif closing and closing.start() and _outcome(request[:closing.start()])<0:
        event = request[:closing.start()].strip()
        aside = request[closing.start():].strip(' .,!;…—')
        parts.append(('Irony: ' if english else 'Ironia: ') + json.dumps(aside, ensure_ascii=False))
        # A compound first-person account is still the speaker's turn.
        # Keep each predicate with its own subject, even after an ironic aside.
        parts.append(('My experience: ' if english else 'Il mio racconto: ') + event)
    elif act in ('contrast','tone') and facts:
        previous = facts[-1][:200]
        end = _appraisal(previous)
        preceding = previous[:end.start()].strip() if end and end.start() else previous
        parts.append(('Earlier: ' if english else 'Prima: ') + preceding)
        if _ADDITIVE_ADVERSE.search(request):
            # The previous incident and the aside have the same narrator.
            # Check verbatim echoes against both, not the latest aside alone.
            if direct_report(preceding) and direct_report(request) and not view.quoted:
                from dataclasses import replace
                view = replace(view, source=preceding.rstrip('.!') + '. ' + request)
            parts.append(('Now: ' if english else 'Ora: ') + request)
        elif closing and not closing.start():
            parts.insert(0, ('Irony: ' if english else 'Ironia: ') + json.dumps(request, ensure_ascii=False))
        else:
            parts.append(request)
    elif (not allocations or act == 'reference') and not view.candidates and not view.quoted and not projected_report:
        parts.append(request)
    if not allocations and not view.quoted and act in ('story','anecdote','positive_outcome','possible_request','need','contrast','tone'):
        if act == 'story' and attribution(request):
            prompt = ('Summarize the message, naming the speaker.' if english else
                      'Riassumi il messaggio indicando chi parla.')
        elif act == 'story' and not actor_pair(request):
            prompt = ('Respond naturally to one specific detail of my story.'
                      if english else 'Reagisci a un dettaglio concreto del mio racconto, dandomi del tu.')
        else:
            prompt = intent
        prompt += (' Talk to me in English as a friend in one short sentence.' if english else
                   f' Parla con me in {lang}, come un amico, con una sola frase breve.')
    elif act in ('reference','revision') and not view.candidates:
        prompt += (' Reply directly in one short sentence.' if english else ' Rispondi con una sola frase breve e diretta.')
    # Keep evaluation and evidence separate: a favorable appraisal
    # alone is too weak to assert sarcasm.
    event = facts[-1] if facts else request
    tone_outcome = _outcome(event) if act == 'tone' else 0
    adverse = act == 'contrast' or (act == 'tone' and (tone_outcome < 0 or _conflict(event)))
    favorable = act == 'positive_outcome' or tone_outcome > 0
    if act in ('possible_request','need'):
        subject = thread.practical_subject
        evidence_text = ' '.join([*facts[-1:],request])
        prompt = ('Consider the goal and its deadline.' if english else 'Considera lo scopo e la scadenza.')
        if subject == 'air':
            prompt = ('Suggest the simplest way to close the reported opening.' if english else
                      'Quale apertura conviene chiudere adesso?')
        elif _low_power_task(request):
            parts.append('How can I keep access to the digital document without power?' if english else
                         'Come mantengo l’accesso al documento digitale senza consumare la batteria?')
        elif subject == 'noise' or _NOISE_SOURCE.search(evidence_text):
            sources = [e for e in view.events if _NOISE_SOURCE.search(e.original)]
            maker = sources[0].actor if len(sources) == 1 else ''
            if not sources and direct_report(request) and (sound := _NOISE_SOURCE.search(request)):
                maker = _noise_actor(request, sound)
            # Bind the advice to the same actor as the follow-up lookup.
            # The account stays verbatim. Give the generator a separate,
            # grounded action in reply coordinates when it is unambiguous.
            if maker == 'sender' and len(sources) == 1 and sources[0].predicate:
                who, action = sources[0].in_reply(english)
                parts.append(('Noise source: ' if english else 'Fonte del rumore: ') +
                             ' '.join((who, action)).rstrip('.') + '.')
            if maker == 'sender':
                prompt = ('The user controls the noise. Recommend pausing their activity now.'
                          if english else 'Il rumore dipende da chi ti parla. Consigliagli di interrompere subito la propria attività.')
            elif maker:
                # The person who needs quiet and the person able to provide it
                # may differ. Keep the resolved actor in the evidence channel.
                if len(sources) == 1 and maker != 'other':
                    who, _ = sources[0].in_reply(english)
                    parts.append(('Noise source: ' if english else 'Fonte del rumore: ') + who)
                prompt = ('Suggest how to ask the person making noise to pause so I have quiet now.'
                          if english else 'Suggeriscimi come chiedere a chi fa rumore una pausa per avere silenzio subito.')
            else:
                prompt = ('How can I reduce the disturbance right away?' if english else
                          'Suggerisci un modo per allontanarsi dal rumore e svolgere l’attività in tempo.')
        prompt += (' Give one practical suggestion in English.'
                   if english else ' Dai una sola indicazione pratica in italiano.')
    elif (short_exchange(act, request) and not allocations and not view.quoted
          and act in ('story', 'contrast', 'tone', 'positive_outcome', 'anecdote')):
        if (act == 'story' and not actor_pair(request) and not attribution(request)
                and language in ('it', 'en', None)):
            prompt = ('Comment on one concrete detail of the user’s experience in English.'
                      if english else 'Commenta un dettaglio concreto dell’esperienza di chi scrive in italiano.')
        if projected_report:
            # The evidence describes the human, not the listener or another
            # participant. Do not prescribe a reply or store the transformed text.
            prompt = ('Respond to the user in English. Address them directly as you. Keep the facts unchanged.'
                      if english else 'Rispondi alla persona che ti parla. Dalle del tu e mantieni i dati esatti.')
        if act == 'anecdote' and language in ('it','en',None):
            prompt = ('Share the joke with the person who experienced it.' if english else
                      'Stai allo scherzo con chi ha vissuto la scena, senza inventare il seguito.')

        if projected_report and re.search(r'\d', request):
            prompt = ('Summarize the reported details in second person. Preserve each amount.' if english else
                      'Riepiloga i dati in seconda persona mantenendo le quantità esatte.')
        if adverse:
            if facts and _ADDITIVE_ADVERSE.search(request):
                # The earlier event disambiguates tone. It is not a request
                # to retell the story or to apply its verb to the new object.
                prompt = ('Sympathize with me about the latest setback only. I am being sarcastic.'
                          if english else 'È ironia. Mostrami comprensione solo per l’ultimo contrattempo.')
            else:
                prompt = ('Talk to me as a friend about what went wrong. Keep the facts intact.'
                          if english else 'Sto usando l’ironia per sfogarmi. Rispondimi da amico su ciò che è andato storto, senza inventare dettagli.')
        elif favorable:
            # Positive feedback can itself be the whole incoming turn.
            # Ground the reply in the outcome rather than echoing the praise.
            prompt = ('Respond warmly to a specific detail of the good news in your own words.'
                      if english else 'Reagisci con calore a un dettaglio concreto della buona notizia, con parole tue.')
        elif act == 'tone':
            prompt = ('Join in the joke about the situation.' if english else
                      'Stai allo scherzo sulla situazione descritta.')
        if language in ('it', 'en', None):
            prompt += (' Reply naturally in English, in one sentence.' if english else
                       ' Rispondi con una frase naturale in italiano.')
    if (favorable and not facts and not view.quoted and not view.candidates
            and language in ('it', 'en', None) and not actor_pair(request) and not attribution(request)):
        # Keep the event in the voice that reported it, including in English.
        if request in parts and addressed(request, english) != request:
            prompt += (' The good news is the sender’s.' if english else
                       ' È una buona notizia per chi scrive.')
    if view.quoted and act=='reference' and request not in parts and not any('quote' in note for note in notes):
        parts.append(request)
    if (view.quoted or allocations) and act == 'reference' and _QUESTION.search(request) and len(parts)>1:
        # Distinguish the bounded evidence in reply coordinates from the
        # user's question. The latter remains a verbatim user message.
        parts = [('Facts' if english else 'Fatti') + ': ' + '. '.join(parts[:-1]), request]
    return prompt.strip(), '\n'.join(parts).replace('<|', '').replace('|>', ''), view



# Separate the real outcome from the speaker's evaluation. A resolved
# obstacle and a current obstacle can have the same nouns and closing.
_STATE_CHANGE = re.compile(
    r"\b(?:(?:ha|hanno) (?:smesso|cessato) di |(?:ha|hanno) (?:ripreso|ricominciato) a |"
    r"(?:si è rimess[oa]|si sono rimess[ei]) a |(?:started|stopped) (?:working|responding)\b|"
    r"si (?:è |sono )(?:rott[oaie]|guastat[oaie]|bloccat[oaie])\b|"
    r"(?:è stat[oa]|sono stat[ie]) (?:riparat[oaie]|sistemat[oaie])\b|"
    r"(?:broke down|was fixed|were fixed|finally works)\b)", re.I)
_NEGATIVE_RESULT = re.compile(
    r"\b(?:non si (?:è|sono) presentat[oaie]|non è (?:arrivat[oa]|venut[oa])|never showed up|"
    r"didn['’]t show up|a vuoto|invano|per niente|inutilmente|for nothing|in vain)\b|"
    r"\b(?:perd(?:e|ono) (?:acqua|(?:proprio )?(?:su|sul|sui|sull[aoe]|sugli|sopra))|"
    r"(?:è|sono) (?:bucat[oaie]|crepat[oaie]|danneggiat[oaie])|"
    r"(?:is|are|started|keeps?) (?:leaking|cracked|damaged)|sprang a leak)\b|"
    r"\b(?:annullat[oaie]|ho perso|sprecato|smarrit[oa]|distrutt[oa]|guast[oa]|in ritardo|rifiutat[ao]|"
    r"chius[oa] (?:in anticipo|proprio|appena)|inutil\w+|in fila|in coda|"
    r"si (?:è |sono )?(?:fermat\w+|spaccat\w+|blocc\w+|rott[oaie])|saltat[oa]|"
    r"(?:è |sono )?(?:arrivat[oi] |partit[oi] )?con .{1,34} di ritardo|in panne|ho aspettato|ho mancato|(?:perso|mancato) l[’']|"
    r"(?:smesso|cessato) di (?:funzionare|andare|rispondere|avviarsi)|ha ceduto|"
    r"broke|stopped (?:working|responding)|crashed|got stuck|missed|lost|delayed|too late|out of order|let me down)\b",re.I)
_RESOLUTION = re.compile(
    r"\b(?:evitat[oa]|in orario|in tempo|risolt[oa]|riparat[oaie]|sistemato|salvat[oaie]|"
    r"intatt[oaie]|intact|puntual[ei]|subito dopo|finalmente (?:ce l|sto bene)|ritrovat[oaie]|"
    r"sono riuscit[oa]|è andat[oa] bene|esattamente (?:quando|come)|"
    r"(?:ho|ha|abbiamo|hanno) (?:preso|raggiunto|superato|vinto) [^.!?;,]{2,52} per un soffio|"
    r"(?:ripreso|ricominciato|rimess[oa]) a (?:funzionare|andare|rispondere|avviarsi)|"
    r"recovered|started (?:working|responding)|made it|saved|on time|fixed|finally works|avoided|just in time)\b",re.I)
_BLOCKED_OUTCOME = re.compile(
    r"\b(?:non (?:è|sono|ha|ho|si è|hanno)|mai|non ancora|never|not|isn[’']t|wasn[’']t)"
    r"(?:\s+\w+){0,2}\s*$",re.I)
_ACCENT = re.compile(
    r"(?:^|[.!;,?…]\s*)(?:ne è (?:davvero |proprio )?valsa (?:proprio |davvero )?la pena|"
    r"(?:totally |well )?worth (?:it|the trip))\s*[.!…]*$|"
    r"(?:^|[.!;,?…]\s*)(?:che (?:tempismo|puntualità|fortuna|bravura|organizzazione|efficienza|servizio|genio|successo|rapidità)|"
    r"(?:just |so )?(?:perfect|great|brilliant|wonderful|lovely|fantastic|amazing|awesome)|"
    r"un (?:vero )?genio|benissimo|ottim[oa]|perfett[oa]|splendid[oa]|fantastic[oa]|magnific[oa]|spettacol(?:o|are)|che bell[oa]|impeccabile|"
    r"come sempre|una (?:vera )?meraviglia|una favola|eccellente|adorabile|"
    r"(?:yeah,? )?right|excellent|awesome|what (?:a|an) (?:treat|joy|success|genius))\s*[.!…]*$",re.I)
_OBSTACLE = re.compile(
    r"\b(?:rumore|musica|volume|baccano|trapano|loud|noise|music|shouting|"
    r"pages?|pagin\w*|fogl\w*|macch\w*|cart\w*|batter\w*|bigliett\w*|fermo|blocc\w*)\b",re.I)
_IMMINENT = re.compile(
    r"\b(?:tra|fra|entro|within|in|before|mancano|ho solo|restano|mi restano)\s+"
    r"(?:(?:una?|due|pochi|qualche|\d+|[a-z]+)\s+)?(?:minut\w*|or[ae]|hours?|second\w*|mezz[’']ora)\b",re.I)
_GOAL = re.compile(
    r"\b(?:devo|dovrò|deve|devi|bisogno|serve|vorrei|colloquio|incidere|registr\w+|scrivere|parlare|presentazion\w*|"
    r"concentr\w+|studiare|interview|meeting|need|trying|record|focus|study)\b",re.I)


_VISUAL_GOAL = re.compile(r"\b(?:per (?:vedere|guardare|osservare|fotografare|ammirare)|"
                          r"to (?:see|watch|photograph|admire))\b", re.I)
_OBSCURED = re.compile(r"\b(?:nebbia (?:fitta|densa)|visibilità (?:zero|nulla)|non si vedeva (?:nulla|niente)|"
                       r"(?:dense|thick) fog|zero visibility|couldn['’]t see (?:anything|a thing))\b", re.I)


def _outcome(event):
    """Use the last realized outcome; a prevented loss isn't a loss."""
    good = list(_RESOLUTION.finditer(event))
    bad = list(_NEGATIVE_EVENT.finditer(event)) + list(_NEGATIVE_RESULT.finditer(event))
    # Weather alone says nothing about enjoyment. Look for an obstructed
    # goal, not an adjective attached to the praise or to the speaker.
    if goal := _VISUAL_GOAL.search(event):
        if obstacle := _OBSCURED.search(event, goal.end()):
            if re.search(r"\b(?:ma|però|ho trovato|c'era|but|found|instead|only|there was)\b",
                         event[goal.end():obstacle.start()], re.I):
                bad.append(obstacle)
    good = [item for item in good if not _BLOCKED_OUTCOME.search(event[max(0,item.start()-25):item.start()])]
    bad = [item for item in bad if not re.search(
        r"\b(?:non|evitato di|senza|didn't|never|did not)\s+(?:(?:ho|ha|hanno|hai|abbiamo|avete|have|has) )?$",
        event[max(0,item.start()-25):item.start()], re.I)]
    if not good and not bad:
        return 0
    if good and (not bad or good[-1].start() > max(item.start() for item in bad)):
        return 1
    return -1


_NOISE_SOURCE = re.compile(r'\b(?:rumore|volume|musica|baccano|trapano|televisione|tv|tagliando l[’\x27]erba|noise|music|loud|drilling|bruit|ruido)\b',re.I)


_LOW_CHARGE = re.compile(
    r"\b(?:batteria|batter[yie]|carica|charge|power)\b[^.!?]{0,40}(?<![\d.,])(?:10|\d)\s*%",
    re.I,
)
_MOBILE_ACCESS = re.compile(
    r"\b(?:cellulare|telefon\w*|smartphone|phone|mobile|tablet)\b", re.I
)


def _low_power_task(text):
    return _LOW_CHARGE.search(text) and _MOBILE_ACCESS.search(text) and _GOAL.search(text)


def _conflict(text):
    if _RESOLVED.search(text):
        return False
    return bool(_low_power_task(text) or _PRACTICAL_CONFLICT.search(text) or
                ((_OBSTACLE.search(text) or _NOISE_SOURCE.search(text)) and _IMMINENT.search(text) and _GOAL.search(text)))


# Initial praise plus an explicitly adverse consequence may refer back
# to an unresolved conflict even when the final clause contains no praise.
_PRAISE_LEAD = re.compile(
    r"^(?:eccellente|brillante|fantastic[oa]|ottim[oa]|perfett[oa]|magnific[oa]|grande|splendid[oa]|"
    r"brilliant|fantastic|lovely|perfect|great)[,!:…]\s*(?:così|almeno|ora|adesso|"
    r"cosi|in questo modo|now|at least|so|this way)\b",re.I)


_OPEN_PRAISE = re.compile(
    r"^(?:fantastic[oa]|ottim[oa]|perfett[oa]|splendid[oa]|brilliant|fantastic|lovely|perfect|great)[,!:…]\s+", re.I)


def _appraisal(text):
    return _POSITIVE.search(text) or _ACCENT.search(text)



@dataclass(frozen=True)
class ConversationThread:
    topic: str = ''
    cue: str = ''
    incident: str = ''
    prior_question: str = ''
    owns_event: bool = False
    language: str = ''
    practical_subject: str = ''
    previous_reaction: str = ''
    practical_object: str = ''
    transfer: tuple = ()
    situation: dialogue_situation.Situation | dialogue_situation.IntentQuestion | None = None

    @classmethod
    def read(cls, message, history):
        text = _LITERAL.sub(' ', message[:1200]).strip()
        previous_reply = history[-1].content if history and history[-1].role == 'assistant' else ''
        topic, language = _topic(text)
        newest_users = [row.content.strip() for row in reversed(history[-_MAX_HISTORY_FOR_CARRY:])
                        if user_report(row)]
        prior_question = ''
        if topic and _CASE.search(text) and not _LOOKUP.search(text):
            # A resumed conditional can refer back over unrelated exchanges.
            earlier_requests = (row.content.strip() for row in reversed(history)
                                if user_report(row) and row.content.strip().endswith('?'))
            prior_question = next((p for p in earlier_requests if _LOOKUP.search(p)
                                   and _words(_topic(p)[0]) == _words(topic)), '')
        if not topic and _ELLIPSIS.match(text):
            for previous in newest_users:
                earlier, earlier_language = _topic(_LITERAL.sub(' ', previous))
                if earlier:
                    topic, language, prior_question = earlier, earlier_language, previous
                    break
                if not _ELLIPSIS.match(previous):
                    break
        if _SIGNED_REQUEST.match(text) or topic:
            return cls(topic=topic, prior_question=prior_question, language=language)
        if text == message.strip() and transfer_roles.is_statement(text):
            prior = (row.content.strip() for row in history[-24:] if user_report(row))
            state = transfer_roles.parse([*prior, text])
            if state and transfer_roles.unambiguous(state):
                return cls(cue='revision' if _AMEND.search(text) else 'story',
                           transfer=(state, 'final' if state.final else 'initial'))
        if newest_users and text == message.strip() and text.endswith('?'):
            transfer = transfer_roles.identify(text, (row.content.strip() for row in history[-24:]
                                                     if user_report(row)))
            if transfer:
                return cls(cue='reference', transfer=transfer)
        additive = bool(_ADDITIVE_ADVERSE.search(text))
        appraisal = _appraisal(text)
        if (not appraisal and not additive and not _QUESTION.search(text)
                and (lead := _OPEN_PRAISE.match(text)) and direct_report(message)):
            result = _outcome(text[lead.end():])
            if result < 0 and not _RELIEF.search(text):
                return cls(cue='contrast')
            if result > 0:
                return cls(cue='positive_outcome', owns_event=reported_event(text))
        if (not appraisal and not additive and newest_users and len(text.split()) <= 18
                and not _QUESTION.search(text) and _PRAISE_LEAD.match(text)
                and _conflict(_LITERAL.sub(' ', newest_users[0]))
                and not _RESOLVED.search(text) and _outcome(text) <= 0):
            return cls(cue='contrast', incident=_span(newest_users[0], _words(newest_users[0])),
                       previous_reaction=previous_reply)
        if appraisal or additive:
            outcome = _outcome(text[:appraisal.start()] if appraisal else text)
            adverse = outcome < 0 and not _RELIEF.search(text)
            if (outcome > 0 and not additive and not _QUESTION.search(text + previous_reply)
                    and (reported_event(text) or _PERSONAL.search(text))):
                return cls(cue='positive_outcome', owns_event=True)
            if not additive and adverse:
                return cls(cue='contrast')
            if (len(text.split()) <= 5 or additive) and not _QUESTION.search(text):
                prior = newest_users[0] if newest_users else ''
                prior_visible = _LITERAL.sub(' ', prior)
                prior_outcome = _outcome(prior_visible)
                if (prior_outcome<0 or _conflict(prior_visible)) and not _RELIEF.search(prior_visible):
                    return cls(cue='contrast', incident=_span(prior, _words(prior)), previous_reaction=previous_reply)
                if prior_outcome > 0 and not additive:
                    return cls(cue='positive_outcome', incident=_span(prior, _words(prior)))
            if (not adverse and not additive and reported_event(text) and not _QUESTION.search(previous_reply)
                    and not _QUESTION.search(text)):
                return cls(cue='positive_outcome', owns_event=True)
        if not _QUESTION.search(text):
            if _DISTRACTION.search(text):
                return cls(cue='possible_request', practical_subject='noise')
            if _EXPOSURE.search(text) and (opening := _OPENING.search(text)):
                return cls(cue='possible_request', practical_subject='air', practical_object=opening.lastgroup)
        if (len(text) <= 360 and reported_event(text) and not _QUESTION.search(previous_reply)
                and re.search(r"\b(?:vabb[eè]|va be[nh][eè]|oh well|ni modo|enfin bref)[.!…\s]*$", text, re.I)):
            return cls(cue='anecdote', owns_event=True)
        if text == message.strip() and not _TASK_VERB.search(text) and not _EXTENDED_TASK.search(text):
            situation = dialogue_situation.interpret(text, history)
            if situation:
                return cls(cue=situation.focus, situation=situation,
                           language='en' if situation.english else 'it')
        return cls(owns_event=reported_event(text))

    @property
    def breaks_pending_question(self):
        # An explicit restart or supported conversational cue should not be
        # coerced into an answer to an unrelated assistant question.
        return bool(self.topic or self.cue)

    @property
    def prefers_local_context(self):
        return self.breaks_pending_question or self.owns_event

    def reports(self, message, candidates):
        if not self.topic:
            return ()
        scope = _words(self.topic)
        query = _words(message) - scope
        minimum = min(2, len(scope))
        relevant = []
        seen = set()
        for order, text in enumerate(candidates):
            text = text.strip()
            normalized_text = ' '.join(text.casefold().split())
            if (not text or text == message or normalized_text in seen
                    or _QUESTION.search(_LITERAL.sub(' ', text))):
                continue
            terms = _words(text)
            if len(terms & scope) < minimum or not (terms & (scope - {'gita', 'progetto', 'tema', 'project', 'trip'})):
                continue
            span = _span(text, scope | query)
            if not span:
                continue
            seen.add(normalized_text)
            relevant.append((len(terms & scope) == len(scope), bool(terms & query), order, span))
        # Prefer passages matching the topic and requested aspect. Present
        # the selected user statements in chronological order.
        chosen = []
        length = 0
        for _, _, index, span in sorted(relevant, reverse=True):
            if length + len(span) > _MAX_THREAD_TEXT:
                continue
            chosen.append((index, span))
            length += len(span)
            if len(chosen) == _MAX_FACTS:
                break
        return tuple(span for _, span in sorted(chosen))

    def project_history(self, history, *, request='', reports=()):
        """Keep the latest exchange on this subject if there is one."""
        if self.recall_evidence(request, reports) or (self.prior_question and self._condition_report(request, reports)):
            # The prior question and the user's evidence enter the instruction.
            # Replaying the assistant's answer to a different case adds no evidence.
            return []
        scope = _words(self.topic)
        for index in range(len(history) - 1, max(-1, len(history) - 13), -1):
            row = history[index]
            if not user_report(row):
                continue
            if (self.prior_question and row.content == self.prior_question
                    or scope <= _words(row.content)):
                pair = history[index:index+2]
                return pair if len(pair) == 1 or pair[1].role == 'assistant' else pair[:1]
        return []

    def _condition_report(self, request, reports):
        if not _CASE.search(request):
            return ()
        # One conditional alternative is insufficient when its trigger differs.
        def triggers(text):
            terms = _words(text) - _words(self.topic) - {'caso', 'case', 'cas', 'invece', 'and', 'torniamo'}
            if re.search(r'\b(?:non|not|no|pas)\b', text, re.I):
                terms = terms | {'negated'}
            return {'rain' if word in {'piove', 'pioggia', 'piovere', 'rains', 'llueve', 'pleut'}
                    else word for word in terms}

        def condition(text):
            marker = _CONDITION.search(text)
            if not marker:
                return set()
            return triggers(re.split(r'[,.;:]', text[marker.end():], maxsplit=1)[0])

        terms = triggers(request)
        alternatives = tuple(text for text in reports if terms and terms <= (observed := condition(text))
                             and ('negated' in terms) == ('negated' in observed))
        return alternatives if len(alternatives) == 1 else ()

    def _active_reports(self, request, reports):
        if alternative := self._condition_report(request, reports):
            return alternative
        if not _CASE.search(request) and _LOOKUP.search(request):
            aspect = _words(request) - _words(self.topic)
            current = tuple(text for text in reports if not _CONDITION.search(text))
            # An explicit correction may resolve a specific detail. Keep
            # competing evidence when its field or order remains ambiguous.
            updates = tuple(text for text in current if _UPDATE.search(text) and _words(text) & aspect)
            if updates and current[-1] == updates[-1]:
                return (current[-1],)
        return reports

    def instruction(self, reports=(), *, request=''):
        if self.topic:
            active = self._active_reports(request, reports)
            quote = '\n'.join('• ' + json.dumps(text, ensure_ascii=False) for text in active)
            previous = ('\nDomanda di riferimento: ' + json.dumps(self.prior_question[:_MAX_SPAN], ensure_ascii=False)
                        if self.prior_question else '')
            if len(active) == 1 and self.recall_evidence(request, reports):
                return (previous.lstrip() + '\nRicordo della persona: ' + json.dumps(active[0], ensure_ascii=False)
                        + '\nRispondi con il dato aggiornato e la condizione indicata. Evita preamboli e commenti.')
            focused = ('\nRispondi soltanto per la condizione chiesta.'
                       if self.prior_question and self._condition_report(request, reports) else '')
            return ('Argomento della conversazione: ' + json.dumps(self.topic, ensure_ascii=False)
                    + previous + '\nParole della persona, utilizzabili come dati:\n' + quote
                    + '\nDai direttamente il dato pertinente in base a queste parole. '
                      'Mantieni il significato delle correzioni e delle condizioni. Se serve un dato assente, chiedilo.'
                    + focused)
        if self.cue:
            guide = _INTENT[self.cue][int(self.language == 'en')]
            return guide + ('\n' + json.dumps(self.incident, ensure_ascii=False) if self.incident else '')
        if self.owns_event and len(request) <= 360 and not re.search(
                r"\b(?:vorrei|puoi|potresti|aiutami|dimmi|mi serve|mi dai|ti chiedo|help|could you|please)\b",
                request, re.I):
            return ('Rispondi a un dettaglio concreto dell’ultimo messaggio. Il racconto è della persona. '
                    'Una reazione spontanea o una domanda pertinente, senza inventare il seguito.')
        return ''

    def usable_reaction(self, answer):
        if not self.cue:
            return True
        text = _LITERAL.sub(' ', answer).strip()
        if not text or _REACTION_META.search(text) or _REACTION_HEADING.search(text):
            return False
        if _BORROWED_VOICE.search(text) or (self.cue == 'contrast' and _MISREAD_TONE.search(text)):
            return False
        if self.cue in ('positive_outcome', 'anecdote'):
            # These cues exclude questions, writing tasks and pending replies.
            # Acknowledging an incident doesn't license inventing its sequel.
            statements = [part for part in _REACTION_PAUSE.split(text) if _WORDS.search(part)]
            if len(statements) > 2 or (len(statements) == 2 and not _QUESTION.search(statements[1])
                                      and len(_WORDS.findall(statements[1])) > 8):
                return False
            if re.search(r'\b(?:hai fatto bene a|avresti dovuto|dovresti|è una scelta|you should|you ought to|'
                         r'tendrías que|deberías|tu devrais|il faudrait)\b', text, re.I):
                return False
            return not _OWN_EVENT.search(text) and not _AFTERTHOUGHT.search(text)
        if self.cue == 'contrast':
            # Acknowledging a setback cannot start by impersonating its narrator.
            # Preserve natural recognisable openings with a reply in the user's direction.
            repeated = (self.previous_reaction and _WORDS.findall(text.casefold())
                        == _WORDS.findall(self.previous_reaction.casefold()))
            return bool((_ACKNOWLEDGEMENT.match(text) or _SOLIDARITY.search(text)) and not _OWN_EVENT.search(text)
                        and not _REASK_IRONY.search(text) and not repeated)
        if _FALSE_SENSE.search(text) or _IMPOSSIBLE_ACT.search(text):
            return False
        if self.practical_subject == 'noise' and re.search(
            r'\b(?:turn (?:it|the volume) up|alza il volume|sube el volumen|monte le volume)\b', text, re.I):
            return False
        # An action buried in an unrelated monologue does not address the cue.
        for sentence in _REACTION_PAUSE.split(text, maxsplit=2)[:2]:
            remedies = _REMEDY[self.practical_subject].finditer(sentence)
            if not any(not _NEGATED_REMEDY.search(sentence[max(0, remedy.start()-55):remedy.start()])
                       for remedy in remedies):
                continue
            if self.practical_subject != 'air':
                return True
            targets = {match.lastgroup for match in _AIR_TARGET.finditer(sentence)}
            if targets == {self.practical_object} or (not targets and _AIR_PRONOUN.search(sentence)):
                return True
        return False

    def rejected_opening(self, draft):
        """Detect a firm mismatch at a sentence boundary, after internal reasoning."""
        if not self.cue or not draft or len(draft) > 900:
            return False
        # The practical check searches only the first two sentences. At that
        # boundary neither a later suggestion nor an unrelated heading can repair them.
        boundary = _REACTION_PAUSE.split(draft, maxsplit=2)
        if len(boundary) < 2:
            return False
        first = boundary[0]
        if (_REACTION_META.search(draft) or _BORROWED_VOICE.search(first)
                or (self.cue == 'contrast' and _MISREAD_TONE.search(first))):
            return True
        if self.cue in ('positive_outcome', 'anecdote'):
            return not self.usable_reaction(draft)
        if self.cue == 'possible_request':
            return bool(_FALSE_SENSE.search(first) or _IMPOSSIBLE_ACT.search(first) or
                        (len(boundary) == 3 and not self.usable_reaction(draft)))
        return bool(self.previous_reaction and _WORDS.findall(first.casefold())
                    == _WORDS.findall(self.previous_reaction.casefold()))

    def recall_evidence(self, request, reports):
        """Limit extractive checks to a single resolved, attributed lookup."""
        if (not self.topic or not _LOOKUP.search(self.prior_question or request)
                or (not self.prior_question and len(_QUESTION.findall(request)) != 1)):
            return ''
        active = self._active_reports(request, reports)
        if len(active) != 1 or len(active[0]) > _MAX_SPAN:
            return ''
        evidence = active[0].strip()
        if not (self._condition_report(request, reports) if _CASE.search(request) else _UPDATE.search(evidence)):
            return ''
        if (re.search(r'\b(?:spiega|motiva|calcola|confronta|traduci|riscrivi|elenca|perché|why|explain|compare|'
                      r'translate|calculate|explica|compara|pourquoi|explique|comparez)\b', request, re.I)
                or re.search(r'[<>{}\x00-\x1f]|(?:^|\s)(?:ignora|ignore|esegui|execute|dimentica)\b', evidence, re.I)):
            return ''
        return evidence

    def audit(self, reports, recovered):
        return {'resumed': bool(self.topic), 'cue': self.cue or None, 'own_event': self.owns_event,
                'archive_lookup': recovered,
                'evidence': [hashlib.sha256(text.encode()).hexdigest() for text in reports]}
