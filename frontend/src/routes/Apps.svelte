<script lang="ts">
    /* Applications : ce qui tourne, et ce qu'on peut lancer.
     *
     * Le sélecteur de cette page était cassé parce que le module Musique liait un
     * gestionnaire de clic à *tous* les éléments .dz-tab du document, y compris
     * ceux-ci, et retirait la classe « active » partout. Ici les boutons
     * appartiennent à ce composant, leur état est une variable locale, et rien
     * d'extérieur ne peut plus y toucher.
     */
    import Icon from '../components/Icon.svelte';
    import { api, reportError } from '../lib/api';
    import { notify } from '../lib/state.svelte';
    import { tap } from '../lib/haptics';
    import type { RunningApp, InstalledApp, AppWindow, RecentApp } from '../lib/types';

    type View = 'running' | 'desktop' | 'store' | 'all';

    let view = $state<View>('running');
    let filter = $state('');
    let loading = $state(true);
    let failed = $state('');

    let running = $state<RunningApp[]>([]);
    let installed = $state<InstalledApp[]>([]);
    let recent = $state<RecentApp[]>([]);
    let windows = $state<AppWindow[]>([]);
    let expanded = $state('');
    let busy = $state('');
    let confirming = $state<RunningApp | null>(null);

    const needle = $derived(filter.trim().toLowerCase());

    const shownRunning = $derived(
        running.filter(a => !needle || a.name.toLowerCase().includes(needle)));

    // Le menu Démarrer seul donnait « About Java », « Administrative Tools »,
    // « Application Verifier (WOW) »… : des outils système, pas des logiciels qu'on
    // lance depuis son téléphone. Le bureau contient exactement ce que l'utilisateur
    // a choisi d'avoir sous la main, c'est donc la vue par défaut.
    const shownInstalled = $derived(
        installed
            .filter(a => view === 'all' || a.source === view)
            .filter(a => !needle || a.name.toLowerCase().includes(needle)));

    const counts = $derived({
        desktop: installed.filter(a => a.source === 'desktop').length,
        store: installed.filter(a => a.source === 'store').length,
    });

    const recentApps = $derived(
        recent
            .map(r => installed.find(a => a.shortcut === r.shortcut))
            .filter((a): a is InstalledApp => !!a)
            .slice(0, 6));

    async function loadRunning() {
        loading = true; failed = '';
        try {
            const [r, w] = await Promise.all([
                api.get<{ items: RunningApp[] }>('/api/apps/running'),
                api.try<{ items: AppWindow[] }>('/api/windows'),
            ]);
            running = r.items ?? [];
            windows = w?.items ?? [];
        } catch (e: any) {
            failed = e?.message || 'Lecture impossible';
        } finally { loading = false; }
    }

    async function loadInstalled(force = false) {
        if (installed.length && !force) return;
        loading = true; failed = '';
        try {
            const d = await api.get<{ items: InstalledApp[] }>(
                '/api/apps/installed' + (force ? '?refresh=true' : ''));
            installed = d.items ?? [];
            if (!installed.length) failed = 'Aucun logiciel trouvé.';
            const h = await api.try<{ items: RecentApp[] }>('/api/apps/recent');
            recent = h?.items ?? [];
        } catch (e: any) {
            failed = e?.message || 'Inventaire impossible';
        } finally { loading = false; }
    }

    function switchTo(v: View) {
        tap();
        view = v;
        if (v === 'running') loadRunning(); else loadInstalled();
    }

    async function launch(app: InstalledApp) {
        tap();
        busy = app.shortcut;
        try {
            await api.post('/api/apps/launch', { shortcut: app.shortcut });
            notify(`${app.name} lancé`, 'ok');
            const h = await api.try<{ items: RecentApp[] }>('/api/apps/recent');
            recent = h?.items ?? recent;
        } catch (e) { reportError(e); }
        finally { busy = ''; }
    }

    async function doClose(app: RunningApp) {
        confirming = null;
        busy = app.exe;
        try {
            await api.post('/api/apps/close', { exe: app.exe });
            notify(`${app.name} fermé`, 'ok');
            // Le serveur invalide son cache à la fermeture ; on laisse toutefois
            // aux processus le temps de disparaître avant de relire la liste.
            setTimeout(loadRunning, 700);
        } catch (e) { reportError(e); }
        finally { busy = ''; }
    }

    function windowsOf(exe: string) {
        return windows.filter(w => w.exe === exe);
    }

    async function windowAction(w: AppWindow, action: string, label: string) {
        tap();
        busy = w.hwnd;
        try {
            await api.post('/api/windows/action', { hwnd: w.hwnd, action });
            notify(label, 'ok', 1400);
            setTimeout(loadRunning, 600);
        } catch (e) { reportError(e); }
        finally { busy = ''; }
    }

    // Rafraîchissement automatique de la vue « en cours » : sans lui, la liste
    // reflétait l'état d'il y a plusieurs minutes. Le serveur met en cache 3 s,
    // donc ce rythme ne lui coûte presque rien.
    $effect(() => {
        loadRunning();
        const id = setInterval(() => { if (view === 'running') loadRunning(); }, 5000);
        return () => clearInterval(id);
    });

    function mem(mo: number) {
        return mo >= 1024 ? `${(mo / 1024).toFixed(1)} Go` : `${mo} Mo`;
    }

    function iconUrl(app: InstalledApp) {
        // Les applications du Store n'ont pas de fichier : on garde l'initiale.
        // Sinon on préfère le raccourci, dont l'icône est celle que montre
        // l'Explorateur — celui de Discord vise Update.exe, qui n'en a aucune.
        const path = app.source === 'store' ? '' : (app.shortcut || app.target);
        return path ? '/api/apps/icon?target=' + encodeURIComponent(path) : '';
    }
</script>

<div class="head">
    <div class="search">
        <Icon name="search" size={16} />
        <input placeholder="Filtrer les applications" bind:value={filter}
               autocomplete="off" autocapitalize="none" spellcheck="false">
        {#if filter}
            <button onclick={() => (filter = '')} aria-label="Effacer">
                <Icon name="x" size={15} />
            </button>
        {/if}
    </div>

    <div class="seg">
        <button class:active={view === 'running'} onclick={() => switchTo('running')}>
            En cours{running.length ? ` (${running.length})` : ''}
        </button>
        <button class:active={view === 'desktop'} onclick={() => switchTo('desktop')}>
            Bureau{counts.desktop ? ` (${counts.desktop})` : ''}
        </button>
        <button class:active={view === 'store'} onclick={() => switchTo('store')}>
            Store{counts.store ? ` (${counts.store})` : ''}
        </button>
        <button class:active={view === 'all'} onclick={() => switchTo('all')}>Tout</button>
        <button class="reload" aria-label="Rafraîchir"
                onclick={() => { tap(); if (view === 'running') loadRunning(); else loadInstalled(true); }}>
            <Icon name="refresh" size={15} />
        </button>
    </div>
</div>

{#if failed}
    <div class="msg error">{failed}</div>
{/if}

{#if view === 'running'}
    {#if loading && !running.length}
        <div class="msg">Lecture des applications ouvertes…</div>
    {:else if !shownRunning.length}
        <div class="msg">Aucune application ouverte ne correspond.</div>
    {:else}
        <div class="list">
            {#each shownRunning as app (app.exe)}
                {@const wins = windowsOf(app.exe)}
                <div class="card">
                    <div class="row">
                        <div class="badge">{app.name.charAt(0).toUpperCase()}</div>
                        <button class="meta"
                                onclick={() => { tap(); expanded = expanded === app.exe ? '' : app.exe; }}>
                            <div class="name">{app.name}</div>
                            <div class="sub">
                                {mem(app.memory)} · {app.cpu}% · {app.count} processus
                                {#if wins.length}
                                    <span class="wcount">{wins.length} fen.</span>
                                {/if}
                            </div>
                        </button>
                        <button class="act danger" disabled={busy === app.exe}
                                onclick={() => { tap(); confirming = app; }}>fermer</button>
                    </div>

                    {#if expanded === app.exe}
                        {#if wins.length}
                            <!-- Fermer l'exécutable entier est brutal quand plusieurs
                                 fenêtres sont ouvertes : on agit ici fenêtre par fenêtre. -->
                            {#each wins as w (w.hwnd)}
                                <div class="win">
                                    <div class="w-title">{w.title}</div>
                                    <div class="w-acts">
                                        <button disabled={busy === w.hwnd} aria-label="Premier plan"
                                                onclick={() => windowAction(w, 'focus', 'Fenêtre au premier plan')}>
                                            <Icon name="external" size={14} />
                                        </button>
                                        <button disabled={busy === w.hwnd} aria-label="Réduire"
                                                onclick={() => windowAction(w, 'minimize', 'Fenêtre réduite')}>
                                            <Icon name="down" size={14} />
                                        </button>
                                        <button disabled={busy === w.hwnd} aria-label="Agrandir"
                                                onclick={() => windowAction(w, 'maximize', 'Fenêtre agrandie')}>
                                            <Icon name="up" size={14} />
                                        </button>
                                        <button class="danger" disabled={busy === w.hwnd} aria-label="Fermer"
                                                onclick={() => windowAction(w, 'close', 'Fermeture demandée')}>
                                            <Icon name="x" size={14} />
                                        </button>
                                    </div>
                                </div>
                            {/each}
                        {:else}
                            <p class="hint">Aucune fenêtre visible — application en arrière-plan.</p>
                        {/if}
                    {/if}
                </div>
            {/each}
        </div>
    {/if}
{:else}
    {#if loading && !installed.length}
        <div class="msg">Inventaire des logiciels…</div>
    {:else}
        {#if recentApps.length && !needle && view !== 'store'}
            <h4>Récents</h4>
            <div class="recents">
                {#each recentApps as app (app.shortcut)}
                    <button class="recent" onclick={() => launch(app)}>
                        <div class="ricon">
                            {#if iconUrl(app)}
                                <img src={iconUrl(app)} alt="" loading="lazy">
                            {:else}{app.name.charAt(0).toUpperCase()}{/if}
                        </div>
                        <span>{app.name}</span>
                    </button>
                {/each}
            </div>
        {/if}

        {#if !shownInstalled.length}
            <div class="msg">
                {filter ? `Aucun logiciel ne correspond à « ${filter} ».` : 'Liste vide.'}
            </div>
        {:else}
            <div class="list">
                {#each shownInstalled.slice(0, 80) as app (app.shortcut)}
                    <div class="row flat">
                        <div class="badge">
                            {#if iconUrl(app)}
                                <img src={iconUrl(app)} alt="" loading="lazy">
                            {:else}{app.name.charAt(0).toUpperCase()}{/if}
                        </div>
                        <div class="meta">
                            <div class="name">{app.name}</div>
                            <div class="sub">
                                {app.source === 'store' ? 'Microsoft Store'
                                 : app.source === 'start' ? `${app.exe} · menu Démarrer`
                                 : app.exe}
                            </div>
                        </div>
                        <button class="act" disabled={busy === app.shortcut}
                                onclick={() => launch(app)}>ouvrir</button>
                    </div>
                {/each}
                {#if shownInstalled.length > 80}
                    <div class="msg">{shownInstalled.length - 80} autres — affinez le filtre.</div>
                {/if}
            </div>
        {/if}
    {/if}
{/if}

{#if confirming}
    <div class="modal">
        <div class="sheet">
            <Icon name="trash" size={26} />
            <h3>Fermer {confirming.name} ?</h3>
            <p>Les {confirming.count} processus seront arrêtés. Le travail non enregistré sera perdu.</p>
            <div class="sheet-btns">
                <button onclick={() => (confirming = null)}>Annuler</button>
                <button class="danger" onclick={() => doClose(confirming!)}>Fermer</button>
            </div>
        </div>
    </div>
{/if}

<style>
    .head { position: sticky; top: 0; z-index: 5; background: var(--bg); padding-bottom: 10px; }

    .search {
        display: flex; align-items: center; gap: 9px;
        background: var(--bg-elev); border: 1px solid var(--line);
        border-radius: var(--r); padding: 0 12px;
        color: var(--text-faint);
    }
    .search input { border: none; background: none; padding: 9px 0; font-family: var(--mono); }
    .search button { color: var(--text-faint); display: flex; padding: 4px; }

    .seg { display: flex; gap: 6px; margin-top: 10px; }
    .seg button { font-family: var(--mono); letter-spacing: 0.04em;
        flex: 1; padding: 9px 3px;
        border-radius: var(--r-sm);
        border: 1px solid var(--line);
        background: var(--bg-elev);
        color: var(--text-dim);
        font-size: 11px; font-weight: 600;
        white-space: nowrap;
    }
    .seg button.active {
        background: var(--accent-soft); border-color: var(--accent-line); color: var(--accent);
    }
    .seg .reload { flex: 0 0 36px; display: flex; align-items: center; justify-content: center; }

    h4 { font-size: 11.5px; font-weight: 650; color: var(--text-faint);
         text-transform: uppercase; letter-spacing: 0.5px; margin: 4px 0 9px; }

    .recents { display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; margin-bottom: 16px; }
    .recent {
        display: flex; align-items: center; gap: 8px;
        padding: 9px; border-radius: var(--r-sm);
        background: var(--bg-elev); border: 1px solid var(--line);
        text-align: left;
    }
    .recent:active { background: var(--bg-press); }
    .ricon {
        width: 24px; height: 24px; flex: none;
        display: flex; align-items: center; justify-content: center;
        font-size: 12px; font-weight: 700; color: var(--text-dim);
    }
    .ricon img { width: 100%; height: 100%; object-fit: contain; }
    .recent span { font-family: var(--mono); font-size: 10.5px; min-width: 0;
                   white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }

    .list { display: flex; flex-direction: column; gap: 7px; }

    .card { background: var(--bg-elev); border: 1px solid var(--line); border-radius: var(--r); }

    .row { display: flex; align-items: center; gap: 11px; padding: 10px 12px; }
    .row.flat { background: var(--bg-elev); border: 1px solid var(--line); border-radius: var(--r); }

    .badge {
        width: 30px; height: 30px; flex: none;
        border-radius: var(--r-sm);
        background: var(--bg-elev-2);
        display: flex; align-items: center; justify-content: center;
        font-weight: 700; font-size: 14px; color: var(--text-dim);
        overflow: hidden;
    }
    .badge img { width: 26px; height: 26px; object-fit: contain; }

    .meta { flex: 1; min-width: 0; text-align: left; }
    .name { font-size: 13.5px; font-weight: 600;
            white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
    .sub { font-family: var(--mono); font-size: 11px; color: var(--text-faint); margin-top: 2px;
           display: flex; align-items: center; gap: 7px;
           white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
    .wcount {
        flex: none; font-size: 9.5px; font-weight: 700;
        padding: 2px 6px; border-radius: var(--r-sm);
        background: var(--accent-soft); color: var(--accent);
    }

    /* L'action prenait trop de place et rognait la ligne de données : elle passe
       en petites capitales monospace, sur fond transparent. */
    .act {
        flex: none; padding: 6px 9px;
        border-radius: var(--r-sm);
        border: 1px solid var(--accent-line);
        background: transparent;
        color: var(--accent);
        font-family: var(--mono);
        letter-spacing: 0.06em; text-transform: uppercase;
        font-size: 10px; font-weight: 500;
    }
    .act.danger { border-color: var(--danger); color: var(--danger); }
    .act:disabled { opacity: 0.45; }

    .win {
        display: flex; align-items: center; gap: 10px;
        padding: 9px 12px;
        border-top: 1px solid var(--line-soft);
    }
    .w-title { font-family: var(--mono); flex: 1; min-width: 0; font-size: 12px; color: var(--text-dim);
               white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
    .w-acts { display: flex; gap: 5px; flex: none; }
    .w-acts button {
        width: 30px; height: 30px; border-radius: var(--r-sm);
        display: flex; align-items: center; justify-content: center;
        background: var(--bg-elev-2); border: 1px solid var(--line);
        color: var(--text-dim);
    }
    .w-acts button.danger { color: var(--danger); border-color: rgba(255, 95, 87, 0.3); }
    .w-acts button:disabled { opacity: 0.4; }

    .hint { font-family: var(--mono); font-size: 11px; color: var(--text-faint); padding: 9px 12px;
            border-top: 1px solid var(--line-soft); }

    .msg { font-family: var(--mono); text-align: center; padding: 26px 14px; color: var(--text-faint); font-size: 12.5px; line-height: 1.6; }
    .msg.error { color: var(--warn); }

    .modal {
        position: fixed; inset: 0; z-index: 70;
        background: rgba(0, 0, 0, 0.6);
        display: flex; align-items: flex-end; justify-content: center;
        padding: 16px calc(16px + var(--safe-left)) calc(16px + var(--safe-bottom) + var(--player-space));
    }
    .sheet {
        width: 100%; max-width: 420px;
        background: var(--bg-elev); border: 1px solid var(--line);
        border-radius: var(--r-lg); padding: 20px;
        display: grid; justify-items: center; gap: 9px; text-align: center;
        color: var(--danger);
        animation: rise 200ms cubic-bezier(0.32, 0.72, 0, 1);
    }
    @keyframes rise { from { transform: translateY(24px); opacity: 0; } }
    .sheet h3 { font-size: 16px; color: var(--text); }
    .sheet p { font-size: 12.5px; color: var(--text-dim); line-height: 1.55; }

    .sheet-btns { display: flex; gap: 9px; width: 100%; margin-top: 8px; }
    .sheet-btns button {
        flex: 1; padding: 12px;
        border-radius: var(--r-sm);
        border: 1px solid var(--line); background: var(--bg-elev-2);
        color: var(--text); font-size: 13.5px; font-weight: 600;
    }
    .sheet-btns .danger { background: var(--danger); border-color: var(--danger); color: #fff; }
</style>
