<script lang="ts">
    /* Musique.
     *
     * La navigation est une pile : accueil → artiste → album → …, et le bouton
     * retour dépile. C'est ce qui manquait à la version précédente, où revenir
     * d'une fiche artiste ramenait toujours à l'accueil au lieu de la recherche.
     */
    import Icon from '../components/Icon.svelte';
    import TrackRow from '../components/TrackRow.svelte';
    import { api, reportError } from '../lib/api';
    import { music, notify } from '../lib/state.svelte';
    import { tap, bump } from '../lib/haptics';

    interface Item {
        type: string; id: string; title: string; subtitle: string; cover: string;
        current?: boolean;
        artists?: { id: string; name: string; cover: string }[];
        artistId?: string; albumId?: string; duration?: number;
    }
    interface Section { title: string; items: Item[] }

    type View =
        | { kind: 'home' }
        | { kind: 'playlists' }
        | { kind: 'charts' }
        | { kind: 'queue' }
        | { kind: 'recent' }
        | { kind: 'favorites' }
        | { kind: 'search'; q: string }
        | { kind: 'artist'; id: string; name: string }
        | { kind: 'tracks'; type: string; id: string; name: string };

    let stack = $state<View[]>([{ kind: 'home' }]);
    const view = $derived(stack[stack.length - 1]);

    let loading = $state(false);
    let error = $state('');
    let sections = $state<Section[]>([]);
    let tracks = $state<Item[]>([]);
    let cards = $state<Item[]>([]);
    let artistInfo = $state<{ name: string; cover: string; fans: number } | null>(null);
    let query = $state('');
    let searchResults = $state<{ artists: Item[]; tracks: Item[]; albums: Item[] } | null>(null);
    let artistSheet = $state<Item | null>(null);
    let menuTrack = $state<Item | null>(null);
    let favorites = $state<Set<string>>(new Set());

    async function loadFavorites() {
        const d = await api.try<{ ids: string[] }>('/api/deezer/favorites?ids_only=true');
        if (d?.ids) favorites = new Set(d.ids);
    }

    async function toggleLove(item: Item) {
        tap();
        const next = !favorites.has(item.id);
        // Copie explicite : muter le Set en place ne déclencherait pas le rendu.
        const updated = new Set(favorites);
        if (next) updated.add(item.id); else updated.delete(item.id);
        favorites = updated;
        try {
            await api.post('/api/deezer/favorite', { id: item.id, loved: next });
            notify(next ? 'Ajouté aux favoris' : 'Retiré des favoris', 'ok', 1400);
        } catch (e) {
            const revert = new Set(favorites);
            if (next) revert.delete(item.id); else revert.add(item.id);
            favorites = revert;
            reportError(e);
        }
        menuTrack = null;
    }

    async function queueRemove(item: Item) {
        tap();
        menuTrack = null;
        try {
            await api.post('/api/deezer/queue/remove', { index: Number(item.id) });
            notify('Retiré de la file', 'ok', 1400);
            load(view);
        } catch (e) { reportError(e); }
    }

    async function queueMoveNext(item: Item) {
        tap();
        menuTrack = null;
        try {
            await api.post('/api/deezer/queue/next', { index: Number(item.id) });
            notify('Sera lu juste après', 'ok', 1400);
            load(view);
        } catch (e) { reportError(e); }
    }

    async function queueClear() {
        tap();
        try {
            const r = await api.post<{ removed: number }>('/api/deezer/queue/clear');
            notify(`${r.removed} titres retirés`, 'ok');
            load(view);
        } catch (e) { reportError(e); }
    }

    /** Ajoute un contenu entier (album, playlist, mix, artiste) à la file. */
    async function enqueueItem(item: Item, next: boolean) {
        tap();
        cardMenu = null;
        try {
            const r = await api.post<{ count: number }>('/api/deezer/enqueue',
                { type: item.type, id: item.id, next });
            notify(next ? `${r.count} titres juste après` : `${r.count} titres ajoutés`, 'ok');
        } catch (e) { reportError(e); }
    }

    let cardMenu = $state<Item | null>(null);

    async function enqueue(item: Item, next: boolean) {
        tap();
        menuTrack = null;
        try {
            const r = await api.post<{ count: number }>('/api/deezer/enqueue',
                { type: 'song', id: item.id, next });
            notify(next ? 'Sera lu juste après' : `Ajouté à la file (${r.count})`, 'ok');
        } catch (e) { reportError(e); }
    }
    let searchTimer: number | null = null;

    function push(v: View) { tap(); stack = [...stack, v]; }
    function back() { tap(); if (stack.length > 1) stack = stack.slice(0, -1); }
    function root(v: View) { tap(); stack = [v]; }

    /* ---------------------------------------------------------------- chargement */

    async function load(v: View) {
        loading = true; error = '';
        sections = []; tracks = []; cards = []; artistInfo = null; searchResults = null;
        try {
            switch (v.kind) {
                case 'home': {
                    const d = await api.get<{ sections: Section[] }>('/api/deezer/home');
                    sections = d.sections ?? [];
                    if (!sections.length) error = "Accueil indisponible : Deezer doit être ouvert depuis WinRemote.";
                    break;
                }
                case 'playlists': {
                    const d = await api.get<{ items: Item[] }>('/api/deezer/playlists');
                    cards = d.items ?? [];
                    if (!cards.length) error = "Vos playlists demandent que Deezer soit ouvert depuis WinRemote.";
                    break;
                }
                case 'charts': {
                    const d = await api.get<{ tracks: Item[] }>('/api/deezer/charts');
                    tracks = d.tracks ?? [];
                    break;
                }
                case 'queue': {
                    const d = await api.get<{ items: any[] }>('/api/deezer/queue');
                    tracks = (d.items ?? []).map((t: any) => ({
                        type: 'queue', id: String(t.index), title: t.title,
                        subtitle: t.artist, cover: t.cover, duration: 0,
                        current: !!t.current,
                    }));
                    break;
                }
                case 'recent': {
                    const d = await api.get<{ items: Item[] }>('/api/deezer/recent-searches');
                    cards = d.items ?? [];
                    break;
                }
                case 'favorites': {
                    const d = await api.get<{ items: Item[] }>('/api/deezer/favorites');
                    tracks = d.items ?? [];
                    if (!tracks.length) error = "Vos favoris demandent que Deezer soit ouvert depuis WinRemote.";
                    break;
                }
                case 'search': {
                    const d = await api.get<{ artists: Item[]; tracks: Item[]; albums: Item[] }>(
                        '/api/deezer/search?q=' + encodeURIComponent(v.q));
                    searchResults = d;
                    break;
                }
                case 'artist': {
                    const d = await api.get<any>('/api/deezer/artist/' + v.id);
                    artistInfo = { name: d.name, cover: d.cover, fans: d.fans };
                    tracks = d.tracks ?? [];
                    cards = d.albums ?? [];
                    break;
                }
                case 'tracks': {
                    const d = await api.get<{ items: Item[] }>(
                        `/api/deezer/tracks?type=${encodeURIComponent(v.type)}&id=${encodeURIComponent(v.id)}`);
                    tracks = d.items ?? [];
                    break;
                }
            }
        } catch (e: any) {
            error = e?.message || 'Chargement impossible';
        } finally {
            loading = false;
        }
    }

    // Se déclenche à chaque changement de vue : c'est la pile qui commande, il n'y
    // a pas d'autre chemin pour charger du contenu.
    $effect(() => { load(view); });

    $effect(() => { loadFavorites(); });

    function onSearch() {
        const q = query.trim();
        if (searchTimer !== null) clearTimeout(searchTimer);
        if (!q) { root({ kind: 'home' }); return; }
        searchTimer = window.setTimeout(() => root({ kind: 'search', q }), 350);
    }

    /* ------------------------------------------------------------------ actions */

    async function play(item: Item, index = 0) {
        tap();
        try {
            if (item.type === 'queue') {
                await api.post('/api/deezer/queue/play', { index: Number(item.id) });
            } else {
                await api.post('/api/deezer/play', { type: item.type, id: item.id, index });
            }
            notify('Lecture lancée', 'ok', 1400);
        } catch (e) { reportError(e); }
    }

    async function playTrackList(item: Item, index: number) {
        tap();
        const v = view;
        try {
            // Lancer un titre depuis une liste doit charger *la liste*, pas le seul
            // titre : sinon la lecture s'arrête au bout de trois minutes.
            if (v.kind === 'tracks') {
                await api.post('/api/deezer/play', { type: v.type, id: v.id, index });
            } else if (v.kind === 'artist') {
                await api.post('/api/deezer/play', { type: 'artist', id: v.id, index });
            } else {
                await api.post('/api/deezer/play', { type: 'song', id: item.id, index: 0 });
            }
            notify('Lecture lancée', 'ok', 1400);
        } catch (e) { reportError(e); }
    }

    /** Tous les artistes d'un titre.
     *
     *  La recherche publique ne renvoie qu'un seul nom, même sur un featuring :
     *  « California Love » y apparaît comme un titre de 2Pac seul, alors que Roger
     *  Troutman et Dr. Dre y figurent. Une liste d'un seul artiste n'est donc pas
     *  une preuve — on interroge le détail du titre avant de conclure.
     */
    async function openArtists(item: Item) {
        tap();
        if (item.artists && item.artists.length > 1) { artistSheet = item; return; }

        const d = await api.try<Item>('/api/deezer/track/' + item.id);
        if (d?.artists && d.artists.length > 1) {
            artistSheet = { ...d, title: item.title };
            return;
        }

        const one = d?.artists?.[0]
            ?? item.artists?.[0]
            ?? (item.artistId ? { id: item.artistId, name: item.subtitle, cover: '' } : null);
        if (one) push({ kind: 'artist', id: one.id, name: one.name });
    }

    /* Appui long sur une vignette : le menu d'ajout à la file. Un appui bref garde
       son sens habituel — on ouvre. */
    let holdTimer: number | null = null;

    function cardDown(item: Item) {
        if (item.type === 'song') return;
        holdTimer = window.setTimeout(() => { holdTimer = null; bump(); cardMenu = item; }, 480);
    }
    function cardUp() {
        if (holdTimer !== null) { clearTimeout(holdTimer); holdTimer = null; }
    }
    function cardClick(item: Item) {
        // Le menu vient de s'ouvrir sur appui long : on n'enchaîne pas l'ouverture.
        if (cardMenu) return;
        openCard(item);
    }

    function openCard(item: Item) {
        if (item.type === 'artist') push({ kind: 'artist', id: item.id, name: item.title });
        else if (item.type === 'song') play(item);
        else push({ kind: 'tracks', type: item.type, id: item.id, name: item.title });
    }

    function fmt(s?: number) {
        if (!s) return '';
        return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;
    }

    const TABS = [
        { kind: 'home' as const, label: 'Accueil' },
        { kind: 'favorites' as const, label: 'Favoris' },
        { kind: 'playlists' as const, label: 'Playlists' },
        { kind: 'charts' as const, label: 'Top' },
        { kind: 'queue' as const, label: 'File' },
    ];

    const title = $derived(
        view.kind === 'artist' ? view.name
        : view.kind === 'tracks' ? view.name
        : view.kind === 'search' ? `« ${view.q} »`
        : view.kind === 'recent' ? 'Recherches récentes'
        : view.kind === 'favorites' ? 'Favoris'
        : '');
</script>

<div class="bar">
    <div class="search">
        <Icon name="search" size={16} />
        <input placeholder="Titre, artiste, album…" bind:value={query} oninput={onSearch}
               onfocus={() => { if (!query.trim()) root({ kind: 'recent' }); }}
               autocomplete="off" autocapitalize="none" spellcheck="false">
        {#if query}
            <button onclick={() => { query = ''; root({ kind: 'home' }); }} aria-label="Effacer">
                <Icon name="x" size={15} />
            </button>
        {/if}
    </div>
</div>

{#if !music.status.connected}
    <div class="warn">
        <Icon name="music" size={15} />
        <span>Deezer n'est pas piloté. La navigation fonctionne, pas la lecture.</span>
    </div>
{/if}

{#if stack.length > 1}
    <button class="back" onclick={back}>
        <Icon name="back" size={16} /> {title || 'Retour'}
    </button>
{:else}
    <div class="tabs">
        {#each TABS as t}
            <button class:active={view.kind === t.kind} onclick={() => root({ kind: t.kind })}>
                {t.label}
            </button>
        {/each}
    </div>
{/if}

{#if loading}
    <div class="msg">Chargement…</div>
{:else if error}
    <div class="msg warn-text">{error}</div>
{/if}

{#if view.kind === 'artist' && artistInfo}
    <div class="artist-head">
        {#if artistInfo.cover}<img src={artistInfo.cover} alt="">{/if}
        <div>
            <h2>{artistInfo.name}</h2>
            {#if artistInfo.fans}<span>{artistInfo.fans.toLocaleString('fr-FR')} fans</span>{/if}
        </div>
    </div>
{/if}

{#if searchResults}
    {#if searchResults.artists?.length}
        <h3>Artistes</h3>
        <div class="hscroll">
            {#each searchResults.artists as a (a.id)}
                <button class="card round" onclick={() => cardClick(a)}
                        onpointerdown={() => cardDown(a)} onpointerup={cardUp}
                        onpointercancel={cardUp} onpointerleave={cardUp}>
                    <div class="cover">
                        {#if a.cover}<img src={a.cover} alt="" loading="lazy">
                        {:else}<Icon name="user" size={20} />{/if}
                    </div>
                    <span class="c-title">{a.title}</span>
                    <span class="c-sub">{a.subtitle}</span>
                </button>
            {/each}
        </div>
    {/if}
    {#if searchResults.albums?.length}
        <h3>Albums</h3>
        <div class="hscroll">
            {#each searchResults.albums as a (a.id)}
                <button class="card" onclick={() => cardClick(a)}
                        onpointerdown={() => cardDown(a)} onpointerup={cardUp}
                        onpointercancel={cardUp} onpointerleave={cardUp}>
                    <div class="cover">
                        {#if a.cover}<img src={a.cover} alt="" loading="lazy">
                        {:else}<Icon name="album" size={20} />{/if}
                    </div>
                    <span class="c-title">{a.title}</span>
                    <span class="c-sub">{a.subtitle}</span>
                </button>
            {/each}
        </div>
    {/if}
    {#if searchResults.tracks?.length}
        <h3>Titres</h3>
        <div class="list">
            {#each searchResults.tracks as t, i (t.id)}
                {@render trackRow(t, i)}
            {/each}
        </div>
    {/if}
{/if}

{#each sections as s (s.title)}
    {#if s.items.length}
        <h3>{s.title}</h3>
        <div class="hscroll">
            {#each s.items as it (it.type + it.id)}
                <button class="card" class:round={it.type === 'artist'} onclick={() => cardClick(it)}
                        onpointerdown={() => cardDown(it)} onpointerup={cardUp}
                        onpointercancel={cardUp} onpointerleave={cardUp}>
                    <div class="cover">
                        {#if it.cover}<img src={it.cover} alt="" loading="lazy">
                        {:else}<Icon name="album" size={20} />{/if}
                    </div>
                    <span class="c-title">{it.title}</span>
                    <span class="c-sub">{it.subtitle}</span>
                </button>
            {/each}
        </div>
    {/if}
{/each}

{#if cards.length}
    {#if view.kind === 'artist'}<h3>Discographie</h3>{/if}
    <div class="grid">
        {#each cards as it (it.type + it.id)}
            <button class="card wide" class:round={it.type === 'artist'} onclick={() => cardClick(it)}
                    onpointerdown={() => cardDown(it)} onpointerup={cardUp}
                    onpointercancel={cardUp} onpointerleave={cardUp}>
                <div class="cover">
                    {#if it.cover}<img src={it.cover} alt="" loading="lazy">
                    {:else}<Icon name="album" size={20} />{/if}
                </div>
                <span class="c-title">{it.title}</span>
                <span class="c-sub">{it.subtitle}</span>
            </button>
        {/each}
    </div>
{/if}

{#if tracks.length && !searchResults}
    {#if view.kind === 'artist'}<h3>Titres populaires</h3>{/if}
    {#if view.kind === 'tracks' || view.kind === 'artist'}
        <div class="listbar">
            <button class="playall" onclick={() => playTrackList(tracks[0], 0)}>
                <Icon name="play" size={14} /> Tout lire
            </button>
            <button class="listbtn" onclick={() => {
                const src = view.kind === 'tracks'
                    ? { type: view.type, id: view.id } : { type: 'artist', id: view.id };
                enqueueItem({ ...src, title: title, subtitle: '', cover: '' } as Item, false);
            }}>
                <Icon name="plus" size={14} /> À la file
            </button>
        </div>
    {:else if view.kind === 'queue' && tracks.length > 1}
        <div class="listbar">
            <button class="listbtn" onclick={queueClear}>
                <Icon name="trash" size={14} /> Vider la file
            </button>
            <span class="listinfo">Balayez un titre : → juste après, ← retirer</span>
        </div>
    {/if}
    <div class="list">
        {#each tracks as t, i (t.type + t.id + i)}
            {@render trackRow(t, i)}
        {/each}
    </div>
{/if}

{#snippet trackRow(t: Item, i: number)}
    {#if t.type === 'queue'}
        <TrackRow title={t.title} subtitle={t.subtitle} cover={t.cover}
                  current={t.current}
                  onplay={() => playTrackList(t, i)}
                  onmenu={() => { tap(); menuTrack = t; }}
                  onnext={() => queueMoveNext(t)}
                  onqueue={() => queueRemove(t)} />
    {:else}
        <TrackRow title={t.title} subtitle={t.subtitle} cover={t.cover}
                  duration={t.duration} loved={favorites.has(t.id)}
                  onplay={() => playTrackList(t, i)}
                  onmenu={() => { tap(); menuTrack = t; }}
                  onnext={() => enqueue(t, true)}
                  onqueue={() => enqueue(t, false)} />
    {/if}
{/snippet}

{#if menuTrack}
    <div class="modal">
        <div class="sheet">
            <div class="sheet-head">
                <h3>{menuTrack.title}</h3>
                <button onclick={() => (menuTrack = null)} aria-label="Fermer">
                    <Icon name="x" size={18} />
                </button>
            </div>
            <p class="sheet-track">{menuTrack.subtitle}</p>

            {#if menuTrack.type === 'queue'}
                <button class="sheet-row" onclick={() => queueMoveNext(menuTrack!)}>
                    <div class="thumb round"><Icon name="next" size={14} /></div>
                    <span>Lire juste après</span>
                </button>
                <button class="sheet-row" onclick={() => queueRemove(menuTrack!)}>
                    <div class="thumb round"><Icon name="trash" size={14} /></div>
                    <span>Retirer de la file</span>
                </button>
            {:else}
            <button class="sheet-row" onclick={() => toggleLove(menuTrack!)}>
                <div class="thumb round"><Icon name="heart" size={14} /></div>
                <span>{favorites.has(menuTrack.id) ? 'Retirer des favoris' : 'Ajouter aux favoris'}</span>
            </button>
            <button class="sheet-row" onclick={() => enqueue(menuTrack!, true)}>
                <div class="thumb round"><Icon name="next" size={14} /></div>
                <span>Lire juste après</span>
            </button>
            <button class="sheet-row" onclick={() => enqueue(menuTrack!, false)}>
                <div class="thumb round"><Icon name="plus" size={14} /></div>
                <span>Ajouter à la file</span>
            </button>
            <button class="sheet-row" onclick={() => { const t = menuTrack!; menuTrack = null; openArtists(t); }}>
                <div class="thumb round"><Icon name="user" size={14} /></div>
                <span>Voir les artistes</span>
                <Icon name="right" size={15} />
            </button>
            {/if}
        </div>
    </div>
{/if}

{#if cardMenu}
    <div class="modal">
        <div class="sheet">
            <div class="sheet-head">
                <h3>{cardMenu.title}</h3>
                <button onclick={() => (cardMenu = null)} aria-label="Fermer">
                    <Icon name="x" size={18} />
                </button>
            </div>
            <p class="sheet-track">{cardMenu.subtitle}</p>

            <button class="sheet-row" onclick={() => { const c = cardMenu!; cardMenu = null; openCard(c); }}>
                <div class="thumb round"><Icon name="play" size={14} /></div>
                <span>Ouvrir</span>
            </button>
            <button class="sheet-row" onclick={() => enqueueItem(cardMenu!, true)}>
                <div class="thumb round"><Icon name="next" size={14} /></div>
                <span>Lire juste après</span>
            </button>
            <button class="sheet-row" onclick={() => enqueueItem(cardMenu!, false)}>
                <div class="thumb round"><Icon name="plus" size={14} /></div>
                <span>Ajouter à la file</span>
            </button>
        </div>
    </div>
{/if}

{#if artistSheet}
    <div class="modal">
        <div class="sheet">
            <div class="sheet-head">
                <h3>Artistes du titre</h3>
                <button onclick={() => (artistSheet = null)} aria-label="Fermer">
                    <Icon name="x" size={18} />
                </button>
            </div>
            <p class="sheet-track">{artistSheet.title}</p>
            {#each artistSheet.artists ?? [] as a (a.id)}
                <button class="sheet-row"
                        onclick={() => { artistSheet = null; push({ kind: 'artist', id: a.id, name: a.name }); }}>
                    <div class="thumb round">
                        {#if a.cover}<img src={a.cover} alt="">
                        {:else}<Icon name="user" size={14} />{/if}
                    </div>
                    <span>{a.name}</span>
                    <Icon name="right" size={15} />
                </button>
            {/each}
        </div>
    </div>
{/if}

<style>
    .bar { position: sticky; top: 0; z-index: 5; background: var(--bg); padding-bottom: 10px; }
    .search {
        display: flex; align-items: center; gap: 9px;
        background: var(--bg-elev); border: 1px solid var(--line);
        border-radius: var(--r); padding: 0 12px; color: var(--text-faint);
    }
    .search input { border: none; background: none; padding: 11px 0; }
    .search button { color: var(--text-faint); display: flex; padding: 4px; }

    .warn {
        display: flex; align-items: center; gap: 9px;
        background: var(--music-soft); border: 1px solid rgba(255, 91, 110, 0.3);
        border-radius: var(--r-sm); padding: 9px 12px; margin-bottom: 11px;
        font-size: 11.5px; color: var(--music);
    }

    .tabs { display: flex; gap: 7px; margin-bottom: 14px; }
    .tabs button { font-family: var(--mono); letter-spacing: 0.04em;
        flex: 1; padding: 9px 4px; border-radius: var(--r-sm);
        background: var(--bg-elev); border: 1px solid var(--line);
        color: var(--text-dim); font-size: 12.5px; font-weight: 600;
    }
    .tabs button.active {
        background: var(--music-soft); border-color: rgba(255, 91, 110, 0.45); color: var(--music);
    }

    .back {
        display: flex; align-items: center; gap: 8px;
        padding: 9px 13px; margin-bottom: 12px;
        border-radius: var(--r-sm); background: var(--bg-elev);
        border: 1px solid var(--line); color: var(--text-dim);
        font-size: 12.5px; font-weight: 600;
        max-width: 100%; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
    }

    h3 { font-family: var(--mono); font-size: 10.5px; letter-spacing: 0.12em; text-transform: uppercase; font-weight: 650; color: var(--text-faint);
         text-transform: uppercase; letter-spacing: 0.5px; margin: 16px 0 9px; }

    .artist-head { display: flex; align-items: center; gap: 13px; margin-bottom: 6px; }
    .artist-head img { width: 68px; height: 68px; border-radius: 50%; object-fit: cover; }
    .artist-head h2 { font-size: 19px; font-weight: 700; }
    .artist-head span { font-size: 11.5px; color: var(--text-faint); }

    .hscroll {
        display: flex; gap: 11px; overflow-x: auto;
        scroll-snap-type: x proximity; padding-bottom: 4px;
    }
    .grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(104px, 1fr)); gap: 12px; }

    .card { flex: 0 0 112px; scroll-snap-align: start; text-align: left; }
    .card.wide { flex: none; width: 100%; }
    .cover {
        width: 112px; height: 112px; border-radius: 9px; overflow: hidden;
        background: var(--bg-elev-2);
        display: flex; align-items: center; justify-content: center;
        color: var(--text-faint); margin-bottom: 6px;
    }
    .card.wide .cover { width: 100%; height: auto; aspect-ratio: 1; }
    .card.round .cover { border-radius: 50%; }
    .cover img { width: 100%; height: 100%; object-fit: cover; }
    .c-title {
        display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical;
        overflow: hidden; font-size: 12px; font-weight: 600; line-height: 1.3;
    }
    .c-sub { font-family: var(--mono); display: block; font-size: 10.5px; color: var(--text-faint); margin-top: 2px;
             white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }

    .listbar { display: flex; align-items: center; gap: 8px; margin-bottom: 10px; }
    .playall {
        display: flex; align-items: center; gap: 7px;
        padding: 9px 16px; border-radius: var(--r-sm);
        background: var(--music); color: #fff; font-size: 12.5px; font-weight: 650;
    }
    .listbtn {
        display: flex; align-items: center; gap: 6px;
        padding: 9px 14px; border-radius: var(--r-sm);
        background: var(--bg-elev); border: 1px solid var(--line);
        color: var(--text-dim); font-size: 12px; font-weight: 600;
    }
    .listinfo { font-family: var(--mono); font-size: 10.5px; color: var(--text-faint); }

    .list { display: flex; flex-direction: column; }
    .row { display: flex; align-items: center; gap: 8px; padding: 5px 0; }
    .row-play { flex: 1; min-width: 0; display: flex; align-items: center; gap: 10px; text-align: left; }
    .row-play:active { opacity: 0.6; }

    .thumb {
        width: 42px; height: 42px; flex: none; border-radius: 7px; overflow: hidden;
        background: var(--bg-elev-2);
        display: flex; align-items: center; justify-content: center; color: var(--text-faint);
    }
    .thumb.round { border-radius: 50%; width: 34px; height: 34px; }
    .thumb img { width: 100%; height: 100%; object-fit: cover; }

    .row-meta { flex: 1; min-width: 0; }
    .r-title { font-size: 13px; font-weight: 600;
               white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
    .r-sub { font-size: 11px; color: var(--text-faint); margin-top: 2px;
             white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }

    .dur { font-family: var(--mono); font-size: 10.5px; color: var(--text-faint); font-variant-numeric: tabular-nums; }

    .row-artist {
        flex: none; width: 32px; height: 32px; border-radius: 50%;
        display: flex; align-items: center; justify-content: center;
        color: var(--text-faint); border: 1px solid var(--line-soft);
    }
    .row-artist:active { background: var(--bg-press); color: var(--music); }
    .row-artist.loved { color: var(--music); border-color: rgba(255, 91, 110, 0.4); }

    .msg { font-family: var(--mono); text-align: center; padding: 22px 14px; color: var(--text-faint); font-size: 12.5px; line-height: 1.6; }
    .warn-text { color: var(--warn); }

    .modal {
        position: fixed; inset: 0; z-index: 70;
        background: rgba(0, 0, 0, 0.62);
        display: flex; align-items: flex-end;
    }
    .sheet {
        width: 100%; max-height: 70vh; overflow-y: auto;
        background: var(--bg-elev); border-top: 1px solid var(--line);
        border-radius: var(--r-lg) var(--r-lg) 0 0;
        padding: 16px 16px calc(16px + var(--safe-bottom) + var(--player-space));
        animation: rise 220ms cubic-bezier(0.32, 0.72, 0, 1);
    }
    @keyframes rise { from { transform: translateY(40px); opacity: 0; } }
    .sheet-head { display: flex; align-items: center; justify-content: space-between; }
    .sheet-head h3 { margin: 0; }
    .sheet-head button { color: var(--text-dim); display: flex; }
    .sheet-track { font-family: var(--mono); font-size: 12.5px; color: var(--text-dim); margin: 4px 0 12px; }

    .sheet-row {
        width: 100%; display: flex; align-items: center; gap: 11px;
        padding: 9px 4px; border-radius: var(--r-sm);
        font-size: 13.5px; font-weight: 550; text-align: left;
    }
    .sheet-row:active { background: var(--bg-press); }
    .sheet-row span { flex: 1; min-width: 0;
                      white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
</style>
