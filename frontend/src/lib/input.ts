/* Canal d'entrées temps réel.
 *
 * Le pavé produit jusqu'à 60 gestes par seconde. En HTTP, chacun payait une
 * requête complète — connexion, en-têtes, vérification du cookie — soit bien plus
 * que l'injection de l'entrée elle-même. Sur une connexion ouverte en permanence,
 * un geste ne coûte plus qu'une trame minuscule (mesuré : 1,464 ms → 0,009 ms).
 *
 * Le repli HTTP reste actif : si le canal tombe, le pavé continue de fonctionner,
 * simplement moins vite.
 */

import { Socket } from './ws';
import { api } from './api';

let socket: Socket | null = null;

export function openInput(onUnauthorized?: () => void) {
    if (socket) return;
    socket = new Socket('/ws/input', { onUnauthorized });
    socket.open();
}

export function closeInput() {
    socket?.close();
    socket = null;
}

export function inputReady() { return socket?.connected ?? false; }

function send(msg: unknown, fallback: () => void) {
    if (!socket?.send(msg)) fallback();
}

export function move(dx: number, dy: number, precise = false) {
    if (dx === 0 && dy === 0) return;
    send({ t: 'm', x: dx, y: dy, p: precise ? 1 : 0 },
         () => { api.try('/api/mouse/move', {
             method: 'POST', headers: { 'Content-Type': 'application/json' },
             body: JSON.stringify({ dx, dy }) }); });
}

export function scrollHorizontal(dx: number) {
    send({ t: 'hs', x: dx }, () => { /* pas d'équivalent HTTP : geste d'agrément */ });
}

export function sideButton(which: 'back' | 'forward') {
    send({ t: 'sb', b: which }, () => {
        api.try('/api/keyboard/hotkey', {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ combo: which === 'back' ? 'alt+left' : 'alt+right' }),
        });
    });
}

/** Enfonce une touche et l'y laisse — indispensable pour un jeu. */
export function keyDown(key: string) {
    send({ t: 'kd', k: key }, () => { /* le maintien exige le canal ouvert */ });
}

export function keyUp(key: string) {
    send({ t: 'ku', k: key }, () => { /* idem */ });
}

export function click(button: 'left' | 'right' | 'middle' = 'left', double = false) {
    send({ t: 'c', b: button, dbl: double },
         () => { api.try('/api/mouse/click', {
             method: 'POST', headers: { 'Content-Type': 'application/json' },
             body: JSON.stringify({ button, double }) }); });
}

export function buttonDown() {
    send({ t: 'd' }, () => { api.try('/api/mouse/down', { method: 'POST' }); });
}

export function buttonUp() {
    send({ t: 'u' }, () => { api.try('/api/mouse/up', { method: 'POST' }); });
}

export function scroll(dy: number) {
    send({ t: 's', y: dy },
         () => { api.try('/api/mouse/scroll', {
             method: 'POST', headers: { 'Content-Type': 'application/json' },
             body: JSON.stringify({ dy }) }); });
}
