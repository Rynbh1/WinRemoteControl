"""Parcours des fichiers du PC depuis le téléphone.

Portée et garde-fous
--------------------
C'est la fonction la plus sensible de l'application : elle expose le disque. Trois
règles la cadrent.

* **Chemins résolus, jamais concaténés.** Toute entrée passe par `os.path.realpath`,
  qui déroule les « .. » et les liens symboliques. On compare ensuite le résultat
  réel à la liste des racines autorisées : un chemin fabriqué ne peut pas sortir
  du périmètre en remontant l'arborescence.
* **Racines explicites.** Les disques fixes et le profil utilisateur, rien d'autre.
  Les dossiers système de Windows sont écartés : on ne vient pas chercher
  `System32` depuis un téléphone, et les exposer n'apporterait que du risque.
* **Envoi borné.** Un fichier reçu du téléphone est limité en taille et ne peut
  atterrir que dans un dossier autorisé, sous un nom nettoyé.

L'authentification par code reste la première barrière : ces règles protègent
contre un appel forgé une fois la session ouverte, pas contre le partage du code.
"""

import os
import shutil
import subprocess

# Dossiers que l'on n'expose jamais : rien d'utile pour l'utilisateur, et une
# surface d'erreur inutile.
_BLOCKED = (
    "\\windows\\system32", "\\windows\\syswow64", "\\windows\\winsxs",
    "\\$recycle.bin", "\\system volume information",
    "\\programdata\\microsoft\\windows\\wer",
)

# Taille maximale d'un fichier envoyé depuis le téléphone.
MAX_UPLOAD = 512 * 1024 * 1024

_ICON_BY_EXT = {
    "image": (".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".heic", ".svg"),
    "video": (".mp4", ".mkv", ".avi", ".mov", ".webm", ".wmv"),
    "audio": (".mp3", ".flac", ".wav", ".m4a", ".ogg", ".aac"),
    "archive": (".zip", ".rar", ".7z", ".tar", ".gz"),
    "document": (".pdf", ".doc", ".docx", ".odt", ".txt", ".md", ".rtf"),
    "sheet": (".xls", ".xlsx", ".csv", ".ods"),
    "code": (".py", ".js", ".ts", ".html", ".css", ".json", ".xml", ".c", ".cpp", ".java"),
    "app": (".exe", ".msi", ".bat", ".cmd", ".lnk"),
}


def _kind(name):
    ext = os.path.splitext(name)[1].lower()
    for kind, exts in _ICON_BY_EXT.items():
        if ext in exts:
            return kind
    return "file"


def roots():
    """Points de départ proposés : dossiers personnels puis disques."""
    profile = os.environ.get("USERPROFILE", "")
    out = []
    for label, path in (
        ("Bureau", os.path.join(profile, "Desktop")),
        ("Documents", os.path.join(profile, "Documents")),
        ("Téléchargements", os.path.join(profile, "Downloads")),
        ("Images", os.path.join(profile, "Pictures")),
        ("Vidéos", os.path.join(profile, "Videos")),
        ("Musique", os.path.join(profile, "Music")),
    ):
        if os.path.isdir(path):
            out.append({"label": label, "path": path, "kind": "folder"})

    for letter in "CDEFGHIJKLMNOPQRSTUVWXYZ":
        drive = f"{letter}:\\"
        if os.path.isdir(drive):
            out.append({"label": f"Disque {letter}:", "path": drive, "kind": "disk"})
    return out


def _allowed_roots():
    profile = os.path.realpath(os.environ.get("USERPROFILE", ""))
    allowed = [profile] if profile and os.path.isdir(profile) else []
    for letter in "CDEFGHIJKLMNOPQRSTUVWXYZ":
        drive = f"{letter}:\\"
        if os.path.isdir(drive):
            allowed.append(os.path.realpath(drive))
    return allowed


def resolve(path):
    """Chemin réel, vérifié comme appartenant au périmètre autorisé."""
    if not path:
        raise PermissionError("Chemin vide")

    real = os.path.realpath(os.path.abspath(path))
    low = os.path.normcase(real)

    if any(blocked in low for blocked in _BLOCKED):
        raise PermissionError("Ce dossier système n'est pas accessible à distance.")

    for root in _allowed_roots():
        root_nc = os.path.normcase(root)
        if low == root_nc or low.startswith(root_nc.rstrip("\\") + "\\"):
            return real

    raise PermissionError("Chemin hors du périmètre autorisé.")


def listdir(path, show_hidden=False):
    """Contenu d'un dossier : sous-dossiers d'abord, puis fichiers."""
    real = resolve(path)
    if not os.path.isdir(real):
        raise NotADirectoryError("Ce chemin n'est pas un dossier.")

    folders, files = [], []
    try:
        entries = list(os.scandir(real))
    except PermissionError:
        raise PermissionError("Windows refuse l'accès à ce dossier.")

    for entry in entries:
        try:
            hidden = bool(entry.stat().st_file_attributes & 0x2) if os.name == "nt" else \
                entry.name.startswith(".")
        except Exception:
            hidden = False
        if hidden and not show_hidden:
            continue
        try:
            stat = entry.stat()
        except Exception:
            continue

        item = {
            "name": entry.name,
            "path": entry.path,
            "modified": stat.st_mtime,
        }
        if entry.is_dir(follow_symlinks=False):
            item["kind"] = "folder"
            item["size"] = 0
            folders.append(item)
        else:
            item["kind"] = _kind(entry.name)
            item["size"] = stat.st_size
            files.append(item)

    folders.sort(key=lambda f: f["name"].lower())
    files.sort(key=lambda f: f["name"].lower())

    parent = os.path.dirname(real.rstrip("\\"))
    if parent == real or len(real.rstrip("\\")) <= 2:
        parent = ""

    return {"path": real, "parent": parent, "items": folders + files}


def file_for_download(path):
    """Chemin d'un fichier à envoyer vers le téléphone."""
    real = resolve(path)
    if not os.path.isfile(real):
        raise FileNotFoundError("Fichier introuvable.")
    return real


def open_on_pc(path):
    """Ouvre le fichier avec l'application par défaut du PC."""
    real = resolve(path)
    if not os.path.exists(real):
        raise FileNotFoundError("Fichier introuvable.")
    # On passe par explorer.exe comme pour les raccourcis : le programme hérite
    # ainsi du contexte de bureau de la session interactive.
    subprocess.Popen(["explorer.exe", real])
    return True


def _safe_name(name):
    """Nom de fichier débarrassé de tout ce qui pourrait désigner un autre dossier."""
    name = os.path.basename(name or "").strip()
    for bad in '<>:"/\\|?*':
        name = name.replace(bad, "_")
    name = name.lstrip(".") or "fichier"
    return name[:180]


def save_upload(folder, filename, stream, max_size=MAX_UPLOAD):
    """Écrit un fichier reçu du téléphone dans un dossier autorisé.

    L'écriture se fait par blocs, avec un compteur : un envoi trop gros est
    interrompu et le fichier partiel supprimé, plutôt que de remplir le disque.
    """
    real_folder = resolve(folder)
    if not os.path.isdir(real_folder):
        raise NotADirectoryError("Destination introuvable.")

    target = os.path.join(real_folder, _safe_name(filename))
    # On ne remplace jamais un fichier existant en silence.
    base, ext = os.path.splitext(target)
    n = 1
    while os.path.exists(target):
        target = f"{base} ({n}){ext}"
        n += 1

    written = 0
    try:
        with open(target, "wb") as out:
            while True:
                chunk = stream.read(1024 * 256)
                if not chunk:
                    break
                written += len(chunk)
                if written > max_size:
                    raise ValueError("Fichier trop volumineux "
                                     f"(limite {max_size // 1048576} Mo).")
                out.write(chunk)
    except Exception:
        try:
            os.remove(target)
        except Exception:
            pass
        raise

    return {"path": target, "size": written}


def disk_free(path):
    try:
        usage = shutil.disk_usage(resolve(path))
        return {"free": usage.free, "total": usage.total}
    except Exception:
        return {}
