"""Pilotage de l'application Discord depuis le téléphone.

Même principe que pour Deezer : Discord est une application Electron, on exécute
donc du JavaScript dans sa page via le port de débogage de Chromium.

Pourquoi passer par les modules internes plutôt que par le DOM
--------------------------------------------------------------
On pourrait cliquer les boutons de l'interface. C'est ce que j'avais commencé à
faire, mais deux choses le rendent fragile : les libellés dépendent de la langue
(« Rendre muet » ici, « Mute » ailleurs), et les noms de classes changent à chaque
mise à jour de Discord.

Discord expose en revanche ses propres magasins d'état et ses actions dans son
paquet webpack. On y trouve l'état réel — salon vocal courant, micro coupé,
sourdine, qui est connecté — et les mêmes actions que déclenche l'interface. C'est
indépendant de la langue, et cela reflète l'état véritable plutôt que ce qui est
affiché.

Ces modules restent une interface interne, non documentée : une mise à jour de
Discord peut en changer la forme. Le code identifie donc chaque magasin par le nom
que Discord lui donne lui-même (getName() renvoie « ChannelStore »,
« VoiceStateStore »…), et chaque appel dégrade proprement si le magasin est
introuvable.
"""

import asyncio
import json
import os
import subprocess

from cdp import CdpBridge, CdpError  # noqa: F401  (CdpError réexporté)

CDP_PORT = 9223

# Le dossier d'installation change à chaque mise à jour (app-1.0.9254, puis
# app-1.0.9255...) : on prend systématiquement le plus récent.
DISCORD_ROOT = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Discord")


def discord_exe():
    """Chemin de l'exécutable Discord de la version installée la plus récente."""
    if not os.path.isdir(DISCORD_ROOT):
        return ""
    versions = sorted(
        (d for d in os.listdir(DISCORD_ROOT) if d.startswith("app-")),
        reverse=True,
    )
    for v in versions:
        exe = os.path.join(DISCORD_ROOT, v, "Discord.exe")
        if os.path.isfile(exe):
            return exe
    return ""


bridge = CdpBridge(port=CDP_PORT,
                   probe="!!window.webpackChunkdiscord_app",
                   app_name="Discord")


# ---------------------------------------------------------------------------
# Résolution des magasins internes
#
# On force webpack à nous livrer sa table de modules, puis on identifie chaque
# magasin par son nom. Le résultat est mémorisé dans la page : le parcours des
# 8 400 modules ne doit avoir lieu qu'une fois par session.
# ---------------------------------------------------------------------------

SETUP_JS = r"""
(() => {
  if (window.__winremote_dc && window.__winremote_dc.ok) return true;
  try {
    const mods = [];
    webpackChunkdiscord_app.push([[Symbol('winremote')], {}, r => {
      for (const id in r.c) mods.push(r.c[id]);
    }]);

    // Les magasins d'état de Discord portent tous un nom stable, renvoyé par
    // getName() : « ChannelStore », « VoiceStateStore »… C'est le seul repère
    // fiable. Chercher par signature de méthode, comme je l'avais fait d'abord,
    // attrapait le premier objet venu exposant une méthode homonyme — d'où un
    // identifiant de salon qui valait « [object Object] » et des serveurs sans nom.
    const stores = {};
    const actions = [];
    const visit = (o) => {
      if (!o) return;
      try {
        if (typeof o.getName === 'function') {
          const nm = o.getName();
          if (typeof nm === 'string' && !stores[nm]) stores[nm] = o;
        }
      } catch (e) { /* getter piégé */ }
      try {
        if (typeof o.selectVoiceChannel === 'function'
            || typeof o.toggleSelfMute === 'function') actions.push(o);
      } catch (e) { /* idem */ }
    };

    for (const m of mods) {
      const ex = m && m.exports;
      if (!ex || typeof ex !== 'object') continue;
      visit(ex);
      let keys;
      try { keys = Object.keys(ex); } catch (e) { continue; }
      for (const k of keys.slice(0, 40)) {
        let o; try { o = ex[k]; } catch (e) { continue; }
        visit(o);
      }
    }

    window.__winremote_dc = {
      ok: true,
      selectedChannel: stores['SelectedChannelStore'] || null,
      channelStore:    stores['ChannelStore'] || null,
      guildChannels:   stores['GuildChannelStore'] || null,
      guildStore:      stores['GuildStore'] || null,
      mediaEngine:     stores['MediaEngineStore'] || null,
      voiceStates:     stores['VoiceStateStore'] || null,
      userStore:       stores['UserStore'] || null,
      channelActions:  actions.find(a => typeof a.selectVoiceChannel === 'function') || null,
      mediaActions:    actions.find(a => typeof a.toggleSelfMute === 'function'
                                      && typeof a.toggleSelfDeaf === 'function') || null,
    };
    return true;
  } catch (e) {
    window.__winremote_dc = { ok: false, error: String(e) };
    return false;
  }
})()
"""


async def _run(body_js, timeout=10.0):
    """Exécute une expression avec les magasins déjà résolus sous le nom `d`."""
    expr = "(() => { %s\n const d = window.__winremote_dc; %s })()" % (
        "if (!window.__winremote_dc || !window.__winremote_dc.ok) { %s }" % SETUP_JS.strip(),
        body_js,
    )
    return await bridge.evaluate(expr, timeout=timeout)


# ---------------------------------------------------------------------------
# État
# ---------------------------------------------------------------------------

STATE_JS = r"""
  if (!d || !d.ok) return { ready: false };

  const chanId = d.selectedChannel && d.selectedChannel.getVoiceChannelId
               ? d.selectedChannel.getVoiceChannelId() : null;
  const chan = chanId && d.channelStore ? d.channelStore.getChannel(chanId) : null;
  const guild = chan && chan.guild_id && d.guildStore
              ? d.guildStore.getGuild(chan.guild_id) : null;

  // Les personnes présentes dans le salon, avec leur état : c'est l'information
  // qu'on cherche depuis le téléphone (« qui est en vocal ? »).
  let members = [];
  if (chanId && d.voiceStates && d.userStore) {
    const states = d.voiceStates.getVoiceStatesForChannel(chanId) || {};
    for (const uid of Object.keys(states)) {
      const st = states[uid] || {};
      const u = d.userStore.getUser(uid);
      if (!u) continue;
      members.push({
        id: String(uid),
        name: u.globalName || u.username || '',
        avatar: u.avatar
          ? 'https://cdn.discordapp.com/avatars/' + uid + '/' + u.avatar + '.webp?size=64'
          : '',
        muted: !!(st.selfMute || st.mute),
        deafened: !!(st.selfDeaf || st.deaf),
        streaming: !!st.selfStream,
        video: !!st.selfVideo,
      });
    }
    members.sort((a, b) => a.name.localeCompare(b.name));
  }

  const me = d.userStore ? d.userStore.getCurrentUser() : null;

  return {
    ready: true,
    user: me ? (me.globalName || me.username || '') : '',
    muted: d.mediaEngine ? !!d.mediaEngine.isSelfMute() : false,
    deafened: d.mediaEngine ? !!d.mediaEngine.isSelfDeaf() : false,
    connected: !!chanId,
    channelId: chanId ? String(chanId) : '',
    channelName: chan ? (chan.name || '') : '',
    guildId: chan && chan.guild_id ? String(chan.guild_id) : '',
    guildName: guild ? (guild.name || '') : '',
    members: members,
  };
"""


async def state():
    """État vocal courant : micro, sourdine, salon, personnes présentes."""
    return await _run(STATE_JS)


async def status():
    """Discord tourne-t-il, et le pilotage est-il possible ?"""
    running = bool(_pids())
    if not running:
        return {"running": False, "connected": False}
    return {"running": True, "connected": await bridge.available()}


def _pids():
    try:
        out = subprocess.run(
            ["tasklist", "/FI", "IMAGENAME eq Discord.exe", "/NH", "/FO", "CSV"],
            capture_output=True, text=True, timeout=8).stdout
        return [l for l in out.splitlines() if l.strip().startswith('"Discord.exe"')]
    except Exception:
        return []


# ---------------------------------------------------------------------------
# Actions
# ---------------------------------------------------------------------------

async def toggle_mute():
    return await _run("""
      if (!d || !d.mediaActions) return { ok: false };
      d.mediaActions.toggleSelfMute();
      return { ok: true, muted: d.mediaEngine ? !!d.mediaEngine.isSelfMute() : null };
    """)


async def toggle_deaf():
    return await _run("""
      if (!d || !d.mediaActions) return { ok: false };
      d.mediaActions.toggleSelfDeaf();
      return { ok: true, deafened: d.mediaEngine ? !!d.mediaEngine.isSelfDeaf() : null };
    """)


async def disconnect():
    """Quitte le salon vocal (sélectionner « aucun salon » revient à raccrocher)."""
    return await _run("""
      if (!d || !d.channelActions) return { ok: false };
      d.channelActions.selectVoiceChannel(null);
      return { ok: true };
    """)


async def join(channel_id):
    return await _run("""
      if (!d || !d.channelActions) return { ok: false };
      d.channelActions.selectVoiceChannel(%s);
      return { ok: true };
    """ % json.dumps(str(channel_id)))


async def guilds():
    """Serveurs de l'utilisateur, triés par nom."""
    return await _run(r"""
      if (!d || !d.guildStore) return [];
      const all = d.guildStore.getGuilds() || {};
      return Object.keys(all).map(id => {
        const g = all[id] || {};
        return {
          id: String(id),
          name: g.name || '',
          icon: g.icon
            ? 'https://cdn.discordapp.com/icons/' + id + '/' + g.icon + '.webp?size=64'
            : '',
        };
      }).sort((a, b) => a.name.localeCompare(b.name));
    """)


async def voice_channels(guild_id):
    """Salons vocaux d'un serveur, avec les personnes déjà présentes.

    Le type 2 désigne un salon vocal et le type 13 un salon de conférence : c'est
    la numérotation officielle de l'API Discord, donc stable, contrairement aux
    icônes de l'interface.
    """
    return await _run(r"""
      if (!d || !d.channelStore || !d.guildStore) return [];
      const gid = %s;
      let list = [];

      // Selon les versions, le magasin expose getMutableGuildChannelsForGuild ou
      // seulement une table globale : on prend ce qui est disponible.
      const byGuild = d.channelStore.getMutableGuildChannelsForGuild
        ? d.channelStore.getMutableGuildChannelsForGuild(gid)
        : null;

      const collect = (table) => {
        for (const id of Object.keys(table || {})) {
          const c = table[id];
          if (!c || String(c.guild_id) !== gid) continue;
          if (c.type !== 2 && c.type !== 13) continue;
          let people = [];
          if (d.voiceStates && d.userStore) {
            const st = d.voiceStates.getVoiceStatesForChannel(String(id)) || {};
            people = Object.keys(st).map(uid => {
              const u = d.userStore.getUser(uid);
              return u ? (u.globalName || u.username || '') : '';
            }).filter(Boolean);
          }
          list.push({
            id: String(id),
            name: c.name || '',
            position: c.position || 0,
            people: people,
          });
        }
      };

      if (byGuild) collect(byGuild);
      if (!list.length && d.channelStore.getMutableBasicGuildChannelsForGuild)
        collect(d.channelStore.getMutableBasicGuildChannelsForGuild(gid));

      list.sort((a, b) => a.position - b.position);
      return list;
    """ % json.dumps(str(guild_id)))


# ---------------------------------------------------------------------------
# Lancement
# ---------------------------------------------------------------------------

def launch():
    """Ouvre Discord avec le port de débogage, en remplaçant l'instance en cours.

    Chromium ne peut pas activer ce port après coup : si Discord a été ouvert
    normalement, le pilotage est impossible pour toute la durée de la session. Il
    faut donc redémarrer l'application — d'où la confirmation demandée côté
    interface avant d'appeler cette fonction.
    """
    exe = discord_exe()
    if not exe:
        raise FileNotFoundError("Discord introuvable")

    if _pids():
        subprocess.run(["taskkill", "/F", "/IM", "Discord.exe", "/T"],
                       capture_output=True, timeout=15)

    subprocess.Popen([exe, "--remote-debugging-port={}".format(CDP_PORT)])


async def wait_ready(timeout=45.0):
    """Attend que Discord soit lancé et pilotable, après un redémarrage."""
    loop = asyncio.get_event_loop()
    deadline = loop.time() + timeout
    while loop.time() < deadline:
        if await bridge.available():
            return True
        await asyncio.sleep(1.5)
    return False
