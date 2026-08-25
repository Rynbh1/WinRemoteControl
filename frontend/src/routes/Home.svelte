<script lang="ts">
    /* Accueil.
     *
     * L'application s'ouvrait sur le pavé tactile, qui n'est pas ce qu'on vient
     * faire le plus souvent. Ici on trouve d'un coup d'œil l'état de la machine,
     * les commandes les plus courantes, et les logiciels qu'on a soi-même épinglés
     * — donc lançables en un seul appui, sans passer par l'inventaire.
     */
    import Icon from '../components/Icon.svelte';
    import MacroEditor from '../components/MacroEditor.svelte';
    import type { Macro } from '../components/MacroEditor.svelte';
    import { api, reportError } from '../lib/api';
    import { notify, go, music, pc } from '../lib/state.svelte';
    import { tap } from '../lib/haptics';
    import type { InstalledApp } from '../lib/types';

    interface Pin { name: string; shortcut: string; exe: string; }

    let cpu = $state(0);
    let ram = $state(0);
    let runningCount = $state(0);
    let pins = $state<Pin[]>(load());
    let picking = $state(false);
    let catalogue = $state<InstalledApp[]>([]);
    let search = $state('');
    let editing = $state(false);
    let macros = $state<Macro[]>([]);
    let editor = $state<Macro | null>(null);
    let running = $state('');

    function load(): Pin[] {
        try { return JSON.parse(localStorage.getItem('pins') || '[]'); }
        catch { return []; }
    }
    function persist() { localStorage.setItem('pins', JSON.stringify(pins)); }

    /* -------------------------------------------------------------- combos */

    async function loadMacros() {
        const d = await api.try<{ items: Macro[] }>('/api/macros');
        if (d) macros = d.items ?? [];
    }

    async function persistMacros(items: Macro[]) {
        try {
            const d = await api.post<{ items: Macro[] }>('/api/macros', { items });
            macros = d.items ?? items;
        } catch (e) { reportError(e); }
    }

    function newMacro() {
        tap();
        editor = { id: String(Date.now()), name: '', icon: 'star', steps: [] };
    }

    async function saveMacro(macro: Macro) {
        const exists = macros.some(m => m.id === macro.id);
        const items = exists
            ? macros.map(m => (m.id === macro.id ? macro : m))
            : [...macros, macro];
        editor = null;
        await persistMacros(items);
        notify('Combo enregistré', 'ok', 1600);
    }

    async function deleteMacro(macro: Macro) {
        tap();
        await persistMacros(macros.filter(m => m.id !== macro.id));
    }

    async function runMacro(macro: Macro) {
        if (running) return;
        tap();
        running = macro.id;
        try {
            const r = await api.post<{ name: string; failed: number; steps: any[] }>(
                `/api/macros/${encodeURIComponent(macro.id)}/run`);
            // On dit ce qui a échoué : un combo est une commodité, pas une
            // transaction — annoncer un succès inexact serait pire que rien.
            if (r.failed) {
                notify(`${macro.name} : ${r.failed} étape(s) en échec`, 'error', 4000);
            } else {
                notify(`${macro.name} exécuté`, 'ok');
            }
        } catch (e) { reportError(e); }
        finally { running = ''; }
    }

    async function refresh() {
        const s = await api.try<{ cpu: number; ram: number }>('/api/system/status');
        if (s) { cpu = Math.round(s.cpu ?? 0); ram = Math.round(s.ram ?? 0); }
        const r = await api.try<{ items: unknown[] }>('/api/apps/running');
        if (r) runningCount = r.items?.length ?? 0;
    }

    async function openPicker() {
        tap();
        picking = true;
        if (!catalogue.length) {
            const d = await api.try<{ items: InstalledApp[] }>('/api/apps/installed');
            catalogue = d?.items ?? [];
        }
    }

    function addPin(app: InstalledApp) {
        tap();
        if (!pins.some(p => p.shortcut === app.shortcut)) {
            pins = [...pins, { name: app.name, shortcut: app.shortcut, exe: app.exe }];
            persist();
        }
        picking = false;
        search = '';
    }

    function removePin(p: Pin) {
        tap();
        pins = pins.filter(x => x.shortcut !== p.shortcut);
        persist();
    }

    async function launch(p: Pin) {
        tap();
        try { await api.post('/api/apps/launch', { shortcut: p.shortcut }); notify(`${p.name} lancé`, 'ok'); }
        catch (e) { reportError(e); }
    }

    async function key(k: string, label: string) {
        tap();
        try { await api.post('/api/keyboard/press', { key: k }); notify(label, 'ok', 1200); }
        catch (e) { reportError(e); }
    }

    async function lock() {
        tap();
        try { await api.post('/api/system/lock'); notify('Session verrouillée', 'ok'); }
        catch (e) { reportError(e); }
    }

    async function hotkey(combo: string, label: string) {
        tap();
        try { await api.post('/api/keyboard/hotkey', { combo }); notify(label, 'ok', 1200); }
        catch (e) { reportError(e); }
    }

    const filtered = $derived(
        search.trim()
            ? catalogue.filter(a => a.name.toLowerCase().includes(search.trim().toLowerCase()))
            : catalogue);

    $effect(() => {
        refresh();
        loadMacros();
        const id = setInterval(refresh, 5000);
        return () => clearInterval(id);
    });
</script>

<div class="hero">
    <div class="hero-top">
        <Icon name="laptop" size={18} />
        <span class="pc">{pc.name}</span>
    </div>
    <div class="stats">
        <div class="stat">
            <span>Processeur</span>
            <b class:hot={cpu > 85}>{cpu}%</b>
        </div>
        <div class="stat">
            <span>Mémoire</span>
            <b class:hot={ram > 88}>{ram}%</b>
        </div>
        <div class="stat">
            <span>Applications</span>
            <b>{runningCount}</b>
        </div>
    </div>
</div>

{#if music.now.title}
    <button class="np" onclick={() => { tap(); go('music'); }}>
        {#if music.now.cover}
            <img src={music.now.cover} alt="" />
        {:else}
            <div class="np-ph"><Icon name="music" size={17} /></div>
        {/if}
        <div class="np-meta">
            <div class="np-title">{music.now.title}</div>
            <div class="np-artist">
                {music.now.artists?.length
                    ? music.now.artists.map(a => a.name).join(', ')
                    : (music.now.artist ?? '')}
            </div>
        </div>
        <Icon name="right" size={17} />
    </button>
{/if}

<h2>Actions rapides</h2>
<div class="quick">
    <button onclick={lock}><Icon name="lock" size={19} /><span>Verrouiller</span></button>
    <button onclick={() => key('volumemute', 'Son coupé')}><Icon name="mute" size={19} /><span>Muet</span></button>
    <button onclick={() => key('volumedown', 'Volume −')}><Icon name="volume" size={19} /><span>Volume −</span></button>
    <button onclick={() => key('volumeup', 'Volume +')}><Icon name="volume" size={19} /><span>Volume +</span></button>
    <button onclick={() => hotkey('win+d', 'Bureau affiché')}><Icon name="grid" size={19} /><span>Bureau</span></button>
    <button onclick={() => hotkey('alt+tab', 'Fenêtre suivante')}><Icon name="external" size={19} /><span>Alt+Tab</span></button>
</div>

<div class="row-head">
    <h2>Combos</h2>
    <div class="row-actions">
        <button class="txt" onclick={newMacro}><Icon name="plus" size={14} /> Créer</button>
    </div>
</div>

{#if macros.length}
    <div class="macros">
        {#each macros as m (m.id)}
            <div class="macro-wrap">
                <button class="macro" disabled={running === m.id} onclick={() => runMacro(m)}>
                    <Icon name={(m.icon as any) || 'star'} size={18} />
                    <span>{m.name}</span>
                    <small>{m.steps.length} étape{m.steps.length > 1 ? 's' : ''}</small>
                </button>
                {#if editing}
                    <button class="macro-edit" onclick={() => { tap(); editor = { ...m }; }}
                            aria-label="Modifier">
                        <Icon name="sliders" size={12} />
                    </button>
                    <button class="pin-del" onclick={() => deleteMacro(m)} aria-label="Supprimer">
                        <Icon name="x" size={12} />
                    </button>
                {/if}
            </div>
        {/each}
    </div>
{:else}
    <p class="empty">
        Un combo enchaîne plusieurs actions d'un seul appui : lancer un logiciel,
        régler le volume, passer en écran étendu…
    </p>
{/if}

<div class="row-head">
    <h2>Épinglés</h2>
    <div class="row-actions">
        {#if pins.length || macros.length}
            <button class="txt" onclick={() => { tap(); editing = !editing; }}>
                {editing ? 'Terminé' : 'Modifier'}
            </button>
        {/if}
        <button class="txt" onclick={openPicker}><Icon name="plus" size={14} /> Ajouter</button>
    </div>
</div>

{#if pins.length}
    <div class="pins">
        {#each pins as p (p.shortcut)}
            <div class="pin-wrap">
                <button class="pin" onclick={() => launch(p)}>
                    <div class="pin-badge">{p.name.charAt(0).toUpperCase()}</div>
                    <span>{p.name}</span>
                </button>
                {#if editing}
                    <button class="pin-del" onclick={() => removePin(p)} aria-label="Retirer">
                        <Icon name="x" size={12} />
                    </button>
                {/if}
            </div>
        {/each}
    </div>
{:else}
    <p class="empty">Épinglez vos logiciels favoris pour les lancer d'un seul appui.</p>
{/if}

{#if editor}
    <MacroEditor macro={editor} onsave={saveMacro} oncancel={() => (editor = null)} />
{/if}

{#if picking}
    <div class="modal">
        <div class="picker">
            <div class="picker-head">
                <h3>Épingler un logiciel</h3>
                <button onclick={() => { picking = false; search = ''; }} aria-label="Fermer">
                    <Icon name="x" size={18} />
                </button>
            </div>
            <input placeholder="Rechercher…" bind:value={search}
                   autocomplete="off" autocapitalize="none" spellcheck="false">
            <div class="picker-list">
                {#if !catalogue.length}
                    <p class="empty">Inventaire en cours…</p>
                {:else}
                    {#each filtered.slice(0, 60) as app (app.shortcut)}
                        <button class="picker-row" onclick={() => addPin(app)}>
                            <div class="pin-badge sm">{app.name.charAt(0).toUpperCase()}</div>
                            <span>{app.name}</span>
                        </button>
                    {/each}
                {/if}
            </div>
        </div>
    </div>
{/if}

<style>
    /* Le nom de la machine est déjà dans la barre d'onglet : le répéter ici
       n'apportait rien, la place revient aux chiffres. */
    .hero { margin-bottom: 13px; }
    .hero-top, .pc { display: none; }

    .stats {
        display: grid; grid-template-columns: repeat(3, 1fr); gap: 1px;
        background: var(--line-soft);
        border: 1px solid var(--line-soft);
    }
    .stat { background: var(--bg-elev); padding: 9px 11px; }
    .stat span {
        display: block;
        font-family: var(--mono);
        font-size: 9.5px; letter-spacing: 0.1em; text-transform: uppercase;
        color: var(--text-faint);
    }
    .stat b {
        font-family: var(--mono);
        font-size: 18px; font-weight: 500;
        font-variant-numeric: tabular-nums;
        color: var(--accent);
    }
    .stat b.hot { color: var(--warn); }

    h2 {
        font-family: var(--mono);
        font-size: 10px; font-weight: 500; color: var(--text-faint);
        text-transform: uppercase; letter-spacing: 0.13em;
        margin: 16px 0 8px;
    }

    .np {
        width: 100%;
        display: flex; align-items: center; gap: 10px;
        background: var(--bg-elev);
        border: 1px solid var(--line-soft);
        border-left: 2px solid var(--music);
        padding: 8px 11px;
        color: var(--music); text-align: left;
    }
    .np img, .np-ph { width: 36px; height: 36px; border-radius: 7px; flex: none; object-fit: cover; }
    .np-ph { background: var(--bg-press); display: flex; align-items: center; justify-content: center; }
    .np-meta { flex: 1; min-width: 0; }
    .np-title { font-size: 13px; font-weight: 600; color: var(--text);
                white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
    .np-artist { font-size: 11px; color: var(--text-dim); margin-top: 1px;
                 white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }

    .quick {
        display: grid; grid-template-columns: repeat(3, 1fr); gap: 1px;
        background: var(--line-soft);
        border: 1px solid var(--line-soft);
    }
    .quick button {
        display: flex; flex-direction: column; align-items: center; gap: 6px;
        padding: 13px 5px;
        background: var(--bg-elev);
        font-family: var(--mono);
        font-size: 10px; letter-spacing: 0.04em;
        color: var(--text-dim);
    }
    .quick button:active { background: var(--bg-press); color: var(--accent); }

    .row-head { display: flex; align-items: center; justify-content: space-between; }
    .row-actions { display: flex; gap: 12px; align-items: center; }
    .txt { font-family: var(--mono); letter-spacing: 0.04em;
        display: flex; align-items: center; gap: 4px;
        font-size: 12px; font-weight: 600; color: var(--accent);
        margin-top: 7px;
    }

    .macros {
        display: grid; grid-template-columns: repeat(2, 1fr); gap: 1px;
        background: var(--line-soft);
        border: 1px solid var(--line-soft);
    }
    .macro-wrap { position: relative; }
    .macro {
        width: 100%; display: flex; flex-direction: column; align-items: flex-start; gap: 4px;
        padding: 12px 13px;
        background: var(--bg-elev);
        color: var(--accent); text-align: left;
    }
    .macro:active { background: var(--bg-press); }
    .macro:disabled { opacity: 0.5; }
    .macro span {
        font-size: 13px; font-weight: 650; color: var(--text);
        max-width: 100%; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
    }
    .macro small { font-family: var(--mono); font-size: 10.5px; color: var(--text-faint); }

    .macro-edit {
        position: absolute; top: -4px; right: 24px;
        width: 20px; height: 20px; border-radius: 50%;
        background: var(--bg-press); color: var(--text-dim);
        display: flex; align-items: center; justify-content: center;
    }

    .pins { display: grid; grid-template-columns: repeat(4, 1fr); gap: 9px; }
    .pin-wrap { position: relative; }
    .pin {
        width: 100%;
        display: flex; flex-direction: column; align-items: center; gap: 6px;
    }
    .pin span {
        font-size: 10.5px; color: var(--text-dim); text-align: center;
        max-width: 100%; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
    }
    .pin-badge {
        width: 46px; height: 46px; border-radius: var(--r);
        background: var(--bg-elev-2); border: 1px solid var(--line);
        display: flex; align-items: center; justify-content: center;
        font-size: 18px; font-weight: 700; color: var(--accent);
    }
    .pin-badge.sm { width: 30px; height: 30px; border-radius: 8px; font-size: 13px; }
    .pin:active .pin-badge { background: var(--bg-press); }

    .pin-del {
        position: absolute; top: -4px; right: 4px;
        width: 20px; height: 20px; border-radius: 50%;
        background: var(--danger); color: #fff;
        display: flex; align-items: center; justify-content: center;
    }

    .empty { font-size: 12px; color: var(--text-faint); line-height: 1.6; padding: 6px 2px; }

    .modal {
        position: fixed; inset: 0; z-index: 70;
        background: rgba(0, 0, 0, 0.62);
        display: flex; align-items: flex-end;
        padding: 0;
    }
    .picker {
        width: 100%; max-height: 78vh;
        background: var(--bg-elev);
        border-top: 1px solid var(--line);
        border-radius: var(--r-lg) var(--r-lg) 0 0;
        padding: 16px 16px calc(16px + var(--safe-bottom) + var(--player-space));
        display: flex; flex-direction: column; gap: 11px;
        animation: rise 220ms cubic-bezier(0.32, 0.72, 0, 1);
    }
    @keyframes rise { from { transform: translateY(40px); opacity: 0; } }
    .picker-head { display: flex; align-items: center; justify-content: space-between; }
    .picker-head h3 { font-size: 15px; font-weight: 650; }
    .picker-head button { color: var(--text-dim); display: flex; }

    .picker-list { overflow-y: auto; display: flex; flex-direction: column; gap: 3px; }
    .picker-row {
        display: flex; align-items: center; gap: 11px;
        padding: 9px 6px; border-radius: var(--r-sm);
        font-size: 13px; text-align: left;
    }
    .picker-row:active { background: var(--bg-press); }
    .picker-row span { flex: 1; min-width: 0;
                       white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
</style>
