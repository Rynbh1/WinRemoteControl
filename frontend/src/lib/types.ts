export interface NowPlaying {
    ok?: boolean;
    empty?: boolean;
    connected?: boolean;
    title?: string;
    trackId?: string;
    albumId?: string;
    artistId?: string;
    artist?: string;
    /** Tous les artistes crédités, invités compris. */
    artists?: { id: string; name: string; cover: string }[];
    album?: string;
    cover?: string;
    elapsed?: number;
    duration?: number;
    playing?: boolean;
    shuffle?: boolean;
    repeat?: number;
    volume?: number;
    index?: number;
    queueLength?: number;
}

export interface DeezerStatus {
    running: boolean;
    connected: boolean;
}

export interface RunningApp {
    exe: string;
    name: string;
    memory: number;
    /** Part du processeur total, tous processus de l'application confondus. */
    cpu: number;
    count: number;
}

export interface AppWindow {
    hwnd: string;
    title: string;
    exe: string;
    pid: number;
    width: number;
    height: number;
    monitor: { left: number; top: number; width: number; height: number };
    borderless: boolean;
    fullscreen: boolean;
    restorable: boolean;
}

export interface RecentApp {
    shortcut: string;
    name: string;
    at: number;
}

export interface InstalledApp {
    name: string;
    shortcut: string;
    target: string;
    exe: string;
    /** Provenance : bureau, Microsoft Store, ou menu Démarrer. */
    source: 'desktop' | 'store' | 'start';
}

export interface SystemStatus {
    cpu: number;
    ram: number;
    [k: string]: unknown;
}

export interface Device {
    id: string;
    label: string;
    ip: string;
    created: number;
    last_seen: number;
    current: boolean;
}
