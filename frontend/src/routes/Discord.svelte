<script lang="ts">
    /* Discord.
     *
     * L'état affiché vient des magasins internes de Discord, pas de son interface :
     * c'est donc l'état réel du client, indépendant de la langue et de la mise en
     * page. Voir discord_bridge.py pour le détail.
     */
    import Icon from '../components/Icon.svelte';
    import { api, reportError } from '../lib/api';
    import { notify } from '../lib/state.svelte';
    import { tap, bump } from '../lib/haptics';

    interface Member {
        id: string; name: string; avatar: string;
        muted: boolean; deafened: boolean; streaming: boolean; video: boolean;
    }
    interface State {
        ready: boolean; user: string; muted: boolean; deafened: boolean;
        connected: boolean; channelId: string; channelName: string;
        guildId: string; guildName: string; members: Member[];
    }
    interface Guild { id: string; name: string; icon: string }
    interface VoiceChannel { id: string; name: string; people: string[] }

    let status = $state({ running: false, connected: false });
    let state = $state<State | null>(null);
    let guilds = $state<Guild[]>([]);
    let openGuild = $state<Guild | null>(null);
    let channels = $state<VoiceChannel[]>([]);
    let busy = $state(false);
    let relaunching = $state(false);
    let confirmRelaunch = $state(false);
    let filter = $state('');

    async function refresh() {
        const s = await api.try<{ running: boolean; connected: boolean }>('/api/discord/status');
        if (s) status = s;
        if (!s?.connected) { state = null; return; }
        const st = await api.try<State>('/api/discord/state');
        if (st) state = st;
    }

    async function loadGuilds() {
        const d = await api.try<{ items: Guild[] }>('/api/discord/guilds');
        if (d) guilds = d.items ?? [];
    }

    async function openServer(g: Guild) {
        tap();
        openGuild = g;
        channels = [];
        const d = await api.try<{ items: VoiceChannel[] }>(
            `/api/discord/guilds/${encodeURIComponent(g.id)}/voice`);
        channels = d?.items ?? [];
    }

    async function act(path: string, label: string) {
        if (busy) return;
        busy = true;
        bump();
        try {
            await api.post('/api/discord/' + path);
            await refresh();
            if (label) notify(label, 'ok', 1200);
        } catch (e) { reportError(e); }
        finally { busy = false; }
    }

    async function join(c: VoiceChannel) {
        tap();
        try {
            await api.post('/api/discord/join', { channel_id: c.id });
            notify('Connexion à ' + c.name, 'ok');
            setTimeout(refresh, 1200);
        } catch (e) { reportError(e); }
    }

    async function relaunch() {
        confirmRelaunch = false;
        relaunching = true;
        try {
            const r = await api.post<{ connected: boolean }>('/api/discord/relaunch');
            notify(r.connected ? 'Discord piloté' : 'Discord relancé, pilotage indisponible',
                   r.connected ? 'ok' : 'error');
            await refresh();
            if (r.connected) loadGuilds();
        } catch (e) { reportError(e); }
        finally { relaunching = false; }
    }

    const shownGuilds = $derived(
        filter.trim()
            ? guilds.filter(g => g.name.toLowerCase().includes(filter.trim().toLowerCase()))
            : guilds);

    $effect(() => {
        refresh().then(() => { if (status.connected) loadGuilds(); });
        const id = setInterval(refresh, 4000);
        return () => clearInterval(id);
    });
</script>

{#if !status.running}
    <div class="card center">
        <Icon name="user" size={28} />
        <h3>Discord n'est pas ouvert</h3>
        <p>Lancez-le depuis la section Applications, puis revenez ici.</p>
    </div>
{:else if !status.connected}
    <div class="card center">
        <Icon name="user" size={28} />
        <h3>Pilotage inactif</h3>
        <p>
            Discord tourne sans le port de débogage. Chromium ne peut pas l'activer
            après coup : il faut relancer l'application. Les raccourcis sont déjà
            configurés, un simple redémarrage de Discord suffit.
        </p>
        <button class="primary" disabled={relaunching}
                onclick={() => { tap(); confirmRelaunch = true; }}>
            {relaunching ? 'Redémarrage…' : 'Redémarrer Discord'}
        </button>
    </div>
{:else if state?.ready}
    <div class="voice">
        <div class="voice-head">
            <Icon name={state.connected ? 'volume' : 'mute'} size={16} />
            <div class="voice-meta">
                {#if state.connected}
                    <div class="v-title">{state.channelName}</div>
                    <div class="v-sub">{state.guildName}</div>
                {:else}
                    <div class="v-title">Aucun salon vocal</div>
                    <div class="v-sub">{state.user}</div>
                {/if}
            </div>
        </div>

        <div class="controls">
            <button class="ctl" class:on={state.muted} disabled={busy}
                    onclick={() => act('mute', state?.muted ? 'Micro activé' : 'Micro coupé')}>
                <Icon name={state.muted ? 'mute' : 'volume'} size={20} />
                <span>{state.muted ? 'Micro coupé' : 'Micro actif'}</span>
            </button>
            <button class="ctl" class:on={state.deafened} disabled={busy}
                    onclick={() => act('deafen', state?.deafened ? 'Son rétabli' : 'Sourdine')}>
                <Icon name={state.deafened ? 'mute' : 'volume'} size={20} />
                <span>{state.deafened ? 'En sourdine' : 'Son actif'}</span>
            </button>
            <button class="ctl danger" disabled={busy || !state.connected}
                    onclick={() => act('disconnect', 'Déconnecté')}>
                <Icon name="power" size={20} />
                <span>Raccrocher</span>
            </button>
        </div>

        {#if state.connected && state.members.length}
            <div class="members">
                {#each state.members as m (m.id)}
                    <div class="member">
                        <div class="avatar">
                            {#if m.avatar}<img src={m.avatar} alt="">
                            {:else}{m.name.charAt(0).toUpperCase()}{/if}
                        </div>
                        <span class="m-name">{m.name}</span>
                        {#if m.streaming}<span class="tag live">Stream</span>{/if}
                        {#if m.deafened}<Icon name="mute" size={13} />
                        {:else if m.muted}<Icon name="mute" size={13} />{/if}
                    </div>
                {/each}
            </div>
        {/if}
    </div>

    {#if openGuild}
        <button class="back" onclick={() => { tap(); openGuild = null; }}>
            <Icon name="back" size={16} /> {openGuild.name}
        </button>
        {#if channels.length}
            <div class="list">
                {#each channels as c (c.id)}
                    <button class="chan" class:current={c.id === state.channelId} onclick={() => join(c)}>
                        <Icon name="volume" size={15} />
                        <div class="chan-meta">
                            <div class="c-name">{c.name}</div>
                            {#if c.people.length}
                                <div class="c-sub">{c.people.join(', ')}</div>
                            {/if}
                        </div>
                        {#if c.people.length}<span class="count">{c.people.length}</span>{/if}
                    </button>
                {/each}
            </div>
        {:else}
            <div class="msg">Aucun salon vocal accessible sur ce serveur.</div>
        {/if}
    {:else}
        <div class="search">
            <Icon name="search" size={16} />
            <input placeholder="Filtrer les serveurs" bind:value={filter}
                   autocomplete="off" autocapitalize="none" spellcheck="false">
        </div>
        <div class="guilds">
            {#each shownGuilds as g (g.id)}
                <button class="guild" onclick={() => openServer(g)}>
                    <div class="g-icon">
                        {#if g.icon}<img src={g.icon} alt="" loading="lazy">
                        {:else}{g.name.charAt(0).toUpperCase()}{/if}
                    </div>
                    <span>{g.name}</span>
                </button>
            {/each}
        </div>
    {/if}
{:else}
    <div class="msg">Lecture de l'état de Discord…</div>
{/if}

{#if confirmRelaunch}
    <div class="modal">
        <div class="sheet">
            <Icon name="refresh" size={26} />
            <h3>Redémarrer Discord ?</h3>
            <p>L'application va se fermer puis se rouvrir. Si vous êtes en vocal, l'appel sera coupé.</p>
            <div class="sheet-btns">
                <button onclick={() => (confirmRelaunch = false)}>Annuler</button>
                <button class="go" onclick={relaunch}>Redémarrer</button>
            </div>
        </div>
    </div>
{/if}

<style>
    .card {
        background: var(--bg-elev); border: 1px solid var(--line);
        border-radius: var(--r); padding: 20px;
    }
    .center { display: grid; justify-items: center; gap: 10px; text-align: center; color: var(--text-faint); }
    .center h3 { font-size: 15px; color: var(--text); }
    .center p { font-size: 12px; color: var(--text-dim); line-height: 1.6; }

    .primary {
        margin-top: 6px; padding: 11px 20px; border-radius: var(--r-sm);
        background: var(--accent); color: #fff; font-size: 13px; font-weight: 600;
    }
    .primary:disabled { opacity: 0.5; }

    .voice {
        background: var(--bg-elev); border: 1px solid var(--line);
        border-radius: var(--r); padding: 14px; margin-bottom: 14px;
    }
    .voice-head { display: flex; align-items: center; gap: 10px; color: var(--accent); }
    .voice-meta { min-width: 0; }
    .v-title { font-size: 14px; font-weight: 650; color: var(--text);
               white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
    .v-sub { font-size: 11px; color: var(--text-faint); margin-top: 1px; }

    .controls { display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; margin-top: 13px; }
    .ctl {
        display: flex; flex-direction: column; align-items: center; gap: 7px;
        padding: 13px 5px; border-radius: var(--r-sm);
        background: var(--bg-elev-2); border: 1px solid var(--line);
        font-size: 10.5px; font-weight: 550; color: var(--text-dim);
    }
    .ctl.on { background: var(--danger-soft); border-color: rgba(255, 95, 87, 0.42); color: var(--danger); }
    .ctl.danger { color: var(--danger); }
    .ctl:disabled { opacity: 0.4; }

    .members { margin-top: 13px; border-top: 1px solid var(--line-soft); padding-top: 11px;
               display: flex; flex-direction: column; gap: 8px; }
    .member { display: flex; align-items: center; gap: 9px; color: var(--text-faint); }
    .avatar {
        width: 26px; height: 26px; border-radius: 50%; flex: none;
        background: var(--bg-press); overflow: hidden;
        display: flex; align-items: center; justify-content: center;
        font-size: 11px; font-weight: 700; color: var(--text-dim);
    }
    .avatar img { width: 100%; height: 100%; object-fit: cover; }
    .m-name { font-family: var(--mono); flex: 1; min-width: 0; font-size: 12.5px; color: var(--text);
              white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
    .tag.live { font-size: 9.5px; font-weight: 700; padding: 2px 6px; border-radius: var(--r-sm);
                background: var(--danger-soft); color: var(--danger); }

    .search {
        display: flex; align-items: center; gap: 9px;
        background: var(--bg-elev); border: 1px solid var(--line);
        border-radius: var(--r); padding: 0 12px; color: var(--text-faint);
        margin-bottom: 11px;
    }
    .search input { border: none; background: none; padding: 11px 0; }

    .guilds { display: grid; grid-template-columns: repeat(auto-fill, minmax(74px, 1fr)); gap: 12px; }
    .guild { display: flex; flex-direction: column; align-items: center; gap: 6px; }
    .g-icon {
        width: 50px; height: 50px; border-radius: 16px; overflow: hidden;
        background: var(--bg-elev-2); border: 1px solid var(--line);
        display: flex; align-items: center; justify-content: center;
        font-size: 17px; font-weight: 700; color: var(--accent);
    }
    .g-icon img { width: 100%; height: 100%; object-fit: cover; }
    .guild span { font-size: 10px; color: var(--text-dim); text-align: center;
                  max-width: 100%; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }

    .back {
        display: flex; align-items: center; gap: 8px;
        padding: 9px 13px; margin-bottom: 11px;
        border-radius: var(--r-sm); background: var(--bg-elev);
        border: 1px solid var(--line); color: var(--text-dim);
        font-size: 12.5px; font-weight: 600;
    }

    .list {
        display: grid; gap: 1px;
        background: var(--line-soft);
        border: 1px solid var(--line-soft);
    }
    .chan {
        display: flex; align-items: center; gap: 10px;
        padding: 10px 12px;
        background: var(--bg-elev);
        color: var(--text-faint); text-align: left;
    }
    .chan.current { border-color: var(--accent-line); background: var(--accent-soft); color: var(--accent); }
    .chan-meta { flex: 1; min-width: 0; }
    .c-name { font-size: 13px; font-weight: 600; color: var(--text);
              white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
    .c-sub { font-family: var(--mono); font-size: 10.5px; color: var(--text-faint); margin-top: 2px;
             white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
    .count {
        flex: none; min-width: 22px; text-align: center;
        font-size: 11px; font-weight: 700; padding: 3px 7px;
        border-radius: var(--r-sm); background: var(--bg-press); color: var(--text-dim);
    }

    .msg { font-family: var(--mono); text-align: center; padding: 24px 14px; color: var(--text-faint); font-size: 12.5px; line-height: 1.6; }

    .modal {
        position: fixed; inset: 0; z-index: 70;
        background: rgba(0, 0, 0, 0.6);
        display: flex; align-items: flex-end; justify-content: center;
        padding: 16px 16px calc(16px + var(--safe-bottom) + var(--player-space));
    }
    .sheet {
        width: 100%; max-width: 420px;
        background: var(--bg-elev); border: 1px solid var(--line);
        border-radius: var(--r-lg); padding: 20px;
        display: grid; justify-items: center; gap: 9px; text-align: center;
        color: var(--warn);
        animation: rise 200ms cubic-bezier(0.32, 0.72, 0, 1);
    }
    @keyframes rise { from { transform: translateY(24px); opacity: 0; } }
    .sheet h3 { font-size: 16px; color: var(--text); }
    .sheet p { font-size: 12.5px; color: var(--text-dim); line-height: 1.55; }
    .sheet-btns { display: flex; gap: 9px; width: 100%; margin-top: 8px; }
    .sheet-btns button {
        flex: 1; padding: 12px; border-radius: var(--r-sm);
        border: 1px solid var(--line); background: var(--bg-elev-2);
        color: var(--text); font-size: 13.5px; font-weight: 600;
    }
    .sheet-btns .go { background: var(--accent); border-color: var(--accent); color: #fff; }
</style>
