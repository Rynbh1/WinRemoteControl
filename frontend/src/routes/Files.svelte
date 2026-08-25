<script lang="ts">
    /* Fichiers du PC.
     *
     * Navigation par pile : on descend dans les dossiers, le bouton retour remonte.
     * Trois actions par fichier — ouvrir sur le PC, récupérer sur le téléphone,
     * ou envoyer un fichier du téléphone vers le dossier courant.
     */
    import Icon from '../components/Icon.svelte';
    import { api, reportError } from '../lib/api';
    import { notify } from '../lib/state.svelte';
    import { tap } from '../lib/haptics';
    import type { IconName } from '../lib/icons';

    interface Entry {
        name: string; path: string; kind: string; size: number; modified: number;
    }
    interface Root { label: string; path: string; kind: string }

    let roots = $state<Root[]>([]);
    let path = $state('');
    let parent = $state('');
    let items = $state<Entry[]>([]);
    let loading = $state(false);
    let failed = $state('');
    let filter = $state('');
    let uploading = $state(false);
    let fileInput: HTMLInputElement | undefined = $state();

    const KIND_ICON: Record<string, IconName> = {
        folder: 'grid', image: 'album', video: 'monitor', audio: 'music',
        archive: 'disk', document: 'list', sheet: 'list', code: 'cpu',
        app: 'external', file: 'list',
    };

    const shown = $derived(
        filter.trim()
            ? items.filter(i => i.name.toLowerCase().includes(filter.trim().toLowerCase()))
            : items);

    async function open(target: string) {
        loading = true; failed = '';
        try {
            const d = await api.get<{ path: string; parent: string; items: Entry[] }>(
                '/api/files/list?path=' + encodeURIComponent(target));
            path = d.path;
            parent = d.parent;
            items = d.items ?? [];
            filter = '';
        } catch (e: any) {
            failed = e?.message || 'Dossier illisible';
        } finally { loading = false; }
    }

    async function openOnPc(entry: Entry) {
        tap();
        try {
            await api.post('/api/files/open', { path: entry.path });
            notify(`${entry.name} ouvert sur le PC`, 'ok');
        } catch (e) { reportError(e); }
    }

    function download(entry: Entry) {
        tap();
        // Safari n'ouvre pas de sélecteur d'enregistrement : le fichier part dans
        // un onglet, d'où on l'enregistre ou on le partage. C'est le seul chemin
        // fiable sur iOS.
        const a = document.createElement('a');
        a.href = '/api/files/download?path=' + encodeURIComponent(entry.path);
        a.download = entry.name;
        a.target = '_blank';
        a.rel = 'noopener';
        document.body.appendChild(a);
        a.click();
        a.remove();
    }

    async function upload(e: Event) {
        const input = e.currentTarget as HTMLInputElement;
        const file = input.files?.[0];
        input.value = '';
        if (!file || !path) return;

        uploading = true;
        try {
            const form = new FormData();
            form.append('folder', path);
            form.append('file', file);
            const res = await fetch('/api/files/upload', { method: 'POST', body: form });
            if (!res.ok) {
                const d = await res.json().catch(() => ({}));
                throw new Error(d.detail || `Erreur ${res.status}`);
            }
            notify(`${file.name} envoyé`, 'ok');
            open(path);
        } catch (err) { reportError(err); }
        finally { uploading = false; }
    }

    function size(bytes: number) {
        if (!bytes) return '';
        const units = ['o', 'ko', 'Mo', 'Go', 'To'];
        let i = 0;
        let v = bytes;
        while (v >= 1024 && i < units.length - 1) { v /= 1024; i++; }
        return `${v < 10 && i > 0 ? v.toFixed(1) : Math.round(v)} ${units[i]}`;
    }

    function when(ts: number) {
        if (!ts) return '';
        return new Date(ts * 1000).toLocaleDateString('fr-FR',
            { day: '2-digit', month: '2-digit', year: '2-digit' });
    }

    $effect(() => {
        api.try<{ items: Root[] }>('/api/files/roots').then(d => {
            roots = d?.items ?? [];
            if (!path && roots.length) open(roots[0].path);
        });
    });
</script>

{#if !path}
    <div class="msg">Chargement…</div>
{:else}
    <div class="head">
        <div class="crumbs">
            {#each roots as r (r.path)}
                <button class="crumb" class:active={path === r.path}
                        onclick={() => { tap(); open(r.path); }}>
                    <Icon name={r.kind === 'disk' ? 'disk' : 'grid'} size={13} />
                    {r.label}
                </button>
            {/each}
        </div>

        <div class="pathbar">
            {#if parent}
                <button class="up" onclick={() => { tap(); open(parent); }} aria-label="Dossier parent">
                    <Icon name="back" size={16} />
                </button>
            {/if}
            <span class="path">{path}</span>
            <button class="up" onclick={() => { tap(); open(path); }} aria-label="Rafraîchir">
                <Icon name="refresh" size={15} />
            </button>
        </div>

        <div class="search">
            <Icon name="search" size={16} />
            <input placeholder="Filtrer" bind:value={filter}
                   autocomplete="off" autocapitalize="none" spellcheck="false">
            {#if filter}
                <button onclick={() => (filter = '')} aria-label="Effacer">
                    <Icon name="x" size={15} />
                </button>
            {/if}
        </div>
    </div>

    <button class="send" disabled={uploading} onclick={() => { tap(); fileInput?.click(); }}>
        <Icon name="up" size={15} />
        {uploading ? 'Envoi en cours…' : 'Envoyer un fichier ici'}
    </button>
    <input class="hidden-input" type="file" bind:this={fileInput} onchange={upload}>

    {#if failed}
        <div class="msg error">{failed}</div>
    {:else if loading}
        <div class="msg">Lecture du dossier…</div>
    {:else if !shown.length}
        <div class="msg">{filter ? 'Aucun élément ne correspond.' : 'Dossier vide.'}</div>
    {:else}
        <div class="list">
            {#each shown.slice(0, 300) as entry (entry.path)}
                <div class="row">
                    {#if entry.kind === 'folder'}
                        <button class="entry" onclick={() => { tap(); open(entry.path); }}>
                            <div class="ico folder"><Icon name="grid" size={16} /></div>
                            <div class="meta">
                                <div class="name">{entry.name}</div>
                                <div class="sub">dossier · {when(entry.modified)}</div>
                            </div>
                            <Icon name="right" size={15} />
                        </button>
                    {:else}
                        <button class="entry" onclick={() => openOnPc(entry)}>
                            <div class="ico"><Icon name={KIND_ICON[entry.kind] ?? 'list'} size={16} /></div>
                            <div class="meta">
                                <div class="name">{entry.name}</div>
                                <div class="sub">{size(entry.size)} · {when(entry.modified)}</div>
                            </div>
                        </button>
                        <button class="get" onclick={() => download(entry)} aria-label="Récupérer">
                            <Icon name="down" size={15} />
                        </button>
                    {/if}
                </div>
            {/each}
            {#if shown.length > 300}
                <div class="msg">{shown.length - 300} autres — affinez le filtre.</div>
            {/if}
        </div>
    {/if}
{/if}

<style>
    .head { position: sticky; top: 0; z-index: 5; background: var(--bg); padding-bottom: 10px; }

    .crumbs { display: flex; gap: 6px; overflow-x: auto; padding-bottom: 8px; }
    .crumb {
        display: flex; align-items: center; gap: 5px; white-space: nowrap;
        padding: 7px 11px; border-radius: var(--r-sm);
        background: var(--bg-elev); border: 1px solid var(--line);
        font-size: 11.5px; font-weight: 600; color: var(--text-dim);
    }
    .crumb.active { background: var(--accent-soft); border-color: var(--accent-line); color: var(--accent); }

    .pathbar {
        display: flex; align-items: center; gap: 8px;
        padding: 8px 10px; border-radius: var(--r-sm);
        background: var(--bg-elev-2); border: 1px solid var(--line);
        margin-bottom: 8px;
    }
    .path { font-family: var(--mono);
        flex: 1; min-width: 0; font-size: 11px; color: var(--text-faint);
        direction: rtl; text-align: left;
        white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
    }
    .up {
        width: 28px; height: 28px; flex: none; border-radius: var(--r-sm);
        display: flex; align-items: center; justify-content: center;
        color: var(--text-dim); border: 1px solid var(--line);
    }

    .search {
        display: flex; align-items: center; gap: 9px;
        background: var(--bg-elev); border: 1px solid var(--line);
        border-radius: var(--r); padding: 0 12px; color: var(--text-faint);
    }
    .search input { border: none; background: none; padding: 10px 0; }
    .search button { color: var(--text-faint); display: flex; padding: 4px; }

    .send {
        width: 100%; display: flex; align-items: center; justify-content: center; gap: 8px;
        padding: 11px; margin-bottom: 10px;
        border-radius: var(--r-sm);
        background: var(--accent-soft); border: 1px solid var(--accent-line);
        color: var(--accent); font-size: 12.5px; font-weight: 650;
    }
    .send:disabled { opacity: 0.5; }
    .hidden-input { display: none; }

    .list {
        display: grid; gap: 1px;
        background: var(--line-soft);
        border: 1px solid var(--line-soft);
    }

    .row { display: flex; align-items: stretch; gap: 1px; background: var(--line-soft); }

    .entry {
        flex: 1; min-width: 0;
        display: flex; align-items: center; gap: 10px;
        padding: 9px 11px;
        background: var(--bg-elev);
        color: var(--text-faint); text-align: left;
    }
    .entry:active { background: var(--bg-press); }

    .ico {
        width: 30px; height: 30px; flex: none; border-radius: var(--r-sm);
        background: var(--bg-press);
        display: flex; align-items: center; justify-content: center;
        color: var(--text-dim);
    }
    .ico.folder { color: var(--accent); background: var(--accent-soft); }

    .meta { flex: 1; min-width: 0; }
    .name { font-size: 13px; font-weight: 600; color: var(--text);
            white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
    .sub { font-family: var(--mono); font-size: 10.5px; color: var(--text-faint); margin-top: 2px; }

    .get {
        flex: none; width: 40px;
        display: flex; align-items: center; justify-content: center;
        background: var(--bg-elev);
        color: var(--text-faint);
    }
    .get:active { background: var(--accent-soft); color: var(--accent); }

    .msg { font-family: var(--mono); text-align: center; padding: 26px 14px; color: var(--text-faint); font-size: 12.5px; line-height: 1.6; }
    .msg.error { color: var(--warn); }
</style>
