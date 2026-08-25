/* Accès à l'API du serveur.
 *
 * Un point d'entrée unique pour deux raisons : la perte de session (401) doit
 * ramener partout au même écran de couplage, et une coupure réseau doit être
 * signalée une seule fois plutôt qu'à chaque appel.
 */

type Listener = (locked: boolean) => void;

let lockedListener: Listener | null = null;
export function onSessionLost(fn: Listener) { lockedListener = fn; }

let errorListener: ((msg: string) => void) | null = null;
export function onApiError(fn: (msg: string) => void) { errorListener = fn; }

export class ApiError extends Error {
    status: number;
    constructor(message: string, status: number) {
        super(message);
        this.status = status;
    }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
    let res: Response;
    try {
        res = await fetch(path, init);
    } catch {
        throw new ApiError('PC injoignable', 0);
    }

    if (res.status === 401) {
        lockedListener?.(true);
        throw new ApiError('Session expirée', 401);
    }

    let body: any = null;
    if (res.status !== 204) {
        try { body = await res.json(); } catch { body = null; }
    }

    if (!res.ok) {
        throw new ApiError(body?.detail || `Erreur ${res.status}`, res.status);
    }
    return body as T;
}

export const api = {
    get: <T,>(path: string) => request<T>(path),

    post: <T,>(path: string, data?: unknown) =>
        request<T>(path, {
            method: 'POST',
            headers: data === undefined ? undefined : { 'Content-Type': 'application/json' },
            body: data === undefined ? undefined : JSON.stringify(data),
        }),

    /** Variante silencieuse : renvoie null au lieu de lever. Pour les appels
     *  d'agrément (rafraîchissements de fond) dont l'échec ne doit rien casser. */
    async try<T>(path: string, init?: RequestInit): Promise<T | null> {
        try { return await request<T>(path, init); }
        catch { return null; }
    },
};

export function reportError(e: unknown) {
    const msg = e instanceof Error ? e.message : 'Erreur inattendue';
    // Une session perdue affiche déjà l'écran de couplage : inutile d'y ajouter
    // une notification qui ferait doublon.
    if (e instanceof ApiError && e.status === 401) return;
    errorListener?.(msg);
}
