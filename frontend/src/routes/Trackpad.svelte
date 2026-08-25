<script lang="ts">
    /* Pavé tactile.
     *
     * Gestes : un doigt déplace, appui bref = clic gauche, deux doigts = clic
     * droit, glissement à deux doigts = défilement, écartement à deux doigts =
     * zoom, appui long puis glissement = déplacement avec le bouton maintenu.
     */
    import Icon from '../components/Icon.svelte';
    import Slider from '../components/Slider.svelte';
    import {
        move, click, buttonDown, buttonUp, scroll, scrollHorizontal,
        sideButton, keyDown, keyUp, inputReady,
    } from '../lib/input';
    import { prefs, savePref } from '../lib/state.svelte';
    import { tap } from '../lib/haptics';

    let pad = $state<HTMLDivElement>();
    // Les réglages sont repliés : ils occupaient un tiers de la hauteur pour des
    // valeurs qu'on ajuste une fois. Le pavé récupère la place.
    let settingsOpen = $state(false);
    let held = $state(false);      // bouton gauche maintenu (glisser-déposer)
    let live = $state(false);

    // Un doigt posé moins de 250 ms et déplacé de moins de 10 px est un clic, pas
    // un déplacement : sans ce seuil, le moindre tremblement annulait le clic.
    const TAP_MS = 250;
    const TAP_PX = 10;

    const pointers = new Map<number, { x: number; y: number }>();
    let startedAt = 0;
    let travelled = 0;
    let longPress: number | null = null;
    let scrollAcc = 0;
    let hscrollAcc = 0;

    // Double appui rapide = double clic. Ouvrir un dossier ou sélectionner un mot
    // demandait sinon de viser le bouton « clic gauche » deux fois de suite.
    const DOUBLE_MS = 300;
    let lastTapAt = 0;
    let pendingClick: number | null = null;

    // Zoom : on compare l'écartement des deux doigts à celui du geste précédent.
    let pinchStart = 0;
    let pinchAcc = 0;
    let gesture: 'none' | 'scroll' | 'pinch' = 'none';

    function spread() {
        const pts = [...pointers.values()];
        if (pts.length < 2) return 0;
        return Math.hypot(pts[0].x - pts[1].x, pts[0].y - pts[1].y);
    }

    function down(e: PointerEvent) {
        if (!pad) return;
        pad.setPointerCapture(e.pointerId);
        pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });

        if (pointers.size === 1) {
            startedAt = performance.now();
            travelled = 0;
            longPress = window.setTimeout(() => {
                held = true;
                buttonDown();
                tap(22);
            }, 520);
        } else {
            // Un second doigt annule l'appui long : c'est un geste à deux doigts.
            if (longPress !== null) { clearTimeout(longPress); longPress = null; }
            pinchStart = spread();
            pinchAcc = 0;
            gesture = 'none';
        }
    }

    function moved(e: PointerEvent) {
        const prev = pointers.get(e.pointerId);
        if (!prev) return;
        const dx = e.clientX - prev.x;
        const dy = e.clientY - prev.y;
        pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });

        if (pointers.size >= 2) {
            const now = spread();
            const spreadDelta = now - pinchStart;

            // Départager pincement et défilement une bonne fois : le geste s'engage
            // dans un sens et y reste, sinon un léger écartement en cours de
            // défilement ferait sauter le zoom de la page.
            if (gesture === 'none') {
                if (Math.abs(spreadDelta) > 26) gesture = 'pinch';
                else if (Math.abs(dy) + Math.abs(dx) > 4) gesture = 'scroll';
            }

            if (gesture === 'pinch') {
                pinchAcc += spreadDelta - pinchAcc;
                const steps = Math.trunc(pinchAcc / 45);
                if (steps !== 0) {
                    // Ctrl + molette : le zoom universel sous Windows.
                    keyDown('ctrl');
                    scroll(steps * 30);
                    keyUp('ctrl');
                    pinchStart = now;
                    pinchAcc = 0;
                }
                return;
            }

            // Défilement : on accumule pour n'envoyer qu'aux crans entiers, sinon
            // le PC reçoit une rafale de micro-défilements saccadés.
            scrollAcc += prefs.naturalScroll ? dy : -dy;
            hscrollAcc += dx;
            const step = 18;
            while (Math.abs(scrollAcc) >= step) {
                const dir = scrollAcc > 0 ? 1 : -1;
                scroll(dir * 30);
                scrollAcc -= dir * step;
            }
            while (Math.abs(hscrollAcc) >= step * 2) {
                const dir = hscrollAcc > 0 ? 1 : -1;
                scrollHorizontal(dir * 30);
                hscrollAcc -= dir * step * 2;
            }
            return;
        }

        travelled += Math.abs(dx) + Math.abs(dy);
        if (travelled > TAP_PX && longPress !== null) {
            clearTimeout(longPress);
            longPress = null;
        }

        const k = prefs.sensitivity;
        move(Math.round(dx * k), Math.round(dy * k), prefs.precise);
    }

    function up(e: PointerEvent) {
        const wasMulti = pointers.size >= 2;
        const wasGesture = gesture;
        pointers.delete(e.pointerId);
        try { pad?.releasePointerCapture(e.pointerId); } catch { /* déjà relâché */ }

        if (longPress !== null) { clearTimeout(longPress); longPress = null; }

        if (held && pointers.size === 0) {
            held = false;
            buttonUp();
            return;
        }
        if (pointers.size > 0) return;

        gesture = 'none';
        const quick = performance.now() - startedAt < TAP_MS && travelled < TAP_PX;
        // Un pincement se termine souvent vite : ce n'est pas un clic droit.
        if (quick && wasGesture === 'none') {
            tap();
            if (wasMulti) {
                click('right');
            } else {
                const now = performance.now();
                if (now - lastTapAt < DOUBLE_MS) {
                    // Le clic simple encore en attente est annulé : on n'en envoie
                    // pas trois pour un double appui.
                    if (pendingClick !== null) { clearTimeout(pendingClick); pendingClick = null; }
                    lastTapAt = 0;
                    click('left', true);
                } else {
                    lastTapAt = now;
                    // On attend de savoir si un second appui suit avant d'envoyer :
                    // sinon le PC reçoit clic puis double-clic, et sélectionne au
                    // lieu d'ouvrir.
                    pendingClick = window.setTimeout(() => {
                        pendingClick = null;
                        click('left');
                    }, DOUBLE_MS);
                }
            }
        }
        scrollAcc = 0;
        hscrollAcc = 0;
    }

    function toggleHold() {
        tap(22);
        held = !held;
        if (held) buttonDown(); else buttonUp();
    }

    $effect(() => {
        live = inputReady();
        const id = setInterval(() => (live = inputReady()), 1200);
        return () => clearInterval(id);
    });
</script>

<div class="wrap">
    <div class="pad" bind:this={pad} class:held
         role="application" aria-label="Pavé tactile" tabindex="-1"
         onpointerdown={down} onpointermove={moved}
         onpointerup={up} onpointercancel={up}>
        <div class="hint">
            <Icon name="pointer" size={26} />
            <p>
                Un doigt : déplacer &middot; Appui : clic &middot; Double : double-clic<br>
                Deux doigts : clic droit, défilement, zoom<br>
                Appui long : maintenir le bouton
            </p>
            <span class="link" class:on={live}>{live ? 'canal direct' : 'repli HTTP'}</span>
        </div>
    </div>

    <div class="buttons">
        <button class="mb" onpointerdown={() => { tap(); click('left'); }}>Clic gauche</button>
        <button class="mb mid" onpointerdown={() => { tap(); click('middle'); }} aria-label="Clic milieu">
            <Icon name="album" size={17} />
        </button>
        <button class="mb" onpointerdown={() => { tap(); click('right'); }}>Clic droit</button>
    </div>

    <div class="buttons">
        <button class="mb small" onpointerdown={() => { tap(); sideButton('back'); }}>
            <Icon name="left" size={15} /> Précédent
        </button>
        <button class="mb small" class:on={held} onclick={toggleHold}>
            <Icon name={held ? 'lock' : 'pointer'} size={15} />
            {held ? 'Relâcher' : 'Maintenir'}
        </button>
        <button class="mb small" onpointerdown={() => { tap(); sideButton('forward'); }}>
            Suivant <Icon name="right" size={15} />
        </button>
    </div>

    <button class="settings-toggle" onclick={() => { tap(); settingsOpen = !settingsOpen; }}>
        <Icon name="sliders" size={14} />
        Réglages · {prefs.sensitivity.toFixed(1)}× · {prefs.precise ? 'précis' : 'universel'}
        <Icon name={settingsOpen ? 'down' : 'up'} size={14} />
    </button>

    {#if settingsOpen}
    <div class="card">
        <div class="card-head">
            <span>Sensibilité</span>
            <b>{prefs.sensitivity.toFixed(1)}&times;</b>
        </div>
        <Slider value={(prefs.sensitivity - 0.5) / 2.5}
                oncommit={(f) => savePref('sensitivity', Math.round((0.5 + f * 2.5) * 10) / 10)} />

        <div class="modes">
            <button class:active={!prefs.precise} onclick={() => { tap(); savePref('precise', false); }}>
                Universel
            </button>
            <button class:active={prefs.precise} onclick={() => { tap(); savePref('precise', true); }}>
                Précis
            </button>
        </div>
        <p class="note">
            {#if prefs.precise}
                Le curseur parcourt exactement la distance du geste, sans
                l'accélération de Windows. <b>Les jeux ne le verront pas</b> : ils
                lisent les déplacements bruts du pilote, qu'un repositionnement ne
                produit pas.
            {:else}
                Déplacements bruts, vus par le bureau <b>comme par les jeux</b>.
                Windows y applique son accélération : un geste rapide parcourt plus
                de distance qu'un geste lent.
            {/if}
        </p>

        <label class="switch">
            <input type="checkbox" checked={prefs.naturalScroll}
                   onchange={(e) => savePref('naturalScroll', e.currentTarget.checked)}>
            <span>Défilement naturel</span>
        </label>
    </div>
    {/if}
</div>

<style>
    /* Hauteur fixée au conteneur : le pavé prend tout ce qui reste, et la page ne
       défile pas sous les doigts pendant qu'on l'utilise. */
    .wrap { display: flex; flex-direction: column; gap: 9px; height: 100%; }

    .pad {
        flex: 1 1 auto;
        /* Le pavé faisait à peine 190 px de haut, coincé entre les rangées de
           boutons et la carte de réglages : à peine de quoi traverser l'écran du
           PC en un geste. Il occupe désormais la moitié de la hauteur au minimum. */
        min-height: 48vh;
        border-radius: var(--r-lg);
        background: var(--bg-elev);
        border: 1px solid var(--line);
        display: flex; align-items: center; justify-content: center;
        /* Sans touch-action:none, iOS avale les mouvements pour faire défiler la
           page et le pavé ne reçoit jamais rien. */
        touch-action: none;
        user-select: none; -webkit-user-select: none;
    }
    .pad.held { border-color: var(--accent-line); background: var(--accent-soft); }

    .hint { font-family: var(--mono);
        text-align: center; color: var(--text-faint);
        display: grid; justify-items: center; gap: 10px;
        pointer-events: none;
    }
    .hint p { font-size: 11.5px; line-height: 1.65; }

    .link {
        font-size: 10px; letter-spacing: 0.4px; text-transform: uppercase;
        padding: 3px 9px; border-radius: var(--r-sm);
        border: 1px solid var(--line);
    }
    .link.on { color: var(--ok); border-color: rgba(52, 209, 126, 0.4); }

    .buttons { display: flex; gap: 8px; }

    .mb {
        flex: 1; padding: 15px 8px;
        border-radius: var(--r);
        background: var(--bg-elev); border: 1px solid var(--line);
        font-size: 13px; font-weight: 600;
        display: flex; align-items: center; justify-content: center; gap: 6px;
    }
    .mb:active { background: var(--bg-press); }
    .mb.mid { flex: 0 0 58px; color: var(--text-dim); }
    .mb.small { padding: 11px 6px; font-size: 11.5px; color: var(--text-dim); }
    .mb.small.on {
        background: var(--accent-soft); border-color: var(--accent-line); color: var(--accent);
    }

    .settings-toggle {
        display: flex; align-items: center; justify-content: center; gap: 8px;
        padding: 9px; border-radius: var(--r-sm);
        background: none; border: 1px solid var(--line-soft);
        font-size: 11.5px; font-weight: 550; color: var(--text-faint);
    }

    .card {
        background: var(--bg-elev); border: 1px solid var(--line);
        border-radius: var(--r); padding: 12px 14px 10px;
    }
    .card-head { font-family: var(--mono);
        display: flex; justify-content: space-between; align-items: baseline;
        font-size: 12.5px; color: var(--text-dim);
    }
    .card-head b { color: var(--text); font-variant-numeric: tabular-nums; }

    .modes { display: flex; gap: 7px; margin-top: 6px; }
    .modes button { font-family: var(--mono); letter-spacing: 0.04em;
        flex: 1; padding: 8px 4px; border-radius: var(--r-sm);
        background: var(--bg-elev-2); border: 1px solid var(--line);
        color: var(--text-dim); font-size: 12px; font-weight: 600;
    }
    .modes button.active {
        background: var(--accent-soft); border-color: var(--accent-line); color: var(--accent);
    }

    .note { font-family: var(--mono); font-size: 10.5px; color: var(--text-faint); line-height: 1.6; margin: 9px 0 11px; }
    .note b { color: var(--text-dim); }

    .switch { display: flex; align-items: center; gap: 9px; font-size: 12.5px; color: var(--text-dim); }
    .switch input { width: auto; accent-color: var(--accent); }
</style>
