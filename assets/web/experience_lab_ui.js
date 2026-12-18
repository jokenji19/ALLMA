(() => {
    'use strict';
    const element = id => document.getElementById(id);
    const run = element('experience-run');
    const phases = {
        baseline: 'Controllo l’archivio vuoto…',
        formation: 'Leggo gli esempi e formulo le ipotesi…',
        verification: 'Confronto le ipotesi con esempi nuovi…',
        transfer: 'Provo la regola su frasi inedite…',
        consolidation: 'Salvo la competenza e le sue prove…',
        reuse: 'Rileggo la regola e provo nuove frasi…',
        review: 'Controllo il nuovo riscontro…',
        replacement: 'Verifico una nuova regola con riscontri separati…'
    };
    let rendered = null;

    function send(action, fields = {}) {
        if (!window.allmaNativeStartup || !window.pyBridge?.postMessage) {
            run.disabled = true;
            const status = action.startsWith('experience_procedure_') ? 'procedure-status'
                : action.startsWith('experience_dialogue_') ? 'experience-dialogue-status' : 'experience-status';
            element(status).textContent = 'L’esperimento è disponibile nell’app Android.';
            return;
        }
        window.pyBridge.postMessage(JSON.stringify({type: 'action', action, ...fields}));
    }

    function ruleText(rule, states) {
        return Object.entries(rule.conditions).map(([name, value]) => value ? name : states[name])
            .join(rule.operator === 'all' ? ' e ' : ' oppure ');
    }

    const answer = value => value === null ? 'Sospendo il giudizio' : value ? 'Vale' : 'Non vale';

    function step(title, description, rows = []) {
        const detail = document.createElement('details');
        detail.className = 'experience-step';
        const summary = document.createElement('summary');
        summary.textContent = title;
        const note = document.createElement('p');
        note.textContent = description;
        detail.append(summary, note);
        if (rows.length) {
            const list = document.createElement('ul');
            for (const [label, text] of rows) {
                const item = document.createElement('li');
                const heading = document.createElement('strong');
                const body = document.createElement('span');
                heading.textContent = label;
                body.textContent = text;
                item.append(heading, body);
                list.append(item);
            }
            detail.append(list);
        }
        return detail;
    }

    function render(report) {
        const {target, proposal, evaluation, observed, checked, unseen, attribute_states: states} = report;
        const selected = evaluation.selected;
        const confirmed = evaluation.trials.filter(trial => trial.counterexamples.length === 0).length;
        const correct = unseen.filter(row => row.prediction === row.expected).length;
        element('experience-word').textContent = `«${target}»`;
        element('experience-conclusion').textContent = selected
            ? `Negli esempi verificati, «${target}» vale quando il modulo è ${ruleText(selected, states)}.`
            : 'Le prove lasciano aperta la scelta della regola.';
        const checks = new Map(checked.map(row => [row.id, row]));
        element('experience-steps').replaceChildren(
            step('Prima degli esempi', `Archivio vuoto · ${report.baseline_count} ipotesi.`),
            step(`Esperienze osservate · ${observed.length}`, 'Origine: schede sintetiche con esito esplicito.',
                observed.map(row => [answer(row.expected), row.text])),
            step(`Ipotesi iniziali · ${proposal.candidates.length}`, 'Più regole possono spiegare gli stessi esempi.',
                proposal.candidates.map(rule => ['Il modulo è ' + ruleText(rule, states), 'Compatibile con gli esempi iniziali.'])),
            step(`Verifica · ${checked.length} casi`, `${confirmed} ipotesi compatibili dopo il confronto con un archivio separato.`,
                evaluation.trials.map(trial => {
                    const first = checks.get(trial.counterexamples[0]);
                    return ['Il modulo è ' + ruleText(trial.candidate, states),
                        first ? `${trial.counterexamples.length} controesempi. ${first.text}`
                            : `${trial.matches.length} casi coerenti con questa regola.`];
                })),
            step(`Problemi nuovi · ${correct}/${unseen.length}`, 'Le frasi vengono lette localmente. La risposta è confrontata con la scheda dopo la previsione.',
                unseen.map(row => [`ALLMA: ${answer(row.prediction)} · Atteso: ${answer(row.expected)}`, row.text]))
        );
    }

    function renderCompetence(report, competence) {
        element('experience-competence').hidden = !competence;
        if (!competence) return;
        const active = competence.status === 'active';
        const status = active ? 'Competenza attiva' : 'Competenza sospesa';
        element('experience-competence-status').textContent = status + ' · revisione ' + competence.revision;
        element('experience-review').disabled = !active;
        element('experience-replace').hidden = active;
        element('experience-reuse').textContent = active ? 'Prova il riuso' : 'Verifica l’astensione';
        element('experience-conclusion').textContent = active
            ? 'La regola salvata vale quando il modulo è ' + ruleText(competence.rule, report.attribute_states) + '.'
            : 'La regola precedente è sospesa durante il riesame delle prove.';
        const steps = [];
        if (report.reuse && report.reuse[0]?.revision === competence.revision) {
            const correct = report.reuse.filter(row => row.prediction === row.expected).length;
            const absent = report.reuse.filter(row => row.empty === null && row.examples_only === null).length;
            const abstained = report.reuse.filter(row => row.prediction === null).length;
            const title = active ? 'Riuso dall’archivio · ' + correct : 'Astensioni · ' + abstained;
            steps.push(step(title + '/' + report.reuse.length,
                absent + ' frasi senza corrispondenza nei due controlli, archivio vuoto e ricerca esatta degli esempi.',
                report.reuse.map(row => ['ALLMA: ' + answer(row.prediction) + ' · Atteso: ' + answer(row.expected), row.text])
            ));
        }
        if (competence.suspension) {
            const entry = competence.suspension.counterexamples[0];
            const review = report.review;
            steps.push(step('Controesempio verificato',
                'La previsione precedente era «' + answer(entry.prediction) + '». Il riscontro verificato indica «'
                    + answer(entry.outcome) + '». ALLMA si astiene quando la regola è sospesa.',
                review ? [
                    ['Prima verifica', 'La segnalazione non confermata ha lasciato la competenza attiva.'],
                    ['Riscontro sintetico', review.observation.text]
                ] : []
            ));
        }
        if (report.replacement?.revision === competence.revision) {
            const success = report.replacement.status === 'active';
            const evidence = report.review ? [['Riscontro che ha sospeso la regola precedente', report.review.observation.text]] : [];
            steps.push(step(success ? 'Regola sostitutiva verificata' : 'Sostituzione ancora in attesa',
                success ? 'La nuova regola ha superato la verifica separata, compreso il caso che aveva sospeso la precedente.'
                    : 'Le nuove prove lasciano la competenza sospesa.',
                [...evidence, ...report.replacement.checks.map(row => [answer(row.expected), row.text])]
            ));
        }
        element('experience-followup').replaceChildren(...steps);
    }

    window.receiveExperienceLab = ({phase, report, error, competence}) => {
        run.disabled = Boolean(phase);
        run.textContent = phase ? 'Esperimento in corso' : report ? 'Nuovo esperimento' : 'Avvia esperimento';
        element('experience-status').textContent = error || phases[phase] || (report ? 'Ultima prova salvata sul dispositivo.' : '');
        element('experience-report').hidden = !report || Boolean(phase);
        if (report && rendered !== report.id) {
            render(report);
            rendered = report.id;
        }
        if (report && !phase) renderCompetence(report, competence);
    };

    run.addEventListener('click', () => {
        run.disabled = true;
        element('experience-status').textContent = phases.baseline;
        send('experience_lab_run');
    });
    element('experience-reuse').addEventListener('click', () => send('experience_lab_reuse'));
    element('experience-review').addEventListener('click', () => send('experience_lab_review'));
    element('experience-replace').addEventListener('click', () => send('experience_lab_replace'));
    const form = element('experience-dialogue-form');
    const input = element('experience-dialogue-input');
    const submit = element('experience-dialogue-send');
    const reset = element('experience-dialogue-reset');
    let study = null;
    let pending = null;

    function setDialogueEnabled(available) {
        input.disabled = submit.disabled = reset.disabled = !available;
    }

    function renderDialogueTurn({input: question, reply}) {
        const row = document.createElement('article');
        row.className = 'experience-dialogue-turn';
        const source = document.createElement('p');
        source.className = 'experience-input';
        source.textContent = question;
        const output = document.createElement('p');
        output.textContent = reply.text;
        row.append(source, output);
        if (reply.premises.length) {
            const details = document.createElement('details');
            const title = document.createElement('summary');
            title.textContent = 'Premesse usate';
            const list = document.createElement('ul');
            for (const premise of reply.premises) {
                const item = document.createElement('li');
                item.textContent = 'Turno ' + premise.turn + ' · «' + premise.quote + '»';
                list.append(item);
            }
            details.append(title, list);
            row.append(details);
        }
        return row;
    }

    window.receiveExperienceDialogue = state => {
        setDialogueEnabled(state.available);
        element('experience-dialogue-status').textContent = state.error || '';
        if (state.error) {
            pending = null;
            return;
        }
        if (study !== state.study || pending !== null) input.value = '';
        study = state.study;
        const history = element('experience-dialogue-history');
        history.replaceChildren(...state.history.map(renderDialogueTurn));
        element('experience-dialogue-guide').textContent = 'Descrivi un modulo e chiedi se «' + state.target
            + '» vale. Questo dialogo resta nell’archivio del Laboratorio.';
        if (state.status === 'suspended') {
            element('experience-dialogue-status').textContent = 'Competenza sospesa · revisione ' + state.revision;
        }
        if (pending !== null && history.lastElementChild && window.appNav?.current === 'settings/lab-chat') {
            history.lastElementChild.scrollIntoView({block: 'nearest'});
        }
        pending = null;
    };

    form.addEventListener('submit', event => {
        event.preventDefault();
        const text = input.value.trim();
        if (text && !input.disabled) {
            pending = text;
            setDialogueEnabled(false);
            send('experience_dialogue_send', {text});
        }
    });
    reset.addEventListener('click', () => {
        pending = '';
        setDialogueEnabled(false);
        send('experience_dialogue_reset');
    });

    const procedureForm = element('procedure-form');
    let activeProcedure = null;
    let procedurePending = false;
    const procedureActions = [...document.querySelectorAll('[data-procedure-action]')];
    const fields = ['initial', 'amount', 'rate'];
    const describeInputs = v => 'Inizio ' + v.initial + ' · Variazione fissa ' + v.amount + ' · ' + v.rate + '%'
        + (v.conditional_rate === undefined ? '' : ' · Percentuale condizionale ' + v.conditional_rate + '%');

    function observation(row) {
        const checkpoint = row.intermediate === null ? '' : ' · Dopo il primo passo ' + row.intermediate;
        return [describeInputs(row.values), 'Esito ' + row.total + checkpoint + ' · ' + row.reference];
    }

    function planText(plan) {
        const opening = plan.dependency
            ? 'Prima applica ' + plan.dependency.name + ' (revisione ' + plan.dependency.revision + ').'
            : prefixText(plan);
        if (!plan.comparison) return opening;
        const comparison = plan.comparison === 'below' ? 'minore di' : 'almeno';
        const third = plan.conditional === 'add' ? 'aggiungi' : 'sottrai';
        return opening + ' Se dopo due passaggi il saldo è ' + comparison + ' ' + plan.threshold + ', '
            + third + ' la percentuale condizionale su quel saldo.';
    }

    function prefixText(plan) {
        const fixed = plan.fixed === 'add' ? 'aggiungi la quantità fissa' : 'sottrai la quantità fissa';
        const rate = plan.percent === 'add' ? 'aggiungi la percentuale' : 'sottrai la percentuale';
        const base = plan.order === 'fixed_then_initial' ? 'sul totale iniziale' : 'sulla quantità rimasta';
        return plan.order === 'rate_first' ? 'Prima ' + rate + ' sul totale iniziale, poi ' + fixed + '.'
            : 'Prima ' + fixed + ', poi ' + rate + ' ' + base + '.';
    }

    function comparisonPanel(comparison) {
        const {flat, composed, holdout} = comparison;
        const milliseconds = ns => (ns / 1e6).toLocaleString('it-IT', {maximumFractionDigits: 2}) + ' ms';
        const summary = (mode, metrics) => milliseconds(metrics.median_ns) + ' · ' + metrics.hypotheses
            + ' ipotesi · ' + metrics.evaluations + ' valutazioni · '
            + holdout.filter(row => row[mode].correct).length + '/' + holdout.length + ' casi corretti';
        const panel = step('Apprendimento di Orion', 'Stessi esempi e controlli, ' + flat.samples_ns.length
            + ' misure per percorso. Aster era già verificato quando è iniziato il confronto.',
            [['Da zero', summary('flat', flat)], ['Con Aster', summary('composed', composed)]]);
        panel.open = true;
        return panel;
    }

    function procedureEvidence(study) {
        const panels = [
            step('Esempi osservati', study.candidates.length + ' procedure compatibili con gli esiti.',
                study.formation.map(observation))
        ];
        if (study.status === 'proposed') {
            let measurement = study.question.measure_intermediate
                ? 'Serve misurare anche il risultato dopo il primo passo.' : 'Serve misurare il risultato finale.';
            if (study.family === 'conditional') {
                measurement += ' I riscontri sulla soglia servono a distinguere le condizioni.';
            }
            const question = step('Prossima osservazione', measurement,
                [[describeInputs(study.question.values), 'Valori nuovi per distinguere le procedure candidate.']]);
            question.open = true;
            panels.push(question);
        }
        if (study.verification) {
            const count = study.verification.trials.filter(trial => !trial.counterexamples.length).length;
            panels.push(step('Verifica indipendente', count + ' procedure compatibili con le nuove osservazioni.',
                study.validation.map(observation)));
        }
        if (study.reuse) {
            const rows = study.reuse.rows;
            const historical = study.reuse.revision !== study.revision;
            const suspended = rows.every(row => row.status === 'suspended');
            const count = rows.filter(row => suspended ? row.prediction === null
                : row.prediction === row.expected && row.intermediate === row.expected_intermediate).length;
            const controls = rows.filter(row => row.empty === null && row.examples_only === null).length;
            const title = (suspended ? 'Astensioni' : 'Riuso') + ' · ' + count + '/' + rows.length;
            const restart = study.reuse.after_restart ? ' Prova dopo la riapertura di ALLMA.' : '';
            const detail = historical ? 'Prova precedente alla sospensione.' : controls + '/' + rows.length
                + ' astensioni nell’archivio vuoto e nella ricerca esatta degli esempi.' + restart;
            const panel = step(title, detail, rows.map(row => [
                describeInputs(row.values),
                (row.prediction === null ? 'Astensione' : 'Calcolato ' + row.prediction) + ' · Atteso ' + row.expected
            ]));
            panel.open = true;
            panels.push(panel);
        }
        if (study.review && study.review.confirmed.evidence) {
            const checked = study.review.confirmed;
            const title = checked.status === 'suspended' ? 'Controesempio verificato' : 'Nuovo riscontro';
            const panel = step(title, 'La prima segnalazione era in attesa di verifica. La verifica ha confrontato '
                + 'l’esito previsto ' + (checked.prediction?.total ?? 'assente') + ' con l’osservazione sintetica.',
                [observation(checked.evidence)]);
            panel.open = true;
            panels.push(panel);
        }
        if (study.comparison) panels.unshift(comparisonPanel(study.comparison));
        if (study.revalidation) {
            const review = study.revalidation;
            const count = review.cases.filter(row => row.correct).length;
            const panel = step('Riverifica di Orion · ' + count + '/' + review.cases.length,
                'Aster è stato verificato alla revisione ' + review.aster_revision + '.', review.cases.map(row => [
                    describeInputs(row.evidence.values), 'Atteso ' + row.evidence.total + ' · Previsto '
                        + (row.predicted?.total ?? 'assente') + (row.correct ? ' · Verificato' : ' · In conflitto')
                ]));
            panel.open = true;
            panels.unshift(panel);
            if (review.alternative) {
                const search = review.alternative;
                const confirmed = search.cases.filter(row => row.correct).length;
                const statuses = {
                    verified: 'Alternativa verificata', refuted: 'Alternativa smentita dalle nuove prove',
                    no_match: 'Nessuna alternativa compatibile', ambiguous: 'Più alternative compatibili',
                    not_independent: 'Mancano prove indipendenti'
                };
                const evidence = search.cases.map(row => [describeInputs(row.evidence.values),
                    'Atteso ' + row.evidence.total + ' · Previsto ' + (row.predicted?.total ?? 'assente')]);
                const alternative = step(statuses[search.status], search.hypotheses + ' condizioni considerate. '
                    + search.compatible.length + ' compatibili con le osservazioni iniziali.'
                    + (search.cases.length ? ' Nuove prove superate ' + confirmed + '/' + search.cases.length + '.' : ''),
                    evidence);
                alternative.open = true;
                panels.unshift(alternative);
                if (search.distinguishing?.length) {
                    const tests = search.distinguishing.map(test => [
                        'Saldo ' + test.values.initial + ' · Variazione condizionale ' + test.values.conditional_rate + '%',
                        'Totali previsti ' + test.predictions.map(prediction => prediction.total).join(' oppure ')
                            + '. ' + (test.evidence ? 'Osservato ' + test.evidence.total + ' · ' + test.before
                                + ' → ' + test.after + ' candidate.' : 'Riscontro verificato non disponibile.')
                    ]);
                    const distinction = step('Prove che distinguono le alternative',
                        search.compatible.length + ' candidate all’inizio · ' + search.remaining.length + ' alla fine.', tests);
                    distinction.open = true;
                    panels.unshift(distinction);
                }
            }
        }
        element('procedure-evidence').replaceChildren(...panels);
    }

    const procedureScenarios = {
        condition: 'changed_condition', conflict: 'conflicting_confirmation', ambiguous: 'ambiguous_condition',
        partial: 'ambiguous_partial', 'ambiguous-conflict': 'ambiguous_conflict'
    };

    function showProcedureControls() {
        const status = activeProcedure?.status;
        const composition = activeProcedure?.family === 'composition';
        const available = {verify: status === 'proposed', reuse: !composition && ['active', 'suspended'].includes(status),
            review: !composition && status === 'active', suspend_source: composition && status === 'active'};
        element('procedure-run').disabled = procedurePending;
        element('procedure-run-conditional').disabled = procedurePending;
        element('procedure-run-composition').disabled = procedurePending;
        element('procedure-correction').hidden = status !== 'blocked_dependency';
        element('procedure-revalidate-updated').disabled = procedurePending;
        element('procedure-revalidate-unchanged').disabled = procedurePending;
        for (const id of Object.keys(procedureScenarios)) {
            element('procedure-revalidate-' + id).disabled = procedurePending;
        }
        for (const button of procedureActions) {
            const visible = available[button.dataset.procedureAction];
            button.hidden = !visible;
            button.disabled = !visible || procedurePending;
        }
        procedureForm.hidden = status !== 'active';
        procedureForm.elements[0].disabled = procedurePending;
        const conditional = ['conditional', 'composition'].includes(activeProcedure?.family);
        element('procedure-conditional-label').hidden = !conditional;
        element('procedure-conditional-rate').hidden = !conditional;
        element('procedure-conditional-rate').disabled = !conditional;
    }

    window.receiveProcedureExperiment = ({study, error, application}) => {
        if (activeProcedure?.name !== study?.name) procedureForm.reset();
        activeProcedure = study ?? null;
        procedurePending = false;
        showProcedureControls();
        element('procedure-status').textContent = error || '';
        const applicationOutput = element('procedure-application');
        applicationOutput.textContent = '';
        if (application?.result) {
            const {intermediate, total} = application.result;
            applicationOutput.textContent = 'Dopo il primo passo ' + intermediate + '. Risultato finale ' + total + '.';
        } else if (application) {
            applicationOutput.textContent = application.status === 'inconsistent'
                ? 'Con questi valori un passaggio porta la quantità sotto zero.' : 'La procedura non è applicabile.';
        }
        const chatCommand = element('procedure-chat-command');
        const resumeInChat = study?.status === 'blocked_revalidation' && study.revalidation?.alternative?.status === 'ambiguous';
        chatCommand.hidden = study?.status !== 'active' && !resumeInChat;
        chatCommand.textContent = resumeInChat ? 'In chat puoi scrivere «Riprendi la verifica di ' + study.name + '».'
            : chatCommand.hidden ? '' : study.family === 'composition'
            ? 'Per richiamare Orion in chat, descrivi le operazioni in ordine e indica la condizione con la sua soglia.'
            : 'Nella chat puoi scrivere «Applica ' + study.name + ' a 100 unità, quota fissa 20, percentuale 15%'
                + (study.family === 'conditional' ? ', percentuale condizionale 5%' : '') + '».';
        element('procedure-study').hidden = !study;
        if (study) {
            element('procedure-name').textContent = study.name;
            const summaries = {
                proposed: 'Più procedure spiegano gli esempi. Serve una nuova osservazione.',
                suspended: 'Procedura sospesa dopo un controesempio verificato.',
                blocked_dependency: (study.source?.name ?? 'Aster') + ' non è più disponibile nella revisione necessaria. Orion è bloccato.',
                blocked_revalidation: 'Aster è stato corretto. Orion resta bloccato perché i nuovi riscontri non confermano la procedura.',
                verification_failed: 'Le osservazioni disponibili non identificano una procedura.'
            };
            element('procedure-summary').textContent = study.status === 'active'
                ? planText(study.plan) : summaries[study.status] || '';
            procedureEvidence(study);
        }
    };

    function procedureRequest(action, data = {}) {
        if (procedurePending || !window.allmaNativeStartup || !window.pyBridge?.postMessage) return;
        procedurePending = true;
        showProcedureControls();
        element('procedure-status').textContent = 'Verifica in corso…';
        send('experience_procedure_' + action, data);
    }

    element('procedure-run').addEventListener('click', () => procedureRequest('run'));
    element('procedure-run-conditional').addEventListener('click', () => procedureRequest('run_conditional'));
    element('procedure-run-composition').addEventListener('click', () => procedureRequest('run_composition'));
    element('procedure-revalidate-updated').addEventListener('click', () => procedureRequest('revalidate',
        {name: activeProcedure?.name, changed_outcomes: true}));
    element('procedure-revalidate-unchanged').addEventListener('click', () => procedureRequest('revalidate',
        {name: activeProcedure?.name, changed_outcomes: false}));
    for (const [button, scenario] of Object.entries(procedureScenarios)) {
        element('procedure-revalidate-' + button).addEventListener('click', () => procedureRequest('revalidate',
            {name: activeProcedure?.name, changed_outcomes: true, alternative_scenario: scenario}));
    }
    for (const button of procedureActions) {
        button.addEventListener('click', () => procedureRequest(button.dataset.procedureAction, {name: activeProcedure?.name}));
    }
    procedureForm.addEventListener('submit', event => {
        event.preventDefault();
        if (!procedureForm.reportValidity() || activeProcedure?.status !== 'active') return;
        const inputs = ['conditional', 'composition'].includes(activeProcedure.family) ? [...fields, 'conditional_rate'] : fields;
        const values = Object.fromEntries(inputs.map(key => [key, procedureForm.elements.namedItem(key).valueAsNumber]));
        procedureRequest('apply', {name: activeProcedure.name, values});
    });

    window.experienceLabUI = {
        enter: () => send('experience_lab_status'),
        chat: () => send('experience_dialogue_status'),
        procedure: () => send('experience_procedure_status')
    };
})();
