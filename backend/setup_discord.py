"""Active (ou désactive) le pilotage permanent de Discord par WinRemote.

Même raison d'être que setup_deezer.py : Chromium n'expose son port de débogage que
s'il est passé au lancement, et ne peut pas l'activer après coup. Sans cette option
dans les raccourcis, ouvrir Discord normalement rend le pilotage impossible pour
toute la durée de la session.

Particularité de Discord : ses raccourcis existent sous deux formes.
  * certains pointent directement sur ``Discord.exe`` — l'option s'y ajoute telle
    quelle ;
  * d'autres passent par ``Update.exe --processStart Discord.exe``, le lanceur qui
    survit aux mises à jour. Là, l'option doit être transmise à l'application via
    ``--process-start-args``, sans quoi elle s'appliquerait au lanceur.

Portée et réversibilité
-----------------------
Le port n'écoute que sur 127.0.0.1 : il n'est jamais exposé au réseau. En revanche,
n'importe quel programme s'exécutant sur ce PC peut alors piloter Discord et agir
au nom de la session ouverte — c'est le compromis à accepter, le même que pour
Deezer.

Les valeurs d'origine sont sauvegardées ; ``python setup_discord.py uninstall`` les
rétablit à l'identique.

Usage :
    python setup_discord.py            # active le pilotage permanent
    python setup_discord.py uninstall  # rétablit les raccourcis d'origine
"""

import json
import os
import subprocess
import sys

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
BACKUP_PATH = os.path.join(BASE_DIR, "discord_shortcuts_backup.json")
DEBUG_FLAG = "--remote-debugging-port=9223"


def shortcut_paths():
    """Emplacements où Windows range les raccourcis Discord."""
    appdata = os.environ.get("APPDATA", "")
    profile = os.environ.get("USERPROFILE", "")
    candidates = [
        os.path.join(appdata, "Microsoft", "Windows", "Start Menu", "Programs", "Discord.lnk"),
        os.path.join(appdata, "Microsoft", "Windows", "Start Menu", "Programs",
                     "Discord Inc", "Discord.lnk"),
        os.path.join(profile, "Desktop", "Discord.lnk"),
        os.path.join(appdata, "Microsoft", "Internet Explorer", "Quick Launch",
                     "User Pinned", "TaskBar", "Discord.lnk"),
    ]
    return [p for p in candidates if os.path.isfile(p)]


def _powershell(script):
    result = subprocess.run(["powershell", "-NoProfile", "-Command", script],
                            capture_output=True, text=True, timeout=30)
    return result.stdout.strip(), result.returncode


def read_shortcut(path):
    out, _ = _powershell(
        "$sh = New-Object -ComObject WScript.Shell; "
        "$sc = $sh.CreateShortcut('{}'); "
        "Write-Output $sc.TargetPath; Write-Output '---'; Write-Output $sc.Arguments".format(path)
    )
    parts = out.split("---")
    target = parts[0].strip() if parts else ""
    args = parts[1].strip() if len(parts) > 1 else ""
    return target, args


def write_arguments(path, arguments):
    # Guillemets doublés : en PowerShell, c'est ainsi qu'on insère une apostrophe
    # dans une chaîne littérale, et les arguments en contiennent.
    escaped = arguments.replace("'", "''")
    _, code = _powershell(
        "$sh = New-Object -ComObject WScript.Shell; "
        "$sc = $sh.CreateShortcut('{}'); "
        "$sc.Arguments = '{}'; "
        "$sc.Save()".format(path, escaped)
    )
    return code == 0


def new_arguments(target, current):
    """Arguments à écrire, selon la forme du raccourci.

    Renvoie None si l'option est déjà présente.
    """
    if DEBUG_FLAG in current:
        return None

    if os.path.basename(target).lower() == "update.exe":
        # Le lanceur transmet à l'application ce qui suit --process-start-args.
        if "--process-start-args" in current:
            return current.replace("--process-start-args \"",
                                   "--process-start-args \"{} ".format(DEBUG_FLAG), 1)
        return '{} --process-start-args "{}"'.format(current.strip(), DEBUG_FLAG).strip()

    return (current + " " + DEBUG_FLAG).strip()


def install():
    paths = shortcut_paths()
    if not paths:
        print("Aucun raccourci Discord trouvé. Discord est-il installé ?")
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
        target, current = read_shortcut(path)
        if path not in backup:
            backup[path] = current

        args = new_arguments(target, current)
        if args is None:
            print("  déjà actif : {}".format(os.path.basename(path)))
            continue
        if write_arguments(path, args):
            changed += 1
            print("  activé : {}".format(path))
            print("           {}".format(args))
        else:
            print("  ÉCHEC  : {}".format(path))

    with open(BACKUP_PATH, "w", encoding="utf-8") as f:
        json.dump(backup, f, ensure_ascii=False, indent=2)

    print("\n{} raccourci(s) modifié(s).".format(changed))
    print("Fermez puis rouvrez Discord pour que le pilotage devienne actif.")
    print("Pour revenir en arrière : python setup_discord.py uninstall")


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
    print("--- Pilotage permanent de Discord par WinRemote ---")
    if len(sys.argv) > 1 and sys.argv[1].lower() == "uninstall":
        uninstall()
    else:
        install()
