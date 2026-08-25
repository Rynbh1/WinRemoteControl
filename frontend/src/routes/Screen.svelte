<script lang="ts">
    /* Recopie d'écran.
     *
     * Le flux fonctionne en mode « tirage » : le serveur envoie une image, le
     * client redemande la suivante. La cadence s'ajuste donc d'elle-même au réseau
     * et au téléphone, sans jamais accumuler de retard — contrairement à un envoi
     * en continu où les images s'entassent quand la liaison faiblit.
     */
    import Icon from '../components/Icon.svelte';
    import { api, reportError } from '../lib/api';
    import { session, notify } from '../lib/state.svelte';
    import { tap } from '../lib/haptics';

    interface Mon {
        index: number; label: string; primary: boolean;
        left: number; top: number; width: number; height: number;
    }
    interface Win {
        hwnd: string; title: string; exe: string; pid: number;
        width: number; height: number;
        monitor: { left: number; top: number; width: number; height: number };
        borderless: boolean; fullscreen: boolean; restorable: boolean;
    }

    let src = $state('');
    let streaming = $state(false);
    let fps = $state(0);
    let monitors = $state<Mon[]>([]);
    let monitor = $state(Number(localStorage.getItem('screenMonitor') ?? 1));
    let immersive = $state(false);
    let windows = $state<Win[]>([]);
    let busy = $state('');
    let blank = $state(false);
    let method = $state('');

    // Zoom et déplacement dans l'image. Un écran 4K réduit à la largeur d'un
    // téléphone rend le texte illisible : il faut pouvoir s'approcher.
    let zoom = $state(1);
    let panX = $state(0);
    let panY = $state(0);

    // Le cadre prend la forme exacte de l'écran regardé, dès avant l'arrivée de la
    // première image : sans cela il gardait une hauteur arbitraire, la mise en page
    // sautait à chaque capture, et changer d'écran laissait l'ancien format.
    const current = $derived(monitors.find(m => m.index === monitor));
    const ratio = $derived(
        current && current.width && current.height
            ? `${current.width} / ${current.height}`
            : '16 / 10');
    let img = $state<HTMLImageElement>();
    let sock: WebSocket | null = null;
    let lastUrl = '';
    let frames = 0;
    let fpsTimer: number | null = null;

    function start() {
        if (sock) return;
        tap();
        const proto = location.protocol === 'https:' ? 'wss' : 'ws';
        const s = new WebSocket(`${proto}://${location.host}/ws/screen`);
        s.binaryType = 'blob';
        sock = s;

        s.onopen = () => { streaming = true; };

        s.onmessage = (e) => {
            // On révoque l'URL précédente : sans cela chaque image resterait en
            // mémoire, et une minute de flux suffisait à faire enfler l'onglet.
            const url = URL.createObjectURL(e.data as Blob);
            if (lastUrl) URL.revokeObjectURL(lastUrl);
            lastUrl = url;
            src = url;
            frames++;
            // On renvoie l'écran voulu à chaque demande : changer de moniteur ne
            // nécessite donc pas de rouvrir la connexion, la bascule est immédiate.
            s.send('pull:' + monitor);
        };

        s.onclose = (e) => {
            streaming = false;
            sock = null;
            if (e.code === 4401) session.locked = true;
        };

        fpsTimer = window.setInterval(() => { fps = frames; frames = 0; }, 1000);
    }

    function stop() {
        tap();
        streaming = false;
        try { sock?.close(); } catch { /* déjà fermée */ }
        sock = null;
        if (fpsTimer !== null) { clearInterval(fpsTimer); fpsTimer = null; }
        fps = 0;
    }

    async function clickOn(clientX: number, clientY: number) {
        if (!src || !img) return;
        // Le rectangle tient compte du zoom et du déplacement, puisqu'il est mesuré
        // après transformation : le clic tombe donc au bon endroit même agrandi.
        const r = img.getBoundingClientRect();
        const x = (clientX - r.left) / r.width;
        const y = (clientY - r.top) / r.height;
        if (x < 0 || x > 1 || y < 0 || y > 1) return;
        tap();
        try {
            // Le numéro d'écran accompagne le clic : sans lui, le serveur replaçait
            // les coordonnées sur l'écran principal et le clic partait ailleurs.
            await api.post('/api/screen/click',
                           { x_percent: x, y_percent: y, button: 'left', monitor });
        } catch (err) { reportError(err); }
    }

    /* Un doigt : appui bref = clic sur le PC, glissement = déplacement dans
       l'image agrandie. Deux doigts : zoom. */
    const pointers = new Map<number, { x: number; y: number }>();
    let gestureStart = 0;
    let gestureMoved = 0;
    let pinchBase = 0;
    let zoomBase = 1;

    function spread() {
        const p = [...pointers.values()];
        return p.length < 2 ? 0 : Math.hypot(p[0].x - p[1].x, p[0].y - p[1].y);
    }

    function clampPan() {
        // On ne laisse pas l'image sortir complètement du cadre : au-delà, on ne
        // saurait plus la ramener.
        const limit = (zoom - 1) * 50;
        panX = Math.max(-limit, Math.min(limit, panX));
        panY = Math.max(-limit, Math.min(limit, panY));
    }

    function gestureDown(e: PointerEvent) {
        (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId);
        pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
        if (pointers.size === 1) {
            gestureStart = performance.now();
            gestureMoved = 0;
        } else {
            pinchBase = spread();
            zoomBase = zoom;
        }
    }

    function gestureMove(e: PointerEvent) {
        const prev = pointers.get(e.pointerId);
        if (!prev) return;
        const dx = e.clientX - prev.x;
        const dy = e.clientY - prev.y;
        pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
        gestureMoved += Math.abs(dx) + Math.abs(dy);

        if (pointers.size >= 2 && pinchBase > 0) {
            zoom = Math.max(1, Math.min(5, zoomBase * (spread() / pinchBase)));
            if (zoom === 1) { panX = 0; panY = 0; }
            clampPan();
            return;
        }
        if (zoom > 1) {
            const box = (e.currentTarget as HTMLElement).getBoundingClientRect();
            panX += dx / box.width * 100;
            panY += dy / box.height * 100;
            clampPan();
        }
    }

    function gestureUp(e: PointerEvent) {
        pointers.delete(e.pointerId);
        try { (e.currentTarget as HTMLElement).releasePointerCapture(e.pointerId); }
        catch { /* déjà relâché */ }
        if (pointers.size > 0) return;
        if (performance.now() - gestureStart < 260 && gestureMoved < 8) {
            clickOn(e.clientX, e.clientY);
        }
    }

    function resetZoom() {
        tap();
        zoom = 1; panX = 0; panY = 0;
    }

    /* Enregistrement de la capture sur le téléphone. iOS n'ouvre pas de boîte de
       dialogue : l'image s'ouvre dans un onglet, où un appui long propose
       « Ajouter aux photos ». C'est le seul chemin fiable sur Safari. */
    function saveShot() {
        tap();
        if (!src) return;
        const a = document.createElement('a');
        a.href = src;
        a.download = `ecran-${new Date().toISOString().slice(0, 19).replace(/[:T]/g, '-')}.jpg`;
        a.target = '_blank';
        a.rel = 'noopener';
        document.body.appendChild(a);
        a.click();
        a.remove();
    }

    async function loadWindows() {
        const d = await api.try<{ items: Win[] }>('/api/windows');
        if (d) windows = d.items ?? [];
    }

    async function probe() {
        const d = await api.try<{ blank: boolean; method: string }>(
            '/api/screen/probe?monitor=' + monitor);
        blank = !!d?.blank;
        method = d?.method ?? '';
    }

    async function borderless(w: Win) {
        tap();
        busy = w.hwnd;
        try {
            const r = await api.post<{ width: number; height: number }>(
                '/api/windows/borderless', { hwnd: w.hwnd, monitor });
            notify(`${w.title} en ${r.width}×${r.height} sans bordure`, 'ok');
            await loadWindows();
            // La capture est refaite après la bascule : c'est le seul moyen de
            // dire si le jeu est réellement devenu capturable.
            setTimeout(() => { if (!streaming) shot(); probe(); }, 900);
        } catch (e) { reportError(e); }
        finally { busy = ''; }
    }

    async function restoreWindow(w: Win) {
        tap();
        busy = w.hwnd;
        try {
            await api.post('/api/windows/restore', { hwnd: w.hwnd });
            notify(`${w.title} restaurée`, 'ok', 1600);
            await loadWindows();
        } catch (e) { reportError(e); }
        finally { busy = ''; }
    }

    // Les fenêtres de l'écran regardé. En vue « tous les écrans » on les montre
    // toutes, puisque la capture les contient toutes.
    const shownWindows = $derived(
        (() => {
            if (!current || monitor === 0) return windows;
            return windows.filter(w => w.monitor.left === current.left
                                    && w.monitor.top === current.top);
        })());

    function pick(index: number) {
        tap();
        monitor = index;
        localStorage.setItem('screenMonitor', String(index));
        if (!streaming) shot();
        probe();
    }

    async function shot() {
        tap();
        try {
            const r = await fetch('/api/screen?monitor=' + monitor);
            if (!r.ok) throw new Error('Capture impossible');
            const url = URL.createObjectURL(await r.blob());
            if (lastUrl) URL.revokeObjectURL(lastUrl);
            lastUrl = url;
            src = url;
        } catch (e) { reportError(e); }
    }

    $effect(() => {
        api.try<{ items: Mon[] }>('/api/screen/monitors').then(d => {
            monitors = d?.items ?? [];
            if (monitors.length && !monitors.some(m => m.index === monitor)) pick(1);
        });
        loadWindows();
        probe();
        const id = setInterval(loadWindows, 6000);
        return () => {
            clearInterval(id);
            stop();
            if (lastUrl) URL.revokeObjectURL(lastUrl);
        };
    });
</script>

<div class="bar">
    <button class="btn" class:on={streaming} onclick={streaming ? stop : start}>
        <Icon name={streaming ? 'pause' : 'play'} size={15} />
        {streaming ? 'Arrêter' : 'Diffuser'}
    </button>
    <button class="btn" onclick={shot}>
        <Icon name="refresh" size={15} /> Capture
    </button>
    {#if src}
        <button class="btn" onclick={saveShot} aria-label="Enregistrer l'image">
            <Icon name="down" size={15} />
        </button>
    {/if}
    {#if zoom > 1}
        <button class="btn" onclick={resetZoom}>{zoom.toFixed(1)}×</button>
    {/if}
    <span class="fps">
        {#if streaming}{fps} img/s{/if}
        {#if method}<b class:wgc={method === 'wgc'}>{method === 'wgc' ? 'WGC' : 'GDI'}</b>{/if}
    </span>
</div>

{#if monitors.length > 2}
    <div class="mons">
        {#each monitors as m (m.index)}
            <button class:active={m.index === monitor} onclick={() => pick(m.index)}>
                <Icon name={m.index === 0 ? 'grid' : m.primary ? 'laptop' : 'monitor'} size={14} />
                {m.label}
                <span class="res">{m.width}×{m.height}</span>
            </button>
        {/each}
    </div>
{/if}

<div class="frame" class:immersive style:aspect-ratio={ratio}
     role="application" aria-label="Écran du PC" tabindex="-1"
     onpointerdown={gestureDown} onpointermove={gestureMove}
     onpointerup={gestureUp} onpointercancel={gestureUp}>
    {#if src}
        <img bind:this={img} {src} alt="Écran du PC"
             style:transform="translate({panX}%, {panY}%) scale({zoom})">
        <button class="expand" onclick={() => { tap(); immersive = !immersive; }}
                aria-label={immersive ? 'Réduire' : 'Agrandir'}>
            <Icon name={immersive ? 'x' : 'grid'} size={16} />
        </button>
    {:else}
        <div class="empty">
            <Icon name="monitor" size={30} />
            <p>Lancez la diffusion ou prenez une capture</p>
        </div>
    {/if}
</div>

{#if blank}
    <div class="note alert">
        <Icon name="cpu" size={15} />
        <p>
            <b>Image noire.</b>
            {#if method === 'wgc'}
                La capture passe par Windows Graphics Capture, qui sait lire le plein
                écran exclusif : l'écran est donc réellement éteint ou en veille, ou
                le contenu est protégé contre la copie (vidéo sous DRM).
            {:else}
                Cette capture passe par GDI, qui ne lit pas le plein écran exclusif.
                Passez la fenêtre du jeu en sans bordure ci-dessous.
            {/if}
        </p>
    </div>
{/if}

<div class="wins">
    <div class="wins-head">
        <h3><Icon name="grid" size={15} /> Fenêtres{monitor > 0 ? ' sur cet écran' : ''}</h3>
        <button class="reload" onclick={() => { tap(); loadWindows(); probe(); }}
                aria-label="Rafraîchir">
            <Icon name="refresh" size={14} />
        </button>
    </div>

    {#each shownWindows as w (w.hwnd)}
        <div class="win">
            <div class="win-meta">
                <div class="w-title">{w.title}</div>
                <div class="w-sub">
                    {w.exe} · {w.width}×{w.height}
                    {#if w.borderless && w.fullscreen}
                        <span class="tag ok">sans bordure</span>
                    {:else if w.fullscreen}
                        <span class="tag">plein écran</span>
                    {/if}
                </div>
            </div>
            {#if w.restorable}
                <button class="w-act ghost" disabled={busy === w.hwnd}
                        onclick={() => restoreWindow(w)}>Restaurer</button>
            {:else}
                <button class="w-act" disabled={busy === w.hwnd || (w.borderless && w.fullscreen)}
                        onclick={() => borderless(w)}>Sans bordure</button>
            {/if}
        </div>
    {:else}
        <p class="hint">Aucune fenêtre d'application sur cet écran.</p>
    {/each}

    <p class="hint">
        « Sans bordure » retire le cadre de la fenêtre et l'étend à tout l'écran :
        visuellement identique au plein écran, mais Windows continue de la composer
        — donc capturable ici, et l'alt-tab reste instantané. La position d'origine
        est enregistrée, « Restaurer » la rétablit à l'identique.
    </p>
</div>

<style>
    .bar { display: flex; align-items: center; gap: 8px; margin-bottom: 12px; }
    .btn { font-family: var(--mono); letter-spacing: 0.04em;
        display: flex; align-items: center; gap: 7px;
        padding: 10px 15px; border-radius: var(--r-sm);
        background: var(--bg-elev); border: 1px solid var(--line);
        font-size: 12.5px; font-weight: 600; color: var(--text-dim);
    }
    .btn.on { background: var(--accent-soft); border-color: var(--accent-line); color: var(--accent); }
    .fps { font-family: var(--mono);
        margin-left: auto; display: flex; align-items: center; gap: 7px;
        font-size: 11px; color: var(--text-faint);
        font-variant-numeric: tabular-nums;
    }
    .fps b {
        font-size: 9.5px; font-weight: 700; letter-spacing: 0.4px;
        padding: 2px 6px; border-radius: var(--r-sm);
        background: var(--bg-press); color: var(--text-dim);
    }
    /* WGC est mis en avant : c'est l'interface qui capture les jeux. */
    .fps b.wgc { background: rgba(52, 209, 126, 0.14); color: var(--ok); }

    .mons { display: flex; gap: 7px; margin-bottom: 12px; overflow-x: auto; }
    .mons button {
        display: flex; align-items: center; gap: 6px; white-space: nowrap;
        padding: 8px 12px; border-radius: var(--r-sm);
        background: var(--bg-elev); border: 1px solid var(--line);
        font-size: 12px; font-weight: 600; color: var(--text-dim);
    }
    .mons button.active { background: var(--accent-soft); border-color: var(--accent-line); color: var(--accent); }
    .mons .res { font-size: 10px; color: var(--text-faint); font-weight: 400; }

    .frame {
        position: relative;
        background: #000;
        border: 1px solid var(--line);
        border-radius: var(--r);
        overflow: hidden;
        display: flex; align-items: center; justify-content: center;
        /* aspect-ratio vient de l'écran regardé : le cadre a donc exactement sa
           forme, en 16/9, en 16/10 ou en portrait. */
        width: 100%;
        /* Sans cela, iOS interprète le pincement comme un zoom de page et l'image
           ne reçoit jamais les événements. */
        touch-action: none;
    }
    .frame img {
        width: 100%; height: 100%; object-fit: contain; display: block;
        transform-origin: center;
        will-change: transform;
    }

    /* Vue immersive : rien d'autre à l'écran. Ni en-tête, ni mini-lecteur — on
       regarde le PC, pas l'application. La sortie se fait par le bouton en haut
       à droite, seul élément conservé. */
    .frame.immersive {
        position: fixed; inset: 0; z-index: 90;
        border: none; border-radius: 0;
        aspect-ratio: auto !important;
        background: #000;
    }
    .frame.immersive img { width: 100%; height: 100%; object-fit: contain; }

    .expand {
        position: absolute;
        top: 8px; right: 8px;
        width: 34px; height: 34px; border-radius: 50%;
        display: flex; align-items: center; justify-content: center;
        background: rgba(0, 0, 0, 0.55); color: #fff;
        backdrop-filter: blur(6px);
    }
    .frame.immersive .expand { top: calc(var(--safe-top) + 10px); right: calc(var(--safe-right) + 10px); }

    .empty {
        display: grid; justify-items: center; gap: 10px;
        color: var(--text-faint); padding: 44px 16px; text-align: center;
    }
    .empty p { font-size: 12px; }

    .note { font-family: var(--mono);
        display: flex; gap: 10px; align-items: flex-start;
        margin-top: 12px; padding: 12px 14px;
        background: var(--bg-elev); border: 1px solid var(--line);
        border-radius: var(--r); color: var(--text-faint);
    }
    .note p { font-size: 11.5px; line-height: 1.65; }
    .note b { color: var(--text-dim); }
    .note.alert {
        background: rgba(245, 181, 68, 0.09);
        border-color: rgba(245, 181, 68, 0.38);
        color: var(--warn);
    }
    .note.alert b { color: var(--warn); }

    .wins {
        margin-top: 12px; padding: 13px 14px;
        background: var(--bg-elev); border: 1px solid var(--line);
        border-radius: var(--r);
    }
    .wins-head { display: flex; align-items: center; justify-content: space-between; }
    .wins h3 {
        display: flex; align-items: center; gap: 8px;
        font-size: 12.5px; font-weight: 650; color: var(--text-dim);
    }
    .wins .reload {
        width: 30px; height: 30px; border-radius: 50%;
        display: flex; align-items: center; justify-content: center;
        color: var(--text-faint); border: 1px solid var(--line);
    }

    .win {
        display: flex; align-items: center; gap: 10px;
        padding: 10px 0;
        border-top: 1px solid var(--line-soft);
        margin-top: 10px;
    }
    .win-meta { flex: 1; min-width: 0; }
    .w-title { font-family: var(--mono); font-size: 13px; font-weight: 600;
               white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
    .w-sub { font-family: var(--mono); font-size: 10.5px; color: var(--text-faint); margin-top: 3px;
             display: flex; align-items: center; gap: 6px;
             white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }

    .tag {
        flex: none; font-size: 9.5px; font-weight: 700;
        padding: 2px 7px; border-radius: var(--r-sm);
        background: var(--bg-press); color: var(--text-dim);
    }
    .tag.ok { background: rgba(52, 209, 126, 0.14); color: var(--ok); }

    .w-act { font-family: var(--mono); letter-spacing: 0.04em;
        flex: none; padding: 8px 13px; border-radius: var(--r-sm);
        border: 1px solid var(--accent-line); background: var(--accent-soft);
        color: var(--accent); font-size: 11.5px; font-weight: 650;
    }
    .w-act.ghost { border-color: var(--line); background: var(--bg-elev-2); color: var(--text-dim); }
    .w-act:disabled { opacity: 0.4; }

    .hint { font-family: var(--mono); font-size: 11px; color: var(--text-faint); line-height: 1.6; margin-top: 11px; }
</style>
