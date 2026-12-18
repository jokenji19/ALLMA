"""Describe wired capabilities without treating them as personal memories."""
import re
from .dialogue_continuity import normalized, reciprocal_language, wellbeing_question
from .dialogue_recovery import (
    clarification_question, explanation_request, missed_answer_request, unanswered_attempt, opening_recovery,
)


def capability_items(core):
    items = []
    engine = getattr(core, '_llm', None)
    if engine is not None:
        items.append('spiegare concetti, scrivere testi e ragionare con il modello collegato, che può sbagliare')
    items.append('eseguire calcoli aritmetici esatti nel formato supportato')
    items.append('contare lettere, caratteri e occorrenze nei testi indicati esplicitamente, nel formato supportato')
    if getattr(core, 'conversational_memory', None) is not None:
        items.append('conservare e consultare le conversazioni salvate')
    if getattr(core, 'answer_recall', None) is not None:
        items.append('recuperare risposte dopo conferme esplicite, senza modificare i pesi del modello')
    if getattr(core, 'goal_progress', None) is not None:
        items.append('conservare obiettivi, progressi e correzioni tra le chat, distinguendo i risultati dichiarati dalla tua conferma; puoi chiedermi come gestire gli obiettivi')
    references=getattr(core,'public_references',None)
    if references is not None:
        access = references.status()
        if not access['enabled']:
            items.append('consultare fonti pubbliche quando attivi il globo nella barra della chat')
        elif access.get('expanded'):
            items.append('cercare sul web, leggere le pagine pubbliche accessibili e mostrarti le fonti usate')
        else:
            items.append('consultare fonti pubbliche selezionate e il meteo, con fonti visibili')
    runtime = getattr(core, 'decision_runtime', None)
    if runtime is not None and runtime.status().get('enabled') and runtime.status().get('available'):
        items.append('usare un decisore locale per instradare richieste e dare priorità ai ricordi, mantenendo i controlli di ALLMA')
    if getattr(core, 'emotional_core', None) is not None:
        items.append('analizzare le emozioni espresse nei messaggi, senza presumere di conoscerle con certezza')
    if getattr(core, 'dream_manager', None) is not None and getattr(core, 'dream_enabled', False):
        items.append('elaborare ipotesi nel Diario Sogni da sottoporre alla tua verifica')
    return items


def capability_reply(message, core, history):
    if lang := _assessment_language(message):
        return _ASSESSMENT[lang], 'runtime_capabilities', []
    query = normalized(message)
    query = re.sub(r'^(?:(?:ciao|allma|alma|tu)\s+)+', '', query)
    query = re.sub(r'\s+(?:allma|alma)$', '', query)
    if re.fullmatch(
            r'(?:hai (?:accesso (?:diretto )?(?:a|ad|alla) (?:internet|rete|web)|internet)|'
            r'(?:puoi|sai|riesci a|sei in grado di) (?:fare (?:(?:una|le|delle) )?ricerc(?:a|he)|cercare|andare|'
            r'navigare|consultare fonti|usare internet)(?: (?:su internet|in internet|online|sul web|in rete))?|'
            r'quando puoi (?:utilizzare|usare) la (?:versione|funzione) online|'
            r'sei conness[ao] (?:a|ad|alla) (?:internet|rete))'
            r'(?: (?:in tempo reale|adesso|ora))?', query) and re.search(r'\b(?:internet|web|rete|online)\b', query):
        references=getattr(core,'public_references',None)
        status=references.status() if references is not None else {}
        enabled=status.get('enabled') is True
        return (('Le ricerche online sono abilitate. Posso consultare fonti pubbliche, aggiornamenti ufficiali e meteo '
                 'al momento della richiesta, e mostrarti da dove vengono i dati. Identità e memoria restano locali.' if enabled else
            'Le ricerche online sono disattivate. Tocca il globo nella barra della chat per abilitarle.'),
            'runtime_web_access',[])
    direct = re.fullmatch(
        r'(?:e |ma |allora |quindi )?(?:tu )?(?:(?:che cosa|cosa) (?:sai|puoi|riesci a) fare'
        r'|in cosa (?:puoi aiutarmi|mi puoi aiutare)|quali sono le tue capacit[àa])'
        r'(?: di preciso| esattamente| in pratica)?', query)
    followup = query in {'solo questi sai fare', 'solo questo sai fare',
                        'sai fare altro', 'puoi fare altro', 'e poi', 'e altro'}
    previous = history[-1] if history else None
    if not direct and not (followup and previous is not None and previous.role == 'assistant'
                          and previous.metadata.get('source') == 'runtime_capabilities'):
        return None
    items = capability_items(core)
    if followup:
        text = ('Quelle sono le capacità operative che posso descrivere con certezza adesso. '
                'Puoi chiedermi un compito concreto tra quelli elencati. '
                'La riuscita dipende dal modello e dai dati disponibili; non ho capacità fisiche.')
    else:
        text = 'Al momento posso:\n' + '\n'.join('• ' + item + '.' for item in items)
        text += '\nSono capacità del sistema, non esperienze personali; non garantisco risposte sempre corrette.'
    return text, 'runtime_capabilities', []


_ASSESSMENT = {
    'it': ('Me la cavo con calcoli precisi e con le informazioni salvate nelle nostre chat. '
           'Con il modello collegato posso anche spiegarti concetti o aiutarti a scrivere. '
           'Posso sbagliare, soprattutto se la domanda è ambigua o mi mancano dati.'),
    'en': ('I can handle exact calculations and work with information saved in our chats. '
           'With a model connected, I can also explain ideas and help you write. '
           'I can make mistakes when a question is ambiguous or I’m missing information.'),
    'es': ('Se me dan bien los cálculos exactos y puedo consultar lo que hemos guardado en el chat. '
           'Con el modelo conectado puedo explicar conceptos y ayudarte a escribir. '
           'Puedo equivocarme si la pregunta es ambigua o me faltan datos.'),
}
_ASSESSMENT_REQUESTS = {
    'it': r'(?:quanto sei (?:brav[ao]|capace|affidabile)|sei (?:davvero )?brav[ao])',
    'en': r'(?:how (?:good|capable|reliable) are you|are you (?:really )?good)',
    'es': r'(?:qu[eé] tan (?:buen[oa]|capaz|fiable) eres|eres (?:realmente )?buen[oa])',
}


def _assessment_language(message):
    if re.search(r'[\n«»“”"`]', message):
        return None
    query = re.sub(r'^(?:(?:allma|alma|tu) )+| (?:allma|alma)$', '', normalized(message))
    return next((lang for lang, pattern in _ASSESSMENT_REQUESTS.items() if re.fullmatch(pattern, query)), None)


_MISSED_IDENTITY_REPLY = {
    'it': ('Ho scartato il tentativo precedente perché descriveva in modo incoerente la mia identità.',
           'Il controllo di energia e temperatura ha fermato il secondo tentativo.'),
    'en': ('I withheld the previous answer because it gave an inconsistent account of my identity.',
           'The device’s power and temperature check prevented a second attempt.'),
    'es': ('Retuve la respuesta anterior porque describía mi identidad de forma incoherente.',
           'El control de energía y temperatura impidió un segundo intento.'),
}


def _missed_identity_reply(request, history, core):
    language, quote = request
    attempt = unanswered_attempt(history, quote)
    if not attempt or attempt['reason'] != 'identity_conflict':
        return None
    reason, power = _MISSED_IDENTITY_REPLY[language]
    if (attempt['meta'].get('turn_review') or {}).get('repair_status') == 'power_limit':
        reason += ' ' + power
    original = attempt['request'].content
    if _assessment_language(original):
        return reason + ' ' + _ASSESSMENT[language], 'runtime_capabilities', [original]
    available = capability_reply(original, core, ())
    if available is not None:
        content, source, _ = available
        return reason + '\n\n' + content, source, [original]
    return reason, 'runtime_recovery_explanation', [original]


_WELLBEING_REPLY = {
    'it': 'Grazie di avermelo chiesto. Sono qui e possiamo continuare a parlare.',
    'en': 'Thanks for asking. I’m here and we can keep talking.',
}
_UNFORMED_PREFERENCE = {
    'it': 'Su questo non ho ancora una preferenza personale documentata.',
    'en': 'I haven’t formed a documented preference on this.',
    'es': 'Aún no tengo registrada una preferencia propia sobre eso.',
    'fr': 'Je n’ai pas encore de préférence personnelle documentée à ce sujet.',
    'de': 'Dazu habe ich noch keine eigene dokumentierte Vorliebe.',
    'pt': 'Ainda não tenho uma preferência pessoal documentada sobre isso.',
}
_PHYSICAL_ACTIVITY = re.compile(
    r'(?:(?:stamattina|stamani|oggi|ieri|poco fa|questa mattina) )?(?:io )?'
    r'(?:(?P<walk_it>ho fatto (?:un giro a piedi|una (?:breve |lunga )?passeggiata)|'
    r'sono andat[oa] a (?:passeggiare|camminare)|ho (?:camminato|passeggiato))|'
    r'(?P<run_it>ho fatto una corsa|sono andat[oa] a correre|ho corso)|'
    r'(?P<swim_it>sono andat[oa] a nuotare|ho nuotato))\b|'
    r'(?:(?:this morning|today|yesterday) )?i '
    r'(?:(?P<walk_en>walked|went for a walk)|(?P<run_en>ran|went for a run)|(?P<swim_en>swam|went swimming))\b|'
    r'(?:(?:esta mañana|hoy|ayer) )?(?:yo )?'
    r'(?:(?P<walk_es>(?:sal[ií]|fui) a (?:pasear|caminar)|camin[eé])|'
    r'(?P<run_es>(?:sal[ií]|fui) a correr|corr[ií])|(?P<swim_es>fui a nadar|nad[eé]))\b', re.I)
_PHYSICAL_ACTIVITY_DETAIL = re.compile(
    r'(?:(?:stamattina|stamani|oggi|ieri|poco fa|questa mattina|this morning|today|yesterday|'
    r'esta mañana|hoy|ayer)'
    r'|for (?:a while|[\w -]{1,35} (?:seconds?|minutes?|hours?|miles?|feet|km|kilomet(?:er|re)s?))'
    r'|(?:a|al|alla|alle|in|nel|nella|sul|sulla|per|di|'
    r'at|by|along|through|around|from|en|por|hasta|durante) [\w’\' -]{1,60})?', re.I)
_PHYSICAL_ACTIVITY_REPLY = {
    'it': {'walk': 'Io non posso passeggiare. Ti faccio compagnia da qui.',
           'run': 'Io non posso andare a correre. Ti faccio compagnia da qui.',
           'swim': 'Io non posso andare a nuotare. Ti faccio compagnia da qui.'},
    'en': {'walk': 'I can’t go on walks myself. I can keep you company here.',
           'run': 'I can’t go running myself. I can keep you company here.',
           'swim': 'I can’t go swimming myself. I can keep you company here.'},
    'es': {'walk': 'Yo no puedo salir a pasear. Puedo acompañarte desde aquí.',
           'run': 'Yo no puedo salir a correr. Puedo acompañarte desde aquí.',
           'swim': 'Yo no puedo ir a nadar. Puedo acompañarte desde aquí.'},
}


def reported_physical_activity(message):
    if len(message) > 160:
        return None
    statement = message.strip().rstrip('.!')
    activity = _PHYSICAL_ACTIVITY.match(statement)
    if not activity:
        return None
    detail = statement[activity.end():].strip()
    if not _PHYSICAL_ACTIVITY_DETAIL.fullmatch(detail) or re.search(r'\b(?:e|and|y)\b', detail, re.I):
        return None
    action, language = activity.lastgroup.split('_', 1)
    return action, language


def _reciprocal_reply(message, history, processor, user_id):
    language = reciprocal_language(message)
    if language is None or not history:
        return None
    from allma_model.core.autobiographical_identity import ORIGIN, history_eligible
    last = history[-1]
    if last.role != 'assistant':
        return None
    last_eligible = history_eligible(last)
    if len(history) >= 2:
        previous = history[-2]
        if previous.role == 'user' and history_eligible(previous):
            # The user's own report supplies the subject, even if the model's
            # response failed validation. A direct check-in can change it.
            if language in _PHYSICAL_ACTIVITY_REPLY and not (last_eligible and wellbeing_question(last.content)):
                if activity := reported_physical_activity(previous.content):
                    return _PHYSICAL_ACTIVITY_REPLY[language][activity[0]], 'runtime_physical_capability', []
            if not last_eligible:
                return None
            from .personal_facts import is_name_exchange, is_preference_statement
            source = last.metadata.get('source')
            if source in {
                    'user_declaration', 'user_profile', 'no_evidence', 'personal_fact_statement_ack',
                    'personal_fact_clarification', 'personal_fact_revoked',
                } and is_name_exchange(previous.content):
                from .identity_dialogue import name_reply
                return name_reply(language, ORIGIN.name)
            if source == 'personality_style_control' and language == 'it' and processor is not None and user_id:
                from allma_model.core.personality_development import describe
                return (describe(processor.expression_view(user_id), processor.emotion_growth_view(user_id)),
                        'personality_self_description', [])
            if (not wellbeing_question(last.content) and source != 'personality_style_control'
                    and is_preference_statement(previous.content)):
                return _UNFORMED_PREFERENCE[language], 'no_evidence', []
    if last_eligible and language in _WELLBEING_REPLY and wellbeing_question(last.content):
        return _WELLBEING_REPLY[language], 'runtime_self_description', []
    return None


def self_description_reply(message, core, history, user_id=None):
    """Describe the wired system, not a learned biography or subjective feeling."""
    query = normalized(message)
    query = re.sub(r'^(?:ciao|allma|alma)\s+', '', query)
    processor = getattr(core, 'coalescence_processor', None)
    if processor is not None and user_id:
        from allma_model.core.emotional_growth import declared_meaning
        declaration = declared_meaning(message)
        if declaration:
            return (f'Ho registrato il significato che attribuisci a «{declaration[0]}»; lo considero personale, non universale.',
                    'personal_emotion_meaning', [message])
        meaning_query = re.fullmatch(r'(?:cosa|che cosa) significa ([\wÀ-ÿ -]{1,32}) per me', query)
        if meaning_query:
            meanings = processor.emotion_growth_view(user_id)['personal_meanings']
            meaning = meanings.get(meaning_query[1])
            if meaning:
                return (f'Mi hai spiegato che per te «{meaning_query[1]}» significa: «{meaning["definition"]}».',
                        'personal_emotion_meaning_recall', [meaning['definition']])
            return ('Non trovo ancora un significato personale documentato di questa parola per te.', 'no_evidence', [])
    pending = unanswered_attempt(history)
    opening = opening_recovery(message)
    if opening:
        source = opening['source'] if pending else 'dialogue_opening'
        return opening['content'], source, opening['evidence']
    if reply := _reciprocal_reply(message, history, processor, user_id):
        return reply
    if missed := missed_answer_request(message):
        if reply := _missed_identity_reply(missed, history, core):
            return reply
        if missed[1] is not None:
            return None
    if clarification_question(message):
        last = history[-1] if history else None
        from .identity_dialogue import project_origin_followup
        if explanation := project_origin_followup(message, last):
            return explanation
        if pending or (last is not None and last.role == 'assistant' and last.metadata.get('is_valid') is False):
            reason = pending['reason'] if pending else (last.metadata.get('generation') or {}).get('status')
            reasons = {'dialogue_repetition': 'ripeteva una risposta o una domanda già affrontata',
                       'internal_commentary': 'commentava le istruzioni invece di affrontare la domanda',
                       'subject_mismatch': 'non distingueva correttamente la tua esperienza dalla mia',
                       'unsupported_personal_claim': 'attribuiva ad ALLMA esperienze personali non documentate',
                       'identity_conflict': 'descriveva un’identità incoerente con ALLMA',
                       'format_mismatch': 'non rispettava il formato richiesto'}
            if reason in reasons:
                recovery = opening_recovery(pending['request'].content) if pending else None
                explicit_reason = query in {'perché hai bloccato la risposta', 'perche hai bloccato la risposta'}
                text = ((f'Il controllo ha trattenuto la risposta perché {reasons[reason]}. '
                         'Questo segnala un problema della risposta generata, non del tuo messaggio.')
                        if explicit_reason else
                        'La mia risposta precedente non era utilizzabile; la tua richiesta è ancora senza risposta.')
                if query in {'what do you mean', 'why was the answer blocked'}:
                    text = 'My previous answer was unusable; your request is still unanswered.'
                if recovery:
                    text += ' ' + recovery['content']
                return (text,
                        'runtime_recovery_explanation', [])
        if (processor is not None and user_id and (language := explanation_request(message))
                and last is not None and last.role == 'assistant'
                and last.metadata.get('source') in {'personality_self_description', 'personality_development_explanation'}
                and last.metadata.get('is_valid') is not False):
            from allma_model.core.personality_development import clarify_development, explain_development
            if (last.metadata.get('source') == 'personality_development_explanation' and len(history) >= 2
                    and explanation_request(history[-2].content) == language):
                return clarify_development(language), 'clarification', []
            return (explain_development(processor.expression_view(user_id), language),
                    'personality_development_explanation', [])
        if last is not None and last.role == 'assistant' and last.metadata.get('source') == 'runtime_self_description':
            previous_user = next((turn for turn in reversed(history) if turn.role == 'user'), None)
            previous_query = normalized(previous_user.content) if previous_user else ''
            if 'emozioni' in previous_query:
                text = ('Ogni esperienza può lasciare una goccia: una prima associazione resta provvisoria, poi altre esperienze possono consolidarla e orientare le mie risposte. '
                        'È crescita dello stato di ALLMA; non significa che i tuoi vissuti diventino miei o che sia dimostrata un’esperienza soggettiva.')
            elif 'modello' in previous_query or 'macchina' in previous_query:
                text = ('Distinguo il modello collegato dai sistemi di ALLMA che lo utilizzano. '
                        'La memoria delle conversazioni e gli stati del sistema non sono contenuti nei pesi del modello.')
            else:
                text = ('Intendo che posso continuare a leggere i tuoi messaggi e risponderti. '
                        'Non stavo dichiarando uno stato d’animo personale.')
            return text, 'runtime_self_description', []
    if (query in {'bene tu', 'bene grazie tu', 'sto bene tu', 'bene e tu', 'sto bene e tu', 'tutto bene e tu',
                  'bene grazie e tu', 'grazie e tu'}
            or re.fullmatch(r'(?:(?:bene|sto bene|tutto bene|grazie)(?: grazie)? )?(?:e )?'
                            r'(?:come stai(?: tu)?|come ti senti|tu come stai)', query)):
        return _WELLBEING_REPLY['it'], 'runtime_self_description', []
    if query in {'hai emozioni', 'non hai emozioni', 'provi emozioni',
                 'non provi emozioni', 'tu hai emozioni', 'hai delle emozioni',
                 'non sei una macchina hai delle emozioni'}:
        parts = []
        if getattr(core, 'emotional_core', None) is not None:
            parts.append('analizzano le emozioni espresse nei messaggi')
        if getattr(core, 'identity_engine_v5', None) is not None:
            parts.append('gestiscono stati interni del software')
        text = 'Come ALLMA ho sistemi che ' + ' e '.join(parts) + '.' if parts else 'Non ho un sistema emotivo operativo da descrivere al momento.'
        if processor is not None and user_id:
            growth = processor.emotion_growth_view(user_id)
            consolidated = sum(item.get('stage') == 'integrated' for item in growth['associations'].values())
            text += (' Ho iniziato a consolidare associazioni emotive dalle nostre interazioni.' if consolidated
                     else ' Posso costruire associazioni emotive e tendenze di risposta attraverso le nostre interazioni.')
        return (text + ' Questa evoluzione computazionale non dimostra che io provi emozioni soggettive come una persona.',
                'runtime_self_description', [])
    if query in {'sei un modello', 'sei un modello di linguaggio', 'sei solo un modello',
                 'sei una macchina', 'sei solo una macchina', 'che rapporto hai con il modello'}:
        parts = ['Il mio nome è ALLMA']
        if getattr(core, '_llm', None) is not None:
            parts.append('uso il modello collegato per il linguaggio e il ragionamento')
        if getattr(core, 'conversational_memory', None) is not None:
            parts.append('conservo le conversazioni nel mio sistema di memoria')
        return ('; '.join(parts) + '. La mia identità e i ricordi documentati sono separati dai pesi del modello.',
                'runtime_self_description', [])
    return None
