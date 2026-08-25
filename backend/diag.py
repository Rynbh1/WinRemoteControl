"""Diagnostic complet : chaque fonctionnalité est appelée et chronométrée.

Pourquoi un script séparé de test_ui.py
---------------------------------------
test_ui.py vérifie l'interface dans un vrai navigateur — ce qui s'affiche.
Celui-ci vérifie le moteur : chaque endpoint répond-il, en combien de temps, et
que renvoie-t-il vraiment. Les deux sont complémentaires ; c'est le second qui
attrape une lenteur ou une route disparue.

Aucune action destructive : ni extinction, ni fermeture d'application, ni
commande de lecture. Ce qui modifie l'état (fenêtre sans bordure, volume) est
fait sur une cible inoffensive puis remis comme avant.

Usage :
    python diag.py            # le serveur doit tourner sur le port 8000
"""

import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
RACINE = "http://127.0.0.1:8000"

# Au-delà, une commande depuis le téléphone se *sent*. En dessous, elle paraît
# immédiate. Le seuil vient de l'usage, pas d'une norme.
LENT = 0.400
TRES_LENT = 1.200

resultats = []


def jeton():
    with open(os.path.join(BASE_DIR, "sessions.json"), encoding="utf-8") as f:
        data = json.load(f)
    devices = data.get("devices") or {}
    if devices:
        return next(iter(devices))
    return (data.get("tokens") or [None])[0]


TOKEN = jeton()


def appel(methode, chemin, corps=None, timeout=30, brut=False):
    url = RACINE + chemin
    data = None
    entetes = {"Cookie": f"winremote_session={TOKEN}"}
    if corps is not None:
        data = json.dumps(corps).encode()
        entetes["Content-Type"] = "application/json"

    req = urllib.request.Request(url, data=data, headers=entetes, method=methode)
    debut = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            charge = r.read()
            duree = time.perf_counter() - debut
            if brut:
                return duree, r.status, len(charge)
            try:
                return duree, r.status, json.loads(charge)
            except Exception:
                return duree, r.status, charge[:200]
    except urllib.error.HTTPError as e:
        return time.perf_counter() - debut, e.code, e.read()[:200].decode("utf-8", "replace")
    except Exception as e:
        return time.perf_counter() - debut, 0, str(e)[:150]


def verifie(nom, methode, chemin, corps=None, attendu=200, controle=None,
            timeout=30, brut=False):
    duree, code, charge = appel(methode, chemin, corps, timeout, brut)

    souci = None
    if code != attendu:
        souci = f"code {code}"
        if isinstance(charge, str):
            souci += " — " + charge[:90]
    elif controle is not None:
        try:
            message = controle(charge)
            if message:
                souci = message
        except Exception as e:
            souci = "contrôle impossible : " + str(e)[:80]

    resultats.append({"nom": nom, "duree": duree, "souci": souci, "charge": charge})

    marque = "ÉCHEC" if souci else ("LENT " if duree > LENT else "ok   ")
    detail = f" — {souci}" if souci else ""
    print(f"  {marque} {duree * 1000:7.0f} ms  {nom}{detail}")
    return charge


def titre(t):
    print()
    print(f"── {t} " + "─" * max(0, 58 - len(t)))


# ==========================================================================

print("DIAGNOSTIC WINREMOTE")
print("=" * 66)
if not TOKEN:
    print("Aucune session enregistrée : impossible de tester connecté.")
    sys.exit(1)

titre("Authentification et réseau")
verifie("auth/check", "GET", "/api/auth/check",
        controle=lambda d: None if d.get("ok") else "session refusée")
verifie("auth/devices", "GET", "/api/auth/devices",
        controle=lambda d: None if d.get("items") else "aucun appareil listé")
verifie("network", "GET", "/api/network",
        controle=lambda d: None if d.get("ip") else "adresse absente")
verifie("network/qr", "GET", "/api/network/qr", brut=True)

titre("Souris et clavier")
verifie("mouse/move (0,0)", "POST", "/api/mouse/move", {"dx": 0, "dy": 0})
verifie("mouse/scroll (0)", "POST", "/api/mouse/scroll", {"dy": 0})
verifie("keyboard/type (vide)", "POST", "/api/keyboard/type", {"text": ""})
# Touche sans effet visible : verrouillage numérique jamais utilisé par l'app.
verifie("keyboard/press", "POST", "/api/keyboard/press", {"key": "f24"})

titre("Écran")
mons = verifie("screen/monitors", "GET", "/api/screen/monitors",
               controle=lambda d: None if d.get("items") else "aucun écran")
for m in (mons or {}).get("items", []):
    verifie(f"screen (écran {m['index']})", "GET",
            f"/api/screen?monitor={m['index']}", brut=True, timeout=40)
verifie("screen/probe", "GET", "/api/screen/probe?monitor=1",
        controle=lambda d: None if "method" in d else "méthode de capture inconnue")

titre("Applications et fenêtres")
apps = verifie("apps/installed", "GET", "/api/apps/installed",
               controle=lambda d: None if len(d.get("items", [])) > 20
               else f"seulement {len(d.get('items', []))} logiciels")
verifie("apps/running", "GET", "/api/apps/running",
        controle=lambda d: None if d.get("items") else "aucune application")
verifie("apps/recent", "GET", "/api/apps/recent")
if apps and apps.get("items"):
    cible = next((a for a in apps["items"] if a.get("shortcut", "").endswith(".lnk")),
                 apps["items"][0])
    verifie("apps/icon", "GET",
            "/api/apps/icon?target=" + urllib.parse.quote(cible["shortcut"]), brut=True)
verifie("windows", "GET", "/api/windows",
        controle=lambda d: None if d.get("items") else "aucune fenêtre")

titre("Système et audio")
verifie("system/status", "GET", "/api/system/status",
        controle=lambda d: None if d.get("cpu") is not None else "processeur absent")
verifie("system/sensors", "GET", "/api/system/sensors",
        controle=lambda d: None if "disks" in d else "capteurs absents")
verifie("system/history", "GET", "/api/system/history")
verifie("monitors (luminosité)", "GET", "/api/monitors", timeout=40)
verifie("audio", "GET", "/api/audio",
        controle=lambda d: None if "master" in d else "volume principal absent")
verifie("clipboard", "GET", "/api/clipboard")

titre("Fichiers")
racines = verifie("files/roots", "GET", "/api/files/roots",
                  controle=lambda d: None if d.get("items") else "aucune racine")
if racines and racines.get("items"):
    prem = racines["items"][0]["path"]
    verifie("files/list", "GET",
            "/api/files/list?path=" + urllib.parse.quote(prem),
            controle=lambda d: None if "items" in d else "contenu absent")
verifie("files/list (interdit)", "GET",
        "/api/files/list?path=" + urllib.parse.quote(r"C:\Windows\System32"),
        attendu=403)

titre("Deezer")
statut = verifie("deezer/status", "GET", "/api/deezer/status")
lie = bool((statut or {}).get("connected"))
verifie("deezer/now-playing", "GET", "/api/deezer/now-playing")
verifie("deezer/home", "GET", "/api/deezer/home", timeout=45,
        controle=lambda d: None if d.get("sections") or not lie
        else "accueil vide alors que le pont est lié")
verifie("deezer/search", "GET", "/api/deezer/search?q=" + urllib.parse.quote("2pac"),
        timeout=40,
        controle=lambda d: None if d.get("tracks") else "recherche sans résultat")
verifie("deezer/charts", "GET", "/api/deezer/charts", timeout=40)
verifie("deezer/playlists", "GET", "/api/deezer/playlists", timeout=40)
verifie("deezer/favorites (ids)", "GET", "/api/deezer/favorites?ids_only=true", timeout=40)
verifie("deezer/queue", "GET", "/api/deezer/queue", timeout=40)
verifie("deezer/recent-searches", "GET", "/api/deezer/recent-searches", timeout=45)
np = None
for r in resultats:
    if r["nom"] == "deezer/now-playing" and isinstance(r["charge"], dict):
        np = r["charge"]
if np and np.get("trackId"):
    verifie("deezer/lyrics", "GET", f"/api/deezer/lyrics/{np['trackId']}", timeout=40)
    verifie("deezer/track", "GET", f"/api/deezer/track/{np['trackId']}", timeout=40)

titre("Discord")
dstat = verifie("discord/status", "GET", "/api/discord/status", timeout=25)
if (dstat or {}).get("connected"):
    verifie("discord/state", "GET", "/api/discord/state", timeout=25)
    verifie("discord/guilds", "GET", "/api/discord/guilds", timeout=25)
else:
    print("  passé  (Discord fermé ou non piloté)")

titre("Combos")
verifie("macros", "GET", "/api/macros")

# ==========================================================================

print()
print("=" * 66)
echecs = [r for r in resultats if r["souci"]]
lents = [r for r in resultats if not r["souci"] and r["duree"] > LENT]

print(f"{len(resultats)} contrôles · {len(echecs)} en échec · {len(lents)} lents "
      f"(> {int(LENT * 1000)} ms)")

if echecs:
    print()
    print("ÉCHECS")
    for r in echecs:
        print(f"  - {r['nom']} : {r['souci']}")

if lents:
    print()
    print("LENTEURS")
    for r in sorted(lents, key=lambda r: -r["duree"]):
        gravite = "!!" if r["duree"] > TRES_LENT else " ·"
        print(f"  {gravite} {r['duree'] * 1000:7.0f} ms  {r['nom']}")

sys.exit(1 if echecs else 0)
