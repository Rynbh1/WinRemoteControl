"""Pont de contrôle de l'application Deezer Desktop.

Deezer Desktop est une application Electron (Chromium). Lancée avec
--remote-debugging-port, elle expose le protocole de débogage Chrome (CDP), ce qui
permet d'exécuter du JavaScript *à l'intérieur* de l'application. On s'en sert pour :

  * piloter le moteur audio via son objet interne ``window.dzPlayer`` (lecture, pause,
    piste suivante, déplacement, volume, aléatoire, répétition) ;
  * lire l'état exact du lecteur (titre, artiste, pochette, position à la seconde) ;
  * interroger l'API privée de Deezer *avec la session déjà authentifiée de
    l'utilisateur*, ce qui donne accès à ses contenus personnels (ses mixes, son
    historique, ses playlists) et non aux classements génériques publics.

Pourquoi ce détour plutôt que les touches multimédia de Windows :
  * les touches multimédia sont globales — elles pilotent l'application que Windows
    juge prioritaire, qui n'est pas forcément Deezer (un onglet YouTube ouvert suffit
    à les capter) ;
  * l'API Windows « Now Playing » (SMTC) ne fonctionne pas avec ce client : Deezer
    n'y publie aucune session média, d'où l'impossibilité d'afficher le titre en cours.
"""

import asyncio
import json
import time
import os
import subprocess
import urllib.request

# On s'adresse explicitement à 127.0.0.1 et jamais à « localhost » : sous Windows,
# « localhost » est résolu d'abord en IPv6 (::1) alors que Chromium n'écoute que sur
# l'IPv4 de bouclage. Chaque appel payait alors ~2 secondes d'attente avant bascule.
from cdp import CdpBridge, CdpError, CDP_HOST  # noqa: F401  (CdpError réexporté)

CDP_HOST = "127.0.0.1"
CDP_PORT = 9222

DEEZER_EXE = os.path.join(
    os.environ.get("LOCALAPPDATA", ""), "Programs", "deezer-desktop", "Deezer.exe"
)


class DeezerBridge(CdpBridge):
    """Pont vers la page de l'application Deezer qui porte le moteur audio.

    Toute la mécanique CDP (connexion persistante, multiplexage, rétablissement)
    vient de CdpBridge, partagé avec le pont Discord ; il ne reste ici que ce qui
    est propre à Deezer : le port et la façon de reconnaître la bonne page.
    """

    def __init__(self):
        super().__init__(port=CDP_PORT, probe="!!window.dzPlayer", app_name="Deezer")


bridge = DeezerBridge()


# ----------------------------------------------------------------- lecture

# Tout l'état du lecteur en une seule évaluation, lu directement dans le moteur audio
# (et non dans le DOM) : c'est plus rapide, plus stable, et la position est exacte.
NOW_PLAYING_JS = r"""
(() => {
  const p = window.dzPlayer;
  if (!p) return null;
  const s = p.getCurrentSong ? p.getCurrentSong() : null;
  if (!s) return {empty: true};
  const md5 = s.ALB_PICTURE || '';
  return {
    title: s.SNG_TITLE || '',
    artist: s.ART_NAME || '',
    // Tous les crédits du morceau : sur un featuring, ART_NAME ne nomme que
    // l'artiste principal, ce qui rendait les invités inaccessibles.
    artists: (s.ARTISTS || [])
      .filter(a => a && a.ART_ID && a.ART_NAME)
      .map(a => ({
        id: String(a.ART_ID),
        name: a.ART_NAME,
        cover: a.ART_PICTURE
          ? 'https://e-cdns-images.dzcdn.net/images/artist/' + a.ART_PICTURE + '/132x132-000000-80-0-0.jpg'
          : ''
      })),
    album: s.ALB_TITLE || '',
    trackId: String(s.SNG_ID || ''),
    albumId: String(s.ALB_ID || ''),
    artistId: String(s.ART_ID || ''),
    cover: md5 ? 'https://e-cdns-images.dzcdn.net/images/cover/' + md5 + '/500x500-000000-80-0-0.jpg' : '',
    elapsed: Math.round(p.getPosition ? p.getPosition() : 0),
    duration: Math.round(p.getDuration ? p.getDuration() : 0),
    playing: p.isPlaying ? !!p.isPlaying() : false,
    shuffle: p.isShuffle ? !!p.isShuffle() : false,
    repeat: p.getRepeat ? p.getRepeat() : 0,
    volume: p.getVolume ? p.getVolume() : 0,
    index: p.getIndexSong ? p.getIndexSong() : 0,
    queueLength: p.getNbSongs ? p.getNbSongs() : 0
  };
})()
"""


async def now_playing():
    state = await bridge.evaluate(NOW_PLAYING_JS)
    if not state or state.get("empty"):
        return None
    return state


# ---------------------------------------------------------------- contrôle

# Correspondance action -> appel sur le moteur audio.
CONTROLS = {
    "playpause": "p.control.togglePause()",
    "play": "p.control.play()",
    "pause": "p.control.pause()",
    "next": "p.control.nextSong()",
    "prev": "p.control.prevSong()",
    "shuffle": "p.control.setShuffle(!p.isShuffle())",
    # La répétition tourne sur trois états : 0 = aucune, 1 = la piste, 2 = toute la liste.
    "repeat": "p.control.setRepeat((p.getRepeat() + 1) % 3)",
}


async def control(action):
    call = CONTROLS.get(action)
    if not call:
        raise ValueError("Action inconnue : {}".format(action))
    return await bridge.evaluate(
        "(() => {{ const p = window.dzPlayer; if (!p) return false; {}; return true; }})()".format(call)
    )


async def seek(fraction):
    """Déplace la lecture. ``fraction`` va de 0 (début) à 1 (fin du morceau)."""
    fraction = max(0.0, min(1.0, float(fraction)))
    return await bridge.evaluate(
        "(() => {{ const p = window.dzPlayer;"
        " if (!p || !p.control.canSeek()) return false;"
        " p.control.seek({}); return true; }})()".format(fraction)
    )


async def set_volume(level):
    """Règle le volume, de 0 à 1."""
    level = max(0.0, min(1.0, float(level)))
    return await bridge.evaluate(
        "(() => {{ const p = window.dzPlayer; if (!p) return false;"
        " p.control.setVolume({}); return true; }})()".format(level)
    )


# ------------------------------------------------------------ API personnelle

# Appelle l'API privée de Deezer depuis la page, donc avec la session de l'utilisateur
# déjà connecté. C'est ce qui permet d'obtenir SES contenus (ses mixes, son historique)
# plutôt que les classements publics.
DZ_API_JS = r"""
(async () => {
  const root = 'https://www.deezer.com/ajax/gw-light.php';
  if (!window.__winremote_tk) {
    const t = await fetch(root + '?method=deezer.getUserData&input=3&api_version=1.0&api_token=', {credentials:'include'});
    window.__winremote_tk = (await t.json()).results.checkForm;
  }
  const url = root + '?input=3&api_version=1.0&api_token=' + window.__winremote_tk
            + '&method=__METHOD__' + __QS__;
  const r = await fetch(url, {method:'POST', credentials:'include', body: JSON.stringify(__BODY__)});
  return await r.json();
})()
"""


async def dz_api(method, body=None, gateway_input=None, timeout=25.0):
    if gateway_input is not None:
        qs = "'&gateway_input=' + encodeURIComponent({})".format(
            json.dumps(json.dumps(gateway_input))
        )
    else:
        qs = "''"
    expr = (
        DZ_API_JS.replace("__METHOD__", method)
        .replace("__QS__", qs)
        .replace("__BODY__", json.dumps(body or {}))
    )
    return await bridge.evaluate(expr, timeout=timeout)


_user_id_cache = {"id": None}


async def user_id():
    """Identifiant Deezer de l'utilisateur connecté, mis en cache."""
    if _user_id_cache["id"]:
        return _user_id_cache["id"]
    res = await dz_api("deezer.getUserData")
    uid = (((res or {}).get("results") or {}).get("USER") or {}).get("USER_ID")
    _user_id_cache["id"] = uid
    return uid


def _picture_url(md5, kind, size=264):
    """URL d'une image du CDN Deezer.

    Certaines entrées ne donnent pas une simple empreinte mais un objet
    {"TYPE": ..., "MD5": ...} — c'est le cas des « mixes créés pour toi », dont la
    pochette est une mosaïque de quatre artistes (empreintes jointes par des
    tirets). L'ancienne version passait ce dictionnaire tel quel au formatage :
    l'URL contenait littéralement « {'TYPE': 'artist', ... } », d'où les vignettes
    cassées de cette section.
    """
    if isinstance(md5, dict):
        kind = (md5.get("TYPE") or md5.get("type") or kind)
        md5 = md5.get("MD5") or md5.get("md5") or ""
    if not md5 or not isinstance(md5, str):
        return ""
    return "https://e-cdns-images.dzcdn.net/images/{}/{}/{}x{}-000000-80-0-0.jpg".format(
        kind, md5, size, size
    )


# Correspondance : clé d'identifiant -> (type, titre, sous-titre, image, dossier image)
_ITEM_SHAPES = (
    ("ALB_ID", "album", "ALB_TITLE", "ART_NAME", "ALB_PICTURE", "cover"),
    ("PLAYLIST_ID", "playlist", "TITLE", "PARENT_USERNAME", "PLAYLIST_PICTURE", "playlist"),
    ("ART_ID", "artist", "ART_NAME", None, "ART_PICTURE", "artist"),
    ("SNG_ID", "song", "SNG_TITLE", "ART_NAME", "ALB_PICTURE", "cover"),
)


def _normalize_item(raw):
    """Ramène les différents formats d'objets de l'API à une forme unique exploitable
    par l'interface (titre, sous-titre, pochette, et de quoi le relancer)."""
    data = raw.get("data") or raw

    # Les « mixes créés pour toi » sont des smarttracklist : leur identifiant est textuel
    # (par exemple « inspired-by-1 »), d'où un traitement à part.
    stl_id = data.get("SMARTTRACKLIST_ID") or (
        raw.get("id") if raw.get("type") == "smarttracklist" else None
    )
    if stl_id:
        return {
            "type": "smarttracklist",
            "id": str(stl_id),
            "title": raw.get("title") or data.get("TITLE") or "",
            "subtitle": raw.get("subtitle") or data.get("SUBTITLE") or "Mix",
            "cover": _picture_url(
                data.get("COVER") or raw.get("cover") or data.get("PICTURE") or "", "misc")
            or _first_picture(data.get("PICTURES") or raw.get("pictures")),
        }

    for id_key, kind, title_key, sub_key, pic_key, pic_kind in _ITEM_SHAPES:
        if data.get(id_key):
            return {
                "type": kind,
                "id": str(data[id_key]),
                "title": data.get(title_key) or raw.get("title") or "",
                "subtitle": (data.get(sub_key) if sub_key else "") or "",
                "cover": _picture_url(data.get(pic_key) or "", pic_kind),
            }
    return None


HOME_GATEWAY = {
    "PAGE": "home",
    "VERSION": "2.5",
    "SUPPORT": {
        "horizontal-grid": ["album", "playlist", "artist", "flow", "radio", "track",
                            "smarttracklist", "channel"],
        "grid": ["album", "playlist", "artist", "flow", "radio", "track",
                 "smarttracklist", "channel"],
    },
    "LANG": "fr",
    "OPTIONS": [],
}


async def home_sections(max_sections=12, max_items=14):
    """Page d'accueil personnalisée de l'utilisateur (ses mixes, son historique...)."""
    res = await dz_api("page.get", gateway_input=HOME_GATEWAY)
    sections = ((res or {}).get("results") or {}).get("sections") or []

    out = []
    for section in sections[:max_sections]:
        items = []
        for raw in (section.get("items") or [])[:max_items]:
            norm = _normalize_item(raw)
            if norm and norm["id"]:
                items.append(norm)
        if items:
            out.append({"title": section.get("title") or "", "items": items})
    return out


async def queue():
    """Liste de lecture en cours, telle que le moteur audio la connaît."""
    return await bridge.evaluate(r"""
    (() => {
      const p = window.dzPlayer;
      if (!p) return [];
      const list = (p.getSongsList ? p.getSongsList() : p.getTrackList && p.getTrackList()) || [];
      const cur = p.getIndexSong ? p.getIndexSong() : -1;
      return list.slice(0, 100).map((s, i) => ({
        index: i,
        current: i === cur,
        title: s.SNG_TITLE || '',
        artist: s.ART_NAME || '',
        cover: s.ALB_PICTURE ? 'https://e-cdns-images.dzcdn.net/images/cover/' + s.ALB_PICTURE + '/56x56-000000-80-0-0.jpg' : ''
      }));
    })()
    """)


async def remove_from_queue(index, count=1):
    """Retire des titres de la file, sans toucher à la lecture en cours."""
    return await bridge.evaluate(
        "(() => {{ const p = window.dzPlayer;"
        " if (!p || typeof p.removeTracks !== 'function') return false;"
        " p.removeTracks({i}, {n}); return true; }})()".format(
            i=int(index), n=max(1, int(count)))
    )


async def move_to_next(index):
    """Fait remonter un titre de la file juste après celui en cours.

    Le lecteur n'expose pas d'insertion à une position quelconque : il sait
    ajouter à la fin, ou juste après le titre courant. Réécrire toute la liste
    permettrait un glisser-déposer libre, mais `setTrackList` recalcule l'index
    de lecture et redémarrerait le morceau en cours — un prix trop élevé pour un
    réordonnancement. On combine donc retrait et réinsertion, ce qui couvre le
    geste réellement utile depuis un téléphone : « celui-là, tout de suite après ».
    """
    index = int(index)
    payload = await bridge.evaluate(
        "(() => {{ const p = window.dzPlayer;"
        " const list = p.getSongsList ? p.getSongsList() : p.getTrackList();"
        " const cur = p.getIndexSong ? p.getIndexSong() : 0;"
        " if (!list || index_ >= list.length) return null;"
        " if (index_ === cur || index_ === cur + 1) return 'deja';"
        " return list[index_]; }})()".replace("index_", str(index))
    )
    if payload is None:
        raise CdpError("Ce titre n'est plus dans la file.")
    if payload == "deja":
        return False

    await remove_from_queue(index)
    ok = await bridge.evaluate(
        "(() => {{ const p = window.dzPlayer;"
        " if (!p || typeof p.addNextTracks !== 'function') return false;"
        " p.addNextTracks([{d}]); return true; }})()".format(d=json.dumps(payload)),
        timeout=15,
    )
    if not ok:
        raise CdpError("Le lecteur a refusé le déplacement.")
    return True


async def clear_queue():
    """Vide la file, en gardant le titre en cours.

    Tout supprimer, titre courant compris, arrêterait la lecture : ce n'est pas ce
    qu'on demande quand on veut « faire le ménage » dans la suite.
    """
    return await bridge.evaluate(
        "(() => {"
        "  const p = window.dzPlayer;"
        "  if (!p || typeof p.removeTracks !== 'function') return 0;"
        "  const list = p.getSongsList ? p.getSongsList() : p.getTrackList();"
        "  const cur = p.getIndexSong ? p.getIndexSong() : 0;"
        "  const apres = list.length - cur - 1;"
        "  if (apres > 0) p.removeTracks(cur + 1, apres);"
        "  const avant = cur;"
        "  if (avant > 0) p.removeTracks(0, avant);"
        "  return apres + avant;"
        "})()"
    )


async def play_queue_index(index):
    return await bridge.evaluate(
        "(() => {{ const p = window.dzPlayer; if (!p) return false;"
        " p.playTrackAtIndex({}); return true; }})()".format(int(index))
    )


# ------------------------------------------------------------------ paroles

async def lyrics(track_id):
    """Paroles d'un titre, synchronisées quand Deezer les fournit ainsi.

    LYRICS_SYNC_JSON donne une ligne par entrée avec son horodatage en
    millisecondes : de quoi surligner la ligne courante pendant la lecture. À
    défaut, on renvoie le texte brut.
    """
    res = await dz_api("song.getLyrics", body={"sng_id": str(track_id)})
    if not res or res.get("error"):
        return {"lines": [], "text": "", "synced": False}
    r = res.get("results") or {}

    lines = []
    for entry in (r.get("LYRICS_SYNC_JSON") or []):
        text = (entry.get("line") or "").strip()
        ms = entry.get("milliseconds")
        # Les entrées vides marquent les silences : utiles pour l'espacement,
        # inutiles pour le surlignage.
        lines.append({"at": int(ms) / 1000 if ms else None, "text": text})

    return {
        "lines": lines,
        "text": r.get("LYRICS_TEXT") or "",
        "synced": bool(lines),
        "writers": r.get("LYRICS_WRITERS") or "",
    }


# ------------------------------------------------------------------ favoris

# La liste des favoris ne change qu'à la demande de l'utilisateur : on la garde
# quelques minutes plutôt que de la redemander à chaque affichage d'une piste.
_favorites = {"ids": set(), "at": 0.0}
FAVORITES_TTL = 120.0


async def favorites(force=False):
    """Identifiants des titres aimés."""
    now = time.time()
    if _favorites["ids"] and not force and (now - _favorites["at"]) < FAVORITES_TTL:
        return _favorites["ids"]

    uid = await user_id()
    res = await dz_api("favorite_song.getList",
                       body={"user_id": uid, "nb": 2000, "start": 0})
    data = ((res or {}).get("results") or {}).get("data") or []
    ids = {str(t.get("SNG_ID")) for t in data if t.get("SNG_ID")}
    _favorites["ids"] = ids
    _favorites["at"] = now
    return ids


async def favorite_tracks():
    """Titres aimés, prêts à l'affichage."""
    uid = await user_id()
    res = await dz_api("favorite_song.getList",
                       body={"user_id": uid, "nb": 300, "start": 0})
    data = ((res or {}).get("results") or {}).get("data") or []
    return [_track_summary(t) for t in data if t.get("SNG_ID")]


async def set_favorite(track_id, loved):
    """Ajoute ou retire un titre des favoris."""
    method = "favorite_song.add" if loved else "favorite_song.remove"
    res = await dz_api(method, body={"SNG_ID": str(track_id)})
    if res and res.get("error"):
        raise CdpError(str(res["error"])[:120])
    # On met le cache à jour sans le vider : l'interface doit refléter le clic
    # immédiatement, pas dans deux minutes.
    if _favorites["ids"]:
        if loved:
            _favorites["ids"].add(str(track_id))
        else:
            _favorites["ids"].discard(str(track_id))
    return True


# ------------------------------------------------------------- file d'attente

async def enqueue(item_type, item_id, next_up=False):
    """Ajoute un contenu à la file : à la suite, ou juste après le titre courant."""
    tracks = await fetch_tracks(item_type, item_id)
    if not tracks:
        raise CdpError("Aucune piste à ajouter.")

    method = "addNextTracks" if next_up else "enqueueTracks"
    payload = json.dumps(tracks)
    ok = await bridge.evaluate(
        "(() => {{ const p = window.dzPlayer;"
        " if (!p || typeof p.{m} !== 'function') return false;"
        " p.{m}({d}); return true; }})()".format(m=method, d=payload),
        timeout=20,
    )
    if not ok:
        raise CdpError("Le lecteur n'a pas accepté l'ajout à la file.")
    return len(tracks)


# --------------------------------------------------- dernières recherches

# Les dernières recherches ne sont exposées ni par l'API privée ni par le stockage
# local : elles ne vivent que dans l'interface, et n'apparaissent qu'une fois le
# panneau de recherche ouvert. On l'ouvre donc brièvement, on relève la liste, puis on
# referme. Le résultat est mis en cache pour éviter de rouvrir ce panneau à chaque
# consultation depuis le téléphone.
RECENT_SEARCHES_JS = r"""
(async () => {
  const field = document.querySelector('[data-testid=search_field]');
  if (!field) return null;
  const wasFocused = document.activeElement === field;
  field.focus(); field.click();
  await new Promise(r => setTimeout(r, 1400));

  const popper = document.querySelector('[data-testid=search_popper]');
  let items = [];
  if (popper) {
    items = [...popper.querySelectorAll('a[href]')].map(a => {
      const href = a.getAttribute('href') || '';
      const m = href.match(/#\/[a-z]{2}\/(artist|album|playlist|track|show)\/(\d+)/i);
      if (!m) return null;
      const label = (a.innerText || '').trim().split(String.fromCharCode(10))[0].trim();
      return {type: m[1].toLowerCase(), id: m[2], title: label};
    }).filter(Boolean);
  }

  if (!wasFocused) {
    field.blur();
    document.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', bubbles: true}));
  }
  return items;
})()
"""

# « track » côté interface correspond au type « song » attendu par le moteur audio.
_SEARCH_TYPE_TO_PLAYER = {"track": "song"}

_recent_cache = {"items": [], "at": 0.0}
RECENT_TTL = 120.0


async def recent_searches(force=False):
    import time as _time

    fresh = (_time.time() - _recent_cache["at"]) < RECENT_TTL
    if _recent_cache["items"] and fresh and not force:
        return _recent_cache["items"]

    raw = await bridge.evaluate(RECENT_SEARCHES_JS, timeout=20)
    items = []
    seen = set()
    for entry in raw or []:
        key = (entry["type"], entry["id"])
        if key in seen:
            continue
        seen.add(key)
        items.append({
            "type": _SEARCH_TYPE_TO_PLAYER.get(entry["type"], entry["type"]),
            "id": entry["id"],
            "title": entry.get("title") or "",
        })

    # On ne met en cache qu'un résultat non vide : le panneau de recherche peut
    # mettre un instant à s'afficher, et figer un échec ponctuel pendant deux minutes
    # donnerait une liste vide alors que l'historique existe.
    if items:
        _recent_cache["items"] = items
        _recent_cache["at"] = _time.time()
    return items or _recent_cache["items"]


# ------------------------------------------------------- lecture de contenu

# Pour lancer un contenu, on récupère nous-mêmes la liste des pistes puis on l'injecte
# dans le lecteur. Passer seulement {type, id} ne suffit pas : le lecteur délègue alors
# à une routine interne qui ne connaît pas tous les types (un titre isolé, notamment)
# et échoue en silence — la lecture ne démarrait pas.
#
# Chaque type de contenu a sa méthode et son paramètre d'identifiant.
TRACK_SOURCES = {
    "song":           ("song.getListByAlbum", None),  # cas particulier, traité à part
    "album":          ("song.getListByAlbum", "alb_id"),
    "playlist":       ("playlist.getSongs", "playlist_id"),
    "smarttracklist": ("smartTracklist.getSongs", "smartTracklist_id"),
    "artist":         ("artist.getTopTrack", "art_id"),
}


async def fetch_tracks(item_type, item_id, limit=200):
    """Renvoie les objets pistes bruts du lecteur pour un contenu donné."""
    if item_type == "song":
        res = await dz_api("song.getListData", body={"sng_ids": [item_id]})
        return ((res or {}).get("results") or {}).get("data") or []

    source = TRACK_SOURCES.get(item_type)
    if not source:
        raise ValueError("Type non pris en charge : {}".format(item_type))
    method, id_key = source

    body = {id_key: item_id}
    # smartTracklist.getSongs n'accepte pas de pagination
    if item_type != "smarttracklist":
        body["nb"] = limit
        body["start"] = 0
    res = await dz_api(method, body=body)
    return ((res or {}).get("results") or {}).get("data") or []


async def play_item(item_type, item_id, index=0):
    """Lance un contenu dans le lecteur, sans faire naviguer l'interface du PC."""
    tracks = await fetch_tracks(item_type, item_id)
    if not tracks:
        raise CdpError("Aucune piste à lire pour ce contenu.")

    payload = json.dumps({
        "data": tracks,
        "index": int(index),
        "autoplay": True,
        "context": {"ID": str(item_id), "TYPE": "winremote_" + item_type},
    })
    return await bridge.evaluate(
        "(async () => { const p = window.dzPlayer; if (!p) return false;"
        " await p.play(" + payload + "); return true; })()",
        timeout=25,
    )


def _first_picture(pictures):
    """Première image exploitable d'une liste {TYPE, MD5}."""
    for pic in (pictures or []):
        if isinstance(pic, dict):
            url = _picture_url(pic, "cover")
            if url:
                return url
    return ""


def track_artists(t):
    """Toutes les personnes créditées sur un titre, pas seulement la principale.

    Sur un featuring, ART_NAME ne nomme que l'artiste à qui le morceau est
    rattaché : impossible d'atteindre la fiche des invités. ARTISTS porte la liste
    complète, chacun avec son identifiant, donc navigable.
    """
    out, seen = [], set()
    for a in (t.get("ARTISTS") or []):
        if not isinstance(a, dict):
            continue
        art_id = str(a.get("ART_ID") or "")
        name = a.get("ART_NAME") or ""
        if not art_id or not name or art_id in seen:
            continue
        seen.add(art_id)
        out.append({
            "id": art_id,
            "name": name,
            "cover": _picture_url(a.get("ART_PICTURE") or "", "artist", 132),
        })

    # Repli : certains objets ne portent que l'artiste principal.
    if not out and t.get("ART_ID"):
        out.append({
            "id": str(t["ART_ID"]),
            "name": t.get("ART_NAME") or "",
            "cover": _picture_url(t.get("ART_PICTURE") or "", "artist", 132),
        })
    return out


def _track_summary(t):
    """Réduit une piste brute du lecteur aux champs utiles à l'interface."""
    artists = track_artists(t)
    return {
        "type": "song",
        "id": str(t.get("SNG_ID") or ""),
        "title": t.get("SNG_TITLE") or "",
        "subtitle": ", ".join(a["name"] for a in artists) or (t.get("ART_NAME") or ""),
        "artistId": str(t.get("ART_ID") or ""),
        "artists": artists,
        "albumId": str(t.get("ALB_ID") or ""),
        "cover": _picture_url(t.get("ALB_PICTURE") or "", "cover", 264),
        "duration": int(t.get("DURATION") or 0),
    }


async def content_tracks(item_type, item_id):
    """Liste des pistes d'un album, d'une playlist, d'un mix ou d'un artiste."""
    tracks = await fetch_tracks(item_type, item_id)
    return [_track_summary(t) for t in tracks if t.get("SNG_ID")]


async def artist_detail(artist_id):
    """Fiche artiste : informations, titres populaires et discographie."""
    info_res = await dz_api("artist.getData", body={"art_id": artist_id})
    info = (info_res or {}).get("results") or {}

    top_res = await dz_api("artist.getTopTrack", body={"art_id": artist_id, "nb": 30, "start": 0})
    top = ((top_res or {}).get("results") or {}).get("data") or []

    disco_res = await dz_api("album.getDiscography",
                             body={"art_id": artist_id, "nb": 40, "start": 0})
    albums_raw = ((disco_res or {}).get("results") or {}).get("data") or []

    albums, seen = [], set()
    for a in albums_raw:
        alb_id = str(a.get("ALB_ID") or "")
        if not alb_id or alb_id in seen:
            continue
        seen.add(alb_id)
        albums.append({
            "type": "album",
            "id": alb_id,
            "title": a.get("ALB_TITLE") or "",
            "subtitle": (a.get("PHYSICAL_RELEASE_DATE") or "")[:4],
            "cover": _picture_url(a.get("ALB_PICTURE") or "", "cover", 264),
        })

    return {
        "id": str(artist_id),
        "name": info.get("ART_NAME") or "",
        "cover": _picture_url(info.get("ART_PICTURE") or "", "artist", 500),
        "fans": info.get("NB_FAN") or 0,
        "tracks": [_track_summary(t) for t in top if t.get("SNG_ID")],
        "albums": albums,
    }


async def user_playlists():
    """Playlists de l'utilisateur (celles qu'il a créées ou mises en favori)."""
    res = await dz_api("deezer.pageProfile",
                       body={"user_id": await user_id(), "tab": "playlists", "nb": 60})
    tab = ((res or {}).get("results") or {}).get("TAB") or {}
    data = (tab.get("playlists") or {}).get("data") or []

    out = []
    for p in data:
        pid = str(p.get("PLAYLIST_ID") or "")
        if not pid:
            continue
        out.append({
            "type": "playlist",
            "id": pid,
            "title": p.get("TITLE") or "",
            "subtitle": "{} titres".format(p.get("NB_SONG") or 0),
            "cover": _picture_url(p.get("PLAYLIST_PICTURE") or "", "playlist", 264),
        })
    return out


# ---------------------------------------------------------------- lancement

def launch():
    """Démarre Deezer avec le port de débogage activé.

    Le lancement passe par explorer.exe : vérifié en conditions réelles, démarrer
    Deezer.exe directement depuis ce serveur (subprocess, « start », ou le protocole
    deezer://) échoue silencieusement — Electron ouvre puis referme aussitôt sa fenêtre,
    avec un code de sortie 0 et sans erreur. explorer.exe, lui, est déjà rattaché à la
    session de bureau interactive et devient le parent du processus.

    explorer.exe ne transmet pas d'arguments à un .exe : on crée donc un raccourci
    temporaire qui les porte, et on lui demande d'ouvrir ce raccourci.
    """
    if not os.path.isfile(DEEZER_EXE):
        os.system("start deezer://")
        return

    lnk = os.path.join(os.environ.get("TEMP", "."), "WinRemote_Deezer.lnk")
    ps = (
        "$sh = New-Object -ComObject WScript.Shell; "
        "$sc = $sh.CreateShortcut('{}'); ".format(lnk) +
        "$sc.TargetPath = '{}'; ".format(DEEZER_EXE) +
        "$sc.Arguments = '--remote-debugging-port={}'; ".format(CDP_PORT) +
        "$sc.WorkingDirectory = '{}'; ".format(os.path.dirname(DEEZER_EXE)) +
        "$sc.Save()"
    )
    subprocess.run(["powershell", "-NoProfile", "-Command", ps],
                   capture_output=True, timeout=15)
    subprocess.Popen(["explorer.exe", lnk])
