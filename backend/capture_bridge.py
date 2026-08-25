"""Capture d'écran, par Windows Graphics Capture quand c'est possible.

Pourquoi changer de méthode
---------------------------
La capture par GDI (mss) lit le bureau tel que le gestionnaire de fenêtres le
compose. Un jeu en plein écran *exclusif* court-circuite cette composition et
s'adresse directement à la sortie graphique : GDI n'a plus rien à lire, et la
recopie restait noire. C'est la limitation que je t'avais annoncée comme définitive.

Windows Graphics Capture (WGC) est l'interface que Windows expose depuis 1803 pour
ce besoin précis — c'est celle qu'utilise OBS. Elle lit la sortie composée par le
système, donc y compris le plein écran exclusif.

Pourquoi pas DXGI Desktop Duplication
-------------------------------------
Elle marche aussi, et légèrement plus vite (40 ms contre 49 pour GDI sur cette
machine), mais elle est liée à un adaptateur graphique : sur ce PC elle ne voit que
l'écran branché au GPU qu'elle interroge, et l'écran interne lui est inaccessible
(« Failed to find DXGI output »). WGC voit les deux. Le gain de vitesse ne valait
pas la moitié des écrans.

Fonctionnement
--------------
WGC pousse les images au fil de leur production, alors que la diffusion vers le
téléphone fonctionne à la demande. On garde donc, par écran, la dernière image
reçue, qu'on encode quand on nous la réclame. Une session inutilisée s'arrête
d'elle-même : laisser tourner une capture GPU en permanence coûterait de la
batterie et des performances de jeu pour rien.

mss reste le repli : pour la vue « tous les écrans » (WGC capture un écran à la
fois) et si WGC échoue pour une raison quelconque.
"""

import io
import threading
import time

from PIL import Image

# Au-delà de ce délai sans lecture, la session est arrêtée.
IDLE_TIMEOUT = 25.0

# Délai d'attente de la toute première image après démarrage d'une session.
FIRST_FRAME_TIMEOUT = 2.5

_lock = threading.Lock()
_sessions = {}          # index d'écran -> _MonitorSession
_wgc_available = None   # None = pas encore testé


def wgc_available():
    global _wgc_available
    if _wgc_available is None:
        try:
            import windows_capture  # noqa: F401
            _wgc_available = True
        except Exception:
            _wgc_available = False
    return _wgc_available


class _MonitorSession:
    """Capture continue d'un écran, dont on ne garde que la dernière image."""

    def __init__(self, index):
        self.index = index
        self.frame = None            # ndarray BGRA
        self.error = None
        self.started_at = 0.0
        self.last_read = time.time()
        self._control = None
        self._lock = threading.Lock()

    def start(self):
        import windows_capture as wc

        capture = wc.WindowsCapture(cursor_capture=True, draw_border=False,
                                    monitor_index=self.index)

        @capture.event
        def on_frame_arrived(frame, control):
            # Le tampon appartient à la bibliothèque et sera réutilisé pour l'image
            # suivante : sans copie, on encoderait une image en cours de réécriture.
            try:
                data = frame.frame_buffer.copy()
            except Exception:
                return
            with self._lock:
                self.frame = data
            if time.time() - self.last_read > IDLE_TIMEOUT:
                control.stop()

        @capture.event
        def on_closed():
            with self._lock:
                self._control = None

        self._control = capture.start_free_threaded()
        self.started_at = time.time()

    @property
    def running(self):
        return self._control is not None

    def latest(self, wait=0.0):
        self.last_read = time.time()
        deadline = time.time() + wait
        while True:
            with self._lock:
                if self.frame is not None:
                    return self.frame
            if time.time() >= deadline:
                return None
            time.sleep(0.01)

    def stop(self):
        control, self._control = self._control, None
        if control is not None:
            try:
                control.stop()
            except Exception:
                pass


def _session_for(index):
    """Session WGC pour cet écran, démarrée si besoin. None si indisponible."""
    if not wgc_available():
        return None

    with _lock:
        session = _sessions.get(index)
        if session is not None and session.running:
            return session

        # Une session morte (écran débranché, veille) doit être remplacée, pas
        # réutilisée : ses images seraient éternellement périmées.
        if session is not None:
            session.stop()

        session = _MonitorSession(index)
        try:
            session.start()
        except Exception as exc:
            session.error = str(exc)[:120]
            _sessions[index] = session
            return None
        _sessions[index] = session
        return session


def stop_all():
    with _lock:
        for session in _sessions.values():
            session.stop()
        _sessions.clear()


# --------------------------------------------------------------------- images

def _from_wgc(index):
    session = _session_for(index)
    if session is None:
        return None
    wait = FIRST_FRAME_TIMEOUT if session.frame is None else 0.0
    data = session.latest(wait=wait)
    if data is None:
        return None
    # BGRA -> RGB, sans copie intermédiaire inutile.
    return Image.fromarray(data[:, :, 2::-1])


def _from_mss(index, get_sct):
    sct = get_sct()
    if index < 0 or index >= len(sct.monitors):
        index = 1
    shot = sct.grab(sct.monitors[index])
    return Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")


def grab(index, get_sct):
    """Image d'un écran. `get_sct` fournit l'instance mss du thread courant.

    Renvoie (image, méthode) — la méthode sert à l'afficher côté téléphone, pour
    qu'on sache si l'on regarde une capture capable de lire un jeu ou non.
    """
    # WGC capture un écran à la fois : la vue d'ensemble reste du ressort de mss.
    if index > 0:
        try:
            img = _from_wgc(index)
            if img is not None:
                return img, "wgc"
        except Exception:
            with _lock:
                session = _sessions.pop(index, None)
            if session:
                session.stop()

    return _from_mss(index, get_sct), "gdi"


def encode(img, quality=75, max_width=1600):
    """JPEG prêt à partir sur le réseau."""
    if max_width and img.width > max_width:
        ratio = max_width / img.width
        # BILINEAR plutôt que LANCZOS : à cette échelle la différence est
        # invisible sur un téléphone, et le coût est trois fois moindre.
        img = img.resize((max_width, max(1, int(img.height * ratio))), Image.BILINEAR)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=int(quality), optimize=False)
    return buf.getvalue()


def is_blank(img, threshold=0.995):
    """L'image est-elle intégralement noire ?

    Signature d'une capture qui n'a rien pu lire. On échantillonne : parcourir deux
    millions de pixels pour répondre à cette question serait absurde.
    """
    small = img.resize((64, 64)).convert("L")
    data = list(small.getdata())
    dark = sum(1 for p in data if p < 12) / len(data)
    return dark > threshold, round(dark, 4)
