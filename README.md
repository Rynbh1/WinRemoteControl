# WinRemoteControl

Piloter un PC Windows depuis un téléphone, sur le réseau local. Pavé tactile,
clavier, recopie d'écran, gestion des applications et des fenêtres, explorateur
de fichiers, contrôle de Deezer et de Discord, et des combos qui enchaînent
plusieurs actions d'un seul appui.

Le serveur tourne sur le PC et sert une application web ; le téléphone n'installe
rien, il ouvre une adresse. Tout reste sur le réseau local : rien ne transite par
un service tiers.

---

## Ce que ça fait

| Section | Contenu |
|---|---|
| **Accueil** | Charge du PC, logiciels épinglés, combos, actions rapides |
| **Pavé tactile** | Déplacement, clics, défilement, zoom, glisser-déposer, deux modes de précision |
| **Clavier** | Saisie, raccourcis Windows, touches de fonction, multimédia, presse-papiers partagé, formules enregistrées |
| **Écran** | Recopie en direct, choix du moniteur, zoom, plein écran, bascule d'une fenêtre en « sans bordure » |
| **Applications** | Ce qui tourne (mémoire, processeur, fenêtre par fenêtre), bureau, Microsoft Store, lancement |
| **Fichiers** | Navigation, ouverture sur le PC, téléchargement vers le téléphone, envoi depuis le téléphone |
| **Discord** | Micro, sourdine, raccrocher, serveurs, salons vocaux et qui s'y trouve |
| **Système** | Volume principal et par application, luminosité, capteurs, courbes, extinction programmée |
| **Musique** | Deezer complet : recherche, favoris, file d'attente, paroles synchronisées, minuterie de sommeil |

### Deux points techniques qui méritent une mention

**Les jeux.** Les moteurs 3D ne lisent pas la position du curseur : ils s'abonnent
au *Raw Input*, les déplacements bruts remontés par le pilote. Une simulation par
repositionnement de curseur leur est invisible. L'application injecte donc des
déplacements relatifs par `SendInput`, et les touches par code de balayage — ce
que les moteurs lisent réellement.

**La capture d'écran** passe par Windows Graphics Capture, l'interface qu'utilise
OBS, et non par GDI. C'est ce qui permet de voir un jeu en plein écran exclusif,
que GDI rend intégralement noir. Repli automatique sur GDI si WGC est indisponible.

---

## Installation

Prérequis : Windows 10 1803 ou plus récent, Python 3.11+, Node 20+.

```bash
git clone https://github.com/Rynbh1/WinRemoteControl.git
cd WinRemoteControl

# Serveur
pip install -r backend/requirements.txt

# Interface (compilée vers backend/static/)
cd frontend && npm install && npm run build && cd ..

# Démarrage
python backend/server.py
```

Le serveur affiche une icône dans la barre des tâches et un **code à six
chiffres**. Ouvrez `http://winremote.local:8000` depuis le téléphone — ou
l'adresse IP affichée — et saisissez ce code une fois : l'appareil reste couplé.

Pour démarrer avec Windows : `python backend/setup_startup.py`.

### Deezer et Discord

Les deux sont pilotés par le protocole de débogage de Chromium, que ces
applications Electron n'exposent que si elles sont lancées avec l'option
correspondante. Deux scripts l'ajoutent à leurs raccourcis :

```bash
python backend/setup_deezer.py     # puis rouvrir Deezer
python backend/setup_discord.py    # puis rouvrir Discord
```

Les valeurs d'origine sont sauvegardées ; `uninstall` en argument les rétablit.

> Le port de débogage n'écoute que sur `127.0.0.1`, jamais sur le réseau. En
> revanche, tout programme s'exécutant sur ce PC peut alors piloter Deezer et
> Discord et agir au nom de la session ouverte. C'est le compromis à accepter.

---

## Architecture

```
backend/
  server.py            API HTTP + WebSockets, icône de la barre des tâches
  win_input.py         Injection souris et clavier (SendInput, codes de balayage)
  capture_bridge.py    Capture d'écran (Windows Graphics Capture, repli GDI)
  window_bridge.py     Fenêtres : inventaire, focus, plein écran sans bordure
  apps_bridge.py       Inventaire des logiciels, processus, icônes
  files_bridge.py      Explorateur, avec ses garde-fous de chemin
  system_bridge.py     Audio (pycaw), capteurs, alimentation
  network_bridge.py    Nom mDNS, certificat, QR de connexion
  macros_bridge.py     Combos
  cdp.py               Client du protocole de débogage Chromium, partagé
  deezer_bridge.py     Pilotage de Deezer
  discord_bridge.py    Pilotage de Discord
  diag.py              Diagnostic chronométré des 42 fonctionnalités
  test_ui.py           Test de bout en bout dans un Chrome sans interface
  static/              Interface compilée (générée, non versionnée)

frontend/
  src/routes/          Une section par fichier
  src/components/      Tiroir, mini-lecteur, curseur, lignes de titre…
  src/lib/             API, WebSockets, état partagé, entrées temps réel
  public/fonts/        IBM Plex Sans et JetBrains Mono, servies en local
```

**Le pavé tactile passe par un WebSocket**, pas par HTTP. Un geste produit jusqu'à
soixante événements par seconde ; en HTTP, chacun payait une requête complète —
connexion, en-têtes, vérification du cookie — soit bien plus que l'injection de
l'entrée elle-même. Mesuré : **0,009 ms** par geste. Le repli HTTP
reste actif si le canal tombe.

**L'interface est en Svelte 5**, compilée vers du DOM direct. Environ 57 Ko
compressés, polices comprises, et aucune requête vers Internet : sur un réseau
local, un aller-retour vers un CDN coûte plus cher que tout le reste.

---

## Sécurité

- **Couplage par code PIN**, six chiffres, avec limitation des tentatives
  (6 essais par 5 minutes et par adresse). Les appareils couplés sont listés,
  nommés, datés et révocables individuellement.
- **Écoute sur le réseau local uniquement.** Ne pas exposer le port sur Internet.
- L'explorateur de fichiers résout chaque chemin avec `realpath` avant de le
  comparer à une liste de racines autorisées : un chemin fabriqué ne peut pas
  remonter l'arborescence. Les dossiers système sont écartés, les envois bornés
  en taille et renommés.
- La fermeture d'application refuse les processus vitaux de la session.
- Le lancement d'un logiciel n'accepte que des raccourcis du bureau ou des menus
  Démarrer, jamais un chemin arbitraire.
- HTTPS auto-signé disponible (`WINREMOTE_HTTPS=1`, port 8443) en plus de
  l'écoute claire. Désactivé par défaut : il faut approuver le certificat une
  fois sur le téléphone. Il débloque la lecture du presse-papiers et le
  fonctionnement hors ligne, qu'iOS réserve aux contextes sécurisés.

Les fichiers d'état — code PIN, jetons de session, historique de recherche, clé
privée — sont créés à côté du serveur et **exclus du dépôt**. Vérifiez le
`.gitignore` avant tout commit.

---

## Limites connues

- **Windows uniquement.** Le projet s'appuie sur les API du système à peu près
  partout : SendInput, WGC, WMI, COM.
- **Les températures ne sont pas affichées** : Windows ne les expose pas sans
  pilote dédié. Mieux vaut ne rien montrer qu'un chiffre inventé.
- **Les icônes des applications du Store** ne sont pas extraites : elles vivent
  dans un manifeste AppX, pas dans un fichier. Elles gardent leur initiale.
- **La file d'attente Deezer ne se réordonne pas librement.** Le lecteur ne sait
  insérer qu'à la fin ou juste après le titre courant ; réécrire toute la liste
  redémarrerait le morceau en cours. « Lire juste après » et « retirer » couvrent
  le geste utile.
- **Deezer ne conserve aucun historique de recherche côté compte** — ni API, ni
  stockage local, ni cache. L'application tient le sien, enrichi de ce qu'elle
  arrive à lire dans l'interface du PC.
- Les magasins internes de Discord sont une interface non documentée : une mise
  à jour peut en changer la forme. Le code dégrade proprement plutôt que planter.

---

## Développement

```bash
cd frontend && npm run watch     # reconstruit à chaque modification
python backend/server.py         # relancer après une modification Python

python backend/diag.py           # 42 contrôles chronométrés sur l'API
python backend/test_ui.py        # parcours des sections dans un vrai navigateur
```

`diag.py` vérifie ce que le moteur répond et en combien de temps ; `test_ui.py`
vérifie ce qui s'affiche. Les deux sont complémentaires — le premier attrape une
lenteur ou une route disparue, le second une interface cassée.

L'interface reprend le thème **Monokai Pro Spectrum**, y compris son principe :
la couleur y est sémantique. Chaque section porte son accent, comme un jeton de
syntaxe, et l'on sait où l'on se trouve avant d'avoir lu le titre.
