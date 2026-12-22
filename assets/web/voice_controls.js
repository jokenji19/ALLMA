/* Native language inventory and optional offline voices; never contains transcripts. */
window.voiceControls = (() => {
    let latest = {};
    const el = id => document.getElementById(id);
    function send(action, fields = {}) {
        if (window.pyBridge) window.pyBridge.postMessage(JSON.stringify({ type: 'action', action, ...fields }));
    }
    function render(status) {
        latest = status || {};
        const language = el('voice-language'), voice = el('voice-speaker');
        if (!language || !voice) return;
        const options = latest.options || {}, pack = latest.voice_pack || {}, supertonic = latest.supertonic_pack || {};
        language.value = options.language || 'it-IT';
        const requiredPacks = {if_sara: pack, im_nicola: pack, supertonic_3: supertonic};
        for (const option of voice.options) {
            if (requiredPacks[option.value]) option.disabled = !requiredPacks[option.value].ready;
        }
        voice.value = options.voice || 'android';
        language.disabled = voice.disabled = !!latest.voice_busy;
        el('voice-preview').disabled = !!latest.voice_busy;
        el('voice-service-fallback').checked = options.allow_service_fallback === true;
        el('voice-service-fallback').disabled = !!latest.voice_busy;
        el('voice-continuous').checked = options.continuous === true;
        el('voice-continuous').disabled = !!latest.voice_busy;
        el('voice-rate').value = String(options.rate ?? 1);
        el('voice-rate').disabled = !!latest.voice_busy;
        rateLabel();
        const names = {if_sara: 'Sara', im_nicola: 'Nicola', supertonic_3: 'Supertonic 3', automatic: 'Automatica', android: 'Android'};
        el('voice-preferences-summary').textContent = `${language.selectedOptions[0]?.textContent.split(' · ')[0] || 'Lingua'} · ${names[voice.value] || 'Automatica'}`;
        const support = latest.language_support || {};
        const installed = support.installed || [];
        el('voice-language-support').textContent = support.checked
            ? (installed.length ? `Lingue locali installate: ${installed.join(', ')}. L’automatismo dipende dal servizio Android.` : 'Android non ha indicato lingue locali installate. Puoi scegliere la lingua e installarne i dati nelle impostazioni Android.')
            : 'La disponibilità delle lingue viene verificata all’avvio del microfono. Se Android non la comunica, ALLMA segnala eventuali dati mancanti.';
        const button = el('voice-pack-download');
        button.hidden = !!pack.ready;
        button.disabled = !!pack.busy;
        button.textContent = pack.busy ? `Download ${pack.progress || 0}%` : 'Scarica voci naturali · 132 MB';
        el('voice-pack-status').textContent = pack.error || (pack.ready
            ? 'Sara e Nicola pronte per l’italiano.'
            : pack.busy ? 'Download e verifica del pacchetto. Puoi continuare a usare la voce Android.'
                : 'Le voci naturali sono opzionali. Servono 700 MB liberi per prepararle; audio e testi restano sul telefono.');
        const supertonicButton = el('supertonic-pack-download');
        supertonicButton.hidden = !!supertonic.ready;
        supertonicButton.disabled = !!supertonic.busy;
        supertonicButton.textContent = supertonic.busy ? `Download ${supertonic.progress || 0}%` : 'Scarica Supertonic 3 · 129 MB';
        el('supertonic-pack-status').textContent = supertonic.error || (supertonic.ready
            ? 'Supertonic 3 pronta. Per le lingue non supportate viene usata la voce Android.'
            : supertonic.busy ? 'Download e verifica di Supertonic 3.'
                : 'Voce multilingue offline. Servono 700 MB liberi per prepararla.');
    }
    function save() {
        send('set_voice_options', { language: el('voice-language').value, voice: el('voice-speaker').value,
            rate: Number(el('voice-rate').value), continuous: el('voice-continuous').checked,
            allow_service_fallback: el('voice-service-fallback').checked });
    }
    function rateLabel() {
        el('voice-rate-value').textContent = `${Number(el('voice-rate').value).toFixed(2).replace('.', ',')}×`;
    }

    document.addEventListener('DOMContentLoaded', () => {
        const settings = el('voice-preferences-dialog');
        el('voice-settings-open').addEventListener('click', () => {
            send('get_voice_options');
            settings.showModal();
        });
        el('voice-settings-close').addEventListener('click', () => settings.close());
        const shortcut = el('voice-mode-btn');
        const slot = el('chat-voice-slot');
        const surface = el('voice-overlay');
        const chat = el('view-chat');
        let hold, origin, held = false;
        function cancelHold() {
            clearTimeout(hold);
            origin = null;
        }
        function openInline() {
            if (chatBusy || window.appNav?.current !== 'chat' || surface.hasAttribute('data-embedded')) return;
            document.activeElement?.blur();
            slot.append(surface);
            slot.hidden = false;
            surface.hidden = false;
            surface.classList.remove('hidden');
            surface.setAttribute('data-embedded', '');
            chat.setAttribute('data-voice-inline', '');
            window.enterVoiceScreen();
            el('voice-mic-btn').focus({preventScroll:true});
        }
        window.closeInlineVoice = () => {
            if (!surface.hasAttribute('data-embedded')) return false;
            window.leaveVoiceScreen();
            surface.removeAttribute('data-embedded');
            chat.removeAttribute('data-voice-inline');
            el('voice-home').after(surface);
            surface.hidden = true;
            surface.classList.add('hidden');
            slot.hidden = true;
            if (!shortcut.hidden) shortcut.focus({preventScroll:true});
            return true;
        };
        shortcut.addEventListener('pointerdown', event => {
            if (!event.isPrimary || event.button !== 0) return;
            cancelHold();
            held = false;
            origin = [event.clientX, event.clientY];
            hold = setTimeout(() => {
                held = true;
                openInline();
            }, 440);
        });
        shortcut.addEventListener('pointermove', event => {
            if (origin && Math.hypot(event.clientX-origin[0], event.clientY-origin[1]) > 12) cancelHold();
        });
        for (const name of ['pointerup', 'pointercancel', 'pointerleave']) shortcut.addEventListener(name, cancelHold);
        shortcut.addEventListener('contextmenu', event => event.preventDefault());
        shortcut.addEventListener('keydown', event => {
            if (event.key === 'Enter' && event.shiftKey) {
                event.preventDefault();
                openInline();
            }
        });
        shortcut.addEventListener('click', () => {
            if (!held) window.openVoiceMode();
            held = false;
        });
    });
    return { render, save, rateLabel, preview: () => send('preview_voice'), download: (pack = 'kokoro') => send('download_voice_pack', { pack }) };
})();
