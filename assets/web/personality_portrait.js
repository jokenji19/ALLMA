/* Offline portrait animation. Nothing here changes the personality profile. */
(() => {
    'use strict';

    const size = 512;
    const canvas = document.getElementById('personality-portrait-live');
    const reduced = matchMedia('(prefers-reduced-motion: reduce)');
    let atlas;
    let loaded;
    let displayed = false;
    let visible = false;
    let wardrobe = {outfit: 'charcoal', accent: 'amber', motion: true};
    let mode;
    let frame;
    let blinkTimer;
    let breathing;

    function loadAtlas() {
        if (!loaded) {
            loaded = new Promise((resolve, reject) => {
                atlas = new Image();
                atlas.onload = () => atlas.naturalWidth === size * 3 && atlas.naturalHeight === size * 2
                    ? resolve() : reject(new Error('Unexpected portrait dimensions'));
                atlas.onerror = reject;
                atlas.src = document.getElementById('personality-portrait-media').content.querySelector('img').getAttribute('src');
            });
        }
        return loaded;
    }

    function draw(target, outfit, pose, blink = 0) {
        const context = target.getContext('2d');
        if (!context) return;
        const row = outfit === 'ivory' ? size : 0;
        const column = pose === 'exploration' ? size * 2 : 0;
        context.clearRect(0, 0, size, size);
        context.drawImage(atlas, column, row, size, size, 0, 0, size, size);
        if (blink) {
            context.save();
            context.beginPath();
            context.ellipse(265, 185, 82, 32, 0, 0, Math.PI * 2);
            context.clip();
            context.globalAlpha = blink;
            context.drawImage(atlas, size + 183, row + 150, 165, 69, 183, 150, 165, 69);
            context.restore();
        }
    }

    function canMove() {
        return displayed && visible && !document.hidden && wardrobe.motion && !reduced.matches;
    }

    function scheduleBlink() {
        clearTimeout(blinkTimer);
        if (!canMove()) return;
        blinkTimer = setTimeout(() => {
            const start = performance.now();
            function step(now) {
                if (!canMove()) return;
                const progress = Math.min(1, (now - start) / 172);
                draw(canvas, wardrobe.outfit, mode, Math.sin(Math.PI * progress));
                if (progress < 1) frame = requestAnimationFrame(step);
                else scheduleBlink();
            }
            frame = requestAnimationFrame(step);
        }, 3400 + Math.random() * 2400);
    }

    function pause() {
        clearTimeout(blinkTimer);
        cancelAnimationFrame(frame);
        breathing?.cancel();
        breathing = null;
        if (atlas?.naturalWidth === size * 3) draw(canvas, wardrobe.outfit, mode);
    }

    function syncMotion() {
        if (!canMove()) {
            pause();
            return;
        }
        if (!breathing) {
            breathing = canvas.animate([
                {transform: 'scale(1.035) translateY(.32%)'},
                {transform: 'scale(1.049) translateY(-.36%)'},
                {transform: 'scale(1.035) translateY(.32%)'}
            ], {duration: 4800, iterations: Infinity, easing: 'ease-in-out'});
            scheduleBlink();
        }
    }

    function show(appearance, pose) {
        wardrobe = appearance || {outfit: 'charcoal', accent: 'amber', motion: true};
        mode = pose;
        displayed = true;
        canvas.style.rotate = mode === 'care' ? '-.75deg' : '0deg';
        loadAtlas().then(() => {
            if (!displayed) return;
            draw(canvas, wardrobe.outfit, mode);
            syncMotion();
        }).catch(() => {
            if (displayed) {
                canvas.hidden = true;
                document.getElementById('identity-3d-status').textContent = 'Ritratto non disponibile.';
            }
        });
    }

    function showCheckpoint(target, outfit, pose) {
        loadAtlas().then(() => {
            if (target.isConnected) draw(target, outfit, pose);
        }).catch(() => { target.hidden = true; });
    }

    const observer = new IntersectionObserver(([entry]) => {
        visible = entry.isIntersecting;
        if (atlas?.naturalWidth === size * 3) syncMotion();
    });
    observer.observe(canvas);
    document.addEventListener('visibilitychange', syncMotion);
    reduced.addEventListener('change', syncMotion);

    window.personalityPortrait = {
        show, showCheckpoint,
        close() {
            displayed = false;
            pause();
        }
    };
})();
