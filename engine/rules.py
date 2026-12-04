"""Stratégie « à règles » : conditions choisies dans l'interface, sans écrire de code.

Format (JSON) :
{
  "long":  [condition, ...],   # toutes vraies à la clôture -> achat à l'ouverture suivante
  "short": [condition, ...],   # toutes vraies -> vente
  "exit_long":  [condition, ...],  # facultatif : une seule vraie suffit pour sortir d'un achat
  "exit_short": [condition, ...],  # facultatif : une seule vraie suffit pour sortir d'une vente
}
condition = {"a": operande, "op": "gt" | "lt" | "cross_up" | "cross_down", "b": operande}
operande  = {"kind": "close" | "open" | "high" | "low" | "sma" | "ema" | "rsi" | "atr"
                     | "macd" | "macd_signal" | "bb_up" | "bb_mid" | "bb_low"
                     | "highest" | "lowest" | "value", "period": int, "value": float}

Une position est tenue jusqu'au signal inverse, à une condition de sortie, ou au stop / à l'objectif
gérés par le moteur de backtest. Aucun code n'est exécuté : utilisable en ligne sans risque.
"""
from __future__ import annotations

import numpy as np

from . import indicators as ind

KINDS = {"close", "open", "high", "low", "sma", "ema", "rsi", "atr", "macd", "macd_signal",
         "bb_up", "bb_mid", "bb_low", "highest", "lowest", "value"}
OPS = {"gt", "lt", "cross_up", "cross_down"}
MAX_CONDITIONS = 12


def _period(o: dict, default: int) -> int:
    try:
        p = int(o.get("period") or default)
    except (TypeError, ValueError):
        p = default
    return max(1, min(p, 1000))


def _operand(o: dict, c: np.ndarray, cache: dict) -> np.ndarray:
    kind = o.get("kind")
    if kind not in KINDS:
        raise ValueError(f"Élément inconnu dans les règles : {kind}")
    if kind == "value":
        try:
            return np.full(len(c), float(o.get("value", 0)))
        except (TypeError, ValueError) as exc:
            raise ValueError("Une valeur des règles n'est pas un nombre.") from exc
    key = (kind, _period(o, 14))
    if key in cache:
        return cache[key]
    op_, hi, lo, cl = c[:, 1], c[:, 2], c[:, 3], c[:, 4]
    n = key[1]
    if kind == "close":
        out = cl
    elif kind == "open":
        out = op_
    elif kind == "high":
        out = hi
    elif kind == "low":
        out = lo
    elif kind == "sma":
        out = ind.sma(cl, n)
    elif kind == "ema":
        out = ind.ema(cl, n)
    elif kind == "rsi":
        out = ind.rsi(cl, n)
    elif kind == "atr":
        out = ind.atr(hi, lo, cl, n)
    elif kind in ("macd", "macd_signal"):
        line, sig = ind.macd(cl, 12, 26, 9)
        out = line if kind == "macd" else sig
    elif kind in ("bb_up", "bb_mid", "bb_low"):
        mid, up, dn = ind.bollinger(cl, n, 2.0)
        out = {"bb_up": up, "bb_mid": mid, "bb_low": dn}[kind]
    elif kind == "highest":
        # Plus haut des n bougies PRÉCÉDENTES (la bougie courante n'est pas comptée : cassure possible).
        out = np.r_[np.nan, ind.rolling_max(hi, n)[:-1]]
    else:  # lowest
        out = np.r_[np.nan, ind.rolling_min(lo, n)[:-1]]
    cache[key] = out
    return out


def _condition(cond: dict, c: np.ndarray, cache: dict) -> np.ndarray:
    op = cond.get("op")
    if op not in OPS:
        raise ValueError(f"Comparaison inconnue dans les règles : {op}")
    a = _operand(cond.get("a") or {}, c, cache)
    b = _operand(cond.get("b") or {}, c, cache)
    with np.errstate(invalid="ignore"):
        if op == "gt":
            out = a > b
        elif op == "lt":
            out = a < b
        else:
            pa, pb = np.r_[np.nan, a[:-1]], np.r_[np.nan, b[:-1]]
            out = (pa <= pb) & (a > b) if op == "cross_up" else (pa >= pb) & (a < b)
    return out & ~np.isnan(a) & ~np.isnan(b)


def _all(conds: list, c: np.ndarray, cache: dict) -> np.ndarray | None:
    if not conds:
        return None
    out = np.ones(len(c), dtype=bool)
    for cond in conds:
        out &= _condition(cond, c, cache)
    return out


def _any(conds: list, c: np.ndarray, cache: dict) -> np.ndarray | None:
    if not conds:
        return None
    out = np.zeros(len(c), dtype=bool)
    for cond in conds:
        out |= _condition(cond, c, cache)
    return out


def run_rules(rules: dict, candles: np.ndarray) -> np.ndarray:
    """Transforme les règles en position souhaitée par bougie : 1 achat, -1 vente, 0 hors marché."""
    if not isinstance(rules, dict):
        raise ValueError("Règles de stratégie invalides.")
    groups = {k: list(rules.get(k) or []) for k in ("long", "short", "exit_long", "exit_short")}
    if not groups["long"] and not groups["short"]:
        raise ValueError("Ajoute au moins une condition d'achat ou de vente.")
    if sum(len(g) for g in groups.values()) > MAX_CONDITIONS * 4:
        raise ValueError("Trop de conditions.")
    cache: dict = {}
    n = len(candles)
    zeros = np.zeros(n, dtype=bool)
    long_in = _all(groups["long"], candles, cache)
    short_in = _all(groups["short"], candles, cache)
    long_out = _any(groups["exit_long"], candles, cache)
    short_out = _any(groups["exit_short"], candles, cache)
    long_in = zeros if long_in is None else long_in
    short_in = zeros if short_in is None else short_in
    long_out = zeros if long_out is None else long_out
    short_out = zeros if short_out is None else short_out

    out = np.zeros(n, dtype=np.float64)
    state = 0
    li, si, lo, so = long_in.tolist(), short_in.tolist(), long_out.tolist(), short_out.tolist()
    for i in range(n):
        if li[i] and not si[i]:
            state = 1
        elif si[i] and not li[i]:
            state = -1
        elif state == 1 and lo[i]:
            state = 0
        elif state == -1 and so[i]:
            state = 0
        out[i] = state
    return out
