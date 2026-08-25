/* WebSocket qui se rétablit tout seul.
 *
 * Le téléphone coupe ses connexions dès que l'écran s'éteint ou que l'on change
 * d'application. Sans rétablissement automatique, on revenait à une interface
 * figée qu'il fallait recharger à la main. La temporisation croît à chaque échec
 * pour ne pas marteler un PC éteint, et la reconnexion est immédiate au retour
 * au premier plan.
 */

export interface SocketOptions {
    onMessage?: (data: any) => void;
    onOpen?: () => void;
    onClose?: (code: number) => void;
    /** Appelé quand le serveur refuse la session (code 4401). */
    onUnauthorized?: () => void;
}

export class Socket {
    private url: string;
    private opts: SocketOptions;
    private sock: WebSocket | null = null;
    private timer: number | null = null;
    private attempt = 0;
    private wanted = false;

    constructor(path: string, opts: SocketOptions = {}) {
        const proto = location.protocol === 'https:' ? 'wss' : 'ws';
        this.url = `${proto}://${location.host}${path}`;
        this.opts = opts;
    }

    get connected() {
        return this.sock?.readyState === WebSocket.OPEN;
    }

    open() {
        this.wanted = true;
        this.connect();
    }

    close() {
        this.wanted = false;
        if (this.timer !== null) { clearTimeout(this.timer); this.timer = null; }
        const s = this.sock;
        this.sock = null;
        try { s?.close(); } catch { /* déjà fermée */ }
    }

    send(msg: unknown): boolean {
        const s = this.sock;
        if (!s || s.readyState !== WebSocket.OPEN) return false;
        try { s.send(typeof msg === 'string' ? msg : JSON.stringify(msg)); return true; }
        catch { return false; }
    }

    /** Force une tentative immédiate (retour de l'application au premier plan). */
    retryNow() {
        if (!this.wanted || this.connected) return;
        this.attempt = 0;
        if (this.timer !== null) { clearTimeout(this.timer); this.timer = null; }
        this.connect();
    }

    private connect() {
        if (!this.wanted) return;
        if (this.sock && this.sock.readyState <= WebSocket.OPEN) return;

        const sock = new WebSocket(this.url);
        this.sock = sock;

        sock.onopen = () => { this.attempt = 0; this.opts.onOpen?.(); };

        sock.onmessage = (e) => {
            if (!this.opts.onMessage) return;
            try { this.opts.onMessage(JSON.parse(e.data)); }
            catch { this.opts.onMessage(e.data); }
        };

        sock.onclose = (e) => {
            if (this.sock === sock) this.sock = null;
            this.opts.onClose?.(e.code);
            if (e.code === 4401) { this.wanted = false; this.opts.onUnauthorized?.(); return; }
            this.schedule();
        };

        sock.onerror = () => { /* onclose suit toujours : rien à faire ici */ };
    }

    private schedule() {
        if (!this.wanted || this.timer !== null) return;
        // 0,4 s, 0,8 s, 1,6 s… plafonné à 8 s.
        const delay = Math.min(400 * 2 ** this.attempt, 8000);
        this.attempt++;
        this.timer = window.setTimeout(() => { this.timer = null; this.connect(); }, delay);
    }
}
