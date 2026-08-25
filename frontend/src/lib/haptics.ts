/* Retour haptique.
 *
 * Sur un pavé tactile sans repère visuel, une vibration brève confirme qu'un clic
 * est parti — sans elle on ne sait pas si le geste a été pris en compte. iOS ne
 * gère pas navigator.vibrate : l'appel est silencieusement ignoré, et l'appareil
 * reste utilisable.
 */

let enabled = localStorage.getItem('haptics') !== 'off';

export function hapticsEnabled() { return enabled; }

export function setHaptics(on: boolean) {
    enabled = on;
    localStorage.setItem('haptics', on ? 'on' : 'off');
}

export function tap(ms = 8) {
    if (!enabled) return;
    try { navigator.vibrate?.(ms); } catch { /* non géré : sans conséquence */ }
}

export function bump() { tap(18); }
