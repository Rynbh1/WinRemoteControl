"""Combos : des suites d'actions déclenchées d'un seul appui.

L'idée
------
Beaucoup de gestes se répètent à l'identique : lancer Deezer, baisser le son à
30 %, passer en écran étendu, verrouiller. Les faire un par un depuis le téléphone
demande quatre allers-retours dans l'application. Un combo enregistre la suite et
la rejoue.

Chaque étape est un dictionnaire `{"type": ..., ...}`. Le serveur les exécute dans
l'ordre, avec une courte pause entre chacune : sans elle, un raccourci clavier
part avant que l'application lancée n'ait pris le premier plan, et se perd.

Le stockage est côté serveur, pas dans le téléphone : les combos suivent la
machine, restent disponibles depuis n'importe quel appareil couplé, et survivent
au vidage du cache de Safari.
"""

import json
import os
import time

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
MACROS_PATH = os.path.join(BASE_DIR, "macros.json")

# Pause entre deux étapes. Assez courte pour rester fluide, assez longue pour
# qu'une fenêtre ait le temps d'apparaître avant qu'on ne lui parle.
STEP_DELAY = 0.35

MAX_MACROS = 40
MAX_STEPS = 20

# Une étape « attendre » ne doit pas pouvoir bloquer le serveur indéfiniment.
MAX_WAIT = 120


def load():
    try:
        with open(MACROS_PATH, encoding="utf-8") as f:
            data = json.load(f)
        return data.get("items", []) if isinstance(data, dict) else []
    except Exception:
        return []


def save(items):
    if not isinstance(items, list):
        raise ValueError("Format attendu : une liste de combos.")
    if len(items) > MAX_MACROS:
        raise ValueError(f"Pas plus de {MAX_MACROS} combos.")

    clean = []
    for item in items:
        steps = [s for s in (item.get("steps") or []) if isinstance(s, dict)]
        if len(steps) > MAX_STEPS:
            raise ValueError(f"Pas plus de {MAX_STEPS} étapes par combo.")
        clean.append({
            "id": str(item.get("id") or "")[:40] or str(int(time.time() * 1000)),
            "name": (item.get("name") or "Combo").strip()[:60],
            "icon": (item.get("icon") or "star")[:20],
            "steps": steps,
        })

    with open(MACROS_PATH, "w", encoding="utf-8") as f:
        json.dump({"items": clean}, f, ensure_ascii=False, indent=1)
    return clean


def find(macro_id):
    for item in load():
        if item.get("id") == macro_id:
            return item
    raise LookupError("Combo introuvable.")


# ==========================================================================
# EXÉCUTION
# ==========================================================================

def run(macro_id, handlers):
    """Exécute un combo.

    `handlers` associe un type d'étape à la fonction qui la réalise. Les
    dépendances (entrées clavier, audio, applications…) sont ainsi injectées par
    le serveur plutôt qu'importées ici : ce module ne connaît que l'enchaînement,
    pas la mécanique de chaque action.

    Une étape qui échoue n'interrompt pas la suite — un combo est une commodité,
    pas une transaction. Le détail de ce qui s'est passé est renvoyé, pour que
    l'interface puisse le dire au lieu d'annoncer un succès inexact.
    """
    macro = find(macro_id)
    report = []

    for step in macro.get("steps", []):
        kind = step.get("type")
        handler = handlers.get(kind)
        if handler is None:
            report.append({"type": kind, "ok": False, "error": "étape inconnue"})
            continue
        try:
            handler(step)
            report.append({"type": kind, "ok": True})
        except Exception as exc:
            report.append({"type": kind, "ok": False, "error": str(exc)[:120]})
        time.sleep(STEP_DELAY)

    return {"name": macro.get("name"), "steps": report,
            "failed": sum(1 for r in report if not r["ok"])}
