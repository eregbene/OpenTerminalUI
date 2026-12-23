"""Justin Bennett -- "Fair Value Gap Secrets I Wish I Knew as a Beginner" (EURUSD 1H, 3-14 Nov 2025), coded from the video
2026-11-24 (frames D:/trading/bennett_work/fvg_secrets, transcript D:/Downloads/SMC new/_transcripts). His method:

  structure  1H, closes only: a bullish CHoCH = a close above the highest high of the leg since the last bearish BOS; then
             BOSes up (closes above the last high). bensim.faiz.structure gives exactly these events.
  rule 1     with the trend: buys only after a bullish CHoCH/BOS (sells mirrored).
  rule 2     only FVGs in the leg that TRIGGERED the break ("internal FVGs -- that's not what we want").
  rule 3     discount: the leg = external low (where the breaking move started) -> the high so far; buys only below its 50 %.
  rule 4     one-time use: an FVG that price has already traded into is gone.
  area       the FVGs (1H and 15M, plain 3-candle gaps, third candle closed) inside discount; the window must be narrow --
             "10 maybe 15 pips ... 20-30 pips is problematic" (max_area_pips).
  entry      price in the area, then a LOWER-TIMEFRAME CHoCH (ltf: 900 = 15M, his safer choice; 300 = 5M) -> market at that
             close. "Never blindly buy."
  stop       below the low made in the area (the LTF CHoCH leg's low) - buffer.
  target     the leg's high ("targets become obviously highs like this"); his examples were 3R-5R -> min_rr.
  invalid    a 1H close below the external low (the trend changed) or a new 1H BOS (a new leg = new areas).
Prices: ICMarkets M5 (DB) with costs COST pips round trip; exits on M5, stop first on a tie.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from . import faiz
from .backtest import load_m5, resample
from .strategy import pip

COST = {"EURUSD": 0.9, "GBPUSD": 1.2, "USDJPY": 1.0, "AUDUSD": 1.0, "USDCAD": 1.1, "USDCHF": 1.1, "XAUUSD": 3.0}


@dataclass(frozen=True)
class BfParams:
    swing_n: int = 3  # 1H swings must be pullback-confirmed ("well over three candles pulling back")
    ltf: int = 900
    ltf_n: int = 2
    max_area_pips: float = 15.0
    min_rr: float = 2.0  # this video states no minimum ("at least 3R if not 5R" are results); 2R takes his 12 Nov trade (2.25R)
    stop_buf_pips: float = 1.0
    max_hold_days: int = 10
    debug: bool = False
    zone_tf: str = "h1"  # "h1": the area = his '1h FVG' (15M gaps only refine) | "h1+m15": any 1H or 15M gap


def gaps(b: dict, a: int, z: int, d: int) -> list[tuple[int, float, float]]:
    """Plain 3-candle FVGs formed in bars a..z (the 3rd candle closed by z): (bar, bottom, top), in the trade direction."""
    h, lo = b["high"], b["low"]
    out = []
    for j in range(max(a, 1), min(z, len(h) - 1)):
        if d == 1 and lo[j + 1] > h[j - 1]:
            out.append((j + 1, float(h[j - 1]), float(lo[j + 1])))
        if d == -1 and h[j + 1] < lo[j - 1]:
            out.append((j + 1, float(h[j + 1]), float(lo[j - 1])))
    return out


def run(sym: str, start: str, end: str, p: BfParams = BfParams()) -> list[dict]:
    m5 = load_m5(sym, (pd.Timestamp(start) - pd.Timedelta(days=40)).strftime("%Y-%m-%d"), end)
    if len(m5["t"]) < 3000:
        return []
    P = pip(sym)
    h1, lt = resample(m5, 3600), resample(m5, p.ltf)
    m15 = resample(m5, 900)
    ev = faiz.structure(h1, p.swing_n)
    t0 = pd.Timestamp(start, tz="UTC").timestamp()
    out, busy = [], 0
    for x, e in enumerate(ev):
        d, i = e["d"], e["i"]
        t_brk = int(h1["t"][i]) + 3600
        if t_brk < t0:
            continue
        t_next = int(h1["t"][ev[x + 1]["i"]]) + 3600 if x + 1 < len(ev) else int(m5["t"][-1])  # a new leg replaces this one
        s = e["leg_start"]
        ext = float(h1["low"][s] if d == 1 else h1["high"][s])
        # walk the 1H bars after the break: the leg high keeps extending until the pull-back; areas re-measured each hour
        k1 = i + 1
        done = False
        while k1 < len(h1["t"]) and not done and int(h1["t"][k1]) < t_next:
            top_i = s + int(np.argmax(h1["high"][s:k1]) if d == 1 else np.argmin(h1["low"][s:k1]))
            hi = float(h1["high"][top_i] if d == 1 else h1["low"][top_i])
            mid = (hi + ext) / 2
            if (h1["close"][k1 - 1] < ext) if d == 1 else (h1["close"][k1 - 1] > ext):
                break  # the external low closed through: the trend changed
            # FVGs of the breaking leg (1H + 15M), unfilled so far, inside discount
            zones = [(lo_, hi_) for (_, lo_, hi_) in gaps(h1, s, top_i + 1, d)]
            a15 = int(np.searchsorted(m15["t"], h1["t"][s])); z15 = int(np.searchsorted(m15["t"], h1["t"][top_i] + 3600))
            if p.zone_tf == "h1+m15" or not zones:  # 15M gaps only when the leg left no 1H gap
                zones += [(lo_, hi_) for (_, lo_, hi_) in gaps(m15, a15, z15, d)]
            cut = int(h1["t"][k1])
            seen = m5["t"] < cut
            after = (m5["t"] >= h1["t"][top_i]) & seen
            lo_since = m5["low"][after].min() if after.any() else np.inf
            hi_since = m5["high"][after].max() if after.any() else -np.inf
            zones = [(a, b) for a, b in zones
                     if ((b <= mid) if d == 1 else (a >= mid))  # rule 3
                     and ((lo_since > b) if d == 1 else (hi_since < a))]  # rule 4: not traded into yet (as of now)
            if not zones:
                k1 += 1
                continue
            zone = max(zones, key=lambda z: z[1]) if d == 1 else min(zones, key=lambda z: z[0])  # the first one price meets
            if p.debug:
                print(f"  {pd.to_datetime(cut, unit='s'):%d %H:%M} leg {ext:.5f}->{hi:.5f} mid {mid:.5f} zone {zone[0]:.5f}-{zone[1]:.5f} ({(zone[1]-zone[0])/P:.1f}p) of {len(zones)}")
            if (zone[1] - zone[0]) / P > p.max_area_pips:
                k1 += 1
                continue
            # this hour: did price trade into the area? then wait for the LTF CHoCH inside the next hours of this leg
            a5 = int(np.searchsorted(m5["t"], cut)); b5 = int(np.searchsorted(m5["t"], cut + 3600))
            touch = [q for q in range(a5, min(b5, len(m5["t"]))) if ((m5["low"][q] <= zone[1]) if d == 1 else (m5["high"][q] >= zone[0]))]
            if not touch:
                k1 += 1
                continue
            t_touch = int(m5["t"][touch[0]])
            win = (lt["t"] >= t_touch - 40 * p.ltf) & (lt["t"] < t_next + p.ltf)  # only up to the next 1H break (speed)
            lt_w = {k: v[win] for k, v in lt.items()}
            lev = faiz.structure(lt_w, p.ltf_n)
            ch = [y for y in lev if y["d"] == d and int(lt_w["t"][y["i"]]) + p.ltf > t_touch and int(lt_w["t"][y["i"]]) + p.ltf < t_next]
            if p.debug:
                print(f"    touch {pd.to_datetime(t_touch, unit='s'):%d %H:%M}, LTF CHoCH: {[pd.to_datetime(int(lt_w['t'][y['i']]) + p.ltf, unit='s').strftime('%d %H:%M') for y in ch[:3]]}")
            if not ch:
                break
            pick = None
            for y in ch:
                t_in = int(lt_w["t"][y["i"]]) + p.ltf
                seg = (m5["t"] >= t_touch) & (m5["t"] < t_in)
                if not seg.any():
                    continue
                low_area = float(m5["low"][seg].min() if d == 1 else m5["high"][seg].max())
                if (low_area < ext) if d == 1 else (low_area > ext):
                    break  # took out the external low: the idea is dead
                qi = int(np.searchsorted(m5["t"], t_in))
                if qi >= len(m5["t"]) or t_in < busy:
                    continue
                entry = float(m5["open"][qi])
                stop = low_area - d * p.stop_buf_pips * P
                risk = (entry - stop) * d
                if risk > 0 and (hi - entry) * d >= p.min_rr * risk:
                    pick = (t_in, qi, entry, stop, risk)
                    break
                if p.debug:
                    print(f"    skip CHoCH {pd.to_datetime(t_in, unit='s'):%d %H:%M}: entry {entry:.5f} stop {stop:.5f} RR {(hi - entry) * d / max(risk, 1e-9):.2f}")
            if pick is None:
                break
            t_in, qi, entry, stop, risk = pick
            r, why, kx = None, "time", qi
            for q in range(qi, len(m5["t"])):
                if m5["t"][q] >= t_in + p.max_hold_days * 86400:
                    r, why, kx = (m5["open"][q] - entry) * d / risk, "time", q
                    break
                if (m5["low"][q] <= stop) if d == 1 else (m5["high"][q] >= stop):
                    r, why, kx = -1.0, "stop", q
                    break
                if (m5["high"][q] >= hi) if d == 1 else (m5["low"][q] <= hi):
                    r, why, kx = (hi - entry) * d / risk, "target", q
                    break
            if r is None:
                break
            r -= COST.get(sym, 1.2) * P / risk
            out.append({"sym": sym, "dir": d, "kind": e["kind"], "t_break": t_brk, "t_entry": int(m5["t"][qi]), "t_exit": int(m5["t"][kx]),
                        "entry": entry, "stop": stop, "target": hi, "zone": zone, "r": r, "why": why, "risk_pips": risk / P,
                        "rr": (hi - entry) * d / risk})
            busy = int(m5["t"][kx])
            done = True
    return out
