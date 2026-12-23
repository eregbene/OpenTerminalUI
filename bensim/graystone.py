"""Jason Graystone -- "The Best Trading Setups That Are Easy To Find" (EURCAD, 27 Oct 2026; transcript + frames in
D:/trading/new_strategy_work). He shows ONE setup and does not trade it; his checklist, as he says it:

  1 daily   a strong move "off a cliff" + RSI(14) at an EXTREME -- his limits 20 / 80 ("we're oversold at 19")
  2 daily   price at a MAJOR previous structure level "looking left" (an older daily swing low for buys / high for sells)
  3 daily   room to move: target just BELOW the next significant structure level above ("I don't want any stuff in the way")
  4 4H      entry = THREE BAR REVERSAL: bar 1 pushes down, bar 2 = the rejection / low test, bar 3 closes higher than the
            bar before it; enter at the next bar's open. (Aggressive alternative: the close of the rejection bar itself.)
  5 stop    below the low of the reversal (the rejection bar)
Candles: TradingView New York 17:00 boundaries (his 4H candle at 09:00 UTC on 27 Oct 2026) -> bensim.candles mode "ny".
Prices: FXCM 1M bid; EURCAD built as EURUSD x USDCAD.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from . import candles
from .scalp_ma import load_m1, load_m5_fxcm, rsi
from .strategy import atr, pip


@dataclass(frozen=True)
class GsParams:
    rsi_lo: float = 20.0
    rsi_hi: float = 80.0
    rsi_days: int = 3  # the extreme reading within the last N closed daily bars
    swing_n: int = 5  # daily fractal half-width for "structure looking left"
    min_age: int = 20  # the level must be at least N days old
    near_atr: float = 0.5  # price within N x ATR(D1) of that level
    target_buffer_atr: float = 0.1  # target "just below" the next level
    min_rr: float = 1.5
    entry: str = "3bar"  # "3bar" | "pin" (aggressive: the close of the rejection bar)
    stop_buffer_pips: float = 2.0
    wait_bars: int = 12  # 4H bars after the RSI extreme to find the entry
    max_hold_days: int = 10
    slip_pips: float = 0.2


def load(sym: str, start: str, end: str, source: str = "fxcm_m1") -> dict:
    f = load_m1 if source == "fxcm_m1" else load_m5_fxcm
    if sym != "EURCAD":
        return f(sym, start, end)
    a, b = f("EURUSD", start, end), f("USDCAD", start, end)
    t = np.intersect1d(a["t"], b["t"])
    ia, ib = np.searchsorted(a["t"], t), np.searchsorted(b["t"], t)
    out = {"t": t}
    for k in ("open", "high", "low", "close"):
        out[k] = a[k][ia] * b[k][ib]  # synthetic cross (high*high / low*low: a slight over-range, fine for structure)
    out["spr"] = a["spr"][ia] * b["close"][ib] + b["spr"][ib] * a["close"][ia]
    return out


def run(sym: str, start: str, end: str, p: GsParams = GsParams(), warm_days: int = 400, source: str = "fxcm_m1") -> list[dict]:
    m = load(sym, (pd.Timestamp(start) - pd.Timedelta(days=warm_days)).strftime("%Y-%m-%d"), end, source)
    if len(m["t"]) < 10000:
        return []
    P = pip(sym)
    d1 = candles.bars(m, 86400, "ny")
    h4 = candles.bars(m, 14400, "ny")
    r1 = rsi(d1["close"], 14)
    a1 = atr(d1)
    n = p.swing_n
    sl = [k for k in range(n, len(d1["t"]) - n) if d1["low"][k] == d1["low"][k - n:k + n + 1].min()]
    sh = [k for k in range(n, len(d1["t"]) - n) if d1["high"][k] == d1["high"][k - n:k + n + 1].max()]
    t0 = pd.Timestamp(start, tz="UTC").timestamp()
    o4, hi4, lo4, c4, t4 = h4["open"], h4["high"], h4["low"], h4["close"], h4["t"]
    dkey = candles.bar_key(t4, 86400, "ny")  # the NY trading day each 4H bar belongs to
    lo_sofar = pd.Series(lo4).groupby(dkey).cummin().to_numpy()  # today's low / high up to each 4H bar (no look-ahead)
    hi_sofar = pd.Series(hi4).groupby(dkey).cummax().to_numpy()
    out, busy = [], 0
    for k in range(3, len(t4) - 1):
        t_cl = int(t4[k]) + 14400  # this 4H bar has just closed
        if t_cl < t0 or t_cl < busy:
            continue
        j = int(np.searchsorted(d1["t"], dkey[k]))  # today's (still forming) daily bar
        if j < 30 or j >= len(d1["t"]):
            continue
        # 1: LIVE daily RSI -- yesterday's closes + the current price as today's close (what he sees on his chart)
        rl = rsi(np.r_[d1["close"][max(0, j - 300):j], c4[k]], 14)[-1]
        today_lo, today_hi = float(lo_sofar[k]), float(hi_sofar[k])
        for d in (1, -1):
            if not ((rl <= p.rsi_lo) if d == 1 else (rl >= p.rsi_hi)):
                continue
            # 4: the 4H entry pattern completes on this bar
            if p.entry == "3bar":
                b1, b2 = k - 2, k - 1
                ok = ((c4[b1] < o4[b1] and lo4[b2] <= lo4[b1] and c4[k] > c4[b2] and c4[k] > o4[k]) if d == 1 else
                      (c4[b1] > o4[b1] and hi4[b2] >= hi4[b1] and c4[k] < c4[b2] and c4[k] < o4[k]))
                piv = b2
            else:
                rng = hi4[k] - lo4[k]
                ok = rng > 0 and ((min(o4[k], c4[k]) - lo4[k]) >= 0.5 * rng if d == 1 else (hi4[k] - max(o4[k], c4[k])) >= 0.5 * rng)
                piv = k
            if not ok:
                continue
            # 2: today's extreme near an older daily swing level (swings confirmed before today)
            px = today_lo if d == 1 else today_hi
            lv = [d1["low"][q] if d == 1 else d1["high"][q] for q in (sl if d == 1 else sh) if q + n <= j - 1 and j - q >= p.min_age]
            if not any(abs(px - x) <= p.near_atr * a1[j - 1] for x in lv):
                continue
            # 3: room -- target just before the next structure level in the trade direction
            # any older structure in the way counts -- old lows above price act as resistance ("looking left", his
            # yellow zone 1.58-1.59 on EURCAD); the nearest one is where the target sits just before
            nxt = [d1["high"][q] for q in sh if q + n <= j - 1] + [d1["low"][q] for q in sl if q + n <= j - 1]
            nxt = [x for x in nxt if ((x > c4[k]) if d == 1 else (x < c4[k]))]
            if not nxt:
                continue
            target = (min(nxt) - p.target_buffer_atr * a1[j - 1]) if d == 1 else (max(nxt) + p.target_buffer_atr * a1[j - 1])
            i = int(np.searchsorted(m["t"], t_cl))
            if i >= len(m["t"]):
                continue
            entry = float(m["open"][i] + (m["spr"][i] if d == 1 else 0))
            stop = float((lo4[piv] - p.stop_buffer_pips * P) if d == 1 else (hi4[piv] + p.stop_buffer_pips * P + m["spr"][i]))
            risk = (entry - stop) * d
            if risk <= 0 or (target - entry) * d < p.min_rr * risk:
                continue
            r, why, kx = None, "time", None
            end_t = t_cl + p.max_hold_days * 86400
            for q in range(i + 1, len(m["t"])):
                if m["t"][q] >= end_t:
                    r, why, kx = (m["open"][q] + (m["spr"][q] if d == -1 else 0) - entry) * d / risk, "time", q
                    break
                hh, ll = (m["high"][q] + m["spr"][q], m["low"][q] + m["spr"][q]) if d == -1 else (m["high"][q], m["low"][q])
                if (ll <= stop) if d == 1 else (hh >= stop):
                    r, why, kx = -1.0, "stop", q
                    break
                if (hh >= target) if d == 1 else (ll <= target):
                    r, why, kx = (target - entry) * d / risk, "target", q
                    break
            if r is None:
                continue
            r -= 2 * p.slip_pips * P / risk
            out.append({"sym": sym, "dir": d, "day": pd.to_datetime(dkey[k], unit="s").date().isoformat(), "rsi": round(float(rl), 1),
                        "t_entry": int(m["t"][i]), "t_exit": int(m["t"][kx]), "entry": entry, "stop": stop, "target": target,
                        "r": r, "why": why, "risk_pips": risk / P, "rr": (target - entry) * d / risk})
            busy = int(m["t"][kx])
            break
    return out
