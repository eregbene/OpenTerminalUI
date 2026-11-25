"""The Moving Average -- "The ONLY 1 Minute Scalping Guide" + "Best Scalping Strategies (part 2)" + "My Top 3" (2026-11-24,
transcripts/frames D:/trading/new_strategy_work). His day, as he describes it, on EURUSD 1M/5M:

  A  BIAS = Tokyo range breakout. Box = the overnight range 00:00-06:00 UTC (his chart 02:00-08:00 UTC+2 on Wed 7 Oct 2026,
     "I start looking for entries at 7 a.m. my time UTC+1"). From 06:00 UTC the first 5M CLOSE outside the box = trade in that
     direction, at the next open. Stop = half the range SIZE from the entry ("28 pips, my stop is 14"), target = 2 x risk.
     Only when the range is small ("we're looking for ranges of 20 to 30 pips", max_range_pips). Anything still open 1 h after
     the New York open is closed.
  B  FIB SCALPS with the bias (1M): an impulse = the move that breaks the previous swing low (sells) by a CLOSE; from its start
     (the high it began at) to its end (the lowest low so far). Once price retraces > 33% of it, a limit at the 0.618 level;
     stop = the impulse start, target = the impulse end (~1:1.6). Pending orders only ("if it doesn't retrace deep enough, it
     won't execute"). Re-measured on every new break.
  C  RSI DIVERGENCE ("secret sauce"): against the bias, price makes a lower low but RSI(14) a higher low, with the FIRST RSI
     low below 30 and the SECOND inside 30-70. It ends the fib scalps in the bias direction; trade_div=True also takes his
     counter trade: market on the first strong candle the other way (close beyond the prior candle's extreme), stop beyond the
     structure low, target 1.5 R.
  Day limit: "after two, three, four trades, I don't want you to trade anymore" (max_trades). No trading after the cutoff.

Prices: FXCM 1M bid bars (data/bars/fxcm/<SYM>_M1.npz) with FXCM's own spread column; buys pay the ask.
"""
from __future__ import annotations

from dataclasses import dataclass
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from .strategy import pip

NY = ZoneInfo("America/New_York")


@dataclass(frozen=True)
class ScalpParams:
    box_from: int = 0  # UTC hour the Tokyo box starts
    box_to: int = 6  # UTC hour it ends = when breakouts are looked for
    max_range_pips: float = 30.0
    min_range_pips: float = 5.0
    range_pct: bool = False  # True: his EURUSD limits as a share of price (30 pips on 1.12 = 0.27 %) for every market
    rr_breakout: float = 2.0
    fib_enter: float = 0.618
    fib_arm: float = 0.33  # retracement needed before the limit is placed
    swing_n: int = 8  # 1M fractal half-width for the swings an impulse must break (his Fib #1 on 7 Oct 2026)
    div_n: int = 3  # 1M fractal half-width for the divergence lows/highs (his 10:00 / 10:18 lows, 7 Oct 2026)
    rsi_n: int = 14
    max_trades: int = 4
    trade_fib: bool = True
    trade_div: bool = False
    div_rr: float = 1.5
    slip_pips: float = 0.2  # per side
    comm_pips: float = 0.0  # round-trip commission in pips (raw-spread broker); FXCM prices are all-in
    debug: bool = False


def load_m1(sym: str, start: str, end: str) -> dict:
    z = np.load(f"D:/Devops/trading/OpenTerminalUI/data/bars/fxcm/{sym}_M1.npz")
    lo, hi = pd.Timestamp(start, tz="UTC").timestamp(), pd.Timestamp(end, tz="UTC").timestamp()
    k = (z["t"] >= lo) & (z["t"] < hi)
    return {"t": z["t"][k].astype(np.int64), "open": z["o"][k], "high": z["h"][k], "low": z["l"][k], "close": z["c"][k], "spr": z["spr"][k]}


def load_m5_icm(sym: str, start: str, end: str) -> dict:
    """ICMarkets M5 bid bars (DB) with the backtest spread model -- for markets with no FXCM 1M file (XAUUSD). With these
    bars the '5M close' test is every bar and exits are checked on 5M highs/lows (coarser; stop first on a tie)."""
    from .backtest import Exec, _spread, load_m5  # noqa: PLC0415
    m = load_m5(sym, start, end)
    ex = Exec()
    m["spr"] = np.array([_spread(sym, int(x), ex) for x in m["t"]])
    m["bar"] = 300
    return m


def load_m5_fxcm(sym: str, start: str, end: str) -> dict:
    """FXCM M5 bid bars 2012+ (data/bars/fxcm/<SYM>_M5.npz) with FXCM's own spread column -- the long untouched set."""
    z = np.load(f"D:/Devops/trading/OpenTerminalUI/data/bars/fxcm/{sym}_M5.npz")
    lo, hi = pd.Timestamp(start, tz="UTC").timestamp(), pd.Timestamp(end, tz="UTC").timestamp()
    k = (z["t"] >= lo) & (z["t"] < hi)
    return {"t": z["t"][k].astype(np.int64), "open": z["o"][k], "high": z["h"][k], "low": z["l"][k], "close": z["c"][k],
            "spr": z["spr"][k], "bar": 300}


def rsi(c: np.ndarray, n: int = 14) -> np.ndarray:
    d = np.diff(c, prepend=c[0])
    up = pd.Series(np.maximum(d, 0)).ewm(alpha=1 / n, adjust=False).mean()
    dn = pd.Series(np.maximum(-d, 0)).ewm(alpha=1 / n, adjust=False).mean()
    return (100 - 100 / (1 + up / dn.replace(0, np.nan))).fillna(50).to_numpy()


def ny_cutoff_utc(day: pd.Timestamp) -> int:
    """1 hour after the New York open (09:30 NY) of that day, as a UTC epoch."""
    t = pd.Timestamp(day.date()).tz_localize(NY) + pd.Timedelta(hours=10, minutes=30)
    return int(t.tz_convert("UTC").timestamp())


def _exit(m: dict, k0: int, d: int, entry: float, stop: float, target: float, t_end: int) -> tuple[int, float, str]:
    """Walk 1M bars from k0 (the fill bar: only exits on later bars unless it opened beyond); stop first on a tie.
    Sells exit on the ask (bid + spread). Returns (exit bar, exit price, why)."""
    t, h, lo, c, s = m["t"], m["high"], m["low"], m["close"], m["spr"]
    for k in range(k0 + 1, len(t)):
        if t[k] >= t_end:
            return k, float(m["open"][k] + (s[k] if d == -1 else 0)), "time"
        hh, ll = (h[k] + s[k], lo[k] + s[k]) if d == -1 else (h[k], lo[k])
        if (ll <= stop) if d == 1 else (hh >= stop):
            return k, stop, "stop"
        if (hh >= target) if d == 1 else (ll <= target):
            return k, target, "target"
    return len(t) - 1, float(c[-1]), "end"


def day_plan(m: dict, day: pd.Timestamp, sym: str, p: ScalpParams) -> list[dict]:
    """All trades of one trading day (UTC date `day`)."""
    t, o, h, lo, c, s = m["t"], m["open"], m["high"], m["low"], m["close"], m["spr"]
    P = pip(sym)
    d0 = int(day.timestamp())
    a, b = int(np.searchsorted(t, d0 + p.box_from * 3600)), int(np.searchsorted(t, d0 + p.box_to * 3600))
    if b - a < 60:
        return []
    top, bot = float(h[a:b].max()), float(lo[a:b].min())
    rng = (top - bot) / P
    if p.range_pct:  # same size relative to price as his EURUSD 5-30 pips at ~1.12
        rel = (top - bot) / ((top + bot) / 2)
        if not (p.min_range_pips * 0.0001 / 1.12 <= rel <= p.max_range_pips * 0.0001 / 1.12):
            return []
    elif not (p.min_range_pips <= rng <= p.max_range_pips):
        return []
    cut = ny_cutoff_utc(day)
    kcut = int(np.searchsorted(t, cut))
    out: list[dict] = []
    cost = (p.comm_pips + 2 * p.slip_pips) * P

    def add(kind, d, k_fill, entry, stop, target):
        ke, px, why = _exit(m, k_fill, d, entry, stop, target, cut)
        risk = (entry - stop) * d
        if risk <= 0:
            return None
        out.append({"sym": sym, "day": day.date().isoformat(), "kind": kind, "dir": d, "t_entry": int(t[k_fill]), "t_exit": int(t[ke]),
                    "entry": entry, "stop": stop, "target": target, "r": ((px - entry) * d - cost) / risk, "why": why,
                    "risk_pips": risk / P})
        return ke

    # A: the first 5M close outside the box after box_to
    bias, kb = 0, None
    for k in range(b, kcut):
        if (t[k] + m.get("bar", 60)) % 300:
            continue  # only 5M closes (the 1M bar that ends a 5M bar; every bar on 5M data)
        if c[k] < bot or c[k] > top:
            bias, kb = (1 if c[k] > top else -1), k
            break
    if not bias or kb + 1 >= kcut:
        return []
    k = kb + 1
    entry = float(o[k] + (s[k] if bias == 1 else 0))  # buys pay the ask
    risk = (top - bot) / 2
    stop, target = entry - bias * risk, entry + bias * p.rr_breakout * risk
    add("A_breakout", bias, k, entry, stop, target)
    k_busy = k  # scalps run ALONGSIDE the breakout trade ("all the while in my main trade"); one scalp at a time
    n_trades = 1
    if not p.trade_fib and not p.trade_div:
        return out

    # B / C on 1M from the breakout on, until the cutoff
    r = rsi(c, p.rsi_n)
    n, nd = p.swing_n, p.div_n
    lows, highs = [], []  # confirmed swing lows / highs (bar index) for the impulses (B)
    dlows, dhighs = [], []  # smaller swings for the divergence (C)
    # the breakout move is itself the first impulse (it broke the box): from the extreme it started at (the last hour before
    # the break, inside the box) to the extreme reached so far -- his first Fib on 7 Oct 2026 is drawn on exactly this move
    seg = slice(max(a, kb - 60), kb + 1)
    imp = {"start": float(h[seg].max() if bias == -1 else lo[seg].min()), "end": float(lo[kb] if bias == -1 else h[kb]), "armed": False}
    last_sw = None  # the swing in the bias direction the next impulse must break (a low for sells)
    used_sw: set = set()
    div_seen = False
    for k in range(kb + 1, kcut):
        j = k - n  # the bar that becomes a confirmed swing at k
        if j > kb and j >= n:
            if lo[j] == lo[j - n:k + 1].min():
                lows.append(j)
            if h[j] == h[j - n:k + 1].max():
                highs.append(j)
        jd = k - nd
        if jd > kb and jd >= nd:
            if lo[jd] == lo[jd - nd:k + 1].min():
                dlows.append(jd)
            if h[jd] == h[jd - nd:k + 1].max():
                dhighs.append(jd)
        sw_bias = lows if bias == -1 else highs  # swings the impulse breaks
        if sw_bias and sw_bias[-1] not in used_sw:
            last_sw = sw_bias[-1]
        # C: divergence against the bias (bullish divergence while the bias is short)
        piv = dlows if bias == -1 else dhighs
        if not div_seen and len(piv) >= 2 and piv[-1] == k - nd:
            p1, p2 = piv[-2], piv[-1]
            if bias == -1 and lo[p2] < lo[p1] and r[p1] < 30 and 30 <= r[p2] <= 70 and r[p2] > r[p1]:
                div_seen = True
            if bias == 1 and h[p2] > h[p1] and r[p1] > 70 and 30 <= r[p2] <= 70 and r[p2] < r[p1]:
                div_seen = True
            if div_seen and p.trade_div and n_trades < p.max_trades and k >= k_busy:
                d = -bias  # counter trade on the first strong candle the other way
                for q in range(k, min(kcut - 1, k + 30)):
                    if (c[q] > h[q - 1]) if d == 1 else (c[q] < lo[q - 1]):
                        e = float(o[q + 1] + (s[q + 1] if d == 1 else 0))
                        st = float(lo[p2] - P) if d == 1 else float(h[p2] + P + s[q])
                        rk = (e - st) * d
                        if rk > 0:
                            k_busy = add("C_divergence", d, q + 1, e, st, e + d * p.div_rr * rk) or k_busy
                            n_trades += 1
                        break
        if div_seen or not p.trade_fib or n_trades >= p.max_trades:
            imp = None if div_seen else imp
            continue  # (while a scalp is open the structure is still read; only new fills wait -- see below)
        # B: impulse = the move that CLOSES beyond the last swing in the bias direction
        if last_sw is not None and ((c[k] < lo[last_sw]) if bias == -1 else (c[k] > h[last_sw])):
            st_k = last_sw + int(np.argmax(h[last_sw:k + 1]) if bias == -1 else np.argmin(lo[last_sw:k + 1]))
            imp = {"start": float(h[st_k] if bias == -1 else lo[st_k]),
                   "end": float(lo[st_k:k + 1].min() if bias == -1 else h[st_k:k + 1].max()), "armed": False}
            used_sw.add(last_sw)  # one impulse per broken swing (bug fix 2026-11-24: it was re-created every bar)
            if p.debug:
                print(f"  {pd.to_datetime(t[k], unit='s'):%H:%M} UTC impulse break of swing {pd.to_datetime(t[last_sw], unit='s'):%H:%M}: start {imp['start']:.5f} end {imp['end']:.5f}")
            last_sw = None
            continue
        if imp is None:
            continue
        if (lo[k] < imp["end"]) if bias == -1 else (h[k] > imp["end"]):  # the move extends: re-measure
            imp["end"], imp["armed"] = float(lo[k] if bias == -1 else h[k]), False
            continue
        size = abs(imp["start"] - imp["end"])
        retr = (h[k] - imp["end"]) if bias == -1 else (imp["end"] - lo[k])
        if not imp["armed"] and retr > p.fib_arm * size:
            imp["armed"] = True  # "I'm not drawing my Fibonacci until price has reached 33%"
        if imp["armed"]:
            lim = imp["end"] + p.fib_enter * size if bias == -1 else imp["end"] - p.fib_enter * size
            hit = (h[k] >= lim) if bias == -1 else (lo[k] + s[k] <= lim)
            if hit and k < k_busy:
                hit = False  # one scalp at a time: the pending order is placed once the open scalp is closed
            if hit:
                if (h[k] + s[k] >= imp["start"]) if bias == -1 else (lo[k] <= imp["start"]):
                    imp = None  # ran straight through the stop in the fill bar: skip (unknowable order)
                    continue
                k_busy = add("B_fib", bias, k, lim, imp["start"], imp["end"]) or k_busy
                n_trades += 1
                imp = None
            elif (h[k] + s[k] >= imp["start"]) if bias == -1 else (lo[k] <= imp["start"]):
                if p.debug:
                    print(f"  {pd.to_datetime(t[k], unit='s'):%H:%M} UTC impulse dead (back past its start {imp['start']:.5f})")
                imp = None  # retraced past the start: the impulse is dead
    return out


def run(sym: str, start: str, end: str, p: ScalpParams = ScalpParams(), source: str = "fxcm_m1") -> list[dict]:
    m = {"fxcm_m1": load_m1, "icm_m5": load_m5_icm, "fxcm_m5": load_m5_fxcm}[source](sym, start, end)
    if not len(m["t"]):
        return []
    out = []
    for day in pd.date_range(pd.Timestamp(start, tz="UTC").normalize(), pd.Timestamp(end, tz="UTC").normalize(), freq="D"):
        if day.dayofweek >= 5:
            continue
        out += day_plan(m, day, sym, p)
    return out
