<script lang="ts">
    import Icon from '../components/Icon.svelte';
    import Slider from '../components/Slider.svelte';
    import Sparkline from '../components/Sparkline.svelte';
    import { api, reportError } from '../lib/api';
    import { notify, pc } from '../lib/state.svelte';
    import { tap, hapticsEnabled, setHaptics } from '../lib/haptics';
    import type { Device } from '../lib/types';

    interface Monitor {
        uid: string; name: string; width: number; height: number;
        brightness: number; is_native: boolean; method: string;
    }
    interface AudioApp { pid: number; name: string; volume: number; muted: boolean }
    interface Audio { master: { volume: number; muted: boolean }; apps: AudioApp[] }
    interface Network {
        ip: string; port: number; url: string;
        mdns: string; mdnsUrl: string; mdnsActive: boolean;
        https: boolean; httpsUrl: string;
    }
    interface Sensors {
        battery?: { percent: number; plugged: boolean; minutesLeft: number | null };
        disks: { mount: string; total: number; used: number; percent: number }[];
        network: { sent: number; received: number };
        temperatures: { label: string; current: number }[];
    }

    let cpu = $state(0);
    let ram = $state(0);
    let history = $state<{ cpu: number[]; ram: number[] }>({ cpu: [], ram: [] });
    let monitors = $state<Monitor[]>([]);
    let audio = $state<Audio | null>(null);
    let sensors = $state<Sensors | null>(null);
    let devices = $state<Device[]>([]);
    let pin = $state('');
    let haptics = $state(hapticsEnabled());
    let timerMinutes = $state(30);
    let network = $state<Network | null>(null);
    let showQr = $state(false);
    let scheduled = $state<number | null>(null);

    type Confirm = { kind: 'shutdown' | 'sleep' | 'restart' | 'hibernate'; label: string };
    let confirm = $state<Confirm | null>(null);

    async function refreshStatus() {
        const d = await api.try<{ cpu: number; ram: number }>('/api/system/status');
        if (d) { cpu = Math.round(d.cpu ?? 0); ram = Math.round(d.ram ?? 0); }
        const h = await api.try<{ cpu: number[]; ram: number[] }>('/api/system/history');
        if (h) history = { cpu: h.cpu ?? [], ram: h.ram ?? [] };
    }

    async function refreshSlow() {
        const [m, a, s, dv, n] = await Promise.all([
            api.try<Monitor[]>('/api/monitors'),
            api.try<Audio>('/api/audio'),
            api.try<Sensors>('/api/system/sensors'),
            api.try<{ items: Device[]; pin: string }>('/api/auth/devices'),
            api.try<Network>('/api/network'),
        ]);
        if (Array.isArray(m)) monitors = m;
        if (a) audio = a;
        if (s) sensors = s;
        if (dv) { devices = dv.items ?? []; pin = dv.pin ?? ''; }
        if (n) network = n;
    }

    async function setBrightness(uid: string, value: number) {
        try { await api.post('/api/monitors/brightness', { uid, brightness: Math.round(value * 100) }); }
        catch (e) { reportError(e); }
    }

    async function setMaster(volume?: number, muted?: boolean) {
        try {
            await api.post('/api/audio/master', { volume, muted });
            if (audio) audio.master = {
                volume: volume ?? audio.master.volume,
                muted: muted ?? audio.master.muted,
            };
        } catch (e) { reportError(e); }
    }

    async function setApp(app: AudioApp, volume?: number, muted?: boolean) {
        try {
            await api.post('/api/audio/app', { name: app.name, volume, muted });
            if (volume !== undefined) app.volume = volume;
            if (muted !== undefined) app.muted = muted;
        } catch (e) { reportError(e); }
    }

    async function displayMode(mode: string, label: string) {
        tap();
        try { await api.post('/api/display/mode', { mode }); notify(label, 'ok'); }
        catch (e) { reportError(e); }
    }

    async function power(kind: Confirm['kind']) {
        tap();
        confirm = null;
        const routes: Record<string, string> = {
            shutdown: '/api/system/shutdown', sleep: '/api/system/sleep',
            restart: '/api/system/restart', hibernate: '/api/system/hibernate',
        };
        try {
            await api.post(routes[kind], kind === 'shutdown' ? { minutes: 0 } : undefined);
            notify('Commande envoyée', 'ok');
        } catch (e) { reportError(e); }
    }

    async function lock() {
        tap();
        try { await api.post('/api/system/lock'); notify('Session verrouillée', 'ok'); }
        catch (e) { reportError(e); }
    }

    async function scheduleShutdown() {
        tap();
        try {
            const r = await api.post<{ at: number }>('/api/system/shutdown',
                                                     { minutes: timerMinutes });
            scheduled = r.at;
            notify(`Extinction dans ${timerMinutes} min`, 'ok');
        } catch (e) { reportError(e); }
    }

    async function cancelShutdown() {
        tap();
        try {
            await api.post('/api/system/shutdown/cancel');
            scheduled = null;
            notify('Extinction annulée', 'ok');
        } catch (e) { reportError(e); }
    }

    async function revoke(d: Device) {
        tap();
        try {
            await api.post('/api/auth/devices/revoke', { id: d.id });
            notify('Appareil révoqué', 'ok');
            refreshSlow();
        } catch (e) { reportError(e); }
    }

    async function newPin() {
        tap();
        const code = String(Math.floor(Math.random() * 1e6)).padStart(6, '0');
        try {
            await api.post('/api/auth/pin', { pin: code });
            pin = code;
            notify('Nouveau code : ' + code, 'ok', 6000);
        } catch (e) { reportError(e); }
    }

    function ago(ts: number) {
        if (!ts) return 'jamais vu';
        const s = Date.now() / 1000 - ts;
        if (s < 90) return "à l'instant";
        if (s < 3600) return `il y a ${Math.round(s / 60)} min`;
        if (s < 86400) return `il y a ${Math.round(s / 3600)} h`;
        return `il y a ${Math.round(s / 86400)} j`;
    }

    function go(n: number) {
        return n >= 1 ? `${n.toFixed(1)} Go` : `${Math.round(n * 1024)} Mo`;
    }

    $effect(() => {
        refreshStatus(); refreshSlow();
        const fast = setInterval(refreshStatus, 3000);
        const slow = setInterval(refreshSlow, 12000);
        return () => { clearInterval(fast); clearInterval(slow); };
    });

    const MODES = [
        { mode: 'internal', label: 'Écran PC seul', icon: 'laptop' as const },
        { mode: 'extend',   label: 'Étendu',        icon: 'grid' as const },
        { mode: 'clone',    label: 'Dupliqué',      icon: 'album' as const },
        { mode: 'external', label: 'Écran ext.',    icon: 'monitor' as const },
    ];

    const TIMERS = [15, 30, 60, 120];
</script>

<div class="card">
    <h3><Icon name="cpu" size={16} /> Ressources</h3>
    <div class="gauge">
        <div class="gauge-head"><span>Processeur</span><b class:hot={cpu > 85}>{cpu}%</b></div>
        <Sparkline values={history.cpu} color="var(--accent)" />
    </div>
    <div class="gauge">
        <div class="gauge-head"><span>Mémoire vive</span><b class:hot={ram > 88}>{ram}%</b></div>
        <Sparkline values={history.ram} color="var(--warn)" />
    </div>
    {#if history.cpu.length < 3}
        <p class="hint">La courbe se construit au fil de la consultation.</p>
    {/if}
</div>

{#if audio}
    <div class="card">
        <h3><Icon name="volume" size={16} /> Son</h3>
        <div class="mon">
            <div class="mon-head">
                <button class="mute" class:on={audio.master.muted}
                        onclick={() => { tap(); setMaster(undefined, !audio!.master.muted); }}
                        aria-label="Couper le son">
                    <Icon name={audio.master.muted ? 'mute' : 'volume'} size={15} />
                </button>
                <span class="mon-name">Volume principal</span>
                <b>{Math.round(audio.master.volume * 100)}%</b>
            </div>
            <Slider value={audio.master.volume} oncommit={(v) => setMaster(v)} />
        </div>

        {#each audio.apps as app (app.name)}
            <div class="mon">
                <div class="mon-head">
                    <button class="mute" class:on={app.muted}
                            onclick={() => { tap(); setApp(app, undefined, !app.muted); }}
                            aria-label="Couper cette application">
                        <Icon name={app.muted ? 'mute' : 'volume'} size={15} />
                    </button>
                    <span class="mon-name">{app.name.replace(/\.exe$/i, '')}</span>
                    <b>{Math.round(app.volume * 100)}%</b>
                </div>
                <Slider value={app.volume} color="var(--music)"
                        oncommit={(v) => setApp(app, v)} />
            </div>
        {:else}
            <p class="hint">Aucune application ne joue de son en ce moment.</p>
        {/each}
    </div>
{/if}

{#if sensors}
    <div class="card">
        <h3><Icon name="battery" size={16} /> Machine</h3>
        {#if sensors.battery}
            <div class="line">
                <Icon name="battery" size={15} />
                <span>Batterie</span>
                <b>{sensors.battery.percent}%{sensors.battery.plugged ? ' · secteur' : ''}</b>
            </div>
            {#if sensors.battery.minutesLeft}
                <p class="hint">Autonomie estimée : {Math.floor(sensors.battery.minutesLeft / 60)} h {sensors.battery.minutesLeft % 60} min</p>
            {/if}
        {/if}
        {#each sensors.disks as d (d.mount)}
            <div class="line">
                <Icon name="disk" size={15} />
                <span>{d.mount}</span>
                <b class:hot={d.percent > 90}>{d.percent}% · {go(d.total - d.used)} libres</b>
            </div>
        {/each}
        <div class="line">
            <Icon name="wifi" size={15} />
            <span>Réseau</span>
            <b>{go(sensors.network.received / 1073741824)} reçus</b>
        </div>
        {#if sensors.temperatures.length}
            {#each sensors.temperatures as t (t.label)}
                <div class="line"><Icon name="sun" size={15} /><span>{t.label}</span><b>{t.current} °C</b></div>
            {/each}
        {:else}
            <p class="hint">
                Windows n'expose pas les températures sans pilote dédié : je préfère
                ne rien afficher plutôt qu'une valeur inventée.
            </p>
        {/if}
    </div>
{/if}

<div class="card">
    <h3><Icon name="sun" size={16} /> Écrans</h3>
    {#each monitors as m (m.uid)}
        <div class="mon">
            <div class="mon-head">
                <Icon name={m.is_native ? 'laptop' : 'monitor'} size={15} />
                <span class="mon-name">{m.name}</span>
                <span class="res">{m.width}×{m.height}</span>
                <b>{m.brightness}%</b>
            </div>
            <Slider value={m.brightness / 100} color="var(--warn)"
                    oncommit={(v) => setBrightness(m.uid, v)} />
        </div>
    {:else}
        <p class="hint">Aucun écran pilotable détecté.</p>
    {/each}
    {#if monitors.some(m => m.brightness === 0)}
        <p class="hint">
            Une luminosité à 0 % signifie que le pilote ne remonte pas sa valeur à
            Windows — le réglage part quand même à l'écran.
        </p>
    {/if}
</div>

<div class="card">
    <h3><Icon name="monitor" size={16} /> Mode d'affichage</h3>
    <div class="grid">
        {#each MODES as m}
            <button class="tile" onclick={() => displayMode(m.mode, m.label)}>
                <Icon name={m.icon} size={19} />
                <span>{m.label}</span>
            </button>
        {/each}
    </div>
</div>

<div class="card">
    <h3><Icon name="clock" size={16} /> Extinction programmée</h3>
    {#if scheduled}
        <div class="line">
            <Icon name="clock" size={15} />
            <span>Extinction prévue</span>
            <b>{new Date(scheduled * 1000).toLocaleTimeString('fr-FR', { hour: '2-digit', minute: '2-digit' })}</b>
        </div>
        <button class="wide danger" onclick={cancelShutdown}>Annuler l'extinction</button>
    {:else}
        <div class="timers">
            {#each TIMERS as t}
                <button class:active={timerMinutes === t} onclick={() => { tap(); timerMinutes = t; }}>
                    {t < 60 ? `${t} min` : `${t / 60} h`}
                </button>
            {/each}
        </div>
        <button class="wide" onclick={scheduleShutdown}>
            Éteindre dans {timerMinutes < 60 ? `${timerMinutes} min` : `${timerMinutes / 60} h`}
        </button>
    {/if}
</div>

<div class="card">
    <h3><Icon name="power" size={16} /> Alimentation</h3>
    <div class="grid">
        <button class="tile warn" onclick={lock}>
            <Icon name="lock" size={19} /><span>Verrouiller</span>
        </button>
        <button class="tile" onclick={() => { tap(); confirm = { kind: 'sleep', label: 'Mettre en veille' }; }}>
            <Icon name="moon" size={19} /><span>Veille</span>
        </button>
        <button class="tile" onclick={() => { tap(); confirm = { kind: 'hibernate', label: 'Veille prolongée' }; }}>
            <Icon name="moon" size={19} /><span>Veille prol.</span>
        </button>
        <button class="tile" onclick={() => { tap(); confirm = { kind: 'restart', label: 'Redémarrer le PC' }; }}>
            <Icon name="refresh" size={19} /><span>Redémarrer</span>
        </button>
    </div>
    <button class="wide danger" onclick={() => { tap(); confirm = { kind: 'shutdown', label: 'Éteindre le PC' }; }}>
        Éteindre maintenant
    </button>
</div>

{#if network}
    <div class="card">
        <h3><Icon name="wifi" size={16} /> Accès au serveur</h3>

        <div class="line">
            <Icon name="link" size={15} />
            <span>Nom réseau</span>
            <b>{network.mdnsActive ? network.mdns : 'indisponible'}</b>
        </div>
        <div class="line">
            <Icon name="laptop" size={15} />
            <span>Adresse IP</span>
            <b>{network.ip}:{network.port}</b>
        </div>

        <button class="wide" onclick={() => { tap(); showQr = !showQr; }}>
            {showQr ? 'Masquer' : 'Afficher'} le QR de connexion
        </button>
        {#if showQr}
            <div class="qr">
                <img src="/api/network/qr?target=mdns" alt="QR code de connexion">
                <p class="hint">
                    À scanner depuis un autre appareil du réseau. Le QR pointe sur
                    <b>{network.mdns}</b> plutôt que sur l'adresse IP : ce nom reste
                    valable même quand le routeur en attribue une autre.
                </p>
            </div>
        {/if}

        <p class="hint">
            {#if network.https}
                Écoute chiffrée active sur {network.httpsUrl}.
            {:else}
                Connexion en clair, sur le réseau local uniquement. Le chiffrement
                (variable <b>WINREMOTE_HTTPS=1</b>) débloque la lecture du
                presse-papiers du téléphone et le fonctionnement hors ligne, deux
                choses qu'iOS réserve aux contextes sécurisés — au prix d'un
                certificat à approuver une fois dans les réglages.
            {/if}
        </p>
    </div>
{/if}

<div class="card">
    <h3><Icon name="lock" size={16} /> Appareils couplés</h3>
    <div class="pin-row">
        <div>
            <div class="pin-label">Code de couplage</div>
            <div class="pin-code">{pin || '······'}</div>
        </div>
        <button class="mini" onclick={newPin}><Icon name="refresh" size={14} /> Changer</button>
    </div>
    {#each devices as d (d.id)}
        <div class="dev">
            <Icon name={d.current ? 'check' : 'user'} size={15} />
            <div class="dev-meta">
                <div class="dev-name">{d.label}{d.current ? ' · cet appareil' : ''}</div>
                <div class="dev-sub">{d.ip || 'adresse inconnue'} · {ago(d.last_seen)}</div>
            </div>
            {#if !d.current}
                <button class="mini danger" onclick={() => revoke(d)}>Révoquer</button>
            {/if}
        </div>
    {/each}
</div>

<div class="card">
    <h3><Icon name="sliders" size={16} /> Préférences</h3>
    <label class="switch">
        <input type="checkbox" checked={haptics}
               onchange={(e) => { haptics = e.currentTarget.checked; setHaptics(haptics); }}>
        <span>Retour haptique au toucher</span>
    </label>
    <p class="hint">Machine : {pc.name}</p>
</div>

{#if confirm}
    <div class="modal">
        <div class="sheet">
            <Icon name={confirm.kind === 'restart' ? 'refresh'
                        : confirm.kind === 'shutdown' ? 'power' : 'moon'} size={26} />
            <h3>{confirm.label} ?</h3>
            <p>Tout travail non enregistré sera perdu.</p>
            <div class="sheet-btns">
                <button onclick={() => (confirm = null)}>Annuler</button>
                <button class="go" onclick={() => power(confirm!.kind)}>Confirmer</button>
            </div>
        </div>
    </div>
{/if}

<style>
    .card {
        background: var(--bg-elev); border: 1px solid var(--line);
        border-radius: var(--r); padding: 14px; margin-bottom: 12px;
    }
    h3 {
        display: flex; align-items: center; gap: 8px;
        font-family: var(--mono); font-size: 10.5px; letter-spacing: 0.12em; text-transform: uppercase; font-weight: 650; color: var(--text-dim); margin-bottom: 13px;
    }

    .gauge + .gauge { margin-top: 14px; }
    .gauge-head { font-family: var(--mono);
        display: flex; justify-content: space-between; align-items: baseline;
        font-size: 12.5px; color: var(--text-dim); margin-bottom: 4px;
    }
    .gauge-head b { color: var(--text); font-variant-numeric: tabular-nums; }
    b.hot { color: var(--warn); }

    .mon + .mon { margin-top: 8px; border-top: 1px solid var(--line-soft); padding-top: 8px; }
    .mon-head { font-family: var(--mono); display: flex; align-items: center; gap: 8px; font-size: 12.5px; color: var(--text-dim); }
    .mon-name { color: var(--text); font-weight: 600;
                white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
    .res { font-family: var(--mono); font-size: 10.5px; color: var(--text-faint); }
    .mon-head b { margin-left: auto; color: var(--text); font-variant-numeric: tabular-nums; }

    .mute {
        width: 26px; height: 26px; flex: none; border-radius: 50%;
        display: flex; align-items: center; justify-content: center;
        color: var(--text-dim); border: 1px solid var(--line);
    }
    .mute.on { color: var(--danger); border-color: rgba(255, 95, 87, 0.4); background: var(--danger-soft); }

    .line { font-family: var(--mono);
        display: flex; align-items: center; gap: 9px;
        padding: 7px 0; font-size: 12.5px; color: var(--text-faint);
    }
    .line span { flex: 1; color: var(--text-dim); }
    .line b { color: var(--text); font-variant-numeric: tabular-nums; font-size: 12px; }

    .grid { display: grid; grid-template-columns: repeat(2, 1fr); gap: 8px; }

    .tile {
        display: flex; flex-direction: column; align-items: center; gap: 7px;
        padding: 15px 6px; border-radius: var(--r-sm);
        background: var(--bg-elev-2); border: 1px solid var(--line);
        font-size: 11.5px; font-weight: 550; color: var(--text-dim);
        text-align: center;
    }
    .tile:active { background: var(--bg-press); }
    .tile.warn { color: var(--warn); }

    .wide {
        width: 100%; margin-top: 10px; padding: 12px;
        border-radius: var(--r-sm);
        background: var(--bg-elev-2); border: 1px solid var(--line);
        color: var(--text); font-size: 13px; font-weight: 600;
    }
    .wide.danger { background: var(--danger-soft); border-color: rgba(255, 95, 87, 0.4); color: var(--danger); }

    .timers { display: grid; grid-template-columns: repeat(4, 1fr); gap: 7px; }
    .timers button { font-family: var(--mono); letter-spacing: 0.04em;
        padding: 10px 4px; border-radius: var(--r-sm);
        background: var(--bg-elev-2); border: 1px solid var(--line);
        color: var(--text-dim); font-size: 12px; font-weight: 600;
    }
    .timers button.active {
        background: var(--accent-soft); border-color: var(--accent-line); color: var(--accent);
    }

    .pin-row {
        display: flex; align-items: center; justify-content: space-between;
        padding-bottom: 12px; margin-bottom: 10px;
        border-bottom: 1px solid var(--line-soft);
    }
    .pin-label { font-size: 11px; color: var(--text-faint); }
    .pin-code { font-family: var(--mono); font-size: 21px; font-weight: 700; letter-spacing: 4px;
                font-variant-numeric: tabular-nums; }

    .dev { display: flex; align-items: center; gap: 10px; padding: 8px 0; color: var(--text-faint); }
    .dev-meta { flex: 1; min-width: 0; }
    .dev-name { font-size: 12.5px; font-weight: 600; color: var(--text);
                white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
    .dev-sub { font-family: var(--mono); font-size: 10.5px; color: var(--text-faint); margin-top: 1px; }

    .mini { font-family: var(--mono); letter-spacing: 0.04em;
        flex: none; display: flex; align-items: center; gap: 5px;
        padding: 6px 11px; border-radius: var(--r-sm);
        border: 1px solid var(--line); background: var(--bg-elev-2);
        font-size: 11px; font-weight: 600; color: var(--text-dim);
    }
    .mini.danger { color: var(--danger); border-color: rgba(255, 95, 87, 0.35); }

    .hint { font-family: var(--mono); font-size: 11px; color: var(--text-faint); line-height: 1.6; margin-top: 10px; }
    .hint b { color: var(--text-dim); }

    .qr { display: grid; justify-items: center; margin-top: 12px; }
    .qr img {
        width: 190px; height: 190px;
        border-radius: var(--r-sm); background: #fff; padding: 8px;
    }

    .switch { display: flex; align-items: center; gap: 9px; font-size: 12.5px; color: var(--text-dim); }
    .switch input { width: auto; accent-color: var(--accent); }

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
    .sheet h3 { font-size: 16px; color: var(--text); margin: 0; display: block; }
    .sheet p { font-size: 12.5px; color: var(--text-dim); }

    .sheet-btns { display: flex; gap: 9px; width: 100%; margin-top: 8px; }
    .sheet-btns button {
        flex: 1; padding: 12px; border-radius: var(--r-sm);
        border: 1px solid var(--line); background: var(--bg-elev-2);
        color: var(--text); font-size: 13.5px; font-weight: 600;
    }
    .sheet-btns .go { background: var(--danger); border-color: var(--danger); color: #fff; }
</style>
