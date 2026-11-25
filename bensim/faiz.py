"""FAIZ order flow, rebuilt 2026-11-24 from his own words (G:/Faiz SMC Trading Course/_transcripts: Basics 2-4, Trading
Strategies 1-5, ENDGAME 1) and replayed on his 4 example trades (F1-F4, videos 2-5).

  structure  swings = n-candle fractals. Downtrend: lower lows / lower highs. MSB (continuation) = a CLOSE below the
             previous low. MSS (shift up) = after a new low, a CLOSE above "the previous high" = the swing high made
             before that new low (Basics 3). Mirror for uptrends.
  HTF        ENDGAME: "the very first, most important thing": trade only in the direction of the higher-timeframe
             structure (4H for 15M/5M entries, daily for 1H), and only in its DISCOUNT (buys, below 50% of the HTF leg
             that broke structure) / PREMIUM (sells). Option htf = None | "H4" | "D1" | "W1".
  setup      at each MSS/MSB in the trade direction: fib over the move that broke structure (from the swing it started
             at to its extreme so far); the entry is the MOST EXTREME fair value gap / order block inside the discount
             half (video 1-3). OB = the first candle of the imbalance (ENDGAME); small gap (<= small_fvg_atr) -> enter
             at the gap, else at the OB (video 5), entry nudged `entry_buf_pips` toward price for the spread (video 5).
  liquidity  before the touch, price must build liquidity: a swing low (buys) made after the break, between the entry
             and the extreme ("if there's no liquidity you're agreeing to lose", video 2).
  stop       "ob": just beyond the OB (videos 2-3) | "safe": beyond the leg's low wick (video 5 "to be on the safe side").
  target     "the high" = the extreme of the move at the touch (videos 4-5), >= min_rr.
  cancel     an opposite MSS before the touch kills the setup (the idea is gone); a close beyond the leg start too.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from .backtest import load_m5, resample
from .strategy import atr, pip

COST = {"EURUSD": 0.9, "GBPUSD": 1.2, "USDJPY": 1.0, "AUDUSD": 1.0, "USDCAD": 1.1, "USDCHF": 1.1, "XAUUSD": 3.0}
HTF_SEC = {"H4": 14400, "D1": 86400, "W1": 7 * 86400}
BREAK = "close"  # "close" | "wick"
N_PROT = 0  # swing size that moves the protected level (0 = never: protected = where the leg started)


@dataclass(frozen=True)
class FaizParams:
    tf: int = 900  # execution / structure timeframe (videos 2-3: 15M, videos 4-5: 5M)
    n: int = 2  # fractal half-width: a swing high is the highest of n candles each side
    n_prot: int = 0  # swing size that moves the protected HL/LH (0 = off)
    brk: str = "close"  # "close" | "wick": what counts as breaking a level
    htf: str | None = None
    htf_n: int = 2
    stop: str = "ob"
    small_fvg_atr: float = 0.5
    entry_buf_pips: float = 0.3
    min_rr: float = 1.0  # he states no minimum in videos 1-5 (his F2 = 1.39R)
    wait_bars: int = 96  # setup life in execution bars (15M: 24 h)
    max_hold_bars: int = 400
    need_liquidity: bool = True


def swings(b: dict, n: int) -> tuple[list[int], list[int]]:
    """Fractal swing highs / lows (index lists); a swing at k is known only at bar k + n."""
    h, lo = b["high"], b["low"]
    hs = [k for k in range(n, len(h) - n) if h[k] == h[k - n:k + n + 1].max()]
    ls = [k for k in range(n, len(lo) - n) if lo[k] == lo[k - n:k + n + 1].min()]
    return hs, ls


def structure(b: dict, n: int, n_prot: int | None = None, brk: str | None = None) -> list[dict]:
    """Basics 2-4 on CLOSED bars. Events {i, d, kind: 'MSS'|'MSB', leg_start, level}. leg_start = the swing the
    breaking move started from (MSS up: the low before the break; MSB up: the higher low before it)."""
    h, lo, c = b["high"], b["low"], b["close"]
    wick = (BREAK if brk is None else brk) == "wick"  # Faiz: "price broke this level" -- he never asks for a close
    cu, cd = (h, lo) if wick else (c, c)  # what must go beyond the level: up-break / down-break
    hs, ls = swings(b, n)
    known_h = {k + n: k for k in hs}  # bar at which the swing becomes known -> swing bar
    known_l = {k + n: k for k in ls}
    hs_set, ls_set = set(hs), set(ls)
    np_ = N_PROT if n_prot is None else n_prot
    phs, pls = swings(b, np_) if np_ else ([], [])  # bigger swings: the HL / LH that moves the protected level
    d, prot, ev = 0, None, []
    first_h = first_l = None  # before any trend: the latest swings
    for i in range(len(c)):
        if d == 0:
            if i in known_h:
                first_h = known_h[i]
            if i in known_l:
                first_l = known_l[i]
            if first_h is not None and cu[i] > h[first_h]:
                d, prot = 1, first_h + int(np.argmin(lo[first_h:i + 1]))
                ev.append({"i": i, "d": 1, "kind": "MSB", "leg_start": prot, "level": float(h[first_h])})
            elif first_l is not None and cd[i] < lo[first_l]:
                d, prot = -1, first_l + int(np.argmax(h[first_l:i + 1]))
                ev.append({"i": i, "d": -1, "kind": "MSB", "leg_start": prot, "level": float(lo[first_l])})
            continue
        if d == 1:
            # "the low that was created before the new high" (Basics 3): every new high moves the protected low up to
            # the last CONFIRMED swing low before that high (known by bar i)
            top = prot + int(np.argmax(h[prot:i]))
            cand = [k for k in pls if prot < k < top and k + np_ <= i]
            if cand:
                prot = cand[-1]
                top = prot + int(np.argmax(h[prot:i]))
            if top in hs_set and top + n < i and cu[i] > h[top]:
                start = top + int(np.argmin(lo[top:i + 1]))  # "the low that was created before the new high"
                ev.append({"i": i, "d": 1, "kind": "MSB", "leg_start": int(start), "level": float(h[top])})
                prot = int(start)
            elif cd[i] < lo[prot]:  # MSS = a close below that protected low; pull-back lows above it are internal
                start = prot + int(np.argmax(h[prot:i + 1]))
                ev.append({"i": i, "d": -1, "kind": "MSS", "leg_start": int(start), "level": float(lo[prot])})
                d, prot = -1, int(start)
        else:
            bot = prot + int(np.argmin(lo[prot:i]))
            cand = [k for k in phs if prot < k < bot and k + np_ <= i]  # "the previous lower high" before the new low
            if cand:
                prot = cand[-1]
                bot = prot + int(np.argmin(lo[prot:i]))
            if bot in ls_set and bot + n < i and cd[i] < lo[bot]:
                start = bot + int(np.argmax(h[bot:i + 1]))
                ev.append({"i": i, "d": -1, "kind": "MSB", "leg_start": int(start), "level": float(lo[bot])})
                prot = int(start)
            elif cu[i] > h[prot]:
                start = prot + int(np.argmin(lo[prot:i + 1]))
                ev.append({"i": i, "d": 1, "kind": "MSS", "leg_start": int(start), "level": float(h[prot])})
                d, prot = 1, int(start)
    return ev


def htf_ok(hb: dict, n: int, t: int, d: int, price: float) -> bool:
    """ENDGAME: HTF structure trend == d and price in its discount (buys) / premium (sells) of the leg that broke it.
    hb = HTF bars; only bars closed by time t count."""
    k = int(np.searchsorted(hb["t"] + (hb["t"][1] - hb["t"][0]), t, side="right"))
    if k < 10:
        return False
    sub = {x: v[:k] for x, v in hb.items()}
    ev = structure(sub, n)
    if not ev or ev[-1]["d"] != d:
        return False
    e = ev[-1]
    a, z = e["leg_start"], e["i"]
    lo_, hi_ = float(sub["low"][a:k].min()), float(sub["high"][a:k].max())
    mid = (lo_ + hi_) / 2
    return price <= mid if d == 1 else price >= mid


def setup(b: dict, e: dict, k_now: int, p: FaizParams, sym: str) -> dict | None:
    """The order for break event e, using bars up to k_now (inclusive): {entry, stop, ob, far, start} or None."""
    o, h, lo, c = b["open"], b["high"], b["low"], b["close"]
    d, s, i = e["d"], e["leg_start"], e["i"]
    ext = float(h[s:k_now + 1].max() if d == 1 else lo[s:k_now + 1].min())
    base = float(lo[s] if d == 1 else h[s])
    mid = (ext + base) / 2
    a = atr(b)[i]
    best = None  # most extreme gap inside the discount half: lowest for buys
    for j in range(s + 1, min(i, k_now)):
        g_lo, g_hi = (h[j - 1], lo[j + 1]) if d == 1 else (h[j + 1], lo[j - 1])
        if g_hi <= g_lo:
            continue
        near = g_hi if d == 1 else g_lo
        if (near > mid) if d == 1 else (near < mid):
            continue  # not in discount / premium
        if j + 2 <= k_now and ((lo[j + 2:k_now + 1].min() <= g_lo) if d == 1 else (h[j + 2:k_now + 1].max() >= g_hi)):
            continue  # gap already filled: "there's no imbalance here, it's all filled"
        if best is None or ((g_lo < best[1]) if d == 1 else (g_hi > best[2])):
            best = (j, g_lo, g_hi)
    if best is None:
        return None
    j, g_lo, g_hi = best
    ob = j - 1  # "the very first candle is your order block"
    small = (g_hi - g_lo) <= p.small_fvg_atr * a
    if small:
        entry = g_hi if d == 1 else g_lo  # enter at the imbalance (video 5)
    else:
        entry = float(h[ob] if d == 1 else lo[ob])  # top of the OB for buys
    entry += d * p.entry_buf_pips * pip(sym)  # "a little shy above the actual entry point" for the spread
    if p.stop == "ob":
        st = float(lo[ob] if d == 1 else h[ob])
    else:
        st = base
    stop = st - d * 0.5 * pip(sym)
    if (entry - stop) * d < 2 * pip(sym):
        return None
    return {"entry": float(entry), "stop": float(stop), "start": s, "base": base}


def run(sym: str, start: str, end: str, p: FaizParams = FaizParams()) -> list[dict]:
    m5 = load_m5(sym, (pd.Timestamp(start) - pd.Timedelta(days=60 if p.htf != "W1" else 400)).strftime("%Y-%m-%d"), end)
    if len(m5["t"]) < 2000:
        return []
    b = resample(m5, p.tf)
    hb = resample(m5, HTF_SEC[p.htf]) if p.htf else None
    ev = structure(b, p.n, p.n_prot, p.brk)
    highs_, lows = swings(b, 2)
    t0 = pd.Timestamp(start, tz="UTC").timestamp()
    h, lo, c, o = b["high"], b["low"], b["close"], b["open"]
    out, busy = [], 0
    for x, e in enumerate(ev):
        i, d = e["i"], e["d"]
        if b["t"][i] < t0 or i < busy:
            continue
        nxt_opp = next((y["i"] for y in ev[x + 1:] if y["d"] == -d), len(c))  # opposite break kills the idea
        s = setup(b, e, i, p, sym)
        if s is None:
            continue
        fill = None
        for k in range(i + 1, min(len(c), i + 1 + p.wait_bars, nxt_opp + 1)):
            s = setup(b, e, k - 1, p, sym) or s  # the move may extend before the pull-back (fib "to the top")
            if (c[k - 1] < s["base"]) if d == 1 else (c[k - 1] > s["base"]):
                break  # closed beyond the leg start
            if (lo[k] <= s["entry"]) if d == 1 else (h[k] >= s["entry"]):
                fill = k
                break
        if fill is None or fill >= nxt_opp:
            continue
        target = float(h[i:fill].max() if d == 1 else lo[i:fill].min())  # "targeting the high"
        risk = (s["entry"] - s["stop"]) * d
        if (target - s["entry"]) * d < p.min_rr * risk:
            continue
        if p.need_liquidity:  # a swing (stop pool) formed after the break, between entry and the extreme
            pool = lows if d == 1 else highs_
            if not any(i < q and q + 2 < fill and min(s["entry"], target) < (lo[q] if d == 1 else h[q]) < max(s["entry"], target) for q in pool):
                continue
        if p.htf and not htf_ok(hb, p.htf_n, int(b["t"][fill]), d, s["entry"]):
            continue
        r, why, kx = None, "time", min(len(c) - 1, fill + p.max_hold_bars)
        for k in range(fill if (o[fill] - s["entry"]) * d < 0 else fill + 1, kx + 1):  # fill bar: only if it opened beyond
            if (lo[k] <= s["stop"]) if d == 1 else (h[k] >= s["stop"]):
                r, why, kx = -1.0, "stop", k
                break
            if (h[k] >= target) if d == 1 else (lo[k] <= target):
                r, why, kx = (target - s["entry"]) * d / risk, "target", k
                break
        if r is None:
            r = (c[kx] - s["entry"]) * d / risk
        r -= COST.get(sym, 1.2) * pip(sym) / risk
        out.append({"sym": sym, "dir": d, "kind": e["kind"], "t_signal": int(b["t"][i]), "t_entry": int(b["t"][fill]),
                    "t_exit": int(b["t"][kx]), "entry": s["entry"], "sl": s["stop"], "tp": target, "r": r, "why": why,
                    "risk_pips": risk / pip(sym)})
        busy = kx
    return out
