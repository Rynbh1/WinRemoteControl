"""Test de bout en bout de l'interface, dans un vrai navigateur.


Pourquoi ce fichier existe

--------------------------

J'ai déjà annoncé une interface fonctionnelle alors qu'elle était cassée sur le

téléphone : j'avais validé les endpoints à coups de requêtes HTTP, sans jamais

regarder la page rendue. Une erreur JavaScript au démarrage suffisait à laisser un

écran vide, sans qu'aucun test côté serveur ne s'en aperçoive.


Ce script pilote donc un Chrome sans interface, parcourt chaque section, et échoue

si une section reste vide ou si la console rapporte la moindre erreur.


Usage :

    python test_ui.py            # le serveur doit déjà tourner sur le port 8000

"""


import asyncio

import json

import os

import shutil

import subprocess

import sys

import tempfile

import time

import urllib.request


BASE_DIR = os.path.dirname(os.path.abspath(__file__))

APP_URL = "http://127.0.0.1:8000/"

DEBUG_PORT = 9333


# (route, libellé du menu, libellé de l'onglet)
SECTIONS = [
    ("home", "Accueil", "accueil"),
    ("trackpad", "Pavé tactile", "pavé"),
    ("keyboard", "Clavier", "clavier"),
    ("screen", "Écran", "écran"),
    ("apps", "Applications", "applications"),
    ("files", "Fichiers", "fichiers"),
    ("discord", "Discord", "discord"),
    ("system", "Système", "système"),
    ("music", "Musique", "musique"),

]


def chrome_path():

    candidates = [
        os.path.join(os.environ.get("PROGRAMFILES", ""), "Google", "Chrome",
                     "Application", "chrome.exe"),
        os.path.join(os.environ.get("PROGRAMFILES(X86)", ""), "Google", "Chrome",
                     "Application", "chrome.exe"),
        os.path.join(os.environ.get("LOCALAPPDATA", ""), "Google", "Chrome",
                     "Application", "chrome.exe"),
    ]
    for c in candidates:
        if c and os.path.isfile(c):
            return c
    found = shutil.which("chrome") or shutil.which("chromium")
    if found:
        return found
    raise RuntimeError("Chrome introuvable : impossible de tester l'interface.")


def session_token():

    """Un jeton valide, pour entrer sans passer par l'écran de couplage."""
    path = os.path.join(BASE_DIR, "sessions.json")
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    devices = data.get("devices") or {}
    if devices:
        return next(iter(devices))
    return (data.get("tokens") or [None])[0]


def _focus_notepad():

    """Donne le focus au bloc-notes et le confirme. Renvoie son hwnd, ou None.


    Aucune frappe de test ne doit partir sans cette confirmation : elle irait
    dans la fenêtre active de l'utilisateur.
    """
    import win32gui
    import window_bridge


    try:
        note = next(w for w in window_bridge.list_windows()
                    if w["exe"] == "notepad.exe")
    except StopIteration:
        return None
    try:
        window_bridge.focus(note["hwnd"])
    except Exception:
        return None
    time.sleep(0.6)
    return note["hwnd"] if str(win32gui.GetForegroundWindow()) == note["hwnd"] else None


def _undo_typing(times=12):
    """Annule les dernières frappes du test (Ctrl+Z répété)."""
    import win_input

    for _ in range(times):
        win_input.key_down("ctrl")
        win_input.press_scancode("z")
        win_input.key_up("ctrl")
        time.sleep(0.08)


def _write_macro(items):
    """Écrit directement le fichier des combos, sans passer par l'interface.

    On teste l'affichage et l'exécution, pas l'éditeur : le fabriquer à la souris
    rendrait le test long et fragile pour rien.
    """
    import macros_bridge
    macros_bridge.save(items)


def _notepad_text(hwnd):

    """Contenu du bloc-notes, lu par son contrôle d'édition.


    On évite volontairement le presse-papiers : un test ne doit pas écraser celui
    de l'utilisateur.
    """
    import win32gui
    import win32con


    found = []


    def child(h, _):
        if win32gui.GetClassName(h) in ("Edit", "RichEditD2DPT"):
            n = win32gui.SendMessage(h, win32con.WM_GETTEXTLENGTH, 0, 0)


            b = win32gui.PyMakeBuffer((n + 1) * 2)
            win32gui.SendMessage(h, win32con.WM_GETTEXT, n + 1, b)
            found.append(bytes(b).decode("utf-16-le", "ignore").rstrip(chr(0)))
        return True


    try:
        win32gui.EnumChildWindows(hwnd, child, None)
    except Exception:
        pass
    return found[0] if found else ""


async def main():

    import websockets


    token = session_token()
    if not token:
        print("ÉCHEC : aucune session enregistrée, impossible de tester connecté.")
        return 1


    profile = tempfile.mkdtemp(prefix="winremote-test-")
    proc = subprocess.Popen([
        chrome_path(),
        "--headless=new",
        "--remote-debugging-port={}".format(DEBUG_PORT),
        "--user-data-dir=" + profile,
        "--window-size=390,844",          # gabarit iPhone
        "--no-first-run", "--no-default-browser-check",
        "--disable-gpu", "--disable-extensions",
        "about:blank",
    ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


    failures = []
    try:
        # Attente de la disponibilité du protocole de débogage.
        ws_url = None
        for _ in range(40):
            try:
                with urllib.request.urlopen(
                        "http://127.0.0.1:{}/json/list".format(DEBUG_PORT), timeout=2) as r:
                    pages = [p for p in json.load(r) if p.get("type") == "page"]
                    if pages:
                        ws_url = pages[0]["webSocketDebuggerUrl"]
                        break
            except Exception:
                pass
            time.sleep(0.4)
        if not ws_url:
            print("ÉCHEC : Chrome n'a pas ouvert son port de débogage.")
            return 1


        async with websockets.connect(ws_url, max_size=40 * 1024 * 1024) as ws:
            counter = [0]
            errors = []


            async def send(method, params=None, wait=True):
                counter[0] += 1
                mid = counter[0]
                await ws.send(json.dumps({"id": mid, "method": method,
                                          "params": params or {}}))
                if not wait:
                    return None
                while True:
                    msg = json.loads(await asyncio.wait_for(ws.recv(), timeout=30))
                    _collect(msg)
                    if msg.get("id") == mid:
                        return msg


            def _collect(msg):
                m = msg.get("method")
                if m == "Runtime.consoleAPICalled" and msg["params"].get("type") == "error":
                    errors.append(" ".join(
                        str(a.get("value", a.get("description", "")))
                        for a in msg["params"].get("args", [])))
                elif m == "Runtime.exceptionThrown":
                    det = msg["params"]["exceptionDetails"]
                    errors.append(det.get("text", "") + " " +
                                  str((det.get("exception") or {}).get("description", ""))[:200])


            async def evaluate(expr, timeout=30):
                msg = await send("Runtime.evaluate", {
                    "expression": expr, "returnByValue": True, "awaitPromise": True,
                })
                res = msg.get("result", {})
                if res.get("exceptionDetails"):
                    return {"__erreur": str(res["exceptionDetails"])[:200]}
                return res.get("result", {}).get("value")


            await send("Runtime.enable")
            await send("Page.enable")
            await send("Network.enable")
            await send("Network.setCookie", {
                "name": "winremote_session", "value": token,
                "domain": "127.0.0.1", "path": "/",
            })


            await send("Page.navigate", {"url": APP_URL})
            await asyncio.sleep(3.5)


            print("--- démarrage ---")
            boot = await evaluate("""
              ({
                titre: document.querySelector('.tab')?.textContent.trim() || '',
                pc: document.querySelector('.host')?.textContent.trim() || '',
                ecranVerrouille: !!document.querySelector('.lock'),
              })""")
            print("  " + json.dumps(boot, ensure_ascii=False))
            if boot.get("ecranVerrouille"):
                failures.append("l'application reste sur l'écran de couplage")


            async def wait_for(expression, timeout=8.0, label=""):
                """Attend qu'une condition soit vraie dans la page.

                Les délais fixes rendaient le test dépendant de la charge du PC :
                l'inventaire des logiciels arrivait parfois après le contrôle, et
                l'échec ne disait rien du code.
                """
                deadline = time.time() + timeout
                while time.time() < deadline:
                    if await evaluate(expression):
                        return True
                    await asyncio.sleep(0.25)
                if label:
                    failures.append("délai dépassé : " + label)
                return False

            async def goto(label):
                """Navigue par le tiroir, comme le ferait l'utilisateur : cela teste
                aussi le menu, pas seulement le rendu des pages."""
                await evaluate("(() => { document.querySelector('.menu')?.click(); return true; })()")
                await asyncio.sleep(0.35)
                return await evaluate("""
                  (() => {
                    const items = [...document.querySelectorAll('.drawer .item')];
                    const t = items.find(i => i.textContent.trim() === %s);
                    if (!t) return false;
                    t.click();
                    return true;
                  })()""" % json.dumps(label))


            print("--- sections ---")
            for route, label, onglet in SECTIONS:
                clicked = await goto(label)
                if not clicked:
                    failures.append("{} : entrée absente du menu".format(label))
                    continue


                await asyncio.sleep(2.2)
                info = await evaluate("""
                  ({
                    titre: document.querySelector('.tab')?.textContent.trim() || '',
                    contenu: (document.querySelector('main')?.innerText || '').length,
                    tiroirFerme: !document.querySelector('.drawer.open'),
                  })""")
                ok = (info.get("titre") == onglet
                      and info.get("contenu", 0) > 40
                      and info.get("tiroirFerme"))
                print("  {:<14} {}  {}".format(
                    label, "OK " if ok else "ÉCHEC",
                    json.dumps(info, ensure_ascii=False)))
                if not ok:
                    failures.append("{} : {}".format(label, json.dumps(info, ensure_ascii=False)))


            print("--- vérifications ciblées ---")


            # Le sélecteur des applications : c'est précisément ce qui était cassé.
            await goto("Applications")
            await asyncio.sleep(1.5)
            await evaluate("""
              (() => {
                const b = [...document.querySelectorAll('.seg button')]
                  .find(x => x.textContent.includes('Bureau'));
                b?.click(); return true;
              })()""")
            await wait_for("document.querySelectorAll('.row').length > 4",
                           label="liste des logiciels du bureau")
            apps = await evaluate("""
              ({
                actifs: [...document.querySelectorAll('.seg button.active')]
                          .map(b => b.textContent.trim().split(' ')[0]),
                lignes: document.querySelectorAll('.row').length,
                premier: document.querySelector('.row .name')?.textContent || '',
              })""")
            print("  applications : " + json.dumps(apps, ensure_ascii=False))
            if len(apps.get("actifs", [])) != 1:
                failures.append("sélecteur Applications : {} boutons actifs".format(
                    len(apps.get("actifs", []))))
            if apps.get("lignes", 0) < 5:
                failures.append("liste du bureau vide ({} lignes)".format(apps.get("lignes")))


            # La musique : sections de l'accueil, pochettes réellement chargées, et
            # la feuille listant *tous* les artistes d'un featuring.
            await goto("Musique")
            await asyncio.sleep(6)
            musique = await evaluate("""
              ({
                sections: [...document.querySelectorAll('main h3')].map(h => h.textContent).length,
                vignettes: document.querySelectorAll('.cover img').length,
                cassees: [...document.querySelectorAll('.cover img')]
                           .filter(i => i.complete && i.naturalWidth === 0).length,
                miniLecteur: !!document.querySelector('.player'),
                artistesLus: document.querySelector('.player .artist')?.textContent.trim() || '',
              })""")
            print("  musique : " + json.dumps(musique, ensure_ascii=False))
            if musique.get("sections", 0) < 3:
                failures.append("accueil musique : {} sections".format(musique.get("sections")))
            if musique.get("cassees", 0):
                failures.append("{} pochette(s) cassée(s)".format(musique.get("cassees")))


            # Recherche puis ouverture de la liste des artistes d'un titre en featuring.
            await evaluate("""
              (() => {
                const i = document.querySelector('.search input');
                if (!i) return false;
                const setter = Object.getOwnPropertyDescriptor(
                  window.HTMLInputElement.prototype, 'value').set;
                setter.call(i, 'california love');
                i.dispatchEvent(new Event('input', { bubbles: true }));
                return true;
              })()""")
            await asyncio.sleep(4)
            await evaluate("(() => { document.querySelector('.track-menu')?.click(); return true; })()")
            await wait_for("!!document.querySelector('.sheet')", label="menu d'action d'un titre")
            await evaluate("""
              (() => {
                const b = [...document.querySelectorAll('.sheet-row')]
                  .find(x => /Voir les artistes/.test(x.textContent));
                b?.click(); return true;
              })()""")
            await wait_for("[...document.querySelectorAll('.sheet-row span')]"
                           ".some(s => /2Pac|Dre|Troutman/.test(s.textContent))",
                           label="feuille des artistes du titre")
            feat = await evaluate("""
              ({
                feuille: !!document.querySelector('.sheet'),
                artistes: [...document.querySelectorAll('.sheet-row span')].map(s => s.textContent.trim()),
              })""")
            print("  artistes du titre : " + json.dumps(feat, ensure_ascii=False))
            if len(feat.get("artistes", [])) < 2:
                failures.append("featuring : {} artiste(s) listé(s), attendu au moins 2"
                                .format(len(feat.get("artistes", []))))


            # Les feuilles ancrées en bas passaient DERRIÈRE le mini-lecteur : leurs
            # boutons « Annuler / Fermer » étaient inatteignables, et la fermeture
            # d'application paraissait ne pas marcher.
            await goto("Applications")
            await asyncio.sleep(2)
            await evaluate("""
              (() => {
                const b = [...document.querySelectorAll('.act.danger')][0];
                b?.click(); return true;
              })()""")
            await asyncio.sleep(1)
            recouvrement = await evaluate("""
              (() => {
                const sheet = document.querySelector('.sheet');
                const player = document.querySelector('.player');
                if (!sheet) return { feuille: false };
                const s = sheet.getBoundingClientRect();
                const boutons = [...sheet.querySelectorAll('button')]
                  .map(b => b.getBoundingClientRect().bottom);
                if (!player) return { feuille: true, lecteur: false };
                const p = player.getBoundingClientRect();
                return {
                  feuille: true, lecteur: true,
                  basFeuille: Math.round(s.bottom),
                  hautLecteur: Math.round(p.top),
                  boutonSousLecteur: boutons.some(b => b > p.top + 1),
                };
              })()""")
            print("  feuille vs lecteur : " + json.dumps(recouvrement, ensure_ascii=False))
            if not recouvrement.get("feuille"):
                failures.append("la feuille de confirmation ne s'ouvre pas")
            elif recouvrement.get("boutonSousLecteur"):
                failures.append("les boutons de la feuille passent sous le mini-lecteur")
            await evaluate("""
              (() => {
                const a = [...document.querySelectorAll('.sheet-btns button')]
                  .find(b => b.textContent.trim() === 'Annuler');
                a?.click(); return true;
              })()""")
            await asyncio.sleep(0.5)


            # Le cadre de la recopie doit avoir la forme exacte de l'écran regardé.
            await goto("Écran")
            await asyncio.sleep(2.5)
            formats = await evaluate("""
              (async () => {
                const out = [];
                const btns = [...document.querySelectorAll('.mons button')];
                for (const b of btns) {
                  b.click();
                  await new Promise(r => setTimeout(r, 1400));
                  const f = document.querySelector('.frame');
                  const r = f.getBoundingClientRect();
                  const attendu = b.querySelector('.res')?.textContent || '';
                  const [w, h] = attendu.split('×').map(Number);
                  out.push({
                    ecran: b.textContent.trim().split(' ')[0],
                    attendu: +(w / h).toFixed(3),
                    obtenu: +(r.width / r.height).toFixed(3),
                  });
                }
                return out;
              })()""")
            print("  formats : " + json.dumps(formats, ensure_ascii=False))
            for f in formats if isinstance(formats, list) else []:
                if abs(f["attendu"] - f["obtenu"]) > 0.02:
                    failures.append("format {} : attendu {}, obtenu {}".format(
                        f["ecran"], f["attendu"], f["obtenu"]))


            # Plein écran sans bordure, de bout en bout dans l'interface. On opère
            # sur un bloc-notes ouvert pour l'occasion : jamais sur un jeu, et la
            # fenêtre est refermée à la fin.
            subprocess.Popen(["notepad.exe"],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            await asyncio.sleep(2.5)
            await goto("Écran")
            await asyncio.sleep(2.5)
            # Le test des formats vient de laisser le dernier écran sélectionné ;
            # or la liste ne montre que les fenêtres de l'écran regardé. On repasse
            # donc en vue « tous les écrans », qui les contient toutes.
            await evaluate("""
              (() => {
                const b = [...document.querySelectorAll('.mons button')][0];
                b?.click(); return true;
              })()""")
            await asyncio.sleep(1.5)
            await evaluate("""
              (() => {
                const b = [...document.querySelectorAll('.wins .reload')][0];
                b?.click(); return true;
              })()""")
            await asyncio.sleep(2)


            avant = await evaluate("""
              (() => {
                const rows = [...document.querySelectorAll('.win')];
                const r = rows.find(x => x.querySelector('.w-sub')?.textContent.includes('notepad'));
                if (!r) return null;
                return { sous: r.querySelector('.w-sub').textContent.trim(),
                         action: r.querySelector('.w-act').textContent.trim() };
              })()""")
            print("  fenêtre avant : " + json.dumps(avant, ensure_ascii=False))
            if not avant:
                failures.append("le bloc-notes n'apparaît pas dans la liste des fenêtres")
            else:
                await evaluate("""
                  (() => {
                    const rows = [...document.querySelectorAll('.win')];
                    const r = rows.find(x => x.querySelector('.w-sub')?.textContent.includes('notepad'));
                    r?.querySelector('.w-act')?.click();
                    return true;
                  })()""")
                await asyncio.sleep(3.5)
                apres = await evaluate("""
                  (() => {
                    const rows = [...document.querySelectorAll('.win')];
                    const r = rows.find(x => x.querySelector('.w-sub')?.textContent.includes('notepad'));
                    if (!r) return null;
                    return { sous: r.querySelector('.w-sub').textContent.trim(),
                             action: r.querySelector('.w-act').textContent.trim() };
                  })()""")
                print("  fenêtre après : " + json.dumps(apres, ensure_ascii=False))
                if not apres or "sans bordure" not in (apres.get("sous") or ""):
                    failures.append("la bascule sans bordure n'a pas pris effet")
                elif apres.get("action") != "Restaurer":
                    failures.append("le bouton Restaurer n'apparaît pas après la bascule")
                else:
                    await evaluate("""
                      (() => {
                        const rows = [...document.querySelectorAll('.win')];
                        const r = rows.find(x => x.querySelector('.w-sub')?.textContent.includes('notepad'));
                        r?.querySelector('.w-act')?.click();
                        return true;
                      })()""")
                    await asyncio.sleep(3)
                    fin = await evaluate("""
                      (() => {
                        const rows = [...document.querySelectorAll('.win')];
                        const r = rows.find(x => x.querySelector('.w-sub')?.textContent.includes('notepad'));
                        if (!r) return null;
                        return { sous: r.querySelector('.w-sub').textContent.trim(),
                                 action: r.querySelector('.w-act').textContent.trim() };
                      })()""")
                    print("  fenêtre restaurée : " + json.dumps(fin, ensure_ascii=False))
                    if not fin or "sans bordure" in (fin.get("sous") or ""):
                        failures.append("la restauration n'a pas rendu son cadre à la fenêtre")


            subprocess.run(["taskkill", "/IM", "notepad.exe"],
                           capture_output=True, timeout=10)


            # Étape B : icônes réelles, applications du Store, gestion par fenêtre.
            await goto("Applications")
            await asyncio.sleep(2)
            await evaluate("""
              (() => {
                const b = [...document.querySelectorAll('.seg button')]
                  .find(x => x.textContent.includes('Store'));
                b?.click(); return true;
              })()""")
            await asyncio.sleep(3)
            store = await evaluate("""
              ({
                lignes: document.querySelectorAll('.row.flat').length,
                premier: document.querySelector('.row.flat .name')?.textContent || '',
              })""")
            print("  applications Store : " + json.dumps(store, ensure_ascii=False))
            if store.get("lignes", 0) < 5:
                failures.append("aucune application du Store listée")


            await evaluate("""
              (() => {
                const b = [...document.querySelectorAll('.seg button')]
                  .find(x => x.textContent.includes('Bureau'));
                b?.click(); return true;
              })()""")
            # On attend que les images soient *chargées*, pas seulement présentes :
            # les éléments apparaissent avant que la requête ne revienne.
            await wait_for("[...document.querySelectorAll('.badge img')]"
                           ".filter(i => i.naturalWidth > 0).length > 4",
                           timeout=12, label="icônes des logiciels du bureau")
            icones = await evaluate("""
              (() => {
                const imgs = [...document.querySelectorAll('.badge img')];
                return { total: imgs.length,
                         chargees: imgs.filter(i => i.naturalWidth > 0).length };
              })()""")
            print("  icônes : " + json.dumps(icones, ensure_ascii=False))
            if icones.get("chargees", 0) < 5:
                failures.append("les icônes des logiciels ne se chargent pas "
                                "({} sur {})".format(icones.get("chargees"), icones.get("total")))


            # Gestion fenêtre par fenêtre : on déplie une application ouverte.
            await evaluate("""
              (() => {
                const b = [...document.querySelectorAll('.seg button')]
                  .find(x => x.textContent.includes('En cours'));
                b?.click(); return true;
              })()""")
            await asyncio.sleep(3)
            await evaluate("(() => { document.querySelector('.card .meta')?.click(); return true; })()")
            await asyncio.sleep(1.5)
            fen = await evaluate("""
              ({
                fenetres: document.querySelectorAll('.win').length,
                boutons: document.querySelectorAll('.win .w-acts button').length,
                cpuAffiche: /%/.test(document.querySelector('.card .sub')?.textContent || ''),
              })""")
            print("  fenêtres d'une application : " + json.dumps(fen, ensure_ascii=False))
            if not fen.get("cpuAffiche"):
                failures.append("la consommation processeur n'apparaît pas")
            if fen.get("fenetres", 0) and fen.get("boutons", 0) != fen["fenetres"] * 4:
                failures.append("actions de fenêtre incomplètes")


            # Plein écran de la recopie : l'image doit s'arrêter à l'en-tête et au
            # mini-lecteur, qui restent atteignables. La première version les
            # recouvrait, privant de la navigation et des commandes de lecture.
            await goto("Écran")
            await asyncio.sleep(2)
            await evaluate("""
              (() => {
                const b = [...document.querySelectorAll('.bar .btn')]
                  .find(x => x.textContent.includes('Capture'));
                b?.click(); return true;
              })()""")
            await asyncio.sleep(2.5)
            await evaluate("(() => { document.querySelector('.expand')?.click(); return true; })()")
            await asyncio.sleep(1)
            plein = await evaluate("""
              (() => {
                const f = document.querySelector('.frame.immersive');
                const h = document.querySelector('header');
                const p = document.querySelector('.player');
                if (!f) return { immersif: false };
                const fr = f.getBoundingClientRect();
                const hr = h?.getBoundingClientRect();
                const pr = p?.getBoundingClientRect();
                return {
                  immersif: true,
                  // En diffusion plein écran on ne veut PLUS voir l'interface :
                  // l'image doit couvrir l'en-tête et le mini-lecteur.
                  couvreEntete: !hr || fr.top <= hr.top + 1,
                  couvreLecteur: !pr || fr.bottom >= pr.bottom - 1,
                  sortiePresente: !!document.querySelector('.frame.immersive .expand'),
                  hauteurImage: Math.round(fr.height),
                };
              })()""")
            print("  plein écran : " + json.dumps(plein, ensure_ascii=False))
            if not plein.get("immersif"):
                failures.append("le plein écran de la recopie ne s'active pas")
            else:
                if not plein.get("couvreEntete"):
                    failures.append("le plein écran laisse apparaître l'en-tête")
                if not plein.get("couvreLecteur"):
                    failures.append("le plein écran laisse apparaître le mini-lecteur")
                if not plein.get("sortiePresente"):
                    failures.append("aucun bouton de sortie du plein écran")
            await evaluate("(() => { document.querySelector('.expand')?.click(); return true; })()")
            await asyncio.sleep(0.6)


            # Saisie en direct. Le texte part réellement sur le PC : on ouvre donc
            # un bloc-notes et on lui donne le focus AVANT de taper quoi que ce soit.
            # Sans cette précaution la frappe atterrit dans la fenêtre active, quelle
            # qu'elle soit — je m'y suis fait prendre une fois, la frappe est partie
            # dans le navigateur de l'utilisateur.
            subprocess.Popen(["notepad.exe"],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            await asyncio.sleep(2.5)
            cible = _focus_notepad()
            if not cible:
                failures.append("impossible de donner le focus au bloc-notes : "
                                "test de saisie abandonné pour ne rien taper ailleurs")
            await goto("Clavier")
            await asyncio.sleep(1.5)
            saisie = await evaluate("""
              (async () => {
                const live = [...document.querySelectorAll('.live')]
                  .find(b => /Direct|blocs/.test(b.textContent));
                if (live && /blocs/.test(live.textContent)) live.click();
                await new Promise(r => setTimeout(r, 200));


                const ta = document.querySelector('textarea');
                const setter = Object.getOwnPropertyDescriptor(
                  window.HTMLTextAreaElement.prototype, 'value').set;
                setter.call(ta, 'bonjour');
                ta.dispatchEvent(new Event('input', { bubbles: true }));
                await new Promise(r => setTimeout(r, 900));
                const apres = ta.value;


                // On remet le mode par blocs pour ne rien envoyer d'autre au PC.
                const back = [...document.querySelectorAll('.live')]
                  .find(b => /Direct/.test(b.textContent));
                if (back) back.click();
                setter.call(ta, '');
                ta.dispatchEvent(new Event('input', { bubbles: true }));
                return { conserve: apres };
              })()""")
            recu = _notepad_text(cible) if cible else ""
            print("  saisie directe : " + json.dumps(
                {**saisie, "recuParLePC": recu[-20:]}, ensure_ascii=False))
            if saisie.get("conserve") != "bonjour":
                failures.append("le texte tapé en mode direct ne reste pas affiché "
                                "(« {} »)".format(saisie.get("conserve")))
            if cible and "bonjour" not in recu:
                failures.append("le PC n'a pas reçu le texte tapé en direct")

            # Le Bloc-notes de Windows 11 restaure les onglets non enregistrés :
            # tuer le processus ne suffit pas à effacer ce que le test a écrit.
            # On annule donc la frappe avant de fermer.
            if cible:
                _undo_typing()
            subprocess.run(["taskkill", "/F", "/IM", "notepad.exe"],
                           capture_output=True, timeout=10)


            # File d'attente : actions de ligne et vidage.
            await goto("Musique")
            await asyncio.sleep(2)
            await evaluate("""
              (() => {
                const b = [...document.querySelectorAll('.tabs button')]
                  .find(x => x.textContent.trim() === 'File');
                b?.click(); return true;
              })()""")
            # Le nombre de titres dépend de ce qui est en cours d'écoute : on ne
            # vérifie que ce qui doit toujours être là.
            await wait_for("document.querySelectorAll('.wrap .row').length >= 1",
                           label="file d'attente")
            file = await evaluate("""
              ({
                titres: document.querySelectorAll('.wrap .row').length,
                courant: !!document.querySelector('.thumb.current'),
                vider: !!([...document.querySelectorAll('.listbtn')]
                          .find(b => /Vider/.test(b.textContent))),
                indices: !!document.querySelector('.behind'),
              })""")
            print("  file d'attente : " + json.dumps(file, ensure_ascii=False))
            if file.get("titres", 0) < 1:
                failures.append("la file d'attente ne s'affiche pas")
            if not file.get("courant"):
                failures.append("le titre en cours n'est pas marqué dans la file")
            if not file.get("indices"):
                failures.append("indices de balayage absents des lignes de file")
            # Le bouton de vidage n'a de sens qu'au-delà d'un titre.
            if file.get("titres", 0) > 1 and not file.get("vider"):
                failures.append("bouton « vider la file » absent")

            # Combos : création par l'API, affichage et exécution depuis l'accueil.
            # L'étape choisie est une simple attente : rien n'est modifié sur le PC.
            _write_macro([{
                "id": "autotest",
                "name": "Essai automatique",
                "icon": "clock",
                "steps": [{"type": "wait", "seconds": 1}],
            }])
            await goto("Accueil")
            await wait_for("[...document.querySelectorAll('.macro span')]"
                           ".some(s => /Essai automatique/.test(s.textContent))",
                           label="combo affiché sur l'accueil")
            await evaluate("""
              (() => {
                const b = [...document.querySelectorAll('.macro')]
                  .find(x => /Essai automatique/.test(x.textContent));
                b?.click(); return true;
              })()""")
            ok = await wait_for("[...document.querySelectorAll('.toast')]"
                                ".some(t => /exécuté/.test(t.textContent))",
                                timeout=12, label="exécution du combo")
            print("  combo : exécuté depuis l'accueil ->", ok)
            _write_macro([])

            print("--- console ---")
            if errors:
                for e in errors[:8]:
                    print("  ERREUR : " + e[:220])
                failures.append("{} erreur(s) JavaScript".format(len(errors)))
            else:
                print("  aucune erreur")


    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except Exception:
            proc.kill()
        shutil.rmtree(profile, ignore_errors=True)


    print()
    if failures:
        print("RÉSULTAT : ÉCHEC")
        for f in failures:
            print("  - " + f)
        return 1
    print("RÉSULTAT : tout est passé")
    return 0


if __name__ == "__main__":

    sys.exit(asyncio.run(main()))

