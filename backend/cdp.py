"""Client du protocole de débogage de Chromium (CDP), partagé par les ponts.

Deezer et Discord sont deux applications Electron : on les pilote toutes les deux
en exécutant du JavaScript dans leur page, via le port de débogage qu'elles
exposent sur 127.0.0.1. La mécanique — trouver la bonne page, garder une connexion
ouverte, multiplexer les requêtes par identifiant, se rétablir quand l'application
est fermée puis rouverte — est strictement la même des deux côtés ; elle vit donc
ici plutôt qu'en double.

Deux points comptent pour la latence :

* La connexion est **persistante**. Rouvrir un WebSocket à chaque commande coûtait
  plusieurs dizaines de millisecondes et rendait l'interface molle.
* L'hôte est écrit **127.0.0.1**, jamais « localhost ». Sous Windows, « localhost »
  se résout d'abord en ::1, alors que Chromium n'écoute qu'en IPv4 : chaque appel
  attendait l'expiration du délai IPv6, soit 2,02 s mesurées par commande.
"""

import asyncio
import json
import urllib.request

CDP_HOST = "127.0.0.1"


class CdpError(RuntimeError):
    """Le pont n'est pas joignable, ou la page a renvoyé une erreur."""


class CdpBridge:
    """Connexion CDP persistante vers une page identifiée par une sonde JavaScript.

    `probe` est une expression qui doit valoir vrai dans la page recherchée : une
    application Electron héberge plusieurs vues (fenêtre principale, superpositions,
    processus de service) et une seule porte ce qui nous intéresse.
    """

    def __init__(self, port, probe, app_name):
        self.port = port
        self.probe = probe
        self.app_name = app_name
        self._ws = None
        self._next_id = 0
        self._pending = {}
        self._reader = None
        self._lock = asyncio.Lock()

    # ---------------------------------------------------------------- connexion

    def _list_pages(self):
        url = "http://{}:{}/json/list".format(CDP_HOST, self.port)
        with urllib.request.urlopen(url, timeout=3) as r:
            return [
                p for p in json.load(r)
                if p.get("type") == "page" and p.get("webSocketDebuggerUrl")
            ]

    async def _find_page(self):
        import websockets

        loop = asyncio.get_event_loop()
        try:
            pages = await loop.run_in_executor(None, self._list_pages)
        except Exception as exc:
            raise CdpError("{} n'est pas joignable".format(self.app_name)) from exc

        for page in pages:
            url = page["webSocketDebuggerUrl"].replace("localhost", CDP_HOST)
            try:
                async with websockets.connect(url, open_timeout=3, max_size=None) as ws:
                    await ws.send(json.dumps({
                        "id": 1, "method": "Runtime.evaluate",
                        "params": {"expression": self.probe, "returnByValue": True},
                    }))
                    while True:
                        msg = json.loads(await asyncio.wait_for(ws.recv(), timeout=5))
                        if msg.get("id") == 1:
                            if msg.get("result", {}).get("result", {}).get("value"):
                                return url
                            break
            except Exception:
                continue
        raise CdpError("Page {} introuvable".format(self.app_name))

    async def _ensure_connected(self):
        if self._ws is not None:
            return
        import websockets

        url = await self._find_page()
        self._ws = await websockets.connect(url, open_timeout=5, max_size=None)
        self._pending = {}
        self._reader = asyncio.create_task(self._read_loop())

    async def _read_loop(self):
        """Distribue les réponses CDP vers les appels en attente."""
        try:
            async for raw in self._ws:
                msg = json.loads(raw)
                fut = self._pending.pop(msg.get("id"), None)
                if fut and not fut.done():
                    fut.set_result(msg)
        except Exception:
            pass
        finally:
            # La page a disparu (application fermée ou rechargée) : on réveille les
            # appels en attente et on repartira de zéro à la prochaine requête.
            for fut in self._pending.values():
                if not fut.done():
                    fut.set_exception(CdpError("Connexion {} perdue".format(self.app_name)))
            self._pending = {}
            self._ws = None

    async def close(self):
        if self._reader:
            self._reader.cancel()
            self._reader = None
        if self._ws:
            try:
                await self._ws.close()
            except Exception:
                pass
            self._ws = None

    # -------------------------------------------------------------- évaluation

    async def evaluate(self, expression, timeout=10.0):
        """Exécute du JavaScript dans la page et renvoie la valeur produite."""
        async with self._lock:
            await self._ensure_connected()
            self._next_id += 1
            msg_id = self._next_id
            fut = asyncio.get_event_loop().create_future()
            self._pending[msg_id] = fut
            try:
                await self._ws.send(json.dumps({
                    "id": msg_id, "method": "Runtime.evaluate",
                    "params": {
                        "expression": expression,
                        "returnByValue": True,
                        "awaitPromise": True,
                    },
                }))
            except Exception as exc:
                self._pending.pop(msg_id, None)
                self._ws = None
                raise CdpError("Envoi impossible") from exc

        try:
            msg = await asyncio.wait_for(fut, timeout=timeout)
        except asyncio.TimeoutError as exc:
            self._pending.pop(msg_id, None)
            raise CdpError("{} n'a pas répondu".format(self.app_name)) from exc

        result = msg.get("result", {})
        if result.get("exceptionDetails"):
            detail = result["exceptionDetails"]
            text = (detail.get("exception") or {}).get("description") or detail.get("text")
            raise CdpError("Erreur dans {} : {}".format(self.app_name, str(text)[:200]))
        return result.get("result", {}).get("value")

    async def available(self):
        try:
            return bool(await self.evaluate(self.probe, timeout=4))
        except Exception:
            return False
