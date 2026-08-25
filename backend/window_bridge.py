"""Fenêtres Windows : inventaire, et bascule en « plein écran sans bordure ».

Le problème résolu
------------------
Un jeu en plein écran *exclusif* prend le contrôle direct de la sortie graphique.
Windows ne compose plus son image avec le reste du bureau, et aucune capture par
GDI ou par le compositeur ne peut la lire : la recopie d'écran reste noire. C'est
la limitation que l'encart de la section Écran annonçait, en conseillant de passer
le jeu en « fenêtré sans bordure » — manipulation à refaire dans les réglages de
chaque jeu.

Ce module la fait depuis le téléphone : on retire les décorations de la fenêtre
(barre de titre, bordures redimensionnables) et on l'étend aux dimensions exactes
de son écran. Le résultat est visuellement identique à du plein écran, mais la
fenêtre reste composée par Windows — donc capturable, et l'alt-tab reste instantané.

Ce que ce module ne peut pas faire
----------------------------------
Si le jeu a demandé le plein écran *exclusif* à DirectX, retirer les bordures de sa
fenêtre ne l'en fait pas sortir : c'est le moteur du jeu qui détient le mode
d'affichage, et lui seul peut le rendre. Dans ce cas il faut basculer le réglage
dans le jeu. L'endpoint /api/screen/probe permet au moins de le *constater* — il
échantillonne la capture et signale qu'elle est noire — pour le dire clairement au
lieu d'afficher un rectangle vide sans explication.

Réversibilité
-------------
Le style et la position d'origine de chaque fenêtre modifiée sont sauvegardés sur
disque avant toute modification. « Restaurer » les rétablit à l'identique, et la
sauvegarde survit à un redémarrage du serveur — sans quoi une fenêtre rendue sans
bordure serait restée ainsi, sans moyen de revenir en arrière.
"""

import json
import os

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
BACKUP_PATH = os.path.join(BASE_DIR, "window_backup.json")

# Constantes Win32 (voir win32con) : le style porte les décorations de la fenêtre.
GWL_STYLE = -16
GWL_EXSTYLE = -20

WS_CAPTION = 0x00C00000
WS_THICKFRAME = 0x00040000
WS_MINIMIZEBOX = 0x00020000
WS_MAXIMIZEBOX = 0x00010000
WS_BORDER = 0x00800000
WS_DLGFRAME = 0x00400000

WS_EX_DLGMODALFRAME = 0x00000001
WS_EX_CLIENTEDGE = 0x00000200
WS_EX_STATICEDGE = 0x00020000
WS_EX_WINDOWEDGE = 0x00000100

SWP_FRAMECHANGED = 0x0020
SWP_NOZORDER = 0x0004
SWP_SHOWWINDOW = 0x0040

SW_RESTORE = 9
MONITOR_DEFAULTTONEAREST = 2

# Tout ce qui dessine un cadre autour de la zone de rendu.
DECORATIONS = WS_CAPTION | WS_THICKFRAME | WS_BORDER | WS_DLGFRAME
EX_DECORATIONS = (WS_EX_DLGMODALFRAME | WS_EX_CLIENTEDGE
                  | WS_EX_STATICEDGE | WS_EX_WINDOWEDGE)

# Fenêtres qui appartiennent au bureau lui-même : les toucher casserait la session.
_SKIP_EXE = {"explorer.exe", "shellexperiencehost.exe", "searchhost.exe",
             "startmenuexperiencehost.exe", "textinputhost.exe",
             "applicationframehost.exe"}


# ---------------------------------------------------------------- sauvegarde

def _load_backup():
    try:
        with open(BACKUP_PATH, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def _save_backup(data):
    try:
        with open(BACKUP_PATH, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=1)
    except Exception:
        pass


# ---------------------------------------------------------------- inventaire

def _monitor_rect(hwnd):
    """Bornes de l'écran qui porte cette fenêtre, en coordonnées du bureau."""
    import win32api
    mon = win32api.MonitorFromWindow(hwnd, MONITOR_DEFAULTTONEAREST)
    info = win32api.GetMonitorInfo(mon)
    return info["Monitor"]          # (gauche, haut, droite, bas)


def list_windows(include_all=False):
    """Fenêtres d'application visibles, avec leur état d'affichage.

    Le filtrage reprend celui déjà utilisé pour la liste des applications en cours :
    une fenêtre sans titre, invisible ou possédée par une autre (barre flottante,
    info-bulle) n'est pas une fenêtre d'application.
    """
    import win32gui
    import win32process
    import psutil

    out = []
    backup = _load_backup()

    def callback(hwnd, _):
        if not win32gui.IsWindowVisible(hwnd):
            return True
        title = win32gui.GetWindowText(hwnd)
        if not title:
            return True
        if win32gui.GetWindow(hwnd, 4):        # GW_OWNER
            return True

        try:
            _tid, pid = win32process.GetWindowThreadProcessId(hwnd)
            exe = psutil.Process(pid).name().lower()
        except Exception:
            return True

        if not include_all and exe in _SKIP_EXE:
            return True

        try:
            left, top, right, bottom = win32gui.GetWindowRect(hwnd)
            style = win32gui.GetWindowLong(hwnd, GWL_STYLE)
            mon = _monitor_rect(hwnd)
        except Exception:
            return True

        width, height = right - left, bottom - top
        covers = (left <= mon[0] and top <= mon[1]
                  and right >= mon[2] and bottom >= mon[3])

        out.append({
            "hwnd": str(hwnd),
            "title": title,
            "exe": exe,
            "pid": pid,
            "width": width,
            "height": height,
            "monitor": {"left": mon[0], "top": mon[1],
                        "width": mon[2] - mon[0], "height": mon[3] - mon[1]},
            "borderless": not (style & DECORATIONS),
            "fullscreen": covers,
            "restorable": str(hwnd) in backup,
        })
        return True

    win32gui.EnumWindows(callback, None)
    # La fenêtre au premier plan d'abord : c'est presque toujours celle qu'on vise.
    front = foreground_hwnd()
    out.sort(key=lambda w: (w["hwnd"] != str(front), w["title"].lower()))
    return out


def window_pids():
    """Identifiants des processus ayant une fenêtre d'application visible.

    Version dépouillée de list_windows : on ne résout ni le nom du processus, ni
    l'écran, ni l'état de sauvegarde. C'est ce que consomme la liste des
    applications en cours, plusieurs fois par minute.
    """
    import win32gui
    import win32process

    pids = set()

    def callback(hwnd, _):
        if not win32gui.IsWindowVisible(hwnd):
            return True
        if not win32gui.GetWindowText(hwnd):
            return True
        if win32gui.GetWindow(hwnd, 4):        # GW_OWNER
            return True
        try:
            _tid, pid = win32process.GetWindowThreadProcessId(hwnd)
            pids.add(pid)
        except Exception:
            pass
        return True

    win32gui.EnumWindows(callback, None)
    return pids


def foreground_hwnd():
    import win32gui
    try:
        return win32gui.GetForegroundWindow()
    except Exception:
        return 0


# ------------------------------------------------------- plein écran sans bordure

def _check(hwnd):
    import win32gui
    import win32process
    import psutil

    hwnd = int(hwnd)
    if not win32gui.IsWindow(hwnd):
        raise LookupError("Cette fenêtre n'existe plus.")
    try:
        _tid, pid = win32process.GetWindowThreadProcessId(hwnd)
        exe = psutil.Process(pid).name().lower()
    except Exception:
        exe = ""
    if exe in _SKIP_EXE:
        raise PermissionError("Cette fenêtre appartient au bureau Windows.")
    return hwnd


def set_borderless(hwnd, monitor_rect=None):
    """Retire les décorations et étend la fenêtre à tout son écran.

    `monitor_rect` permet d'imposer un écran précis (gauche, haut, droite, bas) ;
    par défaut on prend celui sur lequel la fenêtre se trouve déjà.
    """
    import win32gui

    hwnd = _check(hwnd)

    style = win32gui.GetWindowLong(hwnd, GWL_STYLE)
    exstyle = win32gui.GetWindowLong(hwnd, GWL_EXSTYLE)
    rect = win32gui.GetWindowRect(hwnd)

    # On ne réécrit pas la sauvegarde si la fenêtre est déjà sans bordure de notre
    # fait : on perdrait l'état d'origine, donc toute possibilité de restaurer.
    backup = _load_backup()
    key = str(hwnd)
    if key not in backup:
        backup[key] = {"style": style, "exstyle": exstyle, "rect": list(rect),
                       "title": win32gui.GetWindowText(hwnd)}
        _save_backup(backup)

    # Une fenêtre agrandie garde une géométrie « restaurée » différente : la sortir
    # de cet état d'abord évite qu'elle ne reprenne sa taille au premier clic.
    try:
        win32gui.ShowWindow(hwnd, SW_RESTORE)
    except Exception:
        pass

    win32gui.SetWindowLong(hwnd, GWL_STYLE, style & ~DECORATIONS)
    win32gui.SetWindowLong(hwnd, GWL_EXSTYLE, exstyle & ~EX_DECORATIONS)

    left, top, right, bottom = monitor_rect or _monitor_rect(hwnd)
    win32gui.SetWindowPos(hwnd, 0, left, top, right - left, bottom - top,
                          SWP_FRAMECHANGED | SWP_NOZORDER | SWP_SHOWWINDOW)
    return {"width": right - left, "height": bottom - top}


def restore(hwnd):
    """Rétablit le style et la position d'origine."""
    import win32gui

    hwnd = _check(hwnd)
    backup = _load_backup()
    saved = backup.pop(str(hwnd), None)
    if not saved:
        raise LookupError("Aucun état d'origine enregistré pour cette fenêtre.")

    win32gui.SetWindowLong(hwnd, GWL_STYLE, saved["style"])
    win32gui.SetWindowLong(hwnd, GWL_EXSTYLE, saved["exstyle"])
    left, top, right, bottom = saved["rect"]
    win32gui.SetWindowPos(hwnd, 0, left, top, right - left, bottom - top,
                          SWP_FRAMECHANGED | SWP_NOZORDER | SWP_SHOWWINDOW)
    _save_backup(backup)
    return True


SW_MINIMIZE = 6
SW_MAXIMIZE = 3
WM_CLOSE = 0x0010


def focus(hwnd):
    """Met la fenêtre au premier plan.

    Windows interdit à un processus en arrière-plan de voler le focus : appeler
    SetForegroundWindow depuis ici échoue silencieusement — la fenêtre remonte
    peut-être visuellement, mais la frappe continue d'aller ailleurs. C'est ce qui
    rendait le bouton « premier plan » inopérant.

    Le contournement documenté consiste à rattacher temporairement notre file
    d'entrée à celle de la fenêtre actuellement au premier plan : les deux threads
    partagent alors le même état d'entrée, et la demande n'est plus considérée
    comme venant d'un intrus. On détache immédiatement après, sinon les deux
    applications resteraient couplées.
    """
    import win32gui
    import win32process
    import win32api
    import win32con

    hwnd = _check(hwnd)
    current = win32gui.GetForegroundWindow()
    if current == hwnd:
        return True

    if win32gui.IsIconic(hwnd):
        win32gui.ShowWindow(hwnd, SW_RESTORE)

    target_tid = win32process.GetWindowThreadProcessId(hwnd)[0]
    current_tid = win32process.GetWindowThreadProcessId(current)[0] if current else 0
    own_tid = win32api.GetCurrentThreadId()

    attached = []
    for tid in {current_tid, target_tid}:
        if tid and tid != own_tid:
            try:
                win32process.AttachThreadInput(own_tid, tid, True)
                attached.append(tid)
            except Exception:
                pass

    try:
        win32gui.BringWindowToTop(hwnd)
        win32gui.SetForegroundWindow(hwnd)
    except Exception:
        pass
    finally:
        for tid in attached:
            try:
                win32process.AttachThreadInput(own_tid, tid, False)
            except Exception:
                pass

    if win32gui.GetForegroundWindow() == hwnd:
        return True

    # Dernier recours : une frappe factice sur Alt lève le verrou de premier plan,
    # Windows considérant qu'une entrée utilisateur vient d'avoir lieu.
    try:
        win32api.keybd_event(win32con.VK_MENU, 0, 0, 0)
        win32api.keybd_event(win32con.VK_MENU, 0, win32con.KEYEVENTF_KEYUP, 0)
        win32gui.SetForegroundWindow(hwnd)
    except Exception:
        pass

    if win32gui.GetForegroundWindow() != hwnd:
        raise RuntimeError("Windows a refusé de donner le premier plan à cette fenêtre.")
    return True


def minimize(hwnd):
    import win32gui
    win32gui.ShowWindow(_check(hwnd), SW_MINIMIZE)
    return True


def maximize(hwnd):
    import win32gui
    win32gui.ShowWindow(_check(hwnd), SW_MAXIMIZE)
    return True


def close_window(hwnd):
    """Demande la fermeture d'UNE fenêtre, proprement.

    Différent de la fermeture d'application, qui arrête tous les processus de
    l'exécutable : ici on envoie à la fenêtre le même message que le clic sur sa
    croix, ce qui laisse l'application proposer d'enregistrer.
    """
    import win32gui
    win32gui.PostMessage(_check(hwnd), WM_CLOSE, 0, 0)
    return True


def forget_dead_windows():
    """Purge les sauvegardes dont la fenêtre n'existe plus.

    Sans cela le fichier grossirait indéfiniment, et une fenêtre rouverte pourrait
    hériter d'un identifiant recyclé pointant vers un état qui n'est pas le sien.
    """
    import win32gui
    backup = _load_backup()
    alive = {k: v for k, v in backup.items() if win32gui.IsWindow(int(k))}
    if len(alive) != len(backup):
        _save_backup(alive)
    return len(backup) - len(alive)
