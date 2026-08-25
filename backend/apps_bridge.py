"""Inventaire et pilotage des applications Windows.

Deux besoins distincts :
  * lister les logiciels installés et pouvoir en lancer un depuis le téléphone ;
  * voir ce qui tourne réellement et pouvoir le fermer.

Les logiciels installés sont recensés à partir des raccourcis du menu Démarrer plutôt
que du registre : c'est exactement ce que l'utilisateur voit dans son menu, avec des
noms lisibles, sans les entrées techniques (redistribuables, pilotes...) qui polluent
la base de désinstallation.

Les applications en cours sont filtrées sur la présence d'une fenêtre principale
visible : sans ce filtre, la liste serait noyée sous les dizaines de processus de
service et d'arrière-plan qui n'intéressent pas l'utilisateur.
"""

import io
import json
import os
import subprocess
import time

# Icônes converties en PNG, mises en cache par chemin d'exécutable : l'extraction est
# coûteuse et le résultat ne change jamais pour un logiciel donné.
_icon_cache = {}


# Inventaire des logiciels installés, mis en cache : parcourir les menus Démarrer et
# le bureau prend un instant, et le contenu ne bouge qu'à l'installation d'un logiciel.
_apps_cache = {"items": [], "at": 0.0}
APPS_TTL = 300.0

# Raccourcis sans intérêt pour un lancement à distance.
_SKIP_WORDS = (
    "uninstall", "désinstall", "desinstall", "readme", "lisez-moi", "help",
    "aide", "documentation", "manual", "website", "site web", "support",
    "release notes", "changelog", "repair", "réparer",
)


def _hicon_from_exe(path):
    """Icône embarquée dans un exécutable."""
    import win32gui
    large, small = win32gui.ExtractIconEx(path, 0)
    handles = large + small
    return (handles[0], handles) if handles else (None, [])


def _hicon_from_shell(path):
    """Icône que l'Explorateur affiche pour ce fichier.

    Indispensable pour les raccourcis : celui de Discord vise Update.exe, un
    lanceur sans icône, alors que l'icône Discord est portée par le .lnk lui-même.
    Le shell sait la résoudre, ExtractIconEx non.
    """
    import ctypes
    from ctypes import wintypes

    class SHFILEINFOW(ctypes.Structure):
        _fields_ = [("hIcon", wintypes.HANDLE),
                    ("iIcon", ctypes.c_int),
                    ("dwAttributes", wintypes.DWORD),
                    ("szDisplayName", ctypes.c_wchar * 260),
                    ("szTypeName", ctypes.c_wchar * 80)]

    SHGFI_ICON = 0x000000100
    SHGFI_LARGEICON = 0x000000000

    info = SHFILEINFOW()
    res = ctypes.windll.shell32.SHGetFileInfoW(
        path, 0, ctypes.byref(info), ctypes.sizeof(info),
        SHGFI_ICON | SHGFI_LARGEICON)
    if not res or not info.hIcon:
        return None, []
    return info.hIcon, [info.hIcon]


def _resolve_target(path):
    """Cible d'un raccourci, pour tenter son icône si le shell échoue."""
    try:
        with _ComContext():
            import win32com.client
            shell = win32com.client.Dispatch("WScript.Shell")
            cible = shell.CreateShortcut(path).TargetPath or ""
            del shell
        return cible
    except Exception:
        return ""


def icon_png(path, size=48):
    """Icône d'un logiciel, en PNG.

    Une initiale dans un carré gris ne permet pas de repérer un logiciel d'un coup
    d'œil, surtout dans une liste de quarante entrées : on extrait la vraie icône.

    On tente d'abord l'exécutable, puis on demande au shell ce qu'il afficherait —
    ce second chemin couvre les raccourcis dont l'icône ne vient pas de leur cible.

    L'extraction passe par une bitmap 32 bits avec canal alpha explicite. Dessiner
    l'icône sur une bitmap compatible écran, la méthode habituelle, écrase la
    transparence en noir — d'où des vignettes cerclées de noir sur fond sombre.
    """
    key = (os.path.normcase(path), size)
    if key in _icon_cache:
        return _icon_cache[key]

    data = b""
    handles = []
    try:
        import win32gui
        import win32ui
        from PIL import Image

        # SHGetFileInfoW passe par le shell, donc par COM — qui s'initialise *par
        # thread*. Sans ce contexte, l'appel échouait silencieusement dans le pool
        # du serveur et toutes les icônes de raccourcis ressortaient absentes,
        # alors qu'elles marchaient parfaitement en test direct.
        with _ComContext():
            hicon = None
            if path.lower().endswith(".exe"):
                hicon, handles = _hicon_from_exe(path)
            if hicon is None:
                hicon, handles = _hicon_from_shell(path)
            # Dernier recours pour un raccourci : l'icône de sa cible.
            if hicon is None and path.lower().endswith(".lnk"):
                cible = _resolve_target(path)
                if cible.lower().endswith(".exe") and os.path.isfile(cible):
                    hicon, handles = _hicon_from_exe(cible)
        if hicon is None:
            raise RuntimeError("aucune icône")

        screen = win32ui.CreateDCFromHandle(win32gui.GetDC(0))
        mem = screen.CreateCompatibleDC()
        bmp = win32ui.CreateBitmap()
        bmp.CreateCompatibleBitmap(screen, size, size)
        mem.SelectObject(bmp)
        mem.DrawIcon((0, 0), hicon)

        img = Image.frombuffer("RGBA", (size, size),
                               bmp.GetBitmapBits(True), "raw", "BGRA", 0, 1)

        # DrawIcon laisse un alpha nul là où l'icône est opaque sur certaines
        # sources : si tout est transparent, l'image est en réalité pleine.
        if not img.getchannel("A").getbbox():
            img.putalpha(255)

        buf = io.BytesIO()
        img.save(buf, format="PNG")
        data = buf.getvalue()
    except Exception:
        data = b""
    finally:
        try:
            import win32gui
            for h in handles:
                try:
                    win32gui.DestroyIcon(h)
                except Exception:
                    pass
        except Exception:
            pass

    _icon_cache[key] = data
    return data


def _start_menu_dirs():
    appdata = os.environ.get("APPDATA", "")
    programdata = os.environ.get("PROGRAMDATA", "")
    return [
        os.path.join(appdata, "Microsoft", "Windows", "Start Menu", "Programs"),
        os.path.join(programdata, "Microsoft", "Windows", "Start Menu", "Programs"),
    ]


def _desktop_dirs():
    """Bureau de l'utilisateur et bureau public."""
    profile = os.environ.get("USERPROFILE", "")
    public = os.environ.get("PUBLIC", "")
    return [d for d in (
        os.path.join(profile, "Desktop"),
        os.path.join(profile, "OneDrive", "Desktop"),   # bureau synchronisé
        os.path.join(public, "Desktop"),
    ) if d and os.path.isdir(d)]


def _allowed_dirs():
    """Dossiers depuis lesquels un lancement est autorisé."""
    return _start_menu_dirs() + _desktop_dirs()


_store_cache = {"items": [], "at": 0.0}


def list_store_apps(force=False):
    """Applications du Microsoft Store.

    Elles n'ont pas de raccourci .lnk et n'apparaissaient donc nulle part dans
    l'inventaire. Windows les expose par Get-StartApps, avec un identifiant
    (AppUserModelID) que le shell sait lancer.
    """
    now = time.time()
    if _store_cache["items"] and not force and (now - _store_cache["at"]) < APPS_TTL:
        return _store_cache["items"]

    items = []
    try:
        # PowerShell écrit dans la page de codes OEM de la console, pas en UTF-8 :
        # sans cette bascule explicite, le moindre accent dans un nom d'application
        # faisait échouer le décodage et l'inventaire ressortait vide.
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "[Console]::OutputEncoding=[System.Text.Encoding]::UTF8; "
             "Get-StartApps | Where-Object { $_.AppID -like '*!*' } | "
             "ConvertTo-Json -Compress"],
            capture_output=True, timeout=25).stdout.decode("utf-8", "replace")
        import json as _json
        parsed = _json.loads(out) if out.strip() else []
        if isinstance(parsed, dict):
            parsed = [parsed]
        for entry in parsed:
            name = (entry.get("Name") or "").strip()
            app_id = (entry.get("AppID") or "").strip()
            if not name or not app_id:
                continue
            if any(w in name.lower() for w in _SKIP_WORDS):
                continue
            items.append({
                "name": name,
                "shortcut": "shell:AppsFolder\\" + app_id,
                "target": "",
                "exe": "",
                "source": "store",
            })
    except Exception:
        items = []

    items.sort(key=lambda a: a["name"].lower())
    _store_cache["items"] = items
    _store_cache["at"] = now
    return items


# Derniers logiciels lancés, pour les remonter en tête de liste.
HISTORY_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            "launch_history.json")
HISTORY_MAX = 12


def _load_history():
    try:
        with open(HISTORY_PATH, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return []


def recent_launches():
    return _load_history()


def _record_launch(shortcut, name):
    history = [h for h in _load_history() if h.get("shortcut") != shortcut]
    history.insert(0, {"shortcut": shortcut, "name": name, "at": time.time()})
    try:
        with open(HISTORY_PATH, "w", encoding="utf-8") as f:
            json.dump(history[:HISTORY_MAX], f, ensure_ascii=False, indent=1)
    except Exception:
        pass


class _ComContext:
    """Initialise COM sur le thread courant, le temps d'un bloc.

    Indispensable : l'inventaire tourne dans un thread du pool de FastAPI, et COM
    s'initialise *par thread*. Sans cela, chaque Dispatch échouait, la cible de
    chaque raccourci ressortait vide, et l'inventaire renvoyait zéro application
    tout en répondant 200 — un échec parfaitement silencieux.
    """

    def __enter__(self):
        import pythoncom
        self._com = pythoncom
        try:
            pythoncom.CoInitialize()
            self._owned = True
        except Exception:
            # Déjà initialisé sur ce thread (cas du thread principal) : très bien,
            # mais ce n'est alors pas à nous de le libérer.
            self._owned = False
        return self

    def __exit__(self, *_exc):
        if self._owned:
            try:
                self._com.CoUninitialize()
            except Exception:
                pass
        return False


def _resolve_shortcut(shell, path):
    """Cible réelle d'un raccourci .lnk, via le shell Windows.

    Les échecs unitaires sont tolérés (un .lnk corrompu ne doit pas faire tomber
    tout l'inventaire), mais l'appelant compte les échecs : s'ils sont massifs,
    c'est un problème d'environnement et non un raccourci abîmé.
    """
    try:
        sc = shell.CreateShortcut(path)
        return sc.TargetPath or "", sc.Arguments or ""
    except Exception:
        return None, None


def list_installed(force=False):
    """Logiciels lançables, du bureau d'abord, du menu Démarrer ensuite.

    Le menu Démarrer seul donnait une liste inutilisable depuis le téléphone :
    « About Java », « Administrative Tools », « Application Verifier (WOW) »…
    131 entrées dont l'immense majorité sont des outils système. Le bureau, lui,
    contient exactement ce que l'utilisateur a choisi d'avoir sous la main : c'est
    donc lui qui est présenté en premier, chaque entrée portant sa provenance pour
    que l'interface puisse les séparer.
    """
    now = time.time()
    if _apps_cache["items"] and not force and (now - _apps_cache["at"]) < APPS_TTL:
        return _apps_cache["items"]

    found = {}
    scanned = 0
    failed = 0

    def scan(root, source):
        nonlocal scanned, failed
        for dirpath, _dirnames, filenames in os.walk(root):
            for name in filenames:
                if not name.lower().endswith(".lnk"):
                    continue
                label = os.path.splitext(name)[0]
                low = label.lower()
                if any(w in low for w in _SKIP_WORDS):
                    continue

                scanned += 1
                full = os.path.join(dirpath, name)
                target, _args = _resolve_shortcut(shell, full)
                if target is None:
                    failed += 1
                    continue
                # On ne garde que ce qui lance réellement un programme : les
                # raccourcis vers des dossiers ou des pages web n'en sont pas.
                if not target.lower().endswith(".exe"):
                    continue
                if not os.path.isfile(target):
                    continue

                # Le bureau est parcouru en premier : une entrée déjà vue y a été
                # trouvée, on ne la déclasse pas en la réécrivant depuis le menu.
                if low in found:
                    continue
                found[low] = {
                    "name": label,
                    "shortcut": full,
                    "target": target,
                    "exe": os.path.basename(target).lower(),
                    "source": source,
                }

    with _ComContext():
        import win32com.client
        shell = win32com.client.Dispatch("WScript.Shell")

        for root in _desktop_dirs():
            scan(root, "desktop")
        for root in _start_menu_dirs():
            if os.path.isdir(root):
                scan(root, "start")

        # L'objet COM doit être relâché *avant* CoUninitialize, sinon Windows
        # signale une exception au moment de libérer l'interface.
        del shell

    # Un échec généralisé signale un problème d'environnement, pas un bureau vide :
    # mieux vaut une erreur visible qu'une liste vide inexpliquée.
    if scanned and failed == scanned:
        raise RuntimeError(
            f"Impossible de lire les raccourcis ({failed} échecs)."
        )

    # Les applications du Store n'ont pas de raccourci : elles rejoignent la liste
    # après coup, dans leur propre groupe.
    for app in list_store_apps():
        if app["name"].lower() not in found:
            found[app["name"].lower()] = app

    # Bureau en tête, Store ensuite, menu Démarrer en dernier.
    order = {"desktop": 0, "store": 1, "start": 2}
    items = sorted(found.values(),
                   key=lambda a: (order.get(a["source"], 3), a["name"].lower()))
    _apps_cache["items"] = items
    _apps_cache["at"] = now
    return items


def launch(shortcut_path):
    """Ouvre une application via explorer.exe.

    On passe délibérément par explorer.exe : lancé directement depuis ce serveur, un
    programme peut hériter d'un contexte de bureau incomplet et se refermer aussitôt
    (constaté avec les applications Electron). explorer.exe est le shell de la session
    interactive et devient le parent du processus, comme lors d'un lancement manuel.
    """
    # Applications du Store : pas de fichier, mais un identifiant que le shell
    # résout. La forme est contrainte (préfixe imposé, pas de séparateur de
    # chemin) pour qu'on ne puisse pas y glisser autre chose.
    if shortcut_path.startswith("shell:AppsFolder\\"):
        app_id = shortcut_path[len("shell:AppsFolder\\"):]
        if "!" not in app_id or "/" in app_id or "\\" in app_id or ".." in app_id:
            raise PermissionError("Identifiant d'application invalide")
        subprocess.Popen(["explorer.exe", shortcut_path])
        _record_launch(shortcut_path, app_id.split("!")[-1])
        return

    if not os.path.isfile(shortcut_path):
        raise FileNotFoundError("Raccourci introuvable")

    # Garde-fou : on n'ouvre que des raccourcis du bureau ou des menus Démarrer, afin
    # qu'un appel forgé ne puisse pas faire exécuter un fichier arbitraire du disque.
    allowed = [os.path.normcase(os.path.abspath(d)) for d in _allowed_dirs()]
    target = os.path.normcase(os.path.abspath(shortcut_path))
    if not any(target.startswith(d + os.sep) for d in allowed):
        raise PermissionError("Chemin non autorisé")

    subprocess.Popen(["explorer.exe", shortcut_path])
    _record_launch(shortcut_path, os.path.splitext(os.path.basename(shortcut_path))[0])


def _visible_window_pids():
    """Identifiants des processus possédant une fenêtre visible à l'écran.

    La définition de « fenêtre d'application » vit dans window_bridge, qui en a
    besoin de son côté. On demande ici sa variante légère : la liste complète
    résout en plus le nom de chaque processus, lit la géométrie de son écran et
    relit le fichier de sauvegarde — trois coûts inutiles quand on ne veut que
    des identifiants.
    """
    try:
        import window_bridge
        return window_bridge.window_pids()
    except Exception:
        return set()


def prewarm():
    """Prépare les inventaires en arrière-plan, au démarrage du serveur.

    Le premier appel coûtait 1,5 s : parcours du bureau et des menus Démarrer,
    plus une invocation de PowerShell pour les applications du Store. Le faire
    avant que le téléphone ne le demande rend la section instantanée.
    """
    try:
        list_store_apps()
        list_installed()
        list_running()
    except Exception:
        pass


_running_cache = {"items": [], "at": 0.0}
RUNNING_TTL = 3.0


def list_running(force=False):
    """Applications ouvertes par l'utilisateur, avec leur consommation réelle.

    Le coût est presque entièrement dans psutil : sur cette machine, relever la
    mémoire de tous les processus prend 730 ms et le processeur 720 de plus, pour
    273 processus — alors qu'on en affiche cinq. La liste est consultée toutes les
    cinq secondes ; c'était de loin la commande la plus lente de l'application.

    On procède donc en deux temps : un parcours qui ne lit que les noms (10 ms)
    pour savoir *qui* a une fenêtre, puis les relevés coûteux uniquement sur les
    processus de ces applications-là.
    """
    import psutil

    now = time.time()
    if _running_cache["items"] and not force and (now - _running_cache["at"]) < RUNNING_TTL:
        return _running_cache["items"]

    visibles = _visible_window_pids()

    # Premier parcours, bon marché : nom et identifiant seulement.
    par_nom = {}
    noms_visibles = set()
    for proc in psutil.process_iter(["pid", "name"]):
        try:
            nom = (proc.info.get("name") or "").lower()
            if not nom:
                continue
            par_nom.setdefault(nom, []).append(proc)
            if proc.info["pid"] in visibles:
                noms_visibles.add(nom)
        except Exception:
            continue

    # La mémoire doit être agrégée sur TOUS les processus de l'application, pas
    # seulement sur celui qui porte la fenêtre : un navigateur en lance des
    # dizaines, et n'afficher que le premier donnait un chiffre très en dessous
    # de la réalité.
    cores = psutil.cpu_count() or 1
    items = []
    for nom in noms_visibles:
        memoire = 0
        cpu = 0.0
        compte = 0
        for proc in par_nom.get(nom, []):
            try:
                mem = proc.memory_info()
                memoire += mem.rss if mem else 0
                # cpu_percent() sans intervalle mesure depuis l'appel précédent sur
                # ce même processus : psutil garde ses objets en cache d'un parcours
                # à l'autre, donc la valeur devient juste dès le deuxième
                # rafraîchissement. Un intervalle bloquant aurait figé la requête
                # une seconde entière.
                cpu += proc.cpu_percent() / cores
                compte += 1
            except Exception:
                continue
        if not compte:
            continue
        items.append({
            "exe": nom,
            "name": nom[:-4] if nom.endswith(".exe") else nom,
            "memory": round(memoire / 1048576),
            "cpu": round(cpu, 1),
            "count": compte,
        })

    items = sorted(items, key=lambda a: a["memory"], reverse=True)
    _running_cache["items"] = items
    _running_cache["at"] = now
    return items


# Processus dont l'arrêt casserait la session Windows : on refuse de les fermer.
_PROTECTED = {
    "explorer.exe", "csrss.exe", "wininit.exe", "winlogon.exe", "services.exe",
    "lsass.exe", "smss.exe", "svchost.exe", "dwm.exe", "system", "registry",
    "python.exe", "pythonw.exe",  # le serveur WinRemote lui-même
}


def _alive(exe):
    """Nombre de processus encore vivants pour cet exécutable."""
    import psutil
    n = 0
    for proc in psutil.process_iter(["name"]):
        try:
            if (proc.info.get("name") or "").lower() == exe:
                n += 1
        except Exception:
            continue
    return n


def close(exe_name):
    """Ferme toutes les instances d'une application.

    Le succès se mesure en regardant si les processus ont réellement disparu, pas
    au code de retour de taskkill. C'était le défaut de la version précédente :
    la fermeture douce marchait, puis le passage en force renvoyait 128
    (« processus introuvable » — forcément, il venait de se fermer), et la fonction
    concluait à un échec sur une fermeture parfaitement réussie.
    """
    exe = (exe_name or "").lower()
    if not exe.endswith(".exe"):
        exe += ".exe"
    if exe in _PROTECTED:
        raise PermissionError("Cette application ne peut pas être fermée à distance.")

    if not _alive(exe):
        raise LookupError("Cette application ne tourne plus.")

    # /T ferme aussi les processus enfants (les applications modernes en créent
    # plusieurs) ; sans /F d'abord, on laisse une chance à une fermeture propre,
    # qui laisse à l'application le temps d'enregistrer son travail.
    subprocess.run(["taskkill", "/IM", exe, "/T"], capture_output=True, timeout=10)

    # Une fermeture propre n'est pas instantanée : on laisse jusqu'à 2,5 s avant
    # d'employer la force, plutôt qu'un délai fixe trop court.
    deadline = time.time() + 2.5
    while time.time() < deadline:
        time.sleep(0.25)
        if not _alive(exe):
            _running_cache["at"] = 0.0
            return True

    forced = subprocess.run(["taskkill", "/F", "/IM", exe, "/T"],
                            capture_output=True, text=True, timeout=10)
    time.sleep(0.5)
    remaining = _alive(exe)

    # Sans cette invalidation, la liste continuerait d'afficher l'application fermée
    # pendant la durée du cache.
    _running_cache["at"] = 0.0

    if remaining:
        detail = (forced.stderr or forced.stdout or "").strip().splitlines()
        raise RuntimeError(
            "{} processus résistent{}".format(
                remaining,
                " : " + detail[0][:120] if detail else
                " — l'application tourne peut-être en administrateur."))
    return True
