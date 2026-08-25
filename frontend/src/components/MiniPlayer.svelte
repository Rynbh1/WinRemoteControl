<script lang="ts">
    /* Mini-lecteur permanent.
     *
     * Le reproche principal fait à l'ancienne version : pour changer de morceau il
     * fallait quitter ce qu'on faisait et rejoindre l'onglet Musique. Ici la barre
     * reste en bas de toutes les sections, et se déplie d'un appui pour donner
     * pochette, position et volume.
     */
    import Icon from './Icon.svelte';
    import Slider from './Slider.svelte';
    import { api, reportError } from '../lib/api';
    import {
        music, musicControl, go, nav, notify,
        sleepTimer, startSleepTimer, cancelSleepTimer,
    } from '../lib/state.svelte';
    import { tap } from '../lib/haptics';

    const now = $derived(music.now);
    const hasTrack = $derived(!!now.title);

    // Sur un featuring, ART_NAME ne nomme que l'artiste principal : « California
    // Love » s'affichait « 2Pac » alors que Roger Troutman et Dr. Dre y figurent.
    const artistLine = $derived(
        now.artists?.length ? now.artists.map(a => a.name).join(', ') : (now.artist ?? ''));
    const progress = $derived(now.duration ? music.elapsed / now.duration : 0);

    function fmt(s: number) {
        if (!Number.isFinite(s) || s < 0) s = 0;
        const m = Math.floor(s / 60);
        return `${m}:${String(Math.floor(s % 60)).padStart(2, '0')}`;
    }

    async function seek(f: number) {
        music.seeking = false;
        music.elapsed = Math.round(f * (now.duration || 0));
        await api.try('/api/deezer/seek', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ percent: f }),
        });
    }

    async function volume(f: number) {
        await api.try('/api/deezer/volume', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ level: f }),
        });
    }

    function act(a: string) { tap(); musicControl(a); }

    /* ------------------------------------------------------------- paroles */

    interface Line { at: number | null; text: string }

    let showLyrics = $state(false);
    let lyrics = $state<Line[]>([]);
    let lyricsFor = $state('');
    let lyricsText = $state('');
    let lyricsLoading = $state(false);

    async function openLyrics() {
        tap();
        showLyrics = true;
        const id = String(now.trackId ?? '');
        if (!id || lyricsFor === id) return;
        lyricsLoading = true;
        try {
            const d = await api.try<{ lines: Line[]; text: string }>(
                '/api/deezer/lyrics/' + encodeURIComponent(id));
            lyrics = d?.lines ?? [];
            lyricsText = d?.text ?? '';
            lyricsFor = id;
        } finally { lyricsLoading = false; }
    }

    // Ligne en cours : la dernière dont l'horodatage est déjà passé.
    const activeLine = $derived((() => {
        let idx = -1;
        for (let i = 0; i < lyrics.length; i++) {
            const at = lyrics[i].at;
            if (at !== null && at <= music.elapsed) idx = i;
        }
        return idx;
    })());

    $effect(() => {
        // Suivre la ligne courante n'a de sens que si l'on regarde les paroles.
        if (!showLyrics || activeLine < 0) return;
        document.querySelector('.lyric.on')?.scrollIntoView(
            { block: 'center', behavior: 'smooth' });
    });

    /* ------------------------------------------------- favori et minuterie */

    let loved = $state(false);
    let lovedFor = '';

    $effect(() => {
        const id = String(now.trackId ?? '');
        if (!id || id === lovedFor) return;
        lovedFor = id;
        api.try<{ ids: string[] }>('/api/deezer/favorites?ids_only=true')
            .then(d => { loved = !!d?.ids?.includes(id); });
    });

    async function toggleLove() {
        tap();
        const id = String(now.trackId ?? '');
        if (!id) return;
        const next = !loved;
        loved = next;
        try {
            await api.post('/api/deezer/favorite', { id, loved: next });
            notify(next ? 'Ajouté aux favoris' : 'Retiré des favoris', 'ok', 1400);
        } catch (e) {
            loved = !next;
            reportError(e);
        }
    }

    let showTimer = $state(false);
    const TIMERS = [15, 30, 45, 60];

    const timerLeft = $derived(
        sleepTimer.endsAt
            ? Math.max(0, Math.round((sleepTimer.endsAt - Date.now()) / 60000))
            : 0);
</script>

{#if showLyrics}
    <div class="sheet-wrap">
        <div class="lyrics-head">
            <div class="t">
                <div>{now.title}</div>
                <div>{artistLine}</div>
            </div>
            <button onclick={() => { tap(); showLyrics = false; }} aria-label="Fermer">
                <Icon name="x" size={20} />
            </button>
        </div>
        <div class="lyrics-body">
            {#if lyricsLoading}
                <p class="plain">Chargement des paroles…</p>
            {:else if lyrics.length}
                {#each lyrics as line, i (i)}
                    {#if line.text}
                        <div class="lyric" class:on={i === activeLine}>{line.text}</div>
                    {:else}
                        <div class="lyric blank"></div>
                    {/if}
                {/each}
            {:else if lyricsText}
                <p class="plain">{lyricsText}</p>
            {:else}
                <p class="plain">Deezer ne fournit pas de paroles pour ce titre.</p>
            {/if}
        </div>
    </div>
{/if}

{#if hasTrack}
    <div class="player" class:expanded={music.expanded}>
        <div class="bar-progress"><div style:width="{progress * 100}%"></div></div>

        <div class="row">
            <button class="cover" onclick={() => { tap(); music.expanded = !music.expanded; }}
                    aria-label="Déplier le lecteur">
                {#if now.cover}
                    <img src={now.cover} alt="" />
                {:else}
                    <Icon name="music" size={17} />
                {/if}
            </button>

            <button class="meta" onclick={() => { tap(); music.expanded = !music.expanded; }}>
                <div class="title">{now.title}</div>
                <div class="artist">{artistLine}</div>
            </button>

            <button class="ctl" onclick={() => act('prev')} aria-label="Précédent">
                <Icon name="prev" size={19} />
            </button>
            <button class="ctl main" onclick={() => act('playpause')}
                    aria-label={now.playing ? 'Pause' : 'Lecture'}>
                <Icon name={now.playing ? 'pause' : 'play'} size={17} />
            </button>
            <button class="ctl" onclick={() => act('next')} aria-label="Suivant">
                <Icon name="next" size={19} />
            </button>
        </div>

        {#if music.expanded}
            <div class="panel">
                <div class="times">
                    <span>{fmt(music.elapsed)}</span>
                    <span>{fmt(now.duration ?? 0)}</span>
                </div>
                <Slider value={progress} color="var(--music)"
                        onpreview={(f) => { music.seeking = true;
                                            music.elapsed = Math.round(f * (now.duration || 0)); }}
                        oncommit={seek} />

                <div class="vol">
                    <Icon name="volume" size={16} />
                    <div class="vol-slide">
                        <Slider value={now.volume ?? 0} color="var(--music)" oncommit={volume} />
                    </div>
                </div>

                <div class="extras">
                    <button class:on={now.shuffle} onclick={() => act('shuffle')}>
                        <Icon name="shuffle" size={17} /> Aléatoire
                    </button>
                    <button class:on={(now.repeat ?? 0) > 0} onclick={() => act('repeat')}>
                        <Icon name="repeat" size={17} /> Répéter
                    </button>
                    <button class:on={loved} onclick={toggleLove}>
                        <Icon name="heart" size={17} /> {loved ? 'Aimé' : 'Aimer'}
                    </button>
                </div>

                <div class="extras">
                    <button onclick={openLyrics}>
                        <Icon name="list" size={17} /> Paroles
                    </button>
                    <button class:on={!!sleepTimer.endsAt}
                            onclick={() => { tap(); showTimer = !showTimer; }}>
                        <Icon name="clock" size={17} />
                        {sleepTimer.endsAt ? `${timerLeft} min` : 'Minuterie'}
                    </button>
                    {#if nav.route !== 'music'}
                        <button onclick={() => { tap(); music.expanded = false; go('music'); }}>
                            <Icon name="music" size={17} /> Ouvrir
                        </button>
                    {/if}
                </div>

                {#if showTimer}
                    <div class="timers">
                        {#if sleepTimer.endsAt}
                            <button class="wide" onclick={() => { tap(); cancelSleepTimer(); showTimer = false; }}>
                                Annuler la minuterie ({timerLeft} min)
                            </button>
                        {:else}
                            {#each TIMERS as t}
                                <button onclick={() => { tap(); startSleepTimer(t); showTimer = false;
                                                         notify(`Musique coupée dans ${t} min`, 'ok'); }}>
                                    {t} min
                                </button>
                            {/each}
                        {/if}
                    </div>
                {/if}
            </div>
        {/if}
    </div>
{/if}

<style>
    /* Barre d'état d'éditeur : collée en bas, opaque, alignée sur la grille. */
    .player {
        position: fixed; z-index: 30;
        left: 0; right: 0; bottom: 0;
        background: var(--bg-elev);
        border-top: 1px solid var(--line);
        padding-bottom: var(--safe-bottom);
    }

    .bar-progress { height: 2px; background: var(--line); }
    .bar-progress div { height: 100%; background: var(--music); transition: width 400ms linear; }

    .row {
        height: var(--player-h);
        display: flex; align-items: center; gap: 9px;
        padding: 0 11px 0 0;
    }

    .cover {
        width: var(--player-h); height: var(--player-h); flex: none;
        overflow: hidden;
        background: var(--bg-elev-2);
        border-right: 1px solid var(--line);
        display: flex; align-items: center; justify-content: center;
        color: var(--music);
    }
    .cover img { width: 100%; height: 100%; object-fit: cover; }

    .meta { flex: 1; min-width: 0; text-align: left; padding: 0 2px; }
    .title {
        font-size: 12.5px; font-weight: 600;
        white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
    }
    .artist {
        font-family: var(--mono);
        font-size: 10.5px; color: var(--text-faint); margin-top: 2px;
        white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
    }

    .ctl {
        width: 32px; height: 32px; flex: none;
        display: flex; align-items: center; justify-content: center;
        border-radius: var(--r-sm); color: var(--text-dim);
    }
    .ctl:active { background: var(--bg-press); }
    .ctl.main { background: var(--music); color: var(--bg); }

    .panel { padding: 2px 16px 14px; }
    .times {
        display: flex; justify-content: space-between;
        font-family: var(--mono);
        font-size: 10.5px; color: var(--text-faint);
        font-variant-numeric: tabular-nums;
    }

    .vol { display: flex; align-items: center; gap: 10px; color: var(--text-dim); }
    .vol-slide { flex: 1; }

    .timers { display: grid; grid-template-columns: repeat(4, 1fr); gap: 7px; margin-top: 7px; }
    .timers button {
        padding: 9px 3px; border-radius: var(--r-sm);
        background: var(--bg-elev-2); border: 1px solid var(--line);
        color: var(--text-dim); font-size: 11.5px; font-weight: 600;
    }
    .timers .wide { grid-column: 1 / -1; color: var(--music); }

    .sheet-wrap {
        position: fixed; inset: 0; z-index: 80;
        background: rgba(0, 0, 0, 0.72);
        display: flex; flex-direction: column;
    }
    .lyrics-head {
        display: flex; align-items: center; gap: 12px;
        padding: calc(var(--safe-top) + 14px) 16px 12px;
        border-bottom: 1px solid var(--line);
        background: var(--bg-elev);
    }
    .lyrics-head .t { flex: 1; min-width: 0; }
    .lyrics-head .t div:first-child { font-size: 14px; font-weight: 650;
        white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
    .lyrics-head .t div:last-child { font-size: 11px; color: var(--text-dim); }
    .lyrics-head button { color: var(--text-dim); display: flex; }

    .lyrics-body {
        flex: 1; overflow-y: auto;
        padding: 22px 20px calc(30px + var(--safe-bottom));
        background: var(--bg);
    }
    .lyric {
        font-size: 16px; line-height: 1.75; color: var(--text-faint);
        padding: 3px 0; transition: color 200ms;
    }
    .lyric.on { color: var(--music); font-weight: 700; }
    .lyric.blank { height: 10px; }
    .plain { white-space: pre-wrap; font-size: 14px; line-height: 1.7; color: var(--text-dim); }

    .extras { display: flex; gap: 8px; margin-top: 6px; }
    .extras button {
        flex: 1;
        display: flex; align-items: center; justify-content: center; gap: 6px;
        padding: 9px 4px;
        border-radius: var(--r-sm);
        background: var(--bg-elev-2);
        border: 1px solid var(--line);
        font-family: var(--mono);
        font-size: 10.5px; font-weight: 500;
        color: var(--text-dim);
    }
    .extras button.on { color: var(--music); border-color: var(--music); background: var(--music-soft); }
</style>
