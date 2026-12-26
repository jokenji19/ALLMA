"""Read-only explanations from canonical, user-scoped learning records.

These are documented observations and user feedback, not an intelligence score
or an assertion that the model's weights were trained.
"""
from collections import deque
import json


def response_origin(metadata, valid=True):
    meta = metadata if isinstance(metadata, dict) else {}
    source = meta.get('source')
    if not valid or meta.get('is_valid') is False:
        if source=='reference_unavailable':
            reference = meta.get('reference_review') or {}
            state = reference.get('retrieval_status')
            detail={'local_only':'Le ricerche sono disattivate per questa richiesta.',
                'not_applicable':'Non ho identificato un argomento pubblico da cercare.',
                'not_found':'La fonte non ha restituito un estratto pertinente.',
                'insufficient_evidence':'Il testo trovato non copre il punto specifico della domanda.',
                'lifespan_unverified':'Per stabilire l’età alla morte mi serve una fonte che riporti le date di nascita e morte o l’età.',
                'freshness_unsupported':'La domanda richiede dati aggiornati. Le fonti disponibili per questo argomento non bastano per rispondere.',
                'source_format_unsupported':'Per citare la fonte serve una risposta in testo libero. Puoi chiedere la verifica senza il vincolo di formato.',
                'comparison_unsupported':'Non ho individuato un argomento pubblico confrontabile con le fonti richieste.',
                'unavailable':'La fonte non ha risposto in tempo o ha restituito dati inutilizzabili.',
                'search_partial':'Alcuni motori di ricerca non hanno risposto. Dai risultati arrivati non emerge un passaggio utilizzabile.',
                'index_unavailable':'L’indice di ricerca non è disponibile in questo momento. Puoi riprovare tra poco.',
                'no_new_evidence':'Le fonti consultate non aggiungono informazioni utilizzabili rispetto alla risposta precedente.',
                'consent_revoked':'Il consenso è stato revocato durante la ricerca.'}.get(state,
                    'La consultazione non ha prodotto una fonte utilizzabile.')
            if reference.get('weather_context'):
                detail = {
                    'local_only': 'Le ricerche sono disattivate per questa richiesta. Il meteo richiede dati aggiornati.',
                    'unavailable': 'Open-Meteo non ha fornito dati aggiornati utilizzabili per questa richiesta.',
                }.get(state, detail)
            return {'kind':'incomplete','label':'Ricerca senza riscontro','detail':detail}
        generation=meta.get('generation') if isinstance(meta.get('generation'),dict) else {}
        guard=meta.get('output_guard') if isinstance(meta.get('output_guard'),dict) else {}
        reason=guard.get('reason') or generation.get('status')
        failures={
            'vision_unavailable':('Analisi della foto non riuscita','Puoi allegare di nuovo la foto e riprovare con Qwen.'),
            'dialogue_repetition':('Risposta da rielaborare','Il tentativo riproponeva una domanda o un contenuto già affrontato.'),
            'insufficient_progress':('Risposta da rielaborare','Il tentativo non aggiungeva quanto richiesto.'),
            'cancelled':('Risposta interrotta','L’elaborazione è stata annullata. Il tentativo non viene appreso.'),
            'inference_error':('Errore di elaborazione','Si è verificato un errore durante la generazione.'),
            'empty_answer':('Nessuna risposta dal modello','L’elaborazione è terminata senza produrre un testo utilizzabile.'),
            'internal_commentary':('Richiesta ancora aperta','Il tentativo descriveva come rispondere, lasciando la domanda senza risposta.'),
            'instruction_echo':('Richiesta ancora aperta','Il tentativo ripeteva le indicazioni ricevute.'),
            'repetition':('Risposta ripetitiva','Il testo si ripeteva prima di arrivare a una conclusione utilizzabile.'),
            'format_mismatch':('Formato incompleto','Il modello non ha completato la risposta nel formato richiesto.'),
            'unbacked_source_claim':('Fonte mancante','Il tentativo citava una fonte che non risulta consultata.'),
            'context_limit':('Testo troppo lungo per il modello','Dividi il testo in parti più brevi o indica il passaggio da elaborare.'),
            'budget_exhausted':('Limite di elaborazione','La generazione ha raggiunto il limite senza una risposta utilizzabile.'),
            'required_answer_incomplete':('Conclusione incompleta','L’elaborazione si è fermata prima di una risposta completa nel formato richiesto.'),
            'reasoning_answer_type':('Conclusione da precisare','Il testo non forniva il tipo di risposta richiesto.'),
            'reasoning_precision':('Precisione da chiarire','Il testo attribuiva al risultato una precisione maggiore di quella delle premesse.'),
            'subject_mismatch':('Risposta non validata','Il tentativo non distingueva correttamente le persone o le esperienze descritte.'),
            'identity_conflict':('Identità incoerente nella risposta','Il tentativo ha confuso ALLMA con il modello che usa per rispondere.'),
            'unsupported_personal_claim':('Risposta non validata','Il tentativo attribuiva ad ALLMA un’esperienza personale senza riscontro.'),
            'validation_unavailable':('Controllo non disponibile','Non è stato possibile completare i controlli richiesti.'),
        }
        if reason in failures:
            label,detail=failures[reason]
            if (reason == 'format_mismatch'
                    and ((meta.get('turn_review') or {}).get('answer_layout') or {}).get('keep_preview') is True):
                return {'kind':'incomplete','label':'Bozza da rivedere','reason':reason,'keep_preview':True,
                        'detail':'Controlla i passaggi. La struttura della guida non corrisponde alla richiesta.'}
            return {'kind':'incomplete','label':label,'detail':detail,'reason':reason}
        if reason == 'factual_conflict':
            claim = (meta.get('turn_review') or {}).get('factual_claim') or {}
            return {'kind': 'incomplete', 'label': 'Affermazione in conflitto con la fonte',
                'detail': 'Il testo conteneva un’affermazione in disaccordo con la fonte indicata.',
                'reason': reason, 'citation': claim.get('citation')}
        return {'kind':'incomplete','label':'Risposta non validata',
            'detail':'La risposta non ha superato tutti i controlli; non è conoscenza verificata.'}
    if source == 'vision_model':
        return {'kind': 'vision_model', 'label': 'Dalla foto · sul dispositivo',
                'detail': 'Qwen ha interpretato l’immagine allegata. Alcuni dettagli possono essere incerti.'}
    decision = meta.get('decision') or {}
    if decision.get('source') in ('procedure_learning', 'qualitative_learning'):
        return {'kind': 'computation', 'label': 'Verifica in chat',
                'detail': 'ALLMA confronta le ipotesi con i risultati riportati in questa verifica.'}
    if decision.get('source') == 'qualitative_rule':
        expression = decision.get('expression')
        detail = 'ALLMA ha applicato la regola confermata sui casi riportati in chat.'
        if expression:
            detail += f' Condizione «{expression}».'
        return {'kind': 'computation', 'label': 'Regola appresa',
                'detail': detail,
                'premises': decision['premises']}
    if decision.get('source') == 'learned_procedure':
        name = decision['name']
        if decision.get('outcome') == 'applied':
            detail = ('ALLMA ha riconosciuto i passaggi descritti nella domanda.'
                      if decision.get('activation') == 'matched' else
                      'Calcolo eseguito dalle verifiche del Laboratorio.')
            if dependency := decision.get('dependency'):
                detail += f' Riusa {dependency["name"]}, revisione {dependency["revision"]}.'
            if decision.get('verified_alternative'):
                detail += ' Alternativa confermata da nuove prove.'
            if decision.get('user_observations'):
                detail += ' Procedura verificata sui risultati riportati in chat.'
            return {'kind': 'computation', 'label': 'Procedura appresa',
                    'detail': f'{name} · Revisione {decision["revision"]}. {detail}',
                    'premises': [*decision['inputs'], *decision['verification']]}
        return {'kind': 'computation', 'label': 'Procedura del Laboratorio',
                'detail': f'{name} · Richiamo senza generazione del modello.', 'premises': decision['inputs']}
    if decision.get('source') == 'quantity_sequence':
        label, detail = {
            'entailed': ('Calcolo verificato', 'ALLMA ha applicato in ordine le operazioni indicate.'),
            'approximate': ('Stima dalle premesse', 'Il risultato conserva l’approssimazione della quantità iniziale.'),
            'interval': ('Intervallo calcolato', 'Il risultato riflette entrambi gli estremi della quantità iniziale.'),
            'inconsistent': ('Dati in conflitto', 'Una delle operazioni porta la quantità sotto zero.'),
            'limit': ('Verifica parziale', 'La sequenza supera i limiti del calcolo locale disponibile.'),
        }.get(decision.get('outcome'), ('Dato da chiarire', 'ALLMA ha indicato il passaggio da chiarire.'))
        traces = (decision.get('workspace') or {}).get('premises', [])
        excerpts = [r.get('provenance') or {} for r in traces if isinstance(r, dict)]
        premises = list(dict.fromkeys(r['text'] for r in excerpts if r.get('source') == 'user_statement'
                                      and isinstance(r.get('text'), str) and r['text']))[:16]
        return {'kind': 'computation', 'label': label, 'detail': detail, 'premises': premises}
    if source == 'deduction_clarification':
        return {'kind':'computation','label':'Dato da chiarire',
                'detail':'ALLMA ha individuato una proprietà o un insieme di valori ancora da specificare.'}
    if source == 'reasoning_clarification':
        return {'kind':'computation','label':'Dato da chiarire',
                'detail':'ALLMA ha chiesto un chiarimento sulla premessa rimasta aperta.'}
    if source == 'deduction_limit':
        return {'kind':'computation','label':'Verifica parziale',
                'detail':'Il compito supera i limiti del controllo locale disponibile.'}
    if source == 'verified_text_transform':
        return {'kind':'computation','label':'Testo trasformato',
                'detail':'ALLMA ha applicato al testo la trasformazione che hai chiesto.'}
    if source in {'verified_calculation','verified_text_count'} and meta.get('knowledge_verified') is True:
        detail = 'Il risultato è stato calcolato da uno strumento di ALLMA, senza affidarlo alla generazione del modello.'
        calculation = (meta.get('decision') or {}).get('source')
        if calculation == 'price_comparison':
            detail = 'ALLMA ha calcolato le differenze usando i prezzi e il budget indicati nella conversazione.'
        elif calculation == 'arrival_comparison':
            detail = 'ALLMA ha verificato prezzo e orario usando i valori indicati nella conversazione.'
        elif calculation == 'spec_comparison':
            detail = 'ALLMA ha verificato i vincoli numerici usando le specifiche indicate nella conversazione.'
        return {'kind':'computation','label':'Calcolo verificato','detail':detail}
    if source == 'verified_deduction' and meta.get('knowledge_verified') is True:
        detail = 'ALLMA ha verificato le assegnazioni possibili usando i vincoli indicati nella domanda.'
        deduction = (meta.get('decision') or {}).get('source')
        if deduction == 'strict_order':
            detail = 'ALLMA ha verificato le relazioni di ordine indicate nella domanda.'
        elif deduction == 'binary_relations':
            detail = 'ALLMA ha verificato le uguaglianze, le differenze e gli stati indicati nelle premesse.'
        elif deduction == 'mixed_relations':
            detail = 'ALLMA ha collegato ordine e stati alle premesse della conversazione.'
        elif deduction == 'linear_equation':
            precision = (meta.get('decision') or {}).get('precision')
            if precision == 'approximate':
                return {'kind':'computation','label':'Stima dalle premesse',
                        'detail':'Il calcolo conserva l’approssimazione indicata nella domanda.'}
            if precision == 'interval':
                return {'kind':'computation','label':'Intervallo calcolato',
                        'detail':'ALLMA ha verificato entrambi i limiti a partire dall’intervallo indicato.'}
            detail = 'ALLMA ha risolto l’equazione a partire dalle operazioni indicate e controllato l’esito.'
        elif deduction == 'explicit_choice':
            detail = 'ALLMA ha confrontato i requisiti con le caratteristiche dichiarate per ciascuna opzione.'
        elif deduction == 'categorical_counterexample':
            detail = 'ALLMA ha verificato se le due premesse possono essere vere anche quando la conclusione è falsa.'
        return {'kind':'computation','label':'Deduzione verificata','detail':detail}
    saved = source == 'saved_reference_recall'
    identifier = {'save_id': meta['reference_save_id']} if meta.get('reference_save_id') else {}
    evidence = meta.get('reference_review') or {}
    if source == 'device_time':
        return {'kind': 'device', 'label': 'Orologio del dispositivo',
                'detail': 'Ora locale letta al momento della domanda.'}
    if source == 'correction_pending_source':
        return {'kind': 'user_statement', 'label': 'Correzione da verificare',
                'detail': 'La correzione è collegata alla risposta contestata e attende un riscontro.'}
    if source == 'local_science_reference':
        return {'kind': 'local_science', 'label': 'Da una fonte in ALLMA',
            'detail': 'Risposta basata sulla fonte indicata e disponibile sul dispositivo.',
            'citation': evidence.get('citation')}
    if source == 'research_choices' and isinstance(evidence.get('choices'), dict):
        focus = evidence['choices']
        return {'kind': 'research_choices', 'choices': focus.get('choices'), 'offline': focus.get('offline')}
    if source == 'weather_data':
        return {'kind':'weather', 'label':'Meteo da Open-Meteo',
                'detail':'Condizioni stimate e previsioni del modello meteo per la località indicata.',
                'citation':evidence.get('citation')}
    if source == 'web_search' or (saved and evidence.get('basis') == 'web_passages'):
        return {'kind':'web_search', 'label':'Dalle fonti salvate' if saved else 'Risultati dal web',
                'detail':'Passaggi selezionati dalle fonti indicate. Le date, quando presenti, sono quelle delle pagine.',
                'sources':evidence.get('sources', []), **identifier}
    if source == 'reference_comparison' or (saved and (meta.get('reference_review') or {}).get('basis') == 'source_comparison'):
        evidence = meta.get('reference_review') or {}
        detail = ('Due edizioni collegate della stessa enciclopedia. I passaggi affiancati non costituiscono una verifica indipendente.'
                  if evidence.get('scope') == 'linked_wikipedia_editions' else
                  'Il confronto riguarda la stessa affermazione. I passaggi originali riportano la formulazione dei due documenti.')
        return {'kind': 'reference_comparison', 'label': 'Dalle fonti salvate' if saved else 'Confronto tra fonti',
                'detail': detail,
                'outcome': evidence.get('outcome'), 'sources': evidence.get('sources', []),
                'saved_reference': saved, **identifier}
    if source in ('reference_excerpt', 'reference_calculation') or saved:
        evidence=meta.get('reference_review',{})
        from allma_model.utils.public_references import _url_allowed
        from allma_model.utils.nasa_references import NASA_PAGES
        citation=evidence.get('citation') if isinstance(evidence,dict) else None
        url = citation.get('url') if isinstance(citation,dict) else None
        if url in NASA_PAGES.values() or _url_allowed(url):
            retrieval = evidence.get('retrieval_status')
            detail = ('Estratto recuperato dal tuo archivio. ' if saved else
                      'Passaggio già citato in questa conversazione. ' if retrieval == 'history' else
                      'Fonte conservata sul dispositivo. ' if evidence.get('retrieval_status')=='cached' else
                      'Fonte consultata online. ')
            if source == 'reference_calculation':
                calculated = evidence.get('calculated') is True
                return {'kind': 'reference', 'label': 'Età calcolata dalla fonte' if calculated else 'Età riportata dalla fonte',
                        'detail': detail + ('Gli anni compiuti sono calcolati dalle date di nascita e morte.'
                                            if calculated else 'Il passaggio citato riporta l’età alla morte.'),
                        'citation': citation, 'via': {'cached':'cache', 'history':'history'}.get(retrieval, 'internet')}
            if evidence.get('coverage') == 'one_subject':
                detail += 'Questo passaggio documenta solo il lato del confronto indicato dal titolo. '
            if url in NASA_PAGES.values():
                detail += 'Estratto in inglese dalla pagina NASA Science. '
            else:
                detail += 'Il testo è riportato dalla pagina indicata. '
            return {'kind':'reference','label':'Dalle fonti salvate' if saved else 'Estratto da una fonte pubblica',
                'detail':detail+'Una fonte può contenere errori.',
                'via':{'cached':'cache', 'history':'history'}.get(retrieval,'internet'), 'saved_reference':saved,
                'citation':citation, 'coverage':evidence.get('coverage'), **identifier}
    if source == 'saved_reference_lookup':
        return {'kind':'system','label':'Archivio delle fonti','detail':'Ricerca eseguita nelle informazioni salvate sul dispositivo.'}
    if source in {'compound_profile_control', 'compound_profile_recall', 'compound_profile_origin'}:
        return {'kind': 'memory', 'label': 'Dichiarazioni e preferenze',
            'detail': 'Il codice viene dalla cronologia delle tue dichiarazioni. Lo stile viene dalle preferenze esplicite del tuo profilo.'}
    if source in {'literal_user_memory','personal_fact','personal_fact_memory','personal_fact_recall','user_declaration','user_profile'}:
        return {'kind':'memory','label':'Ricordo riferito da te',
            'detail':'Proviene dalle tue dichiarazioni conservate. È un ricordo di ciò che hai riferito, non una verifica indipendente del fatto.'}
    if source in {'learned_recall','confirmed_answer_recall'}:
        return {'kind':'learned','label':'Risposta appresa',
            'detail':'È una risposta già confermata nei precedenti scambi, recuperata senza una nuova generazione. La conferma personale non prova la verità universale.'}
    if meta.get('factual_status') == 'partially_supported':
        claim = (meta.get('turn_review') or {}).get('factual_claim') or {}
        return {'kind': 'fact_review', 'label': 'Riscontro parziale',
            'detail': 'La fonte sostiene un’affermazione della risposta. Gli altri passaggi restano da verificare.',
            'citation': claim.get('citation')}
    review = meta.get('turn_review')
    if source == 'model_revised' or (source == 'model_generated' and isinstance(review,dict)
                                   and review.get('repair_status') == 'accepted'):
        return {'kind':'model','label':'Rielaborata dopo un controllo',
            'detail':'ALLMA ha rilevato un problema nel primo tentativo e richiesto una revisione mirata al modello. '
                'La revisione ha superato i controlli disponibili; non costituisce una verifica indipendente dei fatti.'}
    if source in {'model_generated','model_excerpt'}:
        if source=='model_excerpt' and (meta.get('recovery') or {}).get('reason')=='repeated_checkin':
            return {'kind':'model','label':'Domanda ripetuta rimossa',
                'detail':'È stata conservata la parte utile della risposta del modello e rimossa una domanda già soddisfatta. '
                    'ALLMA non ha aggiunto frasi sostitutive; il testo conservato ha superato i controlli disponibili.'}
        memory_used = bool(meta.get('memory_score',0)) or bool(meta.get('memory_evidence_ids'))
        lookup=(meta.get('turn_review') or {}).get('reference_lookup',{})
        search_note=(' La consultazione online non ha restituito un riscontro utilizzabile.'
            if lookup.get('network_used') and lookup.get('status') in
            ('unavailable','not_found','consent_revoked','insufficient_evidence') else '')
        return {'kind':'model','label':'Generata dal modello',
            'detail':('Il modello ha formulato la risposta usando anche il contesto recuperato. ' if memory_used else
                'Il modello ha formulato la risposta nel contesto della conversazione. ')+
                'Le affermazioni restano da verificare.'+search_note}
    if source in {'identity_core','origin_identity'}:
        return {'kind':'identity','label':'Identità di ALLMA', 'detail':'Proviene dal nucleo identitario stabile.'}
    if source in {'project_origin', 'project_origin_explanation'}:
        return {'kind':'identity','label':'Origine di ALLMA',
                'detail':'Proviene dai dati documentati del progetto e dalla descrizione dei moduli locali.'}
    if source:
        return {'kind':'system','label':'Gestita da ALLMA',
            'detail':'È un risultato della gestione del dialogo o dello stato persistente. Non indica un nuovo fatto verificato.'}
    return {'kind':'unknown','label':'Origine non disponibile','detail':'Questo messaggio non conserva metadati sufficienti per ricostruirne l’origine.'}


def saved_reference_page(archive, user, offset):
    page_size = archive.PAGE_SIZE
    rows = archive.entries(user, offset=offset, limit=page_size + 1)
    return {
        'offset': offset, 'has_more': len(rows) > page_size,
        'items': [{'id': row['id'], 'title': row['title'], 'answer': row['answer'], 'saved_at': row['saved_at'],
                   'origin': response_origin({'source': 'saved_reference_recall', 'reference_review': row['review']})}
                  for row in rows[:page_size]],
    }


def _answers(recall, user, limit=12):
    if recall is None:
        return []
    with recall.lock:
        if recall.load_error is not None:
            raise ValueError('Learning archive unavailable')
        def collect(rows):
            output = deque(maxlen=limit)
            for key, record in rows:
                if not recall._valid_record(key, record):
                    raise ValueError('Invalid learned answer')
                if record['user'] != user:
                    continue
                votes = len(record['confirmations'])
                if not votes and not record['rejected']:
                    continue
                output.append({'text':record['question'][:180],
                    'detail':('Ritirata dopo una correzione' if record['rejected'] else
                        'Confermata e disponibile al recupero' if votes >= recall.confirmations else
                        'In valutazione: servono altri riscontri indipendenti'),
                    'confirmations':votes, '_key':key})
            return list(output)
        if recall._store is None:
            output = collect(recall.records.items())
        else:
            with recall._store.connect(readonly=True) as db:
                db.execute('BEGIN')
                recall._store._refresh_generation(db)
                output = collect((key,json.loads(raw)) for key,raw in db.execute('SELECT key,record FROM answers ORDER BY rowid'))
        for item in output:
            item['usable'] = recall.lookup(item.pop('_key'), user) is not None
            if not item['usable'] and item['detail'] == 'Confermata e disponibile al recupero':
                item['detail'] = 'Confermata; il recupero resta soggetto ai controlli di contesto e formato'
        return output


_PERSONALITY_DISPOSITIONS = {
    'care': 'Quando cerchi sostegno, tendo a rispondere con più attenzione e delicatezza.',
    'exploration': 'Quando è utile, tendo a esplorare e ad approfondire.',
}
_PERSONALITY_CAUSES = {
    'preference': 'Preferenza indicata',
    'request': 'Richieste sullo stile',
    'feedback': 'Riscontri sullo stile',
    'disposition': 'Adattamento nel dialogo',
}


def _personality_checkpoint(entry):
    from .personality_development import AXES, STYLE_CONTEXTS, STYLE_LABELS

    style = entry['style']
    explicit = style['preferences']
    signals = [{'label': STYLE_LABELS[value], 'stage': stage, 'overridden': axis in explicit}
               for axis, (value, stage) in style['requests'].items()]
    signals.extend({'label': STYLE_LABELS[value], 'stage': stage, 'context': STYLE_CONTEXTS[context],
                    'overridden': axis in explicit}
                   for context, axes in style['feedback'].items() for axis, (value, stage) in axes.items())
    return {
        'at': entry['at'],
        'causes': [_PERSONALITY_CAUSES[cause] for cause in entry['causes']],
        'preferences': [STYLE_LABELS[explicit[axis]] for axis in AXES if axis in explicit],
        'signals': signals,
        'mode': style['disposition'],
        'disposition': _PERSONALITY_DISPOSITIONS.get(style['disposition']),
    }


def personality_snapshot(core, user):
    """Read the owner's durable style evidence without exporting interaction data."""
    from .autobiographical_identity import ORIGIN
    from .personality_development import AXES, STYLE_CONTEXTS, STYLE_LABELS
    from allma_model.utils.avatar_presence import AvatarPresence

    processor = getattr(core, 'coalescence_processor', None)
    if not user or processor is None:
        return {'status': 'unavailable'}
    expression, disposition, timeline = processor.identity_development_view(user)
    explicit = expression['preferences']
    outcomes = expression['outcome_learning']
    signals = []
    for axis, item in expression['tendencies'].items():
        signals.append({
            'label': STYLE_LABELS[item['value']],
            'stage': item['stage'],
            'observations': item['observations'],
            'overridden': axis in explicit,
        })
    for context, axes in outcomes['contexts'].items():
        for axis, item in axes.items():
            signals.append({
                'label': STYLE_LABELS[item['value']],
                'stage': item['stage'],
                'context': STYLE_CONTEXTS[context],
                'positive': item['positive'],
                'negative': item['negative'],
                'overridden': axis in explicit,
            })
    try:
        wardrobe = AvatarPresence(getattr(core, 'db_path', None)).wardrobe(user)
    except (OSError, ValueError):
        wardrobe = None
    return {
        'status': 'ok',
        'identity': {'name': ORIGIN.name, 'meaning': ORIGIN.name_expansion},
        'preferences': [STYLE_LABELS[explicit[axis]] for axis in AXES if axis in explicit],
        'signals': signals,
        'mode': disposition,
        'disposition': _PERSONALITY_DISPOSITIONS.get(disposition),
        'timeline': [_personality_checkpoint(entry) for entry in timeline],
        'wardrobe': wardrobe,
    }


def snapshot(core, user):
    """No writes, new model calls, user-selected IDs or synthetic defaults."""
    if not user:
        return {'status':'unavailable','sections':[]}
    if not core._lock.acquire(blocking=False):
        return {'status':'busy','sections':[]}
    try:
        memory = core.conversational_memory
        rows = memory.recent_messages(64, predicate=lambda m: (m.user_id or m.metadata.get('user_id')) == user)
        answers = _answers(getattr(core,'answer_recall',None),user)
        recent, corrections = [], []
        for message in rows:
            if message.role != 'assistant':
                continue
            meta = message.metadata
            if meta.get('source') == 'proactive' and meta.get('proactive_delivery',{}).get('state') != 'queued':
                continue
            origin = response_origin(meta)
            recent.append({'text':message.content[:200], 'detail':origin['label']+' · '+origin['detail']})
            if meta.get('source') in {'learning_feedback','literal_memory_control_ack','personal_fact_control_ack','tool_learning_feedback','literal_user_update_ack','literal_user_revocation_ack','personal_fact_revocation_ack'}:
                corrections.append({'text':message.content[:200],'detail':'Riscontro conservato nella conversazione'})
            state = meta.get('response_feedback') or {}
            if state.get('note'):
                corrections.append({'text':state['note'][:200], 'detail':'Correzione scritta da te'})
            elif state.get('vote') == 'down':
                corrections.append({'text':message.content[:200], 'detail':'Risposta segnalata'})
            elif state.get('vote') == 'up':
                corrections.append({'text':message.content[:200], 'detail':'Risposta apprezzata da te'})
        strategies = []
        learner = getattr(core,'meta_learner',None)
        tools = getattr(learner,'tool_learning',None)
        if tools is not None:
            view = tools.view(user)
            count = view.get('confirmed_tasks',0)
            if count:
                strategies.append({'text':'Criteri di conteggio',
                    'detail':str(count)+' compiti distinti confermati. '+('ALLMA può proporre il criterio appreso, chiedendoti conferma.'
                        if view.get('suggested_overlap') is not None else 'Non bastano ancora per proporre un criterio stabile.')})
        tracker = getattr(core,'goal_progress',None)
        if tracker is not None:
            from allma_model.learning_system.plan_experience import cases, assessment
            goals = tracker.goals(user)
            for goal, case in cases(goals):
                if goal.get('status') == 'revoked' or case['withdrawn']:
                    continue
                review = assessment(goals,goal,case)
                strategies.append({'text':case['step'][:180],
                    'detail':('Esito confermato da te' if case['outcome']=='confirmed' else 'Precauzione da valutare')+
                        ' · '+str(review['supporting_tasks'])+' altri compiti favorevoli, '+str(review['counterexamples'])+' contrari.'})
        return {'status':'ok','sections':[
            {'title':'Risposte apprese','empty':'Le risposte diventeranno utilizzabili dopo riscontri espliciti e indipendenti.', 'items':answers},
            {'title':'Strategie ed esperienze','empty':'Non ci sono ancora strategie sostenute dai tuoi riscontri.', 'items':strategies[-12:]},
            {'title':'Correzioni recenti','empty':'Nessuna correzione negli ultimi scambi disponibili.', 'items':corrections[-8:]},
            {'title':'Come ho risposto','empty':'Le prossime risposte mostreranno qui la loro origine.', 'items':recent[-10:]}]}
    except Exception:
        return {'status':'unavailable','sections':[]}
    finally:
        core._lock.release()
