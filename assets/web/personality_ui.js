(() => {
    'use strict';

    const element = name => document.getElementById('personality-' + name);
    let sequence = 0;
    let pending = null;
    let timer;
    let profile;
    let timeline = [];
    let compare = false;
    let appearancePending = null;
    let appearanceTimer;
    const original = {outfit: 'charcoal', accent: 'amber', motion: true};
    const dateFormat = new Intl.DateTimeFormat('it-IT', {dateStyle: 'short', timeStyle: 'short'});
    const isPortrait = route => route === 'personality' || route === 'personality/preview';

    function enter(route) {
        const portrait = isPortrait(route);
        const panel = document.getElementById('panel-personality');
        panel.classList.toggle('personality-fullscreen', portrait);
        element('identity').hidden = !portrait;
        element('details').hidden = portrait;
        element('open-options').hidden = route !== 'personality';
        panel.querySelectorAll('[data-personality-page]').forEach(page => {
            page.hidden = route !== 'personality/' + page.dataset.personalityPage;
        });
        if (portrait) {
            window.identity3d.setPreview(route === 'personality/preview');
            if (profile) window.identity3d.show(profile.mode, profile.wardrobe);
            else if (pending === null) document.getElementById('identity-3d-status').textContent = 'Caricamento del ritratto…';
        } else {
            window.identity3d.close();
        }
        if (!profile && pending === null) refresh();
    }

    function finish(message) {
        clearTimeout(timer);
        pending = null;
        element('refresh').disabled = false;
        element('status').textContent = message;
    }

    function unavailable() {
        finish('Impossibile leggere l’evoluzione di ALLMA. Riprova con Aggiorna.');
        if (isPortrait(window.appNav.current)) window.identity3d.show('neutral', original);
    }

    function refresh() {
        if (appearancePending !== null) return;
        clearTimeout(timer);
        if (!window.pyBridge) {
            unavailable();
            return;
        }
        pending = ++sequence;
        element('refresh').disabled = true;
        element('status').textContent = 'Lettura dell’evoluzione…';
        timer = setTimeout(unavailable, 10000);
        try {
            window.pyBridge.postMessage(JSON.stringify({type: 'action', action: 'personality_snapshot', request: pending}));
        } catch (_) {
            unavailable();
        }
    }

    function signalRow(signal) {
        const row = document.createElement('li');
        const label = document.createElement('strong');
        label.textContent = signal.label;
        const stage = document.createElement('span');
        stage.className = 'personality-stage';
        const integrated = signal.stage === 'integrated';
        stage.dataset.integrated = String(integrated);
        stage.textContent = integrated ? 'Consolidata' : 'In osservazione';
        const detail = document.createElement('p');
        if (signal.context) {
            detail.textContent = `Riscontri ${signal.context} · ${signal.positive} positivi, ${signal.negative} negativi`;
        } else {
            const count = signal.observations;
            detail.textContent = count === 1 ? '1 richiesta registrata' : `${count} richieste distinte registrate`;
        }
        if (signal.overridden) detail.textContent += ' · Si applica la tua preferenza esplicita';
        row.append(label, stage, detail);
        return row;
    }

    function renderList(name, rows) {
        element(name).replaceChildren(...rows);
        element(name).hidden = rows.length === 0;
        element(name + '-empty').hidden = rows.length > 0;
    }

    function updateAppearance() {
        const choice = profile?.wardrobe;
        element('appearance').hidden = !choice;
        if (!choice) return;
        element('outfit').value = choice.outfit;
        element('accent').value = choice.accent;
        element('motion').checked = choice.motion;
        const saving = appearancePending !== null;
        element('appearance-controls').querySelectorAll('select,input').forEach(control => { control.disabled = saving; });
        element('appearance-reset').disabled = saving || Object.keys(original).every(key => choice[key] === original[key]);
        element('refresh').disabled = saving;
    }

    function finishAppearance(message) {
        clearTimeout(appearanceTimer);
        appearancePending = null;
        element('appearance-status').textContent = message;
        updateAppearance();
    }

    function saveAppearance(choice) {
        if (!profile?.wardrobe || appearancePending !== null) return;
        appearancePending = ++sequence;
        element('appearance-status').textContent = 'Salvataggio…';
        element('appearance-controls').querySelectorAll('select,input,button').forEach(control => { control.disabled = true; });
        element('refresh').disabled = true;
        const failed = () => finishAppearance('Salvataggio da verificare. Premi Aggiorna per rileggere l’aspetto.');
        appearanceTimer = setTimeout(failed, 9000);
        try {
            window.pyBridge.postMessage(JSON.stringify({type: 'action', action: 'personality_wardrobe', request: appearancePending, choice}));
        } catch (_) {
            failed();
        }
    }

    window.receivePersonalityWardrobe = payload => {
        if (!profile || appearancePending === null || payload?.request !== appearancePending) return;
        if (payload.status !== 'ok') {
            finishAppearance('Impossibile salvare l’aspetto.');
            return;
        }
        profile.wardrobe = payload.wardrobe;
        window.identity3d.setProfile(profile.mode, profile.wardrobe);
        renderTimeline();
        finishAppearance('Aspetto salvato.');
    };

    function option(label, index) {
        const entry = document.createElement('option');
        entry.textContent = label;
        entry.value = index;
        return entry;
    }

    function dateLabel(entry) {
        return dateFormat.format(entry.at * 1000);
    }

    function timelineOptions() {
        return [
            option('Stato attuale', timeline.length),
            ...timeline.map((entry, index) => option(dateLabel(entry) + ' · ' + entry.causes.join(', '), index)).reverse(),
        ];
    }

    function checkpointCard(index) {
        const entry = index === timeline.length ? profile : timeline[index];
        const card = document.createElement('section');
        card.className = 'personality-checkpoint';
        const heading = document.createElement('h3');
        heading.textContent = entry === profile ? 'Stato attuale' : dateLabel(entry);
        const cause = document.createElement('p');
        cause.textContent = entry.causes?.join(' · ') || '';
        const values = document.createElement('ul');
        const labels = entry.preferences.map(value => 'Preferenza · ' + value);
        for (const signal of entry.signals) {
            const stage = signal.stage === 'integrated' ? 'Consolidata' : 'In osservazione';
            const detail = [signal.label, stage, signal.context, signal.overridden ? 'Preferenza esplicita prioritaria' : null];
            labels.push(detail.filter(Boolean).join(' · '));
        }
        if (entry.disposition) labels.push(entry.disposition);
        if (!labels.length) labels.push('Nessuna tendenza documentata in questa tappa.');
        for (const label of labels) {
            const item = document.createElement('li');
            item.textContent = label;
            values.append(item);
        }
        const portrait = document.createElement('canvas');
        portrait.width = portrait.height = 512;
        portrait.setAttribute('role', 'img');
        portrait.setAttribute('aria-label', 'Ritratto illustrativo di ALLMA · ' + heading.textContent);
        card.append(portrait, heading);
        if (cause.textContent) card.append(cause);
        card.append(values);
        window.personalityPortrait.showCheckpoint(portrait, profile.wardrobe?.outfit, entry.mode);
        return card;
    }

    function renderTimeline(changedDate = false) {
        const date = element('timeline-date');
        const other = element('timeline-other');
        const selected = Number(date.value);
        if (changedDate && Number(other.value) === selected) {
            other.value = selected > 0 ? selected - 1 : timeline.length;
        }
        for (const item of other.options) item.disabled = Number(item.value) === selected;
        element('timeline-compare').setAttribute('aria-pressed', String(compare));
        element('timeline-compare').textContent = compare ? 'Chiudi confronto' : 'Confronta';
        element('timeline-other-label').hidden = !compare;
        const cards = element('timeline-cards');
        const indices = compare ? [selected, Number(other.value)].sort((a, b) => a - b)
            : selected < timeline.length ? [selected] : [];
        cards.replaceChildren(...indices.map(checkpointCard));
        cards.hidden = !indices.length;
        element('timeline-caption').hidden = !indices.length;
    }

    function updateTimeline(entries) {
        timeline = entries.slice().sort((first, second) => first.at - second.at);
        compare = false;
        element('timeline-controls').hidden = timeline.length === 0;
        element('timeline-empty').hidden = timeline.length > 0;
        element('timeline-date').replaceChildren(...timelineOptions());
        element('timeline-other').replaceChildren(...timelineOptions());
        element('timeline-other').value = Math.max(0, timeline.length - 1);
        renderTimeline();
        element('timeline').hidden = false;
    }

    window.receivePersonalitySnapshot = payload => {
        if (pending === null || payload?.request !== pending) return;
        if (payload.status !== 'ok') {
            unavailable();
            return;
        }
        const {identity, preferences, signals, disposition} = payload;
        profile = payload;
        element('name').textContent = identity.name;
        element('meaning').textContent = identity.meaning;
        element('preferences-count').textContent = preferences.length;
        const integrated = signals.filter(signal => signal.stage === 'integrated').length;
        element('observed-count').textContent = signals.length - integrated;
        element('integrated-count').textContent = integrated;
        renderList('preferences', preferences.map(value => {
            const item = document.createElement('li');
            item.textContent = value;
            return item;
        }));
        renderList('signals', signals.map(signalRow));
        element('disposition').textContent = disposition || '';
        element('disposition').hidden = !disposition;
        element('development').hidden = false;
        element('appearance-status').textContent = '';
        updateAppearance();
        updateTimeline(payload.timeline || []);
        if (isPortrait(window.appNav.current)) window.identity3d.show(payload.mode, payload.wardrobe);
        finish('');
    };

    const appearanceChanged = () => saveAppearance({
        outfit: element('outfit').value,
        accent: element('accent').value,
        motion: element('motion').checked,
    });
    for (const name of ['outfit', 'accent', 'motion']) element(name).addEventListener('change', appearanceChanged);
    element('appearance-reset').addEventListener('click', () => saveAppearance(original));
    element('timeline-date').addEventListener('change', () => renderTimeline(true));
    element('timeline-other').addEventListener('change', () => renderTimeline());
    element('timeline-compare').addEventListener('click', () => { compare = !compare; renderTimeline(); });
    element('refresh').addEventListener('click', refresh);
    document.addEventListener('allma:screen', event => {
        if (!event.detail.previous.startsWith('personality') || event.detail.route.startsWith('personality')) return;
        clearTimeout(appearanceTimer);
        appearancePending = null;
        profile = null;
        finish('');
        window.identity3d.close();
    });
    window.personalityUI = {enter};
})();
