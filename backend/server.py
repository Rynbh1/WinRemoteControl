import os
import sys

# Fichier de log de débogage immédiat
BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def log_debug(line: str):
    """Écrit une ligne dans debug.txt en conservant un historique borné
    (évite une croissance illimitée du fichier au fil des redémarrages)."""
    path = os.path.join(BASE_DIR, "debug.txt")
    try:
        lines = []
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8", errors="ignore") as f:
                lines = f.readlines()
        lines.append(line + "\n")
        lines = lines[-200:]
        with open(path, "w", encoding="utf-8") as f:
            f.writelines(lines)
    except Exception:
        pass


log_debug(f"Script server.py charge a {sys.executable}")

import socket
import threading
import webbrowser
import io
import time
import subprocess
import urllib.request
import urllib.parse
import json
import asyncio
import secrets
import hashlib
from typing import Optional
from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect, Request
from fastapi.responses import Response, JSONResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
import pyautogui
import win_input
import mss
from PIL import Image, ImageDraw
import pystray

# Configuration de PyAutoGUI
# Désactiver le fail-safe pour éviter le plantage du script si le curseur va dans un coin
pyautogui.FAILSAFE = False
# IMPORTANT : pyautogui insère par défaut une pause de 0.1s après CHAQUE action
# (mouvement, clic, frappe...). Sur un trackpad/clavier distant piloté en temps réel,
# ça plafonne le débit à ~10 actions/seconde et rend l'appli visiblement lente.
# On désactive cette pause : la fluidité prime, les appels HTTP sont déjà throttlés côté client.
pyautogui.PAUSE = 0

# Répertoires statiques
STATIC_DIR = os.path.join(BASE_DIR, "static")

# Création de l'application FastAPI
app = FastAPI(title="Windows Remote Control Server")

# Boucle d'événements du serveur, mémorisée au démarrage. Les combos s'exécutent
# dans un thread (leurs étapes sont bloquantes) mais certaines actions — le
# pilotage de Deezer — sont asynchrones : il faut pouvoir les replanifier ici.
MAIN_LOOP = None


@app.on_event("startup")
async def _remember_loop():
    global MAIN_LOOP
    MAIN_LOOP = asyncio.get_running_loop()

    # Les inventaires coûtent une seconde et demie à froid. On les prépare tout
    # de suite, dans un thread, pour que la première consultation depuis le
    # téléphone soit déjà instantanée.
    import apps_bridge as _apps
    threading.Thread(target=_apps.prewarm, daemon=True).start()

# Modèles de données
class MouseMove(BaseModel):
    dx: float
    dy: float

class MouseClick(BaseModel):
    button: str  # "left", "right", "middle"
    double: Optional[bool] = False

class MouseScroll(BaseModel):
    dy: float

class KeyboardType(BaseModel):
    text: str

class KeyboardPress(BaseModel):
    key: str

class KeyboardHotkey(BaseModel):
    combo: str

class ScreenClick(BaseModel):
    x_percent: float
    y_percent: float
    button: Optional[str] = "left"
    monitor: Optional[int] = 1

class MonitorBrightnessSet(BaseModel):
    uid: str
    brightness: int


# ==========================================================================
# AUTHENTIFICATION (code PIN)
# ==========================================================================
AUTH_CONFIG_PATH = os.path.join(BASE_DIR, "auth_config.json")
SESSIONS_PATH    = os.path.join(BASE_DIR, "sessions.json")
SESSION_COOKIE   = "winremote_session"
# Pas d'expiration : l'appareil couplé reste autorisé à vie
# (cookie navigateur = 10 ans, session côté serveur = permanente)
SESSION_MAX_AGE  = 60 * 60 * 24 * 365 * 10  # 10 ans en secondes pour le cookie

# token -> {"label", "ip", "created", "last_seen"}. Un simple ensemble de jetons
# ne permettait ni de savoir quel appareil était couplé, ni d'en révoquer un seul :
# vingt-deux jetons anonymes s'étaient accumulés sans qu'on puisse faire le tri.
SESSIONS: dict = {}
LOGIN_ATTEMPTS = {}    # ip -> [timestamps des échecs récents]
MAX_LOGIN_ATTEMPTS = 6
LOGIN_WINDOW_SECONDS = 300

# La date de dernière activité change à chaque requête ; l'écrire sur disque à
# chaque fois serait absurde. On ne persiste qu'au-delà de cet intervalle.
_LAST_SEEN_FLUSH = 300.0
_last_seen_flush_at = 0.0


def _device_label(user_agent: str) -> str:
    """Nom lisible déduit de l'en-tête User-Agent, pour reconnaître l'appareil."""
    ua = user_agent or ""
    for needle, label in (
        ("iPhone", "iPhone"), ("iPad", "iPad"), ("Android", "Android"),
        ("Macintosh", "Mac"), ("Windows", "PC Windows"), ("Linux", "Linux"),
    ):
        if needle in ua:
            return label
    return "Appareil inconnu"


def _load_sessions():
    """Charge les sessions persistées, en migrant l'ancien format si besoin."""
    try:
        if not os.path.exists(SESSIONS_PATH):
            return
        with open(SESSIONS_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        return

    # Ancien format : une simple liste de jetons. On la convertit sans rien
    # révoquer — l'appareil déjà couplé ne doit pas avoir à ressaisir le PIN.
    for token in data.get("tokens", []):
        if isinstance(token, str):
            SESSIONS[token] = {"label": "Appareil couplé (avant mise à jour)",
                               "ip": "", "created": 0, "last_seen": 0}

    for token, meta in (data.get("devices") or {}).items():
        if isinstance(token, str) and isinstance(meta, dict):
            SESSIONS[token] = {
                "label": meta.get("label") or "Appareil inconnu",
                "ip": meta.get("ip") or "",
                "created": meta.get("created") or 0,
                "last_seen": meta.get("last_seen") or 0,
            }


def _save_sessions():
    """Persiste les sessions sur disque."""
    global _last_seen_flush_at
    try:
        with open(SESSIONS_PATH, "w", encoding="utf-8") as f:
            json.dump({"devices": SESSIONS}, f, indent=1)
        _last_seen_flush_at = time.time()
    except Exception as e:
        log_debug(f"Impossible de sauvegarder les sessions : {e}")


def _generate_pin() -> str:
    return f"{secrets.randbelow(1000000):06d}"


def _save_config(pin: str):
    try:
        with open(AUTH_CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump({"pin": pin}, f)
    except Exception as e:
        log_debug(f"Impossible d'enregistrer le code PIN : {e}")


def _load_or_create_pin() -> str:
    try:
        if os.path.exists(AUTH_CONFIG_PATH):
            with open(AUTH_CONFIG_PATH, "r", encoding="utf-8") as f:
                cfg = json.load(f)
                if cfg.get("pin"):
                    return cfg["pin"]
    except Exception:
        pass
    pin = _generate_pin()
    _save_config(pin)
    return pin


# Chargement au démarrage
CURRENT_PIN = _load_or_create_pin()
_load_sessions()
log_debug(f"Code PIN actuel : {CURRENT_PIN}  |  Appareils couplés : {len(SESSIONS)}")


def regenerate_pin() -> str:
    global CURRENT_PIN
    CURRENT_PIN = _generate_pin()
    _save_config(CURRENT_PIN)
    # On ne révoque PAS les sessions existantes — l'appareil déjà couplé
    # reste autorisé. Le nouveau PIN sert uniquement pour coupler un nouveau appareil.
    log_debug(f"Code PIN régénéré : {CURRENT_PIN}")
    return CURRENT_PIN


def revoke_all_devices():
    """Révoque tous les appareils couplés (ils devront re-saisir le PIN)."""
    SESSIONS.clear()
    _save_sessions()
    log_debug("Tous les appareils ont été révoqués.")


# Un appareil qui n'a plus donné signe de vie depuis cette durée est oublié.
# Volontairement long : le couplage doit rester permanent à l'usage normal, la
# purge ne vise que les jetons abandonnés (dont ceux qu'ont laissés mes tests).
SESSION_IDLE_DAYS = 90


def _purge_stale_sessions():
    """Oublie les appareils inactifs depuis très longtemps.

    Appelé une fois au démarrage : ni assez fréquent pour surprendre, ni assez
    rare pour laisser le fichier grossir indéfiniment.
    """
    cutoff = time.time() - SESSION_IDLE_DAYS * 86400
    stale = [t for t, meta in SESSIONS.items()
             if (meta.get("last_seen") or meta.get("created") or 0) < cutoff]
    # Les jetons de l'ancien format n'ont pas de date : on les garde, faute de
    # pouvoir distinguer un appareil réel d'un résidu.
    stale = [t for t in stale
             if (SESSIONS[t].get("last_seen") or SESSIONS[t].get("created") or 0) > 0]
    for token in stale:
        SESSIONS.pop(token, None)
    if stale:
        _save_sessions()
        log_debug(f"{len(stale)} appareil(s) inactif(s) oublié(s).")
    return len(stale)


def _touch(token: str):
    """Note l'activité de l'appareil, en n'écrivant sur disque que rarement."""
    global _last_seen_flush_at
    meta = SESSIONS.get(token)
    if meta is None:
        return
    now = time.time()
    meta["last_seen"] = now
    if now - _last_seen_flush_at > _LAST_SEEN_FLUSH:
        _save_sessions()


def is_authenticated(request: Request) -> bool:
    token = request.cookies.get(SESSION_COOKIE)
    if not token or token not in SESSIONS:
        return False
    _touch(token)
    return True


def _check_rate_limit(ip: str) -> bool:
    now = time.time()
    attempts = [t for t in LOGIN_ATTEMPTS.get(ip, []) if now - t < LOGIN_WINDOW_SECONDS]
    LOGIN_ATTEMPTS[ip] = attempts
    return len(attempts) < MAX_LOGIN_ATTEMPTS


def _record_failed_attempt(ip: str):
    LOGIN_ATTEMPTS.setdefault(ip, []).append(time.time())


# Nettoyage au démarrage, une fois les fonctions définies : les jetons oubliés
# depuis trois mois disparaissent, les appareils réellement utilisés restent.
_purge_stale_sessions()

AUTH_PUBLIC_PATHS = {"/api/auth/login", "/api/auth/check"}


@app.middleware("http")
async def auth_middleware(request: Request, call_next):
    path = request.url.path
    if path.startswith("/api/") and path not in AUTH_PUBLIC_PATHS:
        if not is_authenticated(request):
            return JSONResponse({"detail": "Authentification requise"}, status_code=401)
    return await call_next(request)


class AuthLogin(BaseModel):
    pin: str


@app.post("/api/auth/login")
def auth_login(data: AuthLogin, request: Request, response: Response):
    ip = request.client.host if request.client else "unknown"
    if not _check_rate_limit(ip):
        raise HTTPException(status_code=429, detail="Trop de tentatives. Réessayez dans quelques minutes.")
    if not secrets.compare_digest(data.pin.strip(), CURRENT_PIN):
        _record_failed_attempt(ip)
        raise HTTPException(status_code=401, detail="Code PIN incorrect.")
    token = secrets.token_urlsafe(32)
    now = time.time()
    SESSIONS[token] = {
        "label": _device_label(request.headers.get("user-agent", "")),
        "ip": ip,
        "created": now,
        "last_seen": now,
    }
    _save_sessions()  # persiste immédiatement sur disque
    # Cookie permanent (10 ans) — l'appareil est couplé à vie
    response.set_cookie(SESSION_COOKIE, token, max_age=SESSION_MAX_AGE, httponly=True, samesite="lax")
    log_debug(f"Nouvel appareil couplé depuis {ip}")
    return {"ok": True}


@app.get("/api/auth/check")
def auth_check(request: Request):
    return {"ok": is_authenticated(request)}




@app.post("/api/auth/logout")
def auth_logout(request: Request, response: Response):
    token = request.cookies.get(SESSION_COOKIE)
    if token:
        SESSIONS.pop(token, None)
        _save_sessions()
    response.delete_cookie(SESSION_COOKIE)
    return {"ok": True}


def _device_id(token: str) -> str:
    """Identifiant public d'un appareil.

    On n'expose jamais le jeton lui-même : il vaut mot de passe. Une empreinte
    tronquée suffit à désigner l'appareil à révoquer.
    """
    return hashlib.sha256(token.encode()).hexdigest()[:12]


@app.get("/api/auth/devices")
def auth_devices(request: Request):
    """Appareils couplés, le plus récemment actif en premier."""
    current = request.cookies.get(SESSION_COOKIE)
    items = []
    for token, meta in SESSIONS.items():
        items.append({
            "id": _device_id(token),
            "label": meta.get("label") or "Appareil inconnu",
            "ip": meta.get("ip") or "",
            "created": meta.get("created") or 0,
            "last_seen": meta.get("last_seen") or 0,
            "current": token == current,
        })
    items.sort(key=lambda d: d["last_seen"], reverse=True)
    return {"items": items, "pin": CURRENT_PIN}


class DeviceRevoke(BaseModel):
    id: str


@app.post("/api/auth/devices/revoke")
def auth_device_revoke(data: DeviceRevoke, request: Request):
    current = request.cookies.get(SESSION_COOKIE)
    for token in list(SESSIONS):
        if _device_id(token) != data.id:
            continue
        # Se déconnecter soi-même par ce chemin laisserait l'application dans un
        # état incohérent (cookie encore présent) : on renvoie vers /logout.
        if token == current:
            raise HTTPException(
                status_code=400,
                detail="C'est l'appareil courant. Utilisez la déconnexion.")
        SESSIONS.pop(token, None)
        _save_sessions()
        log_debug(f"Appareil révoqué : {data.id}")
        return {"ok": True}
    raise HTTPException(status_code=404, detail="Appareil introuvable")


class PinChange(BaseModel):
    pin: str


@app.post("/api/auth/pin")
def auth_pin_change(data: PinChange):
    """Change le code de couplage. Les appareils déjà couplés le restent."""
    pin = (data.pin or "").strip()
    if not (pin.isdigit() and len(pin) == 6):
        raise HTTPException(status_code=400, detail="Le code doit comporter 6 chiffres.")
    global CURRENT_PIN
    CURRENT_PIN = pin
    _save_config(pin)
    log_debug("Code PIN modifié depuis l'application.")
    return {"ok": True, "pin": pin}


def ws_is_authenticated(websocket: WebSocket) -> bool:
    token = websocket.cookies.get(SESSION_COOKIE)
    if not token or token not in SESSIONS:
        return False
    _touch(token)
    return True


# Récupérer l'adresse IP locale active
def get_local_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(('10.254.254.254', 1))
        ip = s.getsockname()[0]
    except Exception:
        ip = '127.0.0.1'
    finally:
        s.close()
    return ip

LOCAL_IP = get_local_ip()
PORT = 8000

# Écoute chiffrée, désactivée par défaut. Un certificat auto-signé fait afficher un
# avertissement à Safari tant qu'on ne l'a pas approuvé dans les réglages d'iOS, et
# basculer tout le serveur en HTTPS casserait le signet existant. Elle s'ajoute donc
# à l'écoute claire, sur un autre port, quand on en a besoin — c'est ce qui débloque
# la lecture du presse-papiers du téléphone et les service workers, qu'iOS réserve
# aux contextes sécurisés.
HTTPS_ENABLED = os.environ.get("WINREMOTE_HTTPS", "").lower() in ("1", "true", "on")
HTTPS_PORT = 8443

# ==========================================================================
# SOURIS ET CLAVIER (repli HTTP)
#
# Le pavé tactile et le clavier passent normalement par /ws/input, bien plus
# rapide. Ces endpoints restent le chemin de secours quand le canal temps réel
# est fermé, et le seul chemin pour les commandes ponctuelles — touches
# multimédia, raccourcis, saisie de texte.
# ==========================================================================

@app.post("/api/mouse/move")
def mouse_move(data: MouseMove):
    try:
        # Déplacement relatif injecté par SendInput : c'est le seul que voient les
        # jeux, qui lisent le Raw Input et ignorent un repositionnement de curseur.
        win_input.move_relative(data.dx, data.dy)
        return {"status": "success"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/mouse/click")
def mouse_click(data: MouseClick):
    try:
        win_input.click(data.button, bool(data.double))
        return {"status": "success"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/mouse/scroll")
def mouse_scroll(data: MouseScroll):
    try:
        win_input.scroll(data.dy / 100.0)
        return {"status": "success"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/mouse/down")
def mouse_down():
    try:
        win_input.button_down("left")
        return {"status": "success"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/mouse/up")
def mouse_up():
    try:
        win_input.button_up("left")
        return {"status": "success"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/keyboard/type")
def keyboard_type(data: KeyboardType):
    """Écrit un texte sur le PC.

    Passe par l'injection Unicode plutôt que par pyautogui : celui-ci raisonne en
    positions de touches d'un clavier américain, ce qui décale les lettres sur une
    disposition française et fait disparaître espaces, accents et ponctuation.
    """
    try:
        if not win_input.type_text(data.text):
            pyautogui.write(data.text)
        return {"status": "success"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/keyboard/press")
def keyboard_press(data: KeyboardPress):
    """Appuie sur une touche.

    Les codes de balayage d'abord, parce que les moteurs de jeu les lisent ;
    pyautogui prend le relais pour ce qu'ils ne couvrent pas — touches
    multimédia, impression écran.
    """
    try:
        if not win_input.press_scancode(data.key):
            pyautogui.press(data.key)
        return {"status": "success"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/keyboard/hotkey")
def keyboard_hotkey(data: KeyboardHotkey):
    try:
        # « win » est le nom courant ; pyautogui attend « winleft ».
        keys = [k.strip().replace("win", "winleft")
                for k in data.combo.split("+") if k.strip()]
        if not keys:
            raise ValueError("Raccourci vide")
        pyautogui.hotkey(*keys)
        return {"status": "success"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


# ==========================================================================
# Capture d'écran optimisée
# ==========================================================================
# mss n'est pas thread-safe : une instance partagée entre plusieurs threads
# (FastAPI exécute les endpoints synchrones dans un threadpool, donc sur des
# threads différents à chaque appel) peut renvoyer des captures noires ou
# corrompues après un moment. On garde une instance par thread (thread-local),
# recréée automatiquement si un souci de handle survient (écran verrouillé/
# déverrouillé, changement de résolution, moniteur débranché...).
_mss_local = threading.local()


def _get_sct():
    inst = getattr(_mss_local, "sct", None)
    if inst is None:
        inst = mss.mss()
        _mss_local.sct = inst
    return inst


import capture_bridge


def capture_screen(index: int = 1, quality: int = 75, max_width: int = 1600) -> bytes:
    """Capture d'un écran, en JPEG. index 0 = tous les écrans réunis.

    Passe par Windows Graphics Capture quand c'est possible : contrairement à GDI,
    cette interface lit aussi ce qu'affiche un jeu en plein écran exclusif. Voir
    capture_bridge pour le détail et les replis.
    """
    try:
        img, _method = capture_bridge.grab(index, _get_sct)
        return capture_bridge.encode(img, quality=quality, max_width=max_width)
    except Exception as e:
        print(f"Erreur capture d'écran: {e}")
        # L'instance mss de ce thread est peut-être dans un état invalide (handle
        # périmé) : on la jette pour forcer sa recréation au prochain appel.
        try:
            del _mss_local.sct
        except Exception:
            pass
        img = Image.new("RGB", (800, 600), color=(0, 0, 0))
        buf = io.BytesIO()
        img.save(buf, format="JPEG")
        return buf.getvalue()


def capture_method(index: int = 1) -> str:
    """Interface réellement utilisée pour cet écran ('wgc' ou 'gdi')."""
    try:
        _img, method = capture_bridge.grab(index, _get_sct)
        return method
    except Exception:
        return "gdi"


@app.get("/api/screen/monitors")
def screen_monitors():
    """Écrans capturables, tels que le système les expose.

    Distinct de /api/monitors, qui sert au réglage de luminosité : ici on énumère
    les zones de capture, y compris la vue « tous les écrans ».
    """
    try:
        sct = _get_sct()
        items = []
        for i, m in enumerate(sct.monitors):
            items.append({
                "index": i,
                "label": "Tous les écrans" if i == 0 else f"Écran {i}",
                # Les coordonnées permettent au téléphone de rattacher chaque fenêtre
                # à l'écran regardé : deux écrans peuvent avoir la même définition.
                "left": m.get("left", 0),
                "top": m.get("top", 0),
                "width": m.get("width", 0),
                "height": m.get("height", 0),
                "primary": i == 1,
            })
        return {"items": items}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/screen")
def get_screen(monitor: int = 1):
    image_bytes = capture_screen(monitor)
    return Response(content=image_bytes, media_type="image/jpeg", headers={"Cache-Control": "no-cache"})

@app.post("/api/screen/click")
def screen_click(data: ScreenClick):
    try:
        # Le clic doit atterrir sur l'écran *regardé*, pas sur l'écran principal :
        # les coordonnées reçues sont relatives à l'image affichée, il faut donc les
        # replacer dans le repère global à partir de la géométrie de cet écran.
        sct = _get_sct()
        index = data.monitor if data.monitor is not None else 1
        if index < 0 or index >= len(sct.monitors):
            index = 1
        m = sct.monitors[index]
        x = int(m["left"] + data.x_percent * m["width"])
        y = int(m["top"] + data.y_percent * m["height"])
        win_input.set_position(x, y)
        win_input.click(data.button)
        return {"status": "success", "x": x, "y": y}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.websocket("/ws/input")
async def ws_input(websocket: WebSocket):
    """Canal temps réel pour le pavé tactile.

    Le pavé émet jusqu'à 60 événements par seconde. En HTTP, chacun payait une
    requête complète : établissement de connexion, en-têtes, vérification du cookie
    de session, sérialisation JSON. Sur un lien Wi-Fi, ce surcoût dominait très
    largement le temps d'injection de l'entrée elle-même (~0,3 ms).

    Ici la session est vérifiée une seule fois à l'ouverture, et chaque geste tient
    dans une trame minuscule. Les messages sont volontairement sans accusé de
    réception : pour un curseur, arriver vite compte plus que confirmer.

    Format des messages (compact pour limiter le volume) :
        {"t": "m", "x": dx, "y": dy, "p": 1}   déplacement (p=1 : mode précis)
        {"t": "c", "b": "left"|"right"}        clic
        {"t": "d"} / {"t": "u"}                bouton gauche enfoncé / relâché
        {"t": "s", "y": delta}                 défilement vertical
        {"t": "hs", "x": delta}                défilement latéral
        {"t": "sb", "b": "back"|"forward"}     bouton latéral de navigation
        {"t": "kd", "k": "z"} / {"t": "ku"}    touche enfoncée / relâchée
    """
    if not ws_is_authenticated(websocket):
        await websocket.close(code=4401)
        return
    await websocket.accept()

    # Touches maintenues par CE client. Si la connexion tombe alors qu'une touche
    # est enfoncée — écran du téléphone qui s'éteint, Wi-Fi qui saute — le PC la
    # garderait enfoncée indéfiniment : le personnage continuerait d'avancer tout
    # seul. On les relâche donc à la fermeture, et seulement celles-là.
    held = set()

    try:
        while True:
            raw = await websocket.receive_text()
            try:
                msg = json.loads(raw)
            except Exception:
                continue

            kind = msg.get("t")
            if kind == "m":
                dx, dy = msg.get("x", 0), msg.get("y", 0)
                if msg.get("p"):
                    win_input.move_precise(dx, dy)
                else:
                    win_input.move_relative(dx, dy)
            elif kind == "c":
                win_input.click(msg.get("b", "left"), bool(msg.get("dbl")))
            elif kind == "d":
                win_input.button_down("left")
            elif kind == "u":
                win_input.button_up("left")
            elif kind == "s":
                win_input.scroll(msg.get("y", 0) / 100.0)
            elif kind == "hs":
                win_input.scroll_horizontal(msg.get("x", 0) / 100.0)
            elif kind == "sb":
                win_input.side_button(msg.get("b", "back"))
            elif kind == "kd":
                key = (msg.get("k") or "").lower()
                if win_input.key_down(key):
                    held.add(key)
            elif kind == "ku":
                key = (msg.get("k") or "").lower()
                win_input.key_up(key)
                held.discard(key)
    except WebSocketDisconnect:
        pass
    except Exception as e:
        print(f"Erreur WebSocket entrées: {e}")
    finally:
        for key in held:
            try:
                win_input.key_up(key)
            except Exception:
                pass


@app.websocket("/ws/screen")
async def ws_screen(websocket: WebSocket):
    """Flux d'écran en direct par WebSocket, en mode "pull" : le serveur envoie une
    image puis attend que le client redemande la suivante ('pull'). Ça remplace
    l'ancien système qui rouvrait une requête HTTP complète (headers, TCP, JPEG)
    à chaque image, plus lourd et plus lent."""
    if not ws_is_authenticated(websocket):
        await websocket.close(code=4401)
        return
    await websocket.accept()
    loop = asyncio.get_event_loop()

    # L'écran regardé peut changer en cours de flux : le client renvoie « pull:N »
    # plutôt que de rouvrir une connexion, ce qui rend la bascule instantanée.
    try:
        index = int(websocket.query_params.get("monitor", 1))
    except (TypeError, ValueError):
        index = 1

    # Qualité adaptative. Le mode « à la demande » donne une mesure gratuite du
    # débit réel : le temps entre l'envoi d'une image et la demande de la suivante
    # englobe le réseau, le décodage et l'affichage sur le téléphone. On vise une
    # quinzaine d'images par seconde ; en dessous on allège, au-dessus on affine.
    quality = 75
    width = 1600
    QUALITY_RANGE = (40, 88)
    WIDTH_STEPS = [960, 1280, 1600, 1920]
    step = 2

    try:
        while True:
            # capture_screen() est bloquant (I/O écran + encodage JPEG) : on le sort
            # de la boucle d'événements asyncio pour ne pas geler les autres clients.
            data = await loop.run_in_executor(
                None, capture_screen, index, quality, WIDTH_STEPS[step])
            sent_at = loop.time()
            await websocket.send_bytes(data)
            msg = await websocket.receive_text()
            elapsed = loop.time() - sent_at

            if elapsed > 0.22:              # moins de 5 images/s : on allège fort
                quality = max(QUALITY_RANGE[0], quality - 12)
                step = max(0, step - 1)
            elif elapsed > 0.11:            # moins de 9 images/s : on allège un peu
                quality = max(QUALITY_RANGE[0], quality - 5)
            elif elapsed < 0.05:            # plus de 20 images/s : on peut affiner
                if quality < QUALITY_RANGE[1]:
                    quality = min(QUALITY_RANGE[1], quality + 4)
                elif step < len(WIDTH_STEPS) - 1:
                    step += 1

            if msg.startswith("pull:"):
                try:
                    index = int(msg.split(":", 1)[1])
                except ValueError:
                    pass
            elif msg != "pull":
                break
    except WebSocketDisconnect:
        pass
    except Exception as e:
        print(f"Erreur WebSocket écran: {e}")

# 4. Deezer
#
# Toute la logique de pilotage vit dans deezer_bridge : on s'y connecte au protocole
# de débogage de l'application Deezer (Electron) pour piloter son moteur audio et
# interroger l'API Deezer avec la session déjà authentifiée de l'utilisateur. Voir
# l'en-tête de ce module pour le détail et les raisons de cette approche.

import deezer_bridge as dz


class DeezerControl(BaseModel):
    action: str


class DeezerSeek(BaseModel):
    percent: float  # 0.0 -> 1.0


class DeezerVolume(BaseModel):
    level: float  # 0.0 -> 1.0


class DeezerPlay(BaseModel):
    type: str
    id: str
    index: Optional[int] = 0


class DeezerQueueIndex(BaseModel):
    index: int


def _bridge_unavailable(exc: Exception) -> HTTPException:
    """Message unique et actionnable quand le pont n'est pas disponible."""
    return HTTPException(
        status_code=503,
        detail="Deezer doit être ouvert depuis WinRemote pour être piloté.",
    )


@app.get("/api/deezer/status")
async def deezer_status():
    running = False
    try:
        import psutil
        for proc in psutil.process_iter(['name']):
            try:
                if 'deezer' in (proc.info['name'] or '').lower():
                    running = True
                    break
            except Exception:
                pass
    except Exception:
        pass
    # « connected » indique le pilotage complet, « running » le simple fait que
    # l'application tourne : l'interface a besoin de distinguer les deux pour guider
    # l'utilisateur quand Deezer a été ouvert hors de WinRemote.
    return {"running": running, "connected": await dz.bridge.available()}


@app.post("/api/deezer/launch")
def deezer_launch():
    try:
        dz.launch()
        return {"status": "launched"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/deezer/close")
async def deezer_close():
    try:
        await dz.bridge.close()
    except Exception:
        pass
    # /T ferme aussi les processus enfants (Deezer est une application multi-processus)
    os.system('taskkill /F /T /IM Deezer.exe')
    return {"status": "closed"}


@app.get("/api/deezer/now-playing")
async def deezer_now_playing():
    try:
        state = await dz.now_playing()
    except Exception:
        return {"connected": False}
    if not state:
        return {"connected": True, "empty": True}
    state["connected"] = True
    return state


@app.post("/api/deezer/control")
async def deezer_control(data: DeezerControl):
    try:
        await dz.control(data.action)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise _bridge_unavailable(e)
    return {"status": "success"}


@app.post("/api/deezer/seek")
async def deezer_seek(data: DeezerSeek):
    try:
        await dz.seek(data.percent)
    except Exception as e:
        raise _bridge_unavailable(e)
    return {"status": "success"}


@app.post("/api/deezer/volume")
async def deezer_volume(data: DeezerVolume):
    try:
        await dz.set_volume(data.level)
    except Exception as e:
        raise _bridge_unavailable(e)
    return {"status": "success"}


@app.post("/api/deezer/play")
async def deezer_play(data: DeezerPlay):
    try:
        await dz.play_item(data.type, data.id, data.index or 0)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise _bridge_unavailable(e)
    return {"status": "success"}


# L'accueil demande une page entière à Deezer : une seconde de trajet, pour un
# contenu qui change au fil des écoutes, pas à la seconde. Un cache court rend la
# section instantanée quand on y revient.
_home_cache = {"data": None, "at": 0.0}
HOME_TTL = 90.0


@app.get("/api/deezer/home")
async def deezer_home(refresh: bool = False):
    """Accueil personnalisé de l'utilisateur (ses mixes, son historique d'écoute...)."""
    now = time.time()
    if not refresh and _home_cache["data"] and now - _home_cache["at"] < HOME_TTL:
        return _home_cache["data"]
    try:
        data = {"sections": await dz.home_sections()}
        if data["sections"]:
            _home_cache["data"] = data
            _home_cache["at"] = now
        return data
    except Exception:
        # Mieux vaut resservir un accueil d'il y a une minute qu'un écran vide.
        return _home_cache["data"] or {"sections": [], "connected": False}


async def _lire_recherches_deezer(force=False):
    """Lit l'historique visible dans l'application Deezer, et l'absorbe."""
    try:
        _absorb_deezer_searches(await dz.recent_searches(force=force))
    except Exception:
        pass


@app.get("/api/deezer/recent-searches")
async def deezer_recent_searches(refresh: bool = False):
    """Recherches récentes.

    Deezer ne stocke pas d'historique sur le compte : le nôtre fait foi. On tente
    en plus de lire celui de l'application, et tout ce qu'on en tire est absorbé
    une fois pour toutes — l'historique ne peut donc que s'enrichir.

    Cette lecture ouvre le panneau de recherche du PC et attend qu'il se remplisse :
    deux secondes. Elle part donc en tâche de fond, et la réponse est immédiate.
    Les entrées récupérées apparaîtront à la consultation suivante — un historique
    n'a pas besoin d'être à la seconde.
    """
    asyncio.create_task(_lire_recherches_deezer(refresh))

    items = [{"type": "query", "id": i["q"], "title": i["q"],
              "at": i["at"], "source": i["from"]}
             for i in _load_search_history()]
    return {"items": items}


@app.post("/api/deezer/recent-searches/clear")
def deezer_clear_history():
    _save_search_history([])
    return {"status": "success"}


@app.get("/api/deezer/queue")
async def deezer_queue():
    try:
        return {"items": await dz.queue() or []}
    except Exception:
        return {"items": []}


class QueueIndex(BaseModel):
    index: int


@app.post("/api/deezer/queue/remove")
async def deezer_queue_remove(data: QueueIndex):
    """Retire un titre de la file sans toucher à la lecture."""
    try:
        await dz.remove_from_queue(data.index)
        return {"status": "success"}
    except Exception as e:
        raise _bridge_unavailable(e)


@app.post("/api/deezer/queue/next")
async def deezer_queue_next(data: QueueIndex):
    """Fait remonter un titre juste après celui en cours."""
    try:
        moved = await dz.move_to_next(data.index)
        return {"status": "success", "moved": moved}
    except Exception as e:
        raise _bridge_unavailable(e)


@app.post("/api/deezer/queue/clear")
async def deezer_queue_clear():
    """Vide la file en gardant le titre en cours."""
    try:
        removed = await dz.clear_queue()
        return {"status": "success", "removed": removed}
    except Exception as e:
        raise _bridge_unavailable(e)


@app.post("/api/deezer/queue/play")
async def deezer_queue_play(data: DeezerQueueIndex):
    try:
        await dz.play_queue_index(data.index)
    except Exception as e:
        raise _bridge_unavailable(e)
    return {"status": "success"}


# --------------------------------------------------------- navigation musicale
#
# La navigation (recherche, artistes, albums, classements) passe par l'API publique
# de Deezer : elle ne demande aucune authentification et reste donc disponible même
# quand l'application n'est pas pilotable. Seuls la lecture et les contenus personnels
# (mixes, playlists, historique) nécessitent le pont vers l'application.

DEEZER_PUBLIC_API = "https://api.deezer.com"


async def _public_api(path: str):
    loop = asyncio.get_event_loop()

    def fetch():
        with urllib.request.urlopen(DEEZER_PUBLIC_API + path, timeout=8) as r:
            return json.loads(r.read())

    return await loop.run_in_executor(None, fetch)


def _public_track(t):
    album = t.get('album') or {}
    artist = t.get('artist') or {}
    # /search/track ne renvoie que l'artiste principal ; quand la liste complète est
    # présente (contributors, sur /track/{id}), on la garde telle quelle.
    contributors = [
        {'id': str(c.get('id') or ''), 'name': c.get('name') or '',
         'cover': c.get('picture_small') or ''}
        for c in (t.get('contributors') or []) if c.get('id')
    ]
    if not contributors and artist.get('id'):
        contributors = [{'id': str(artist['id']), 'name': artist.get('name') or '',
                         'cover': artist.get('picture_small') or ''}]
    return {
        'type': 'song',
        'id': str(t.get('id')),
        'title': t.get('title') or '',
        'subtitle': ', '.join(c['name'] for c in contributors) or (artist.get('name') or ''),
        'artistId': str(artist.get('id') or ''),
        'artists': contributors,
        'albumId': str(album.get('id') or ''),
        'cover': album.get('cover_medium') or '',
        'duration': t.get('duration') or 0,
    }


# ------------------------------------------------------ historique de recherche
#
# L'historique de Deezer n'existe que dans l'interface de l'application : le relever
# suppose d'ouvrir son panneau de recherche, ce qui dépend de son état d'affichage et
# se révèle irrégulier. On tient donc notre propre historique, persistant et fiable,
# et on le complète avec celui de Deezer quand on parvient à le lire.
# Historique de recherche.
#
# Deezer ne conserve rien côté compte : ni l'API privée (toutes les méthodes
# candidates répondent GATEWAY_ERROR), ni le stockage local de l'application, ni
# son cache IndexedDB. L'historique ne vit que dans l'interface, en mémoire.
#
# On tient donc le nôtre, et on l'enrichit de ce qu'on arrive à lire chez Deezer :
# une lecture réussie est *recopiée ici définitivement*. La lecture chez Deezer est
# opportuniste — quand elle échoue, l'historique déjà accumulé reste entier.
SEARCH_HISTORY_PATH = os.path.join(BASE_DIR, "search_history.json")
SEARCH_HISTORY_MAX = 40


def _load_search_history():
    """Historique, du plus récent au plus ancien.

    Migre au passage l'ancien format (simple liste de chaînes) vers des entrées
    datées et sourcées.
    """
    try:
        with open(SEARCH_HISTORY_PATH, "r", encoding="utf-8") as f:
            raw = json.load(f).get("items", [])
    except Exception:
        return []

    items = []
    for entry in raw:
        if isinstance(entry, str):
            items.append({"q": entry, "at": 0, "from": "winremote"})
        elif isinstance(entry, dict) and entry.get("q"):
            items.append({"q": entry["q"],
                          "at": entry.get("at") or 0,
                          "from": entry.get("from") or "winremote"})
    return items


def _save_search_history(items):
    try:
        with open(SEARCH_HISTORY_PATH, "w", encoding="utf-8") as f:
            json.dump({"items": items[:SEARCH_HISTORY_MAX]}, f, ensure_ascii=False,
                      indent=1)
    except Exception:
        pass


def _record_search(query: str, origin: str = "winremote"):
    """Ajoute une recherche en tête de l'historique.

    La recherche part à chaque frappe : sans précaution, taper « travis scott »
    laissait sept entrées — « t », « tr », « tra »… C'est ce qui rendait
    l'historique inutilisable. Une requête qui prolonge la précédente la
    *remplace* donc, au lieu de s'ajouter : seule la forme la plus complète est
    conservée.
    """
    query = (query or "").strip()
    if len(query) < 2:
        return

    items = _load_search_history()
    low = query.lower()

    def redondant(autre: str) -> bool:
        a = autre.lower()
        # L'une est le début de l'autre : c'est la même recherche en cours de
        # frappe, pas deux intentions différentes.
        return a == low or low.startswith(a) or a.startswith(low)

    items = [i for i in items if not redondant(i["q"])]
    items.insert(0, {"q": query, "at": time.time(), "from": origin})
    _save_search_history(items)


def _absorb_deezer_searches(entries):
    """Recopie dans notre historique ce qu'on a lu chez Deezer.

    Les entrées déjà connues gardent leur date : réabsorber la même liste ne doit
    pas remonter d'anciennes recherches au-dessus des nouvelles. Seules les
    inconnues sont ajoutées, datées de maintenant faute de mieux — Deezer ne
    fournit pas d'horodatage.
    """
    if not entries:
        return
    items = _load_search_history()
    connus = {i["q"].lower() for i in items}
    nouveaux = [{"q": e["title"], "at": time.time(), "from": "deezer"}
                for e in entries
                if e.get("title") and e["title"].lower() not in connus]
    if not nouveaux:
        return
    _save_search_history(nouveaux + items)


@app.get("/api/deezer/search")
async def deezer_search(q: str):
    """Recherche multi-catégories : titres, artistes et albums."""
    if not q.strip():
        return {"tracks": [], "artists": [], "albums": []}
    _record_search(q)
    try:
        enc = urllib.parse.quote(q)
        tracks, artists, albums = await asyncio.gather(
            _public_api(f"/search/track?q={enc}&limit=25"),
            _public_api(f"/search/artist?q={enc}&limit=10"),
            _public_api(f"/search/album?q={enc}&limit=10"),
            return_exceptions=True,
        )

        def data(res):
            return res.get('data', []) if isinstance(res, dict) else []

        return {
            "tracks": [_public_track(t) for t in data(tracks)],
            # L'API publique classe mal les artistes : une recherche « jul » remonte
            # cinq homonymes confidentiels avant l'artiste réellement cherché. On
            # reclasse donc par nombre de fans, bien plus proche de l'intention.
            "artists": [{
                'type': 'artist', 'id': str(a['id']), 'title': a.get('name') or '',
                'subtitle': f"{a.get('nb_fan', 0):,}".replace(',', ' ') + " fans",
                'cover': a.get('picture_medium') or '',
            } for a in sorted(data(artists), key=lambda a: a.get('nb_fan', 0), reverse=True)],
            "albums": [{
                'type': 'album', 'id': str(a['id']), 'title': a.get('title') or '',
                'subtitle': (a.get('artist') or {}).get('name') or '',
                'cover': a.get('cover_medium') or '',
            } for a in data(albums)],
        }
    except Exception as e:
        return {"tracks": [], "artists": [], "albums": [], "error": str(e)}


@app.get("/api/deezer/charts")
async def deezer_charts():
    """Classements du moment (API publique : fonctionne toujours)."""
    try:
        res = await _public_api("/chart/0/tracks?limit=40")
        return {"tracks": [_public_track(t) for t in res.get('data', [])]}
    except Exception as e:
        return {"tracks": [], "error": str(e)}


@app.get("/api/deezer/playlists")
async def deezer_playlists():
    """Playlists personnelles (nécessite le pont vers l'application)."""
    try:
        return {"items": await dz.user_playlists()}
    except Exception:
        return {"items": [], "connected": False}


@app.get("/api/deezer/artist/{artist_id}")
async def deezer_artist(artist_id: str):
    """Fiche artiste : titres populaires et discographie."""
    # On privilégie le pont (données identiques à l'application) et on retombe sur
    # l'API publique quand il n'est pas disponible, pour que la navigation continue.
    try:
        return await dz.artist_detail(artist_id)
    except Exception:
        pass
    try:
        info, top, albums = await asyncio.gather(
            _public_api(f"/artist/{artist_id}"),
            _public_api(f"/artist/{artist_id}/top?limit=30"),
            _public_api(f"/artist/{artist_id}/albums?limit=40"),
            return_exceptions=True,
        )
        info = info if isinstance(info, dict) else {}
        return {
            "id": artist_id,
            "name": info.get('name') or '',
            "cover": info.get('picture_big') or '',
            "fans": info.get('nb_fan') or 0,
            "tracks": [_public_track(t) for t in (top.get('data', []) if isinstance(top, dict) else [])],
            "albums": [{
                'type': 'album', 'id': str(a['id']), 'title': a.get('title') or '',
                'subtitle': (a.get('release_date') or '')[:4],
                'cover': a.get('cover_medium') or '',
            } for a in (albums.get('data', []) if isinstance(albums, dict) else [])],
        }
    except Exception as e:
        raise HTTPException(status_code=502, detail=str(e))


@app.get("/api/deezer/tracks")
async def deezer_tracks(type: str, id: str):
    """Pistes d'un album, d'une playlist, d'un mix ou d'un artiste."""
    try:
        return {"items": await dz.content_tracks(type, id)}
    except Exception:
        pass
    # Repli public pour les albums et playlists (les mixes sont personnels)
    try:
        if type == "album":
            res = await _public_api(f"/album/{id}/tracks?limit=200")
        elif type == "playlist":
            res = await _public_api(f"/playlist/{id}/tracks?limit=200")
        elif type == "artist":
            res = await _public_api(f"/artist/{id}/top?limit=50")
        else:
            return {"items": [], "connected": False}
        return {"items": [_public_track(t) for t in res.get('data', [])]}
    except Exception:
        return {"items": [], "connected": False}


class DeezerFavorite(BaseModel):
    id: str
    loved: bool


class DeezerEnqueue(BaseModel):
    type: str
    id: str
    next: Optional[bool] = False


@app.get("/api/deezer/lyrics/{track_id}")
async def deezer_lyrics(track_id: str):
    """Paroles d'un titre, synchronisées quand Deezer les fournit ainsi."""
    try:
        return await dz.lyrics(track_id)
    except Exception:
        # Beaucoup de titres n'ont tout simplement pas de paroles : ce n'est pas
        # une erreur, c'est une absence.
        return {"lines": [], "text": "", "synced": False}


@app.get("/api/deezer/favorites")
async def deezer_favorites(ids_only: bool = False):
    try:
        if ids_only:
            return {"ids": sorted(await dz.favorites())}
        return {"items": await dz.favorite_tracks()}
    except Exception as e:
        raise _bridge_unavailable(e)


@app.post("/api/deezer/favorite")
async def deezer_set_favorite(data: DeezerFavorite):
    try:
        await dz.set_favorite(data.id, data.loved)
        return {"status": "success", "loved": data.loved}
    except Exception as e:
        raise _bridge_unavailable(e)


@app.post("/api/deezer/enqueue")
async def deezer_enqueue(data: DeezerEnqueue):
    """Ajoute un contenu à la file, à la suite ou juste après le titre courant."""
    try:
        count = await dz.enqueue(data.type, data.id, bool(data.next))
        return {"status": "success", "count": count}
    except Exception as e:
        raise _bridge_unavailable(e)


@app.get("/api/deezer/track/{track_id}")
async def deezer_track(track_id: str):
    """Détail d'un titre, avec **tous** les artistes crédités.

    La recherche ne renvoie que l'artiste principal : sur un featuring, les invités
    restaient inatteignables. Cet appel donne la liste complète, chaque nom menant
    à sa fiche.
    """
    try:
        res = await _public_api(f"/track/{track_id}")
        if isinstance(res, dict) and res.get('id'):
            return _public_track(res)
    except Exception:
        pass
    raise HTTPException(status_code=404, detail="Titre introuvable")


@app.websocket("/ws/deezer")
async def ws_deezer(websocket: WebSocket):
    """Pousse l'état du lecteur vers le téléphone dès qu'il change.

    Remplace le sondage toutes les 3 secondes : l'affichage suit la lecture en direct
    (progression fluide, changement de piste immédiat) sans multiplier les requêtes.
    """
    if not ws_is_authenticated(websocket):
        await websocket.close(code=4401)
        return
    await websocket.accept()

    last = None
    try:
        while True:
            try:
                state = await dz.now_playing()
                payload = {"connected": True, **(state or {"empty": True})}
            except Exception:
                payload = {"connected": False}

            # On n'envoie que si quelque chose a bougé, pour ne pas réveiller le
            # téléphone inutilement ; la position change de toute façon chaque seconde
            # pendant la lecture.
            if payload != last:
                await websocket.send_text(json.dumps(payload))
                last = payload

            await asyncio.sleep(1.0)
    except WebSocketDisconnect:
        pass
    except Exception:
        pass

# 5. Système
class ShutdownRequest(BaseModel):
    minutes: Optional[int] = 0


@app.post("/api/system/shutdown")
async def system_shutdown(data: Optional[ShutdownRequest] = None):
    """Éteint le PC, éventuellement après un délai."""
    minutes = data.minutes if data and data.minutes else 0
    loop = asyncio.get_event_loop()
    try:
        info = await loop.run_in_executor(None, system_bridge.schedule_shutdown, minutes)
        return {"status": "success", **info}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/system/shutdown/cancel")
async def system_shutdown_cancel():
    loop = asyncio.get_event_loop()
    try:
        await loop.run_in_executor(None, system_bridge.cancel_shutdown)
        return {"status": "success"}
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/system/restart")
async def system_restart():
    loop = asyncio.get_event_loop()
    try:
        await loop.run_in_executor(None, system_bridge.restart)
        return {"status": "success"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/system/hibernate")
async def system_hibernate():
    loop = asyncio.get_event_loop()
    try:
        await loop.run_in_executor(None, system_bridge.hibernate)
        return {"status": "success"}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

@app.post("/api/system/sleep")
def system_sleep():
    try:
        # Met en veille Windows
        os.system("rundll32.exe powrprof.dll,SetSuspendState 0,1,0")
        return {"status": "sleep initiated"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/system/lock")
def system_lock():
    try:
        # Verrouille la session Windows
        os.system("rundll32.exe user32.dll,LockWorkStation")
        return {"status": "lock initiated"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

# 5. Mode d'affichage
class DisplayMode(BaseModel):
    mode: str  # "internal", "extend", "clone", "external"

@app.post("/api/display/mode")
def set_display_mode(data: DisplayMode):
    try:
        modes = {
            "internal": "/internal",
            "extend":   "/extend",
            "clone":    "/clone",
            "external": "/external"
        }
        if data.mode not in modes:
            raise HTTPException(status_code=400, detail="Mode invalide")
        os.system(f"DisplaySwitch.exe {modes[data.mode]}")
        return {"status": "success", "mode": data.mode}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/system/info")
def system_info():
    """Informations immédiates, sans le coût de la mesure CPU (qui bloque ~100 ms)."""
    return {"computer_name": socket.gethostname()}


@app.get("/api/system/status")
def system_status():
    try:
        import psutil
        cpu = psutil.cpu_percent()
        ram = psutil.virtual_memory().percent
        # Chaque consultation alimente l'historique : la courbe se construit donc
        # toute seule pendant qu'on regarde la page, sans tâche de fond dédiée.
        system_bridge.record_usage(round(cpu), round(ram))
        return {"cpu": cpu, "ram": ram, "computer_name": socket.gethostname()}
    except ImportError:
        return {"cpu": None, "ram": None, "computer_name": socket.gethostname()}


@app.get("/api/system/history")
def system_history():
    """Historique récent du processeur et de la mémoire, pour tracer une courbe."""
    return system_bridge.usage_history()


@app.get("/api/system/sensors")
async def system_sensors():
    loop = asyncio.get_event_loop()
    try:
        return await loop.run_in_executor(None, system_bridge.sensors)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

# La lecture de la luminosité passe par WMI et coûte 0,4 s. Elle ne change pas
# toute seule : un cache court suffit à rendre la section Système fluide, tout en
# reflétant un réglage fait depuis le PC en quelques secondes.
_monitors_cache = {"items": None, "at": 0.0}
# La section Système relit toutes les 12 s : un cache plus court que cet intervalle
# manquerait à chaque fois. Un réglage fait depuis le téléphone invalide le cache
# immédiatement, donc la valeur affichée ne ment jamais après une action.
MONITORS_TTL = 30.0


@app.get("/api/monitors")
def get_monitors():
    now = time.time()
    if (_monitors_cache["items"] is not None
            and now - _monitors_cache["at"] < MONITORS_TTL):
        return _monitors_cache["items"]
    try:
        import screen_brightness_control as sbc
        import mss

        try:
            sbc_monitors = sbc.list_monitors_info()
        except Exception as e:
            sbc_monitors = []

        try:
            with mss.mss() as sct:
                mss_monitors = sct.monitors
        except Exception as e:
            mss_monitors = []

        monitors_data = []
        for i, sbc_mon in enumerate(sbc_monitors):
            uid = sbc_mon.get('uid')
            mss_match = None
            if uid:
                for m in mss_monitors[1:]:
                    unique_id = m.get('unique_id', '')
                    if unique_id and f"UID{uid}" in unique_id:
                        mss_match = m
                        break
                    if unique_id and uid in unique_id:
                        mss_match = m
                        break

            if mss_match is None and len(mss_monitors) > i + 1:
                mss_match = mss_monitors[i + 1]

            width = mss_match.get('width') if mss_match else None
            height = mss_match.get('height') if mss_match else None

            try:
                b_val = sbc.get_brightness(display=sbc_mon['uid'])
                brightness = b_val[0] if isinstance(b_val, list) else b_val
            except Exception as e:
                brightness = 50

            is_native = False
            method_str = ""
            if 'method' in sbc_mon:
                method_name = getattr(sbc_mon['method'], '__name__', str(sbc_mon['method']))
                method_str = method_name
                if 'WMI' in method_name:
                    is_native = True

            # Beaucoup de pilotes ne renseignent pas le modèle : on obtenait des
            # libellés comme « None 4197 ». On préfère alors un nom parlant, déduit
            # de la méthode de pilotage (WMI = dalle intégrée, DDC/CI = écran branché).
            name = (sbc_mon.get('name') or '').strip()
            model = (sbc_mon.get('model') or '').strip()
            if not name or name.lower().startswith('none'):
                name = "Écran intégré" if is_native else "Écran externe"
                if model and model.lower() != 'none':
                    name = f"{name} {model}"


            monitors_data.append({
                "uid": sbc_mon.get('uid'),
                "name": name,
                "width": width,
                "height": height,
                "brightness": brightness,
                "is_native": is_native,
                "method": method_str
            })

        _monitors_cache["items"] = monitors_data
        _monitors_cache["at"] = time.time()
        return monitors_data
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

def _invalide_monitors():
    _monitors_cache["items"] = None


@app.post("/api/monitors/brightness")
def set_monitor_brightness(data: MonitorBrightnessSet):
    try:
        import screen_brightness_control as sbc
        sbc.set_brightness(data.brightness, display=data.uid)
        _invalide_monitors()
        return {"status": "success", "uid": data.uid, "brightness": data.brightness}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


# ==========================================================================
# APPLICATIONS
# ==========================================================================

import apps_bridge


class AppLaunch(BaseModel):
    shortcut: str


class AppClose(BaseModel):
    exe: str


@app.get("/api/apps/installed")
async def apps_installed(refresh: bool = False):
    """Logiciels installés, tels qu'ils apparaissent dans le menu Démarrer."""
    loop = asyncio.get_event_loop()
    try:
        items = await loop.run_in_executor(None, apps_bridge.list_installed, refresh)
        return {"items": items}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/apps/icon")
async def apps_icon(target: str):
    """Icône d'un logiciel. `target` est l'exécutable ou le raccourci."""
    """Icône d'un exécutable, en PNG.

    Servie à part plutôt qu'incluse dans la liste : quarante icônes en base64
    alourdiraient la réponse de plusieurs centaines de kilo-octets, alors que le
    navigateur sait les mettre en cache une par une.
    """
    loop = asyncio.get_event_loop()
    data = await loop.run_in_executor(None, apps_bridge.icon_png, target)
    if not data:
        raise HTTPException(status_code=404, detail="Pas d'icône")
    return Response(content=data, media_type="image/png",
                    headers={"Cache-Control": "public, max-age=86400"})


@app.get("/api/apps/recent")
async def apps_recent():
    """Derniers logiciels lancés depuis le téléphone."""
    loop = asyncio.get_event_loop()
    return {"items": await loop.run_in_executor(None, apps_bridge.recent_launches)}


@app.get("/api/apps/running")
async def apps_running():
    """Applications actuellement ouvertes, avec leur consommation mémoire."""
    loop = asyncio.get_event_loop()
    try:
        return {"items": await loop.run_in_executor(None, apps_bridge.list_running)}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/apps/launch")
async def apps_launch(data: AppLaunch):
    loop = asyncio.get_event_loop()
    try:
        await loop.run_in_executor(None, apps_bridge.launch, data.shortcut)
        return {"status": "success"}
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


# ==========================================================================
# COMBOS
#
# Suites d'actions déclenchées d'un seul appui. macros_bridge ne connaît que
# l'enchaînement ; les actions elles-mêmes sont branchées ici, sur les modules
# qui savent déjà les faire.
# ==========================================================================

import macros_bridge


class MacroList(BaseModel):
    items: list


def _macro_handlers():
    """Ce que chaque type d'étape sait faire."""

    def hotkey(step):
        keys = [k.strip().replace("win", "winleft")
                for k in (step.get("combo") or "").split("+") if k.strip()]
        if not keys:
            raise ValueError("raccourci vide")
        pyautogui.hotkey(*keys)

    def press(step):
        key = step.get("key") or ""
        if not win_input.press_scancode(key):
            pyautogui.press(key)

    def wait(step):
        seconds = min(macros_bridge.MAX_WAIT, max(0, float(step.get("seconds") or 0)))
        time.sleep(seconds)

    return {
        "launch":     lambda s: apps_bridge.launch(s.get("shortcut") or ""),
        "close":      lambda s: apps_bridge.close(s.get("exe") or ""),
        "hotkey":     hotkey,
        "key":        press,
        "text":       lambda s: win_input.type_text(s.get("text") or ""),
        "volume":     lambda s: system_bridge.set_master_volume(float(s.get("level") or 0)),
        "mute":       lambda s: system_bridge.set_master_mute(bool(s.get("muted"))),
        "appVolume":  lambda s: system_bridge.set_app_volume(
                          s.get("name") or "", float(s.get("level") or 0)),
        "display":    lambda s: os.system(
                          "DisplaySwitch.exe /{}".format(
                              {"internal": "internal", "extend": "extend",
                               "clone": "clone", "external": "external"}[s.get("mode")])),
        "url":        lambda s: subprocess.Popen(["explorer.exe", s["url"]])
                          if str(s.get("url", "")).startswith(("http://", "https://"))
                          else (_ for _ in ()).throw(ValueError("lien non autorisé")),
        "lock":       lambda s: os.system("rundll32.exe user32.dll,LockWorkStation"),
        "wait":       wait,
        # La musique passe par le pont Deezer, qui est asynchrone : on repasse par
        # la boucle d'événements du serveur pour l'appeler depuis ce thread.
        "music":      lambda s: asyncio.run_coroutine_threadsafe(
                          dz.control(s.get("action") or "playpause"), MAIN_LOOP
                      ).result(timeout=10),
    }


@app.get("/api/macros")
def macros_list():
    return {"items": macros_bridge.load()}


@app.post("/api/macros")
def macros_save(data: MacroList):
    try:
        return {"items": macros_bridge.save(data.items)}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/macros/{macro_id}/run")
async def macros_run(macro_id: str):
    loop = asyncio.get_event_loop()
    try:
        return await loop.run_in_executor(
            None, macros_bridge.run, macro_id, _macro_handlers())
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


# ==========================================================================
# ACCÈS AU SERVEUR
# ==========================================================================

import network_bridge


@app.get("/api/network")
def network_info():
    """Comment joindre ce PC : adresses, nom mDNS, état du chiffrement."""
    ip = network_bridge.local_ip()
    return {
        "ip": ip,
        "port": PORT,
        "url": f"http://{ip}:{PORT}",
        "mdns": network_bridge.MDNS_NAME + ".local",
        "mdnsUrl": f"http://{network_bridge.MDNS_NAME}.local:{PORT}",
        "mdnsActive": network_bridge.mdns_active(),
        "https": HTTPS_ENABLED,
        "httpsUrl": (f"https://{network_bridge.MDNS_NAME}.local:{HTTPS_PORT}"
                     if HTTPS_ENABLED else ""),
        "secureContext": False,
    }


@app.get("/api/network/qr")
def network_qr(target: str = "ip"):
    """QR code de l'adresse de connexion."""
    ip = network_bridge.local_ip()
    if target == "mdns":
        url = f"http://{network_bridge.MDNS_NAME}.local:{PORT}"
    elif target == "https" and HTTPS_ENABLED:
        url = f"https://{network_bridge.MDNS_NAME}.local:{HTTPS_PORT}"
    else:
        url = f"http://{ip}:{PORT}"
    try:
        return Response(content=network_bridge.qr_png(url), media_type="image/png",
                        headers={"Cache-Control": "no-cache"})
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/network/certificate")
def network_certificate():
    """Certificat à installer sur le téléphone pour approuver le HTTPS."""
    if not network_bridge.certificate_exists():
        raise HTTPException(status_code=404, detail="Aucun certificat généré.")
    return FileResponse(network_bridge.CERT_PATH, media_type="application/x-x509-ca-cert",
                        filename="winremote.crt")


# ==========================================================================
# FICHIERS
#
# La fonction la plus sensible : elle expose le disque. Les garde-fous (chemins
# résolus, racines explicites, taille bornée) vivent dans files_bridge.
# ==========================================================================

import files_bridge
from fastapi import UploadFile, File, Form


class FilePath(BaseModel):
    path: str


@app.get("/api/files/roots")
def files_roots():
    """Points de départ : dossiers personnels puis disques."""
    return {"items": files_bridge.roots()}


@app.get("/api/files/list")
async def files_list(path: str, hidden: bool = False):
    loop = asyncio.get_event_loop()
    try:
        return await loop.run_in_executor(None, files_bridge.listdir, path, hidden)
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except (FileNotFoundError, NotADirectoryError) as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/files/download")
async def files_download(path: str):
    """Envoie un fichier vers le téléphone.

    FileResponse diffuse par blocs : un film de plusieurs gigaoctets ne charge pas
    le fichier en mémoire.
    """
    loop = asyncio.get_event_loop()
    try:
        real = await loop.run_in_executor(None, files_bridge.file_for_download, path)
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    return FileResponse(real, filename=os.path.basename(real))


@app.post("/api/files/open")
async def files_open(data: FilePath):
    loop = asyncio.get_event_loop()
    try:
        await loop.run_in_executor(None, files_bridge.open_on_pc, data.path)
        return {"status": "success"}
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/files/upload")
async def files_upload(folder: str = Form(...), file: UploadFile = File(...)):
    """Reçoit un fichier depuis le téléphone."""
    loop = asyncio.get_event_loop()
    try:
        info = await loop.run_in_executor(
            None, files_bridge.save_upload, folder, file.filename, file.file)
        return {"status": "success", **info}
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except NotADirectoryError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=413, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


# ==========================================================================
# AUDIO
# ==========================================================================

import system_bridge


class MasterAudio(BaseModel):
    volume: Optional[float] = None
    muted: Optional[bool] = None


class AppAudio(BaseModel):
    name: str
    volume: Optional[float] = None
    muted: Optional[bool] = None


@app.get("/api/audio")
async def audio_get():
    """Volume principal et volume de chaque application qui joue du son."""
    loop = asyncio.get_event_loop()
    try:
        return await loop.run_in_executor(None, system_bridge.audio_state)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/audio/master")
async def audio_master(data: MasterAudio):
    loop = asyncio.get_event_loop()
    try:
        if data.volume is not None:
            await loop.run_in_executor(None, system_bridge.set_master_volume, data.volume)
        if data.muted is not None:
            await loop.run_in_executor(None, system_bridge.set_master_mute, data.muted)
        return {"status": "success"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/audio/app")
async def audio_app(data: AppAudio):
    loop = asyncio.get_event_loop()
    try:
        await loop.run_in_executor(
            None, system_bridge.set_app_volume, data.name, data.volume, data.muted)
        return {"status": "success"}
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


# ==========================================================================
# PRESSE-PAPIERS ET LIENS
# ==========================================================================

class ClipboardSet(BaseModel):
    text: str


class OpenUrl(BaseModel):
    url: str


def _clipboard_read() -> str:
    import win32clipboard
    win32clipboard.OpenClipboard()
    try:
        if win32clipboard.IsClipboardFormatAvailable(win32clipboard.CF_UNICODETEXT):
            return win32clipboard.GetClipboardData(win32clipboard.CF_UNICODETEXT)
        return ""
    finally:
        win32clipboard.CloseClipboard()


def _clipboard_write(text: str):
    import win32clipboard
    win32clipboard.OpenClipboard()
    try:
        win32clipboard.EmptyClipboard()
        win32clipboard.SetClipboardText(text, win32clipboard.CF_UNICODETEXT)
    finally:
        win32clipboard.CloseClipboard()


@app.get("/api/clipboard")
async def clipboard_get():
    """Contenu textuel du presse-papiers du PC."""
    loop = asyncio.get_event_loop()
    try:
        text = await loop.run_in_executor(None, _clipboard_read)
        # Un presse-papiers peut contenir un document entier : on n'en renvoie
        # qu'un extrait, le téléphone ne sert pas d'éditeur.
        return {"text": text[:20000], "truncated": len(text) > 20000}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/clipboard")
async def clipboard_set(data: ClipboardSet):
    loop = asyncio.get_event_loop()
    try:
        await loop.run_in_executor(None, _clipboard_write, data.text)
        return {"status": "success"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/open-url")
async def open_url(data: OpenUrl):
    """Ouvre un lien dans le navigateur du PC.

    Seuls http et https sont acceptés : file:// donnerait accès à n'importe quel
    fichier du disque, et les autres schémas (steam:, ms-settings:...) déclenchent
    des actions non prévisibles depuis une requête.
    """
    url = (data.url or "").strip()
    if not (url.startswith("http://") or url.startswith("https://")):
        raise HTTPException(status_code=400, detail="Seuls les liens http et https sont acceptés.")
    try:
        subprocess.Popen(["explorer.exe", url])
        return {"status": "success"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


# ==========================================================================
# FENÊTRES
#
# Sert au « plein écran sans bordure » : voir window_bridge pour le détail et les
# limites (un jeu en plein écran exclusif ne peut pas en sortir de l'extérieur).
# ==========================================================================

import window_bridge


class WindowTarget(BaseModel):
    hwnd: str
    monitor: Optional[int] = None


class WindowAction(BaseModel):
    hwnd: str
    action: str


@app.get("/api/windows")
async def windows_list():
    loop = asyncio.get_event_loop()
    try:
        await loop.run_in_executor(None, window_bridge.forget_dead_windows)
        items = await loop.run_in_executor(None, window_bridge.list_windows)
        return {"items": items}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


def _monitor_bounds(index):
    """Bornes de l'écran d'indice mss donné, ou None pour laisser le choix à Windows."""
    if index is None or index <= 0:
        return None
    sct = _get_sct()
    if index >= len(sct.monitors):
        return None
    m = sct.monitors[index]
    return (m["left"], m["top"], m["left"] + m["width"], m["top"] + m["height"])


@app.post("/api/windows/borderless")
async def windows_borderless(data: WindowTarget):
    loop = asyncio.get_event_loop()
    try:
        bounds = _monitor_bounds(data.monitor)
        size = await loop.run_in_executor(
            None, window_bridge.set_borderless, data.hwnd, bounds)
        return {"status": "success", **size}
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/windows/action")
async def windows_action(data: WindowAction):
    """Focus, réduction, agrandissement ou fermeture d'UNE fenêtre."""
    actions = {
        "focus": window_bridge.focus,
        "minimize": window_bridge.minimize,
        "maximize": window_bridge.maximize,
        "close": window_bridge.close_window,
    }
    fn = actions.get(data.action)
    if fn is None:
        raise HTTPException(status_code=400, detail="Action inconnue")
    loop = asyncio.get_event_loop()
    try:
        await loop.run_in_executor(None, fn, data.hwnd)
        return {"status": "success"}
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/windows/restore")
async def windows_restore(data: WindowTarget):
    loop = asyncio.get_event_loop()
    try:
        await loop.run_in_executor(None, window_bridge.restore, data.hwnd)
        return {"status": "success"}
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/screen/probe")
def screen_probe(monitor: int = 1):
    """Cette capture donne-t-elle une image noire, et par quelle interface ?

    Sert à expliquer une recopie vide au lieu d'afficher un rectangle noir sans
    justification. Depuis le passage à Windows Graphics Capture, une image noire
    ne signifie plus « plein écran exclusif » : cette interface sait le lire. Cela
    veut désormais dire que l'écran est réellement éteint ou en veille, ou que le
    contenu est protégé contre la copie (lecture vidéo sous DRM).
    """
    try:
        img, method = capture_bridge.grab(monitor, _get_sct)
        blank, ratio = capture_bridge.is_blank(img)
        return {"blank": blank, "darkRatio": ratio, "method": method,
                "wgc": capture_bridge.wgc_available()}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


# ==========================================================================
# DISCORD
#
# Même approche que pour Deezer : on pilote l'application par le protocole de
# débogage de Chromium. Voir discord_bridge pour le détail et les limites.
# ==========================================================================

import discord_bridge as dc


class DiscordJoin(BaseModel):
    channel_id: str


def _discord_unavailable() -> HTTPException:
    return HTTPException(
        status_code=503,
        detail="Discord doit être redémarré depuis WinRemote pour être piloté.",
    )


@app.get("/api/discord/status")
async def discord_status():
    try:
        return await dc.status()
    except Exception:
        return {"running": False, "connected": False}


@app.get("/api/discord/state")
async def discord_state():
    try:
        return await dc.state()
    except Exception as e:
        raise _discord_unavailable() from e


@app.post("/api/discord/mute")
async def discord_mute():
    try:
        return await dc.toggle_mute()
    except Exception as e:
        raise _discord_unavailable() from e


@app.post("/api/discord/deafen")
async def discord_deafen():
    try:
        return await dc.toggle_deaf()
    except Exception as e:
        raise _discord_unavailable() from e


@app.post("/api/discord/disconnect")
async def discord_disconnect():
    try:
        return await dc.disconnect()
    except Exception as e:
        raise _discord_unavailable() from e


@app.get("/api/discord/guilds")
async def discord_guilds():
    try:
        return {"items": await dc.guilds()}
    except Exception as e:
        raise _discord_unavailable() from e


@app.get("/api/discord/guilds/{guild_id}/voice")
async def discord_voice_channels(guild_id: str):
    try:
        return {"items": await dc.voice_channels(guild_id)}
    except Exception as e:
        raise _discord_unavailable() from e


@app.post("/api/discord/join")
async def discord_join(data: DiscordJoin):
    try:
        return await dc.join(data.channel_id)
    except Exception as e:
        raise _discord_unavailable() from e


@app.post("/api/discord/relaunch")
async def discord_relaunch():
    """Redémarre Discord avec le port de débogage.

    Chromium ne peut pas activer ce port après coup : si Discord tourne sans lui,
    le seul moyen d'obtenir le pilotage est de relancer l'application. L'appel est
    donc explicite, et confirmé côté interface — il ferme Discord.
    """
    loop = asyncio.get_event_loop()
    try:
        await loop.run_in_executor(None, dc.launch)
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
    ready = await dc.wait_ready()
    return {"ok": True, "connected": ready}


@app.post("/api/apps/close")
async def apps_close(data: AppClose):
    """Ferme une application.

    Un échec doit se voir : la version précédente répondait 200 quoi qu'il arrive,
    si bien que le téléphone annonçait « fermé » alors que l'application tournait
    toujours.
    """
    loop = asyncio.get_event_loop()
    try:
        await loop.run_in_executor(None, apps_bridge.close, data.exe)
        return {"status": "success"}
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


# Montage des fichiers statiques pour le frontend
if os.path.exists(STATIC_DIR):
    app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")

# Lancement du serveur Web dans un thread secondaire
def run_fastapi():
    import uvicorn

    # Le nom mDNS est publié avant l'écoute : le téléphone peut ainsi joindre
    # « winremote.local » dès que le serveur répond.
    if network_bridge.start_mdns(PORT):
        log_debug(f"Nom réseau publié : {network_bridge.MDNS_NAME}.local:{PORT}")

    if HTTPS_ENABLED:
        # Écoute chiffrée *en plus* de l'écoute claire : l'adresse habituelle
        # continue de fonctionner, rien n'est cassé pour les appareils déjà couplés.
        try:
            cert, key = network_bridge.ensure_certificate()
            config = uvicorn.Config(app, host="0.0.0.0", port=HTTPS_PORT,
                                    log_level="warning",
                                    ssl_certfile=cert, ssl_keyfile=key)
            threading.Thread(target=uvicorn.Server(config).run, daemon=True).start()
            log_debug(f"HTTPS actif sur le port {HTTPS_PORT}")
        except Exception as exc:
            log_debug(f"HTTPS indisponible : {exc}")

    uvicorn.run(app, host="0.0.0.0", port=PORT, log_level="warning")

# Icône de la barre des tâches (System Tray)
def show_qr_action(icon=None, item=None):
    """Affiche le QR code de connexion dans la visionneuse d'images du PC.

    Plus rapide que de dicter une adresse IP : on scanne, on est connecté.
    """
    try:
        url = f"http://{network_bridge.local_ip()}:{PORT}"
        path = os.path.join(BASE_DIR, "connexion-qr.png")
        with open(path, "wb") as f:
            f.write(network_bridge.qr_png(url, box_size=12))
        subprocess.Popen(["explorer.exe", path])
    except Exception as e:
        log_debug(f"QR indisponible : {e}")


def create_tray_icon():
    def open_pc_browser(icon, item):
        webbrowser.open(f"http://localhost:{PORT}")

    def quit_app(icon, item):
        icon.stop()
        os._exit(0)

    # Création d'une icône dynamique (cercle violet avec "R")
    icon_image = Image.new('RGB', (64, 64), color=(26, 26, 36))
    dc = ImageDraw.Draw(icon_image)
    # Fond arrondi coloré
    dc.ellipse((4, 4, 60, 60), fill=(108, 92, 231))
    # Dessiner la lettre R en blanc
    dc.text((25, 20), "R", fill=(255, 255, 255), align="center")

    def get_ip_label(item):
        return f"Adresse IP: {get_local_ip()}:{PORT}"

    def get_pin_label(item):
        return f"Code PIN : {CURRENT_PIN}"

    def regenerate_pin_action(icon, item):
        new_pin = regenerate_pin()
        try:
            icon.notify(f"Nouveau code PIN : {new_pin}", "WinRemote Pro")
        except Exception:
            pass

    menu = pystray.Menu(
        pystray.MenuItem(get_ip_label, lambda: None, enabled=False),
        pystray.MenuItem(get_pin_label, lambda: None, enabled=False),
        pystray.MenuItem("Ouvrir sur le PC", open_pc_browser),
        pystray.MenuItem("Afficher le QR de connexion", show_qr_action),
        pystray.MenuItem("Régénérer le code PIN", regenerate_pin_action),
        pystray.MenuItem("Quitter", quit_app)
    )

    icon = pystray.Icon("WinRemote", icon_image, "Windows Remote Control", menu)

    def on_ready(ic):
        ic.visible = True
        try:
            ic.notify(f"Code PIN : {CURRENT_PIN}\nAdresse : {get_local_ip()}:{PORT}", "WinRemote Pro")
        except Exception:
            pass

    icon.run(setup=on_ready)



if __name__ == "__main__":
    import traceback
    try:
        # Assurer que le dossier static existe
        os.makedirs(STATIC_DIR, exist_ok=True)

        # 0. Bouger légèrement la souris pour la rendre visible (résout la disparition au démarrage)
        def wake_cursor():
            time.sleep(1.5)  # Attendre que le bureau soit prêt
            try:
                pyautogui.moveRel(1, 0, duration=0.05)
                pyautogui.moveRel(-1, 0, duration=0.05)
            except Exception:
                pass
        threading.Thread(target=wake_cursor, daemon=True).start()

        # 1. Démarrer le serveur Web dans un thread séparé
        server_thread = threading.Thread(target=run_fastapi, daemon=True)
        server_thread.start()

        # 2. Lancer l'icône de barre des tâches dans le thread principal (Win32 requiert cela)
        create_tray_icon()
    except Exception as e:
        with open(os.path.join(BASE_DIR, "error_log.txt"), "a") as f:
            f.write(f"Crash in __main__: {traceback.format_exc()}\n")
