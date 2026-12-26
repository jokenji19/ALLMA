(() => {
    'use strict';
    const el = (id) => document.getElementById(id);
    const dialog = el('workflow-dialog');
    const sections = {media: 'Immagini', direct: 'Diretta', work: 'Percorsi'};
    const states = {raccolta: 'In raccolta', pronto: 'Da confermare', approvato: 'Salvataggio confermato', sospeso: 'In pausa', completato: 'Completato'};
    const sources = {schermo: 'Schermo condiviso', fotocamera: 'Fotocamera', galleria: 'Galleria', documento: 'PDF · prima pagina', utente: 'Nota', chat: 'Chat', voce: 'Voce'};
    let timer, awaiting, busy = false, current, observation, approval;
    let projection = 'idle', linked = null, proposal = null;

    function action(name, data = {}) {
        if (window._nativeUpdateReply?.reserved || !window.pyBridge) return;
        window.pyBridge.postMessage(JSON.stringify({type: 'action', action: name, ...data}));
    }

    function open(view) {
        if (view === 'media' && (chatBusy || photoStatus === 'busy' || photoToken)) return;
        dialog.dataset.view = view;
        el('workflow-title').textContent = sections[view];
        Object.keys(sections).forEach(key => { el('workflow-' + key).hidden = key !== view; });
        el('workflow-notice').hidden = true;
        if (!dialog.open) dialog.showModal();
        dialog.scrollTop = 0;
        clearInterval(timer);
        if (view === 'work') action('workflow_open');
        if (view === 'direct') {
            action('direct_status');
            timer = setInterval(() => { if (!document.hidden && dialog.open) action('direct_status'); }, 1000);
        }
        renderButtons();
    }

    function renderProjection() {
        const active = projection === 'active' || projection === 'starting';
        el('composer-direct').dataset.active = String(active);
        el('composer-direct').querySelector('.direct-indicator').hidden = !active;
        el('composer-direct').setAttribute('aria-label', active ? 'Diretta attiva' : 'Diretta');
        el('workflow-direct-status').dataset.state = projection;
        el('workflow-direct-label').textContent = ({active: 'Condivisione attiva', starting: 'Connessione', unavailable: 'Non disponibile', unsupported: 'Richiede Android 14'})[projection] || 'Schermo';
        el('direct-start').hidden = active;
        el('direct-stop').hidden = !active;
        el('direct-frame').hidden = projection !== 'active';
        el('direct-frame').disabled = !!photoToken || chatBusy || photoStatus === 'busy';
        el('direct-start').disabled = projection === 'unsupported';
        el('workflow-projection').textContent = ({active: 'Aggiungi alla chat il fotogramma della finestra condivisa.',
            starting: 'Apri la finestra scelta, poi torna in ALLMA.', unavailable: 'Riprova ad avviare la condivisione.',
            unsupported: 'Aggiorna Android per condividere una singola app.'})[projection]
            || 'Scegli una finestra da mostrare ad ALLMA.';
    }

    function renderButtons() {
        if (dialog.dataset.view === 'direct') renderProjection();
        if (dialog.dataset.view !== 'work') return;
        const state = current?.status;
        const collecting = state === 'raccolta' || state === 'pronto';
        el('workflow-note').hidden = !collecting;
        el('workflow-approval').hidden = !['pronto', 'approvato', 'completato'].includes(state);
        el('workflow-export').hidden = state !== 'pronto' || !!proposal;
        el('workflow-view').hidden = state !== 'completato';
        el('workflow-share').hidden = state !== 'completato';
        el('workflow-link').hidden = !collecting && state !== 'completato';
        el('workflow-link').textContent = linked ? 'Scollega dalla chat' : 'Usa in chat e voce';
        el('workflow-tip').hidden = !linked || !collecting;
        el('workflow-change').hidden = !proposal;
        el('workflow-change-text').textContent = proposal?.description || '';
        el('workflow-pause').hidden = !collecting;
        el('workflow-resume').hidden = state !== 'sospeso';
        el('workflow-keep').hidden = !observation || !collecting;
        el('workflow-observation').hidden = !observation || !collecting;
        el('workflow-observation').textContent = observation ? `Ultima osservazione · ${sources[observation.source]}` : '';
        el('workflow-work').setAttribute('aria-busy', String(busy));
        for (const control of el('workflow-work').querySelectorAll('button, select')) control.disabled = busy;
    }

    function renderWork(payload) {
        const previous = current;
        current = payload.current;
        approval = payload.approval;
        el('workflow-detail').hidden = !current;
        el('workflow-list').hidden = !payload.works.length;
        el('workflow-list-label').hidden = !payload.works.length;
        el('workflow-list').replaceChildren(...payload.works.map(work => new Option(work.title, work.id)));
        if (!current) {
            el('workflow-new').open = true;
            return;
        }
        el('workflow-list').value = current.id;
        el('workflow-status').textContent = `${states[current.status]} · ${current.items.length} ${current.items.length === 1 ? 'osservazione' : 'osservazioni'}`;
        const phase = ({pronto: 1, approvato: 2, completato: 2})[current.status] ?? 0;
        document.querySelectorAll('.workflow-steps li').forEach((step, index) => {
            step.dataset.phase = index < phase || current.status === 'completato' ? 'done' : index === phase ? 'current' : 'next';
            if (index === phase) step.setAttribute('aria-current', 'step');
            else step.removeAttribute('aria-current');
        });
        const items = current.items.map(row => {
            const item = document.createElement('li');
            const title = document.createElement('strong');
            title.textContent = sources[row.source];
            const text = document.createElement('p');
            text.textContent = row.text;
            item.append(title, text);
            if (row.amount) item.append(document.createTextNode(`Importo confermato · ${row.amount}`));
            return item;
        });
        el('workflow-items').replaceChildren(...items);
        el('workflow-notes').hidden = !items.length;
        el('workflow-preview').textContent = payload.preview || '';
        const saved = current.status === 'completato';
        el('workflow-approval').dataset.state = current.status;
        el('workflow-approval-title').textContent = saved ? 'Riepilogo salvato' : current.status === 'approvato' ? 'Salvataggio in corso' : 'Riepilogo da confermare';
        el('workflow-approval-text').hidden = current.status !== 'pronto';
        if (previous?.id !== current.id || previous?.status !== current.status || !saved) {
            el('workflow-preview').hidden = saved || !payload.preview;
            el('workflow-view').setAttribute('aria-expanded', 'false');
        }
    }

    window.workflowState = (payload) => {
        if ('approvalCount' in payload) {
            const count = el('workflow-count');
            count.hidden = !payload.approvalCount;
            count.textContent = payload.approvalCount > 99 ? '99+' : String(payload.approvalCount);
            el('composer-work').setAttribute('aria-label', payload.approvalCount ? `Percorsi, ${payload.approvalCount} da confermare` : 'Percorsi');
        }
        if ('busy' in payload) {
            busy = payload.busy;
            if (!busy && awaiting && ('notice' in payload)) {
                if ('current' in payload) {
                    if (awaiting === 'create') {
                        el('workflow-name').value = '';
                        el('workflow-new').open = false;
                    }
                    if (awaiting === 'note') el('workflow-note-text').value = '';
                    if (awaiting !== 'create') el('workflow-amount').value = '';
                }
                awaiting = null;
            }
        }
        if ('projection' in payload) {
            projection = payload.projection;
            renderProjection();
        }
        if ('linked' in payload) linked = payload.linked;
        if ('proposal' in payload) proposal = payload.proposal;
        if ('linked' in payload || 'proposal' in payload) {
            for (const chip of document.querySelectorAll('.work-link')) {
                chip.hidden = !linked;
                chip.textContent = linked ? (proposal ? 'Conferma modifica · ' : 'Percorso · ') + linked : '';
            }
        }
        if ('observation' in payload) observation = payload.observation;
        if ('notice' in payload) {
            el('workflow-notice').textContent = payload.notice;
            el('workflow-notice').hidden = !payload.notice;
        }
        if ('current' in payload) renderWork(payload);
        if (dialog.open) renderButtons();
    };

    document.querySelectorAll('[data-workflow-open]').forEach(button => button.addEventListener('click', () => open(button.dataset.workflowOpen)));
    el('workflow-link').addEventListener('click', () => {
        if (current) action(linked ? 'workflow_unlink' : 'workflow_link', {id: current.id});
    });
    for (const command of ['apply', 'discard']) {
        el('workflow-' + command).addEventListener('click', () => {
            if (proposal) action('workflow_' + command, {token: proposal.token});
        });
    }
    el('workflow-close').addEventListener('click', () => dialog.close());
    dialog.addEventListener('close', () => clearInterval(timer));
    document.addEventListener('visibilitychange', () => {
        if (!document.hidden && projection !== 'idle') action('direct_status');
    });
    dialog.querySelectorAll('[data-workflow-photo]').forEach(button => button.addEventListener('click', () => {
        if (chatBusy || photoStatus === 'busy' || photoToken) {
            window.workflowState({notice: 'Completa il turno o rimuovi l’immagine già allegata.'});
            return;
        }
        dialog.close();
        photoAction(button.dataset.workflowPhoto);
    }));
    dialog.querySelectorAll('[data-workflow-action]').forEach(button => button.addEventListener('click', () => action(button.dataset.workflowAction)));
    el('workflow-create').addEventListener('submit', event => {
        event.preventDefault();
        awaiting = 'create';
        action('workflow_create', {title: el('workflow-name').value});
    });
    el('workflow-list').addEventListener('change', event => action('workflow_select', {id: event.target.value}));
    el('workflow-note').addEventListener('submit', event => {
        event.preventDefault();
        const text = el('workflow-note-text').value.trim();
        if (!text) return;
        awaiting = 'note';
        action('workflow_note', {text, amount: el('workflow-amount').value, event: crypto.randomUUID()});
    });
    el('workflow-keep').addEventListener('click', () => {
        if (!observation) return;
        awaiting = 'keep';
        action('workflow_keep', {event: observation.event, amount: el('workflow-amount').value});
    });
    el('workflow-export').addEventListener('click', () => {
        if (current?.status === 'pronto' && approval) action('workflow_export', {id: current.id, revision: current.revision, approval});
    });
    el('workflow-view').addEventListener('click', () => {
        const preview = el('workflow-preview');
        preview.hidden = !preview.hidden;
        el('workflow-view').setAttribute('aria-expanded', String(!preview.hidden));
    });
    el('workflow-share').addEventListener('click', () => {
        if (current?.status === 'completato') action('workflow_share', {id: current.id});
    });
})();
