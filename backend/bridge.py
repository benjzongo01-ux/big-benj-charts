"""Pont courtier : le programme « Pont MT5 » tourne sur l'ordinateur de l'utilisateur, à côté de son terminal
MetaTrader 5 (Exness, XM, IC Markets… tout courtier MT5), et relaie au site les bougies et les prix de CE courtier.

- Le pont se connecte en WebSocket à /ws/bridge avec une clé propre à l'utilisateur (signée, sans mot de passe).
- Le site lui demande l'historique quand un graphique s'ouvre ; le pont envoie la bougie en cours en continu.
- Les identifiants du compte de trading ne passent jamais par le site : on se connecte dans MT5 lui-même.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import itertools
import time
from contextlib import suppress
from typing import AsyncIterator

import numpy as np

from connectors import ConnectorError, clean
from connectors.base import EMPTY

from .config import SECRET_KEY

SOURCE = "broker"


# ------------------------------------------------------------------ clé du pont
def make_key(user_id) -> str:
    body = base64.urlsafe_b64encode(str(user_id).encode()).decode().rstrip("=")
    sig = hmac.new(SECRET_KEY.encode(), f"bridge:{body}".encode(), hashlib.sha256).hexdigest()[:32]
    return f"bk_{body}.{sig}"


def read_key(key: str) -> str | None:
    try:
        if not key.startswith("bk_"):
            return None
        body, sig = key[3:].rsplit(".", 1)
        good = hmac.new(SECRET_KEY.encode(), f"bridge:{body}".encode(), hashlib.sha256).hexdigest()[:32]
        if not hmac.compare_digest(good, sig):
            return None
        return base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)).decode()
    except Exception:
        return None


# ------------------------------------------------------------------ connexions des ponts
class BridgeConn:
    """Un pont connecté (un par utilisateur)."""

    def __init__(self, ws, info: dict) -> None:
        self.ws = ws
        self.info = info                      # courtier, serveur, compte, symboles
        self.pending: dict[int, asyncio.Future] = {}
        self.listeners: dict[tuple[str, str], set[asyncio.Queue]] = {}
        self.prices: dict[str, float] = {}    # dernier prix connu par symbole (pour les alertes)
        self.send_lock = asyncio.Lock()
        self.watched: frozenset[str] = frozenset()  # symboles portant une alerte : le pont envoie leur prix

    async def send(self, msg: dict) -> None:
        async with self.send_lock:
            await self.ws.send_json(msg)


class Hub:
    def __init__(self) -> None:
        self.conns: dict[str, BridgeConn] = {}
        self.known: dict[str, dict] = {}      # dernières infos reçues (affichées même pont déconnecté)
        self._ids = itertools.count(1)

    # -- côté pont
    async def attach(self, user_id: str, ws, hello: dict) -> BridgeConn:
        old = self.conns.get(user_id)
        if old:
            with suppress(Exception):
                await old.ws.close(code=4000)
        conn = BridgeConn(ws, hello)
        self.conns[user_id] = conn
        if old and old.watched:
            await self.watch(user_id, set(old.watched))
        self.known[user_id] = {k: hello.get(k) for k in ("broker", "server", "account", "symbols")} | {"seen": time.time()}
        # Les graphiques déjà ouverts reprennent leur flux.
        for (symbol, tf) in list(old.listeners) if old else []:
            conn.listeners[(symbol, tf)] = old.listeners[(symbol, tf)]
            await conn.send({"type": "sub", "symbol": symbol, "tf": tf})
        return conn

    def detach(self, user_id: str, conn: BridgeConn) -> None:
        if self.conns.get(user_id) is conn:
            del self.conns[user_id]
            self.known.setdefault(user_id, {})["seen"] = time.time()
        for fut in conn.pending.values():
            if not fut.done():
                fut.set_exception(ConnectorError("Le pont MT5 s'est déconnecté."))

    def on_message(self, user_id: str, conn: BridgeConn, msg: dict) -> None:
        kind = msg.get("type")
        if kind == "reply":
            fut = conn.pending.pop(int(msg.get("id", 0)), None)
            if fut and not fut.done():
                if msg.get("ok"):
                    fut.set_result(msg.get("data"))
                else:
                    fut.set_exception(ConnectorError(str(msg.get("error") or "Erreur du pont MT5.")))
        elif kind == "bar":
            symbol, tf, bar = msg.get("symbol"), msg.get("tf"), msg.get("bar")
            if isinstance(bar, list) and len(bar) == 6:
                conn.prices[symbol] = float(bar[4])
                for q in conn.listeners.get((symbol, tf), ()):
                    if q.full():
                        with suppress(asyncio.QueueEmpty):
                            q.get_nowait()
                    q.put_nowait(bar)
        elif kind == "price":
            with suppress(Exception):
                conn.prices[str(msg["symbol"])] = float(msg["price"])
        elif kind == "symbols":
            conn.info["symbols"] = msg.get("symbols") or []
            self.known.setdefault(user_id, {})["symbols"] = conn.info["symbols"]

    # -- côté site
    def conn(self, user_id) -> BridgeConn:
        c = self.conns.get(str(user_id))
        if not c:
            raise ConnectorError("Courtier non connecté : lance le programme « Pont MT5 » sur ton ordinateur, avec MetaTrader 5 ouvert.")
        return c

    async def request(self, user_id, payload: dict, timeout: float = 45) -> object:
        c = self.conn(user_id)
        rid = next(self._ids)
        fut: asyncio.Future = asyncio.get_running_loop().create_future()
        c.pending[rid] = fut
        try:
            await c.send({"type": "req", "id": rid, **payload})
            return await asyncio.wait_for(fut, timeout)
        except asyncio.TimeoutError as exc:
            raise ConnectorError("Le pont MT5 ne répond pas (ordinateur en veille ou MT5 fermé ?).") from exc
        finally:
            c.pending.pop(rid, None)

    def status(self, user_id) -> dict:
        uid = str(user_id)
        c = self.conns.get(uid)
        info = c.info if c else self.known.get(uid, {})
        return {"connected": c is not None, "broker": info.get("broker"), "server": info.get("server"),
                "account": info.get("account"), "symbols": len(info.get("symbols") or []), "seen": info.get("seen")}

    async def watch(self, user_id, symbols: set[str]) -> None:
        """Demande au pont le prix de ces symboles (alertes), même si aucun graphique ne les affiche."""
        c = self.conns.get(str(user_id))
        if c and frozenset(symbols) != c.watched:
            c.watched = frozenset(symbols)
            with suppress(Exception):
                await c.send({"type": "watch", "symbols": sorted(symbols)})

    def last_price(self, user_id, symbol: str) -> float | None:
        c = self.conns.get(str(user_id))
        return c.prices.get(symbol) if c else None

    async def subscribe(self, user_id, symbol: str, tf: str) -> AsyncIterator[list[float]]:
        """Bougie en cours, à chaque changement. Reprend tout seul si le pont se reconnecte."""
        uid = str(user_id)
        q: asyncio.Queue = asyncio.Queue(maxsize=4)
        key = (symbol, tf)
        current: BridgeConn | None = None
        try:
            while True:
                c = self.conns.get(uid)
                if c is not current:
                    if c:
                        first = key not in c.listeners
                        c.listeners.setdefault(key, set()).add(q)
                        if first:
                            with suppress(Exception):
                                await c.send({"type": "sub", "symbol": symbol, "tf": tf})
                    current = c
                try:
                    yield await asyncio.wait_for(q.get(), 5)
                except asyncio.TimeoutError:
                    continue
        finally:
            c = self.conns.get(uid)
            if c and key in c.listeners:
                c.listeners[key].discard(q)
                if not c.listeners[key]:
                    del c.listeners[key]
                    with suppress(Exception):
                        await c.send({"type": "unsub", "symbol": symbol, "tf": tf})


HUB = Hub()


class BrokerConnector:
    """Même interface que les autres sources, mais propre à un utilisateur (son pont, son courtier)."""

    name = SOURCE

    def __init__(self, user_id) -> None:
        self.user_id = user_id

    async def symbols(self) -> list[dict]:
        c = HUB.conns.get(str(self.user_id))
        info = c.info if c else HUB.known.get(str(self.user_id), {})
        return list(info.get("symbols") or [])

    async def get_history(self, symbol: str, tf: str, start_ms: int, end_ms: int) -> np.ndarray:
        data = await HUB.request(self.user_id, {"op": "history", "symbol": symbol, "tf": tf, "start": start_ms, "end": end_ms})
        if not data:
            return EMPTY
        raw = base64.b64decode(str(data))
        rows = np.frombuffer(raw, dtype="<f8").reshape(-1, 6).copy()
        return clean(rows)

    def stream(self, symbol: str, tf: str) -> AsyncIterator[list[float]]:
        return HUB.subscribe(self.user_id, symbol, tf)
