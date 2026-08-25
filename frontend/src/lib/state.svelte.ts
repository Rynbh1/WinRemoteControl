/* État partagé de l'application.
 *
 * Tout ce qui doit survivre à un changement de section vit ici : la session, le
 * lecteur (piloté depuis le mini-lecteur, quelle que soit la page affichée), les
 * notifications, les préférences.
 *
 * C'est le remède de fond au défaut de l'ancienne version : deux modules y
 * lisaient et écrivaient le même DOM par sélecteurs globaux, si bien qu'un
 * gestionnaire de la page Musique s'appliquait aussi aux boutons de la page
 * Applications. Ici l'état est nommé, partagé explicitement, et le DOM appartient
 * à un seul composant.
 */

import { Socket } from './ws';
import { api } from './api';
import type { NowPlaying, DeezerStatus } from './types';

export type Route =
    'home' | 'trackpad' | 'keyboard' | 'screen' | 'apps' | 'files' | 'discord'
    | 'system' | 'music';

/* ------------------------------------------------------------------ session */

export const session = $state({
    locked: false,
    checked: false,
});

/* ---------------------------------------------------------------- notifications */

export interface Toast { id: number; text: string; kind: 'info' | 'ok' | 'error'; }

let toastSeq = 0;
export const toasts = $state<{ items: Toast[] }>({ items: [] });

export function notify(text: string, kind: Toast['kind'] = 'info', ms = 2600) {
    const id = ++toastSeq;
    toasts.items = [...toasts.items, { id, text, kind }];
    setTimeout(() => { toasts.items = toasts.items.filter(t => t.id !== id); }, ms);
}

/* ------------------------------------------------------------------- machine */

export const pc = $state({
    name: 'PC',
    online: true,
});

/* ---------------------------------------------------------------- navigation */

export const nav = $state<{ route: Route; drawer: boolean }>({
    route: (localStorage.getItem('route') as Route) || 'home',
    drawer: false,
});

export function go(route: Route) {
    nav.route = route;
    nav.drawer = false;
    localStorage.setItem('route', route);
}

/* ---------------------------------------------------------- préférences */

function num(key: string, fallback: number) {
    const v = Number(localStorage.getItem(key));
    return Number.isFinite(v) && v > 0 ? v : fallback;
}

export const prefs = $state({
    sensitivity: num('sensitivity', 1.4),
    naturalScroll: localStorage.getItem('naturalScroll') === 'on',
    // Mode « précis » : le curseur est repositionné, donc pas d'accélération
    // Windows — mais les jeux, qui lisent le Raw Input, ne voient rien. Le mode
    // relatif reste la valeur par défaut puisqu'il fonctionne partout.
    precise: localStorage.getItem('precise') === 'on',
});

export function savePref<K extends keyof typeof prefs>(key: K, value: (typeof prefs)[K]) {
    prefs[key] = value;
    localStorage.setItem(key as string, typeof value === 'boolean'
        ? (value ? 'on' : 'off') : String(value));
}

/* ------------------------------------------------------------------- musique */

export const music = $state({
    status: { running: false, connected: false } as DeezerStatus,
    now: {} as NowPlaying,
    /** Position affichée, avancée localement entre deux messages du serveur pour
     *  que la barre progresse de façon continue plutôt que par à-coups d'une
     *  seconde. Remise à la valeur réelle à chaque message. */
    elapsed: 0,
    seeking: false,
    expanded: false,
});

let musicSocket: Socket | null = null;
let tick: number | null = null;

/* Minuterie de sommeil.
 *
 * Le compte à rebours vit dans le téléphone : c'est lui qui enverra la mise en
 * pause. Conséquence assumée — si l'application est fermée avant l'échéance, la
 * musique continue. La faire tenir par le serveur supposerait un état persistant
 * pour une fonction qu'on utilise en s'endormant, l'écran allumé.
 */
export const sleepTimer = $state<{ endsAt: number | null }>({ endsAt: null });
let sleepHandle: number | null = null;

export function startSleepTimer(minutes: number) {
    cancelSleepTimer();
    sleepTimer.endsAt = Date.now() + minutes * 60000;
    sleepHandle = window.setTimeout(() => {
        sleepTimer.endsAt = null;
        sleepHandle = null;
        if (music.now.playing) musicControl('playpause');
        notify('Musique arrêtée', 'ok');
    }, minutes * 60000);
}

export function cancelSleepTimer() {
    if (sleepHandle !== null) { clearTimeout(sleepHandle); sleepHandle = null; }
    sleepTimer.endsAt = null;
}

export function startMusic() {
    if (musicSocket) return;

    // Le serveur pousse un objet plat : { connected, title, artist, elapsed… },
    // et { connected: false } quand le pont n'est pas joignable.
    musicSocket = new Socket('/ws/deezer', {
        onMessage: (data) => {
            if (!data || typeof data !== 'object') return;
            music.status = { running: !!data.connected, connected: !!data.connected };
            if (data.connected && !data.empty && data.title) {
                music.now = data as NowPlaying;
                if (!music.seeking) music.elapsed = data.elapsed || 0;
            } else {
                music.now = {};
                music.elapsed = 0;
            }
        },
        onUnauthorized: () => { session.locked = true; },
    });
    musicSocket.open();

    // Avance locale de la position : une image par seconde suffit pour une durée
    // affichée, et évite de solliciter le réseau pour une information qu'on peut
    // déduire.
    tick = window.setInterval(() => {
        if (music.now.playing && !music.seeking) {
            const d = music.now.duration || 0;
            if (music.elapsed < d) music.elapsed += 1;
        }
    }, 1000);
}

export function stopMusic() {
    musicSocket?.close();
    musicSocket = null;
    if (tick !== null) { clearInterval(tick); tick = null; }
}

export function musicRetry() { musicSocket?.retryNow(); }

export async function musicControl(action: string) {
    await api.try('/api/deezer/control', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ action }),
    });
}
