"""Pont MT5 : relie ton terminal MetaTrader 5 (Exness, XM, IC Markets… tout courtier MT5) à Big Benj Charts.

Le site affiche alors les bougies et les prix EXACTS de ton courtier.
- Ouvre MetaTrader 5 et connecte-toi à ton compte (réel ou démo) : le pont lit les données de ce terminal.
- Ton mot de passe de trading reste dans MT5 : il n'est jamais envoyé au site.
- Le pont ne passe AUCUN ordre : il lit seulement les prix et les bougies.
Laisse cette fenêtre ouverte tant que tu veux voir les graphiques de ton courtier sur le site.
"""
from __future__ import annotations

import asyncio
import base64
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

try:
    import MetaTrader5 as mt5
except ImportError:
    print("Module MetaTrader5 absent. Lance « Lancer le pont.bat » : il l'installe tout seul.")
    input("Entrée pour fermer…")
    sys.exit(1)
import websockets

HERE = Path(__file__).resolve().parent
CONFIG = json.loads((HERE / "config.json").read_text(encoding="utf-8"))
TF = {"1m": mt5.TIMEFRAME_M1, "5m": mt5.TIMEFRAME_M5, "15m": mt5.TIMEFRAME_M15, "30m": mt5.TIMEFRAME_M30,
      "1h": mt5.TIMEFRAME_H1, "2h": mt5.TIMEFRAME_H2, "4h": mt5.TIMEFRAME_H4, "1d": mt5.TIMEFRAME_D1, "1w": mt5.TIMEFRAME_W1}
lock = asyncio.Lock()   # l'API MT5 n'accepte qu'un appel à la fois
offset_s = 0            # décalage entre l'heure du serveur du courtier et l'heure universelle


def log(msg: str) -> None:
    print(time.strftime("%H:%M:%S"), msg, flush=True)


async def call(fn, *args):
    async with lock:
        return await asyncio.to_thread(fn, *args)


def connect_mt5() -> bool:
    if mt5.terminal_info() is not None and mt5.account_info() is not None:
        return True
    if not mt5.initialize():
        return False
    return mt5.account_info() is not None


def detect_offset() -> int:
    """Les courtiers datent les bougies à l'heure de LEUR serveur (souvent UTC+2/+3). On ramène tout en heure universelle."""
    if "decalage_heures" in CONFIG:
        return int(float(CONFIG["decalage_heures"]) * 3600)
    best = None
    for name in ("EURUSD", "EURUSDm", "EURUSD.", "BTCUSD", "BTCUSDm", "XAUUSD", "XAUUSDm"):
        tick = mt5.symbol_info_tick(name)
        if tick and tick.time:
            diff = tick.time - time.time()
            hours = round(diff / 3600)
            if abs(diff - hours * 3600) < 300 and -12 <= hours <= 14:  # tick récent : décalage fiable
                best = hours * 3600
                break
    return best if best is not None else 0


def market_of(path: str, name: str) -> str:
    p = (path or "").lower()
    if any(k in p for k in ("crypto", "bitcoin")) or name.upper().startswith(("BTC", "ETH", "LTC", "XRP", "SOL")):
        return "crypto"
    if any(k in p for k in ("metal", "energ", "commod", "oil", "gold", "silver")) or name.upper().startswith(("XAU", "XAG", "XPT", "USOIL", "UKOIL")):
        return "matieres"
    if any(k in p for k in ("ind", "stock", "share", "cfd")):
        return "indices"
    return "forex"


def symbol_list() -> list[dict]:
    out = []
    for s in mt5.symbols_get() or []:
        out.append({"symbol": s.name, "name": s.description or s.name, "market": market_of(s.path, s.name),
                    "precision": int(s.digits), "visible": bool(s.visible)})
    # Les symboles de la fenêtre « Observation du marché » d'abord.
    out.sort(key=lambda x: (not x["visible"], x["symbol"]))
    return out


def rows_of(rates) -> np.ndarray:
    if rates is None or len(rates) == 0:
        return np.empty((0, 6))
    out = np.empty((len(rates), 6), dtype="<f8")
    out[:, 0] = (rates["time"].astype(np.float64) - offset_s) * 1000
    out[:, 1], out[:, 2], out[:, 3], out[:, 4] = rates["open"], rates["high"], rates["low"], rates["close"]
    out[:, 5] = rates["tick_volume"]
    return out


def history(symbol: str, tf: str, start_ms: int, end_ms: int) -> str:
    mt5.symbol_select(symbol, True)
    start = datetime.fromtimestamp(start_ms / 1000 + offset_s, timezone.utc)
    end = datetime.fromtimestamp(end_ms / 1000 + offset_s, timezone.utc)
    rates = mt5.copy_rates_range(symbol, TF[tf], start, end)
    if rates is None or len(rates) == 0:
        # Plage trop grande pour le terminal : on prend le maximum de bougies disponibles jusqu'à la fin.
        rates = mt5.copy_rates_from(symbol, TF[tf], end, 50000)
        if rates is None:
            raise RuntimeError(f"MT5 : pas de données pour {symbol} ({mt5.last_error()[1]}).")
    rows = rows_of(rates)
    rows = rows[(rows[:, 0] >= start_ms - 1) & (rows[:, 0] <= end_ms + 1)] if rows.size else rows
    return base64.b64encode(np.ascontiguousarray(rows, dtype="<f8").tobytes()).decode()


async def session(ws) -> None:
    global offset_s
    info = await call(mt5.account_info)
    offset_s = await call(detect_offset)
    symbols = await call(symbol_list)
    await ws.send(json.dumps({"type": "hello", "broker": info.company, "server": info.server,
                              "account": f"n° {info.login}", "symbols": symbols}))
    log(f"Connecté au site : {info.company} ({info.server}), {len(symbols)} symboles, heure serveur UTC{offset_s / 3600:+.0f}.")
    subs: set[tuple[str, str]] = set()
    watched: set[str] = set()
    last: dict[tuple[str, str], list[float]] = {}

    async def pump() -> None:
        """Bougie en cours des graphiques ouverts (4 fois par seconde) et prix des symboles avec alerte."""
        n = 0
        while True:
            for key in list(subs):
                symbol, tf = key
                rates = await call(mt5.copy_rates_from_pos, symbol, TF[tf], 0, 1)
                rows = rows_of(rates)
                if rows.size:
                    bar = rows[-1].tolist()
                    if bar != last.get(key):
                        last[key] = bar
                        await ws.send(json.dumps({"type": "bar", "symbol": symbol, "tf": tf, "bar": bar}))
            if n % 8 == 0:
                for symbol in list(watched):
                    tick = await call(mt5.symbol_info_tick, symbol)
                    if tick and tick.bid:
                        await ws.send(json.dumps({"type": "price", "symbol": symbol, "price": tick.bid}))
            n += 1
            await asyncio.sleep(0.25)

    async def answer(msg: dict) -> None:
        try:
            data = await call(history, msg["symbol"], msg["tf"], int(msg["start"]), int(msg["end"]))
            await ws.send(json.dumps({"type": "reply", "id": msg["id"], "ok": True, "data": data}))
        except Exception as exc:
            await ws.send(json.dumps({"type": "reply", "id": msg["id"], "ok": False, "error": str(exc)}))

    task = asyncio.create_task(pump())
    try:
        async for raw in ws:
            msg = json.loads(raw)
            kind = msg.get("type")
            if kind == "req" and msg.get("op") == "history":
                asyncio.create_task(answer(msg))
            elif kind == "sub" and msg.get("tf") in TF:
                await call(mt5.symbol_select, msg["symbol"], True)
                subs.add((msg["symbol"], msg["tf"]))
            elif kind == "unsub":
                subs.discard((msg.get("symbol"), msg.get("tf")))
            elif kind == "watch":
                watched = set(msg.get("symbols") or [])
                for s in watched:
                    await call(mt5.symbol_select, s, True)
    finally:
        task.cancel()


async def main() -> None:
    url = CONFIG["url"].replace("https://", "wss://").replace("http://", "ws://") + "/ws/bridge?key=" + CONFIG["key"]
    log("Pont MT5 démarré. Laisse cette fenêtre ouverte.")
    wait = 2
    while True:
        if not await call(connect_mt5):
            log("MetaTrader 5 introuvable ou pas connecté à un compte : ouvre MT5 et connecte-toi. Nouvel essai dans 10 s…")
            await asyncio.sleep(10)
            continue
        try:
            async with websockets.connect(url, max_size=64 * 1024 * 1024, ping_interval=20, ping_timeout=40) as ws:
                wait = 2
                await session(ws)
        except Exception as exc:
            if "4401" in str(exc) or "403" in str(exc):
                log("Clé refusée : retélécharge le pont depuis le site (menu Courtier).")
                await asyncio.sleep(60)
            else:
                log(f"Connexion au site perdue ({exc.__class__.__name__}). Nouvel essai dans {wait} s…")
        await asyncio.sleep(wait)
        wait = min(wait * 2, 60)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
