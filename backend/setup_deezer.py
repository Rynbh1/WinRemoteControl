"""Active (ou désactive) le pilotage permanent de Deezer par WinRemote.

Pourquoi ce script existe
-------------------------
WinRemote pilote Deezer via le protocole de débogage de Chromium, que l'application
n'expose que si elle est lancée avec ``--remote-debugging-port``. Chromium ne permet pas
de l'activer après coup : si Deezer a été ouvert normalement (menu Démarrer, Bureau,
barre des tâches), le pilotage est impossible pour toute la durée de la session.

Ce script ajoute donc l'option aux raccourcis Deezer, pour que le pilotage fonctionne
quelle que soit la façon dont l'application est ouverte.

Portée et réversibilité
-----------------------
Le port n'écoute que sur 127.0.0.1 : il n'est jamais exposé au réseau, contrairement au
serveur WinRemote lui-même. En revanche, n'importe quel programme s'exécutant sur ce PC
peut alors piloter Deezer et accéder à sa session — c'est le compromis à accepter.

Les valeurs d'origine sont sauvegardées ; ``python setup_deezer.py uninstall`` les
rétablit à l'identique.

Usage :
    python setup_deezer.py            # active le pilotage permanent
    python setup_deezer.py uninstall  # rétablit les raccourcis d'origine
"""

import json
import os
import subprocess
import sys

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
BACKUP_PATH = os.path.join(BASE_DIR, "deezer_shortcuts_backup.json")
DEBUG_FLAG = "--remote-debugging-port=9222"


def shortcut_paths():
    """Emplacements où Windows range les raccourcis Deezer."""
    appdata = os.environ.get("APPDATA", "")
    profile = os.environ.get("USERPROFILE", "")
    candidates = [
        os.path.join(appdata, "Microsoft", "Windows", "Start Menu", "Programs", "Deezer.lnk"),
        os.path.join(profile, "Desktop", "Deezer.lnk"),
        os.path.join(appdata, "Microsoft", "Internet Explorer", "Quick Launch",
                     "User Pinned", "TaskBar", "Deezer.lnk"),
    ]
    return [p for p in candidates if os.path.isfile(p)]


def _powershell(script):
    result = subprocess.run(["powershell", "-NoProfile", "-Command", script],
                            capture_output=True, text=True, timeout=30)
    return result.stdout.strip(), result.returncode


def read_arguments(path):
    out, _ = _powershell(
        "$sh = New-Object -ComObject WScript.Shell; "
        "$sc = $sh.CreateShortcut('{}'); "
        "Write-Output $sc.Arguments".format(path)
    )
    return out


def write_arguments(path, arguments):
    _, code = _powershell(
        "$sh = New-Object -ComObject WScript.Shell; "
        "$sc = $sh.CreateShortcut('{}'); "
        "$sc.Arguments = '{}'; "
        "$sc.Save()".format(path, arguments)
    )
    return code == 0


def install():
    paths = shortcut_paths()
    if not paths:
        print("Aucun raccourci Deezer trouvé. Deezer est-il installé ?")
        return

    # On ne sauvegarde qu'une fois : réappliquer le script ne doit pas écraser
    # la sauvegarde d'origine par des valeurs déjà modifiées.
    backup = {}
    if os.path.exists(BACKUP_PATH):
        try:
            with open(BACKUP_PATH, "r", encoding="utf-8") as f:
                backup = json.load(f)
        except Exception:
            backup = {}

    changed = 0
    for path in paths:
        current = read_arguments(path)
        if path not in backup:
            backup[path] = current
        if DEBUG_FLAG in current:
            print("  déjà actif : {}".format(os.path.basename(path)))
            continue
        new_args = (current + " " + DEBUG_FLAG).strip()
        if write_arguments(path, new_args):
            changed += 1
            print("  activé : {}".format(path))
        else:
            print("  ÉCHEC  : {}".format(path))

    with open(BACKUP_PATH, "w", encoding="utf-8") as f:
        json.dump(backup, f, ensure_ascii=False, indent=2)

    print("\n{} raccourci(s) modifié(s).".format(changed))
    print("Fermez puis rouvrez Deezer pour que le pilotage devienne actif.")
    print("Pour revenir en arrière : python setup_deezer.py uninstall")


def uninstall():
    if not os.path.exists(BACKUP_PATH):
        print("Aucune sauvegarde trouvée : rien à rétablir.")
        return
    with open(BACKUP_PATH, "r", encoding="utf-8") as f:
        backup = json.load(f)

    for path, original in backup.items():
        if not os.path.isfile(path):
            continue
        if write_arguments(path, original):
            print("  rétabli : {}".format(path))
        else:
            print("  ÉCHEC   : {}".format(path))

    os.remove(BACKUP_PATH)
    print("\nRaccourcis rétablis dans leur état d'origine.")


if __name__ == "__main__":
    print("--- Pilotage permanent de Deezer par WinRemote ---")
    if len(sys.argv) > 1 and sys.argv[1].lower() == "uninstall":
        uninstall()
    else:
        install()
