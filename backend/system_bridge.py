"""Audio, capteurs et alimentation.

Trois besoins qui partagent la même contrainte : tout passe par COM, qui
s'initialise *par thread*. Le serveur exécute ces appels dans son pool de threads,
d'où le contexte d'initialisation repris ici — c'est exactement le piège qui
faisait ressortir l'inventaire des logiciels vide.
"""

import subprocess
import time

# Historique des ressources, pour tracer une courbe plutôt qu'un chiffre isolé.
# Un point toutes les ~3 s sur 5 minutes : de quoi voir une montée en charge sans
# stocker quoi que ce soit sur disque.
HISTORY_MAX = 100
_history = {"cpu": [], "ram": [], "at": []}


class _Com:
    """Initialise COM sur le thread courant, le temps d'un bloc."""

    def __enter__(self):
        import pythoncom
        self._com = pythoncom
        try:
            pythoncom.CoInitialize()
            self._owned = True
        except Exception:
            self._owned = False
        return self

    def __exit__(self, *_exc):
        if self._owned:
            try:
                self._com.CoUninitialize()
            except Exception:
                pass
        return False


# ==========================================================================
# AUDIO
# ==========================================================================

def _master():
    """Contrôle du volume du périphérique de sortie par défaut.

    Les versions récentes de pycaw enveloppent le périphérique dans un objet
    AudioDevice qui expose directement EndpointVolume ; l'ancienne recette
    (Activate sur l'IMMDevice brut) ne s'applique plus.
    """
    from pycaw.pycaw import AudioUtilities

    device = AudioUtilities.GetSpeakers()
    volume = getattr(device, "EndpointVolume", None)
    if volume is not None:
        return volume

    # Repli pour les versions antérieures de pycaw.
    from ctypes import cast, POINTER
    from comtypes import CLSCTX_ALL
    from pycaw.pycaw import IAudioEndpointVolume

    raw = getattr(device, "_dev", device)
    interface = raw.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
    return cast(interface, POINTER(IAudioEndpointVolume))


def audio_state():
    """Volume principal et volume de chaque application qui joue du son."""
    with _Com():
        from pycaw.pycaw import AudioUtilities, ISimpleAudioVolume

        volume = _master()
        # GetMasterVolumeLevelScalar rend la valeur perçue (celle du curseur
        # Windows), pas les décibels : c'est ce qu'il faut afficher.
        master = {
            "volume": round(volume.GetMasterVolumeLevelScalar(), 3),
            "muted": bool(volume.GetMute()),
        }

        apps = []
        for session in AudioUtilities.GetAllSessions():
            if not session.Process:
                continue
            try:
                ctl = session._ctl.QueryInterface(ISimpleAudioVolume)
                apps.append({
                    "pid": session.Process.pid,
                    "name": session.Process.name(),
                    "volume": round(ctl.GetMasterVolume(), 3),
                    "muted": bool(ctl.GetMute()),
                })
            except Exception:
                continue

        # Une application peut ouvrir plusieurs flux (un onglet par vidéo) : on
        # n'affiche qu'une ligne par programme, celle du flux le plus fort.
        best = {}
        for app in apps:
            current = best.get(app["name"])
            if current is None or app["volume"] > current["volume"]:
                best[app["name"]] = app

        return {"master": master,
                "apps": sorted(best.values(), key=lambda a: a["name"].lower())}


def set_master_volume(level):
    with _Com():
        _master().SetMasterVolumeLevelScalar(max(0.0, min(1.0, float(level))), None)
    return True


def set_master_mute(muted):
    with _Com():
        _master().SetMute(bool(muted), None)
    return True


def set_app_volume(name, level=None, muted=None):
    """Règle toutes les sessions audio d'un programme donné."""
    target = (name or "").lower()
    touched = 0
    with _Com():
        from pycaw.pycaw import AudioUtilities, ISimpleAudioVolume

        for session in AudioUtilities.GetAllSessions():
            if not session.Process or session.Process.name().lower() != target:
                continue
            try:
                ctl = session._ctl.QueryInterface(ISimpleAudioVolume)
                if level is not None:
                    ctl.SetMasterVolume(max(0.0, min(1.0, float(level))), None)
                if muted is not None:
                    ctl.SetMute(bool(muted), None)
                touched += 1
            except Exception:
                continue
    if not touched:
        raise LookupError("Cette application ne joue plus de son.")
    return touched


# ==========================================================================
# CAPTEURS
# ==========================================================================

def sensors():
    """Batterie, disques, réseau, températures — ce que la machine veut bien dire."""
    import psutil

    out = {}

    battery = psutil.sensors_battery()
    if battery is not None:
        out["battery"] = {
            "percent": round(battery.percent),
            "plugged": bool(battery.power_plugged),
            # secsleft vaut une constante sentinelle quand l'estimation n'est pas
            # disponible : on préfère ne rien afficher qu'un nombre absurde.
            "minutesLeft": (round(battery.secsleft / 60)
                            if battery.secsleft not in (psutil.POWER_TIME_UNLIMITED,
                                                        psutil.POWER_TIME_UNKNOWN)
                            else None),
        }

    disks = []
    for part in psutil.disk_partitions(all=False):
        if "cdrom" in part.opts or not part.fstype:
            continue
        try:
            usage = psutil.disk_usage(part.mountpoint)
        except Exception:
            continue
        disks.append({
            "mount": part.mountpoint,
            "total": round(usage.total / 1073741824, 1),
            "used": round(usage.used / 1073741824, 1),
            "percent": round(usage.percent),
        })
    out["disks"] = disks

    net = psutil.net_io_counters()
    out["network"] = {"sent": net.bytes_sent, "received": net.bytes_recv}

    # Les températures ne sont presque jamais exposées sous Windows : psutil s'en
    # remet au système, qui ne les publie pas sans pilote dédié. On le dit plutôt
    # que d'inventer une valeur.
    temps = []
    try:
        for label, entries in (psutil.sensors_temperatures() or {}).items():
            for entry in entries:
                if entry.current:
                    temps.append({"label": entry.label or label,
                                  "current": round(entry.current)})
    except Exception:
        pass
    out["temperatures"] = temps

    return out


def record_usage(cpu, ram):
    """Ajoute un point à l'historique des ressources."""
    now = time.time()
    if _history["at"] and now - _history["at"][-1] < 1.0:
        return
    for key, value in (("cpu", cpu), ("ram", ram), ("at", now)):
        _history[key].append(value)
        del _history[key][:-HISTORY_MAX]


def usage_history():
    return {"cpu": _history["cpu"], "ram": _history["ram"], "at": _history["at"]}


# ==========================================================================
# ALIMENTATION
# ==========================================================================

def _shutdown_cmd(*args):
    return subprocess.run(["shutdown", *args], capture_output=True, text=True, timeout=15)


def schedule_shutdown(minutes):
    """Programme une extinction. 0 = immédiate."""
    seconds = max(0, int(minutes * 60))
    # On annule d'abord : deux programmations concurrentes feraient échouer la
    # seconde, et l'utilisateur croirait sa nouvelle échéance prise en compte.
    _shutdown_cmd("/a")
    result = _shutdown_cmd("/s", "/t", str(seconds))
    if result.returncode != 0:
        raise RuntimeError((result.stderr or result.stdout or "").strip()[:150])
    return {"seconds": seconds, "at": time.time() + seconds}


def cancel_shutdown():
    result = _shutdown_cmd("/a")
    if result.returncode != 0:
        raise LookupError("Aucune extinction n'était programmée.")
    return True


def restart():
    result = _shutdown_cmd("/r", "/t", "0")
    if result.returncode != 0:
        raise RuntimeError((result.stderr or result.stdout or "").strip()[:150])
    return True


def hibernate():
    """Met en veille prolongée.

    Sans hibernation activée, Windows retombe en veille simple sans le dire :
    on vérifie donc au préalable, pour ne pas annoncer autre chose que ce qui
    va réellement se passer.
    """
    check = subprocess.run(["powercfg", "/a"], capture_output=True, timeout=15)
    text = check.stdout.decode("utf-8", "replace") + check.stdout.decode("cp850", "replace")
    if "hiberna" not in text.lower():
        raise RuntimeError("La veille prolongée n'est pas activée sur ce PC "
                           "(powercfg /hibernate on pour l'activer).")
    subprocess.Popen(["shutdown", "/h"])
    return True
