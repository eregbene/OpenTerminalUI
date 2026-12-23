"""STRUCTURE FLOW (sflow) -- JeaFx "Master Market Structure in 68 Minutes", rules in docs/jeafx_market_structure.md.

    python -m bensim.sflow --start 2026-07-19 --end 2026-10-18          # 3-month test, 7 pairs, (H1,M5) + (H4,M15)

Structure (closed HTF bars): a BOS needs a CLOSE beyond the level. Up: the level to beat is the impulse high, valid only
once confirmed (k bars without a higher high AND a pull-back of >= 1 ATR = a real correction, not internal); the protected low = the lowest low between the
broken level and the BOS close. A close under the protected low flips to down (no confirmation needed). A wick
beyond a confirmed level without a close = sweep, the level stays. Each BOS gives ONE zone: the base candle of the
impulse (last opposite candle at or up to 3 bars before the protected swing), box = swing extreme .. that candle's far side,
valid only if no wick traded back into it from 2 bars after the zone candle up to the BOS (open imbalance).

Entries (fills/exits on M5 bid data with spread, stop first on ties, commission + slippage as backtest.Exec):
  A  limit at the zone's near edge, stop = protected swing -/+ 0.1 ATR, target = the impulse extreme at fill (>= 1R)
  B  zone tapped -> first LTF BOS in the trade direction within 24 HTF bars -> limit at that LTF zone, same stop
     (beyond the HTF zone) and target as A
  C  sell-to-buy: HTF up, LTF BOS down above the HTF demand -> sell at the LTF supply, stop above it, target = the
     HTF demand's near edge (>= 1.5R); mirror in HTF down
  D  (2026-10-19, user idea, frozen before testing) at the BOS close, market AGAINST the break, target = the zone's
     near edge, stop = beyond the impulse extreme + 0.1 ATR, >= 1R, closed after 5 days
Placebo (= "R", the zone-failure trade, frozen 2026-10-19): every A/B fill replayed opposite, same distances.
--source fxcm: FXCM M5 2012+ (data/bars/fxcm), FXCM's own spread, no commission -- the untouched-data check.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor

import numpy as np
import pandas as pd

from . import fxcm_history as fxcm
from .backtest import CURRENCIES, Exec, load_m5, resample
from .strategy import pip
from .phantom import _cost_r, _sim
from .strategy import atr
from .backtest import _spread

SYMBOLS = ["EURUSD", "GBPUSD", "USDJPY", "AUDUSD", "USDCHF", "USDCAD", "XAUUSD"]
PAIRS = {"H1/M5": (3600, 300), "H4/M15": (14400, 900), "M15/M5": (900, 300),  # M15/M5 = his NZDJPY 15M + 5M confirm
         "H12/H1": (43200, 3600), "D1/H4": (86400, 14400), "W1/D1": (604800, 86400), "MN/W1": (2678400, 604800)}
W1, MN = 604800, 2678400  # weekly bars start Monday 00:00 UTC; monthly = calendar months (t = month start, length <= 31 d)


def _res(m5: dict, sec: int) -> dict:
    """resample() for fixed buckets; calendar weeks (Monday 00:00 UTC) and calendar months for W1 / MN. A bar's close
    time is taken as t + sec everywhere in this module -- for months that is at or AFTER the real month end (never early)."""
    if sec != MN:
        return resample(m5, sec)  # W1 included: bensim.candles (Monday 00:00 UTC or Sunday 17:00 New York)
    from . import candles  # noqa: PLC0415
    tt = m5["t"] + (candles.ny_offset(m5["t"]) + 7 * 3600 if candles.MODE == "ny" else 0)  # NY trading time
    key = pd.to_datetime(tt, unit="s").to_period("M").to_timestamp().astype("int64").to_numpy() // 10**9
    df = pd.DataFrame({"k": key, "o": m5["open"], "h": m5["high"], "l": m5["low"], "c": m5["close"]})
    g = df.groupby("k", sort=True).agg(o=("o", "first"), h=("h", "max"), l=("l", "min"), c=("c", "last"))
    return {"t": g.index.to_numpy().astype(np.int64), "open": g.o.to_numpy(), "high": g.h.to_numpy(), "low": g.l.to_numpy(), "close": g.c.to_numpy()}
K = 3  # bars without a new extreme that confirm an impulse high/low
PULLBACK_ATR = 1.0  # ...and the pull-back must be this many ATR: smaller dips are internal structure (his 33:00 mistake)
RETRACE = 0.0  # ...and at least this fraction of the leg (protected swing -> extreme): his corrections are ~1/3 of the
#              impulse (AUDJPY 28:10); a smaller dip is internal structure (33:00-38:50). 0 = off (old behaviour)
WAIT_DAYS, HOLD_DAYS, B_WINDOW = 5, 10, 24
ZONE_ORIGIN = "extreme"  # "extreme" (old: zone at the extreme since the broken level) | "impulse" (last swing before the break)
ZONE_LIFE = "next_bos"  # "next_bos" (old: a zone dies at the next HTF BOS) | "touch" (his NZDJPY 7 May 2025 long: the zone
#                        lives until price trades into it or CLOSES through its far side, up to WAIT_DAYS)
PROTECT = "lowest"  # "lowest" (old: lowest low since the broken level) | "impulse" (where the breaking push started)
MIN_BREAKS = 1  # 2 = trade a zone only on the 2nd+ break in the same direction ("clearly mapped ... impulse correction impulse", 48:43)
CONSOL_STOP = False  # True: pending zones die when the HTF enters "no man's land" (wicks both sides, 30:10)


def structure(b: dict, k: int | None = None, state: list | None = None) -> list[dict]:
    """BOS events on closed bars: i (BOS bar), d, origin (protected swing bar), zone (top, bot) or None.
    state (optional list): filled with (phase, consol) after every bar's close -- consol = both live levels only WICKED
    since the last BOS (his "no man's land", 29:20-30:40); phase 0 before the first BOS."""
    k = K if k is None else k
    h, lo, c, o = b["high"], b["low"], b["close"], b["open"]
    n = len(c)
    if n < 25:
        return []
    up_i, dn_i = int(np.argmax(h[:20])), int(np.argmin(lo[:20]))  # range before any trend: both levels live
    d, up_ok, dn_ok, ev = 0, True, True, []
    sw_up = sw_dn = False
    if state is not None:
        state.extend([(0, False)] * 20)
    av = atr(b)
    for i in range(20, n):  # a level is confirmed only after a REAL pull-back: k bars and >= PULLBACK_ATR x ATR away
        if d == 1 and not up_ok and i - up_i > k and h[up_i] - lo[up_i:i + 1].min() >= max(
                PULLBACK_ATR * av[i], RETRACE * (h[up_i] - lo[dn_i])):
            up_ok = True
        if d == -1 and not dn_ok and i - dn_i > k and h[dn_i:i + 1].max() - lo[dn_i] >= max(
                PULLBACK_ATR * av[i], RETRACE * (h[up_i] - lo[dn_i])):
            dn_ok = True
        bull = up_ok and c[i] > h[up_i]
        bear = dn_ok and c[i] < lo[dn_i]
        if bull or bear:
            nd = 1 if bull else -1
            a = up_i if bull else dn_i
            origin = a + int(np.argmin(lo[a:i + 1]) if bull else np.argmax(h[a:i + 1]))
            if PROTECT == "impulse":  # 37:20-37:44: the level that must hold is where the impulse that BROKE started
                # (last 5-candle swing before the break), not the lowest point since the broken level (AUDJPY 28 May
                # 92.742 vs 27 May 92.133 -> his 3 Jun / 5 Jun breaks, 2026-11-24 check)
                sw = [j for j in range(origin, i) if (lo[j] <= lo[max(0, j - 5):min(i, j + 6)].min() if bull
                                                      else h[j] >= h[max(0, j - 5):min(i, j + 6)].max())]
                origin = sw[-1] if sw else origin
            ext = origin + int(np.argmax(h[origin:i + 1]) if bull else np.argmin(lo[origin:i + 1]))
            zo = origin
            if ZONE_ORIGIN == "jea":  # 2026-11-24 re-check (46:27, 48:32, 62:07): zone = "the last candle before an
                # impulse" anywhere in the leg, kept only while its imbalance is open; take the deepest one still open
                zj = _zone_jea(b, origin, i, nd)
                ev.append({"i": i, "d": nd, "origin": origin, "zone": zj[0] if zj else None, "zone_origin": zj[1] if zj else origin,
                           "leg": zj[2] if zj else origin, "level_i": a})  # level_i = the swing whose level was closed through  # stop goes beyond the leg's swing (49:01 "above those highs")
                d = nd
                if bull:
                    dn_i, up_i, dn_ok, up_ok = origin, ext, True, i - ext > k
                else:
                    up_i, dn_i, up_ok, dn_ok = origin, ext, True, i - ext > k
                sw_up = sw_dn = False
                if state is not None:
                    state.append((d, False))
                continue
            if ZONE_ORIGIN == "impulse":  # his NZDJPY 6 May 2025 short: the zone is the base of the impulse that BROKE,
                # i.e. the last 3-candle swing (high for a sell) before the break -- not the extreme since the broken level
                sw = [j for j in range(max(origin, 1), i - 1)
                      if ((h[j] > h[j - 1] and h[j] > h[j + 1]) if nd == -1 else (lo[j] < lo[j - 1] and lo[j] < lo[j + 1]))]
                zo = sw[-1] if sw else origin
            ev.append({"i": i, "d": nd, "origin": origin, "zone": _zone(b, zo, i, nd), "zone_origin": zo})
            d = nd
            if bull:
                dn_i, up_i, dn_ok, up_ok = origin, ext, True, i - ext > k
            else:
                up_i, dn_i, up_ok, dn_ok = origin, ext, True, i - ext > k
            sw_up = sw_dn = False
            if state is not None:
                state.append((d, False))
            continue
        if up_ok and h[i] > h[up_i]:
            sw_up = True  # wick through, no close
        if dn_ok and lo[i] < lo[dn_i]:
            sw_dn = True
        if d == 1 and not up_ok and h[i] > h[up_i]:
            up_i = i  # impulse still running: the level follows it until confirmed
        if d == -1 and not dn_ok and lo[i] < lo[dn_i]:
            dn_i = i
        if state is not None:
            state.append((d, sw_up and sw_dn))
    return ev


def _zone(b: dict, origin: int, i: int, d: int) -> tuple[float, float] | None:
    h, lo, c, o = b["high"], b["low"], b["close"], b["open"]
    # the base: last opposite candle AT or BEFORE the swing (never a candle of the impulse itself -- his 46:40 / 48:20)
    opp = [j for j in range(max(0, origin - 3), origin + 1) if (c[j] < o[j] if d == 1 else c[j] > o[j])]
    z = opp[-1] if opp else origin
    if d == 1:
        top, bot = h[z], lo[origin]
        clean = origin + 2 <= i and bool(np.all(lo[origin + 2:i + 1] > top))
    else:
        top, bot = h[origin], lo[z]
        clean = origin + 2 <= i and bool(np.all(h[origin + 2:i + 1] < bot))
    return (top, bot) if clean and top > bot else None


def _zone_jea(b: dict, origin: int, i: int, d: int) -> tuple[tuple[float, float], int] | None:
    """His zone: a candle against the trend followed by a with-trend candle (the last candle before a push), between the
    protected swing (up to 3 bars before it) and the BOS bar. Box = that candle's wick-to-wick range (46:40), valid only
    if no candle from 2 bars later up to the BOS traded back into it (imbalance open, 47:05-48:32). Of the valid ones,
    the deepest (closest to the swing: 'the lowest possible one', 62:07)."""
    h, lo, c, o = b["high"], b["low"], b["close"], b["open"]
    # the leg = the push that BROKE structure (46:49 "last candle before an impulse ... that broke structure"): it starts
    # at the last 3-bar swing (high for a sell, low for a buy) before the BOS bar, not at the far protected swing
    # swing = the extreme of 5 candles each side (a 3-candle pivot picked 1-pip wiggles: NZDJPY 5 May 19:15 instead of
    # his 16:45 lower high, 2026-11-24 side-by-side check)
    m = 5
    piv = [j for j in range(max(origin, 1), i)
           if (h[j] >= h[max(0, j - m):min(i, j + m + 1)].max() if d == -1 else lo[j] <= lo[max(0, j - m):min(i, j + m + 1)].min())]
    leg = piv[-1] if piv else origin
    best = None
    for j in range(max(1, leg - 3), i - 1):
        opp = c[j] < o[j] if d == 1 else c[j] > o[j]
        push = c[j + 1] > o[j + 1] if d == 1 else c[j + 1] < o[j + 1]
        if not (opp and push):
            continue
        # imbalance: candles AFTER the push (from j+3; the push candles themselves may overlap, his 46:40 box) never
        # traded back into the zone candle
        open_gap = bool(np.all(lo[j + 3:i + 1] > h[j])) if d == 1 else bool(np.all(h[j + 3:i + 1] < lo[j]))
        if not open_gap:
            continue
        if best is None or (h[j] < h[best] if d == 1 else lo[j] > lo[best]):
            best = j
    return ((float(h[best]), float(lo[best])), best, leg) if best is not None else None


def _fill(m5: dict, sym: str, ex: Exec, a: int, z: int, d: int, limit: float, kill: float) -> int | None:
    for j in range(a, min(z, len(m5["t"]))):
        s = _spread(sym, int(m5["t"][j]), ex)
        if (m5["low"][j] + s <= limit) if d == 1 else (m5["high"][j] >= limit):
            return j
        if (m5["close"][j] < kill) if d == 1 else (m5["close"][j] > kill):
            return None
    return None


def _trade(sym, m5, ex, kind, d, k, entry, stop, target, min_rr, t_from, hold=HOLD_DAYS) -> list[dict]:
    risk = (entry - stop) * d
    # 2026-11-24 manual check: entry B could sit ON the HTF stop (0.01-pip risk -> +107R / -79R fake trades); no broker
    # takes a < 3 pip stop, so those are not trades
    if risk < 3 * pip(sym) or (target - entry) * d < min_rr * risk:
        return []
    out = []
    for side, tag in ((d, kind), (-d, kind + "_placebo")):
        if tag in ("C_placebo", "D_placebo"):
            continue
        st, tg = entry - side * risk, entry + side * abs(target - entry)
        r = _sim(sym, m5, k, side, entry, st, ex, hold, target=tg)
        out.append({"symbol": sym, "kind": tag, "dir": side, "fill_t": int(m5["t"][k]), "rr": abs(target - entry) / risk,
                    "r": r["r"] - _cost_r(sym, entry, risk, ex), "how": r["how"], "from": t_from,
                    "entry": entry, "stop": st, "target": tg, "cost_r": _cost_r(sym, entry, risk, ex), "exit_t": r["exit_t"]})
    return out


def run(args: tuple) -> list[dict]:
    sym, pair, start, end, source = args[:5]
    if len(args) > 5:  # (zone_origin, zone_life, consol_stop[, k, min_breaks]): Windows workers don't inherit globals
        global ZONE_ORIGIN, ZONE_LIFE, CONSOL_STOP, K, MIN_BREAKS, PULLBACK_ATR, PROTECT
        ZONE_ORIGIN, ZONE_LIFE, CONSOL_STOP = args[5][:3]
        if len(args[5]) > 3:
            K, MIN_BREAKS = args[5][3:5]
        if len(args[5]) > 5:
            PULLBACK_ATR, PROTECT = args[5][5:7]
    hs, ls = PAIRS[pair]
    t0 = int(pd.Timestamp(start, tz="UTC").timestamp())
    if source == "fxcm":  # FXCM retail bid M5 2012+: its own median spread, no commission (FXCM prices are all-in)
        z = fxcm.load(sym, "M5")
        keep = (z["t"] >= t0 - 60 * 86400) & (z["t"] < int(pd.Timestamp(end, tz="UTC").timestamp()))
        m5 = {k: v[keep] for k, v in z.items()}
        ex = Exec(raw_spread_pips={sym: float(np.median(m5["spr"])) / pip(sym)}, commission_per_lot_rt=0.0)
        CURRENCIES.setdefault(sym, (sym[:3], sym[3:]))  # ponytail: non-USD-quote crosses use 1/price in _cost_r (commission is 0 here, so only slippage)
    else:
        ex = Exec()
        m5 = load_m5(sym, (pd.Timestamp(start) - pd.Timedelta(days=60)).strftime("%Y-%m-%d"), end)
    hb, lb = _res(m5, hs), _res(m5, ls)
    wait_s = max(WAIT_DAYS * 86400, 10 * hs)  # bigger structures: zones wait >= 10 HTF bars, trades hold >= 20
    hold_d = max(HOLD_DAYS, 20 * hs // 86400)
    a_h = atr(hb)
    st: list = []
    allh_st = structure(hb, state=st)
    consol_t = [int(hb["t"][j]) + hs for j, (_, cs) in enumerate(st) if cs]  # HTF closes that end inside "no man's land"
    streak, run_n = {}, 0  # consecutive breaks in the same direction, ending at each event
    for n_, e in enumerate(allh_st):
        run_n = run_n + 1 if n_ and allh_st[n_ - 1]["d"] == e["d"] else 1
        streak[e["i"]] = run_n
    he = [e for e in allh_st if e["zone"] and streak[e["i"]] >= MIN_BREAKS]
    le = [dict(e, t=int(lb["t"][e["i"]]) + ls) for e in structure(lb) if e["zone"]]
    allh = structure(hb)
    nxt = {e["i"]: next((x["i"] for x in allh if x["i"] > e["i"]), None) for e in he}
    idx = lambda t: int(np.searchsorted(m5["t"], t))  # noqa: E731
    out: list[dict] = []
    for e in he:
        t_bos = int(hb["t"][e["i"]]) + hs
        if t_bos < t0:
            continue
        d, (top, bot) = e["d"], e["zone"]
        t_next = int(hb["t"][nxt[e["i"]]]) + hs if nxt[e["i"]] is not None else int(m5["t"][-1])
        t_end = t_bos + wait_s if ZONE_LIFE == "touch" else min(t_next, t_bos + wait_s)
        if CONSOL_STOP:  # 30:10-30:40: wick under the low AND over the high = no man's land -> no new entries
            k_c = int(np.searchsorted(consol_t, t_bos, side="right"))
            if k_c < len(consol_t):
                t_end = min(t_end, consol_t[k_c])
        near, far = (top, bot) if d == 1 else (bot, top)
        stop = far - d * 0.1 * a_h[e["i"]]
        if ZONE_ORIGIN == "jea":  # 49:01 "stop losses above those highs": beyond the protected swing, not the zone
            sw = min(hb["low"][e["leg"]], far) if d == 1 else max(hb["high"][e["leg"]], far)  # never inside the zone
            stop = sw - d * 0.1 * a_h[e["i"]]
        t_org = int(hb["t"][e.get("zone_origin", e["origin"])])

        def target_at(k: int) -> float:  # the impulse extreme printed before the fill bar
            seg = slice(idx(t_org), k)
            return float(m5["high"][seg].max() if d == 1 else m5["low"][seg].min())

        kd = idx(t_bos)  # D: at the BOS close, trade the pull-back INTO the zone (market, against the BOS)
        if 0 < kd < len(m5["t"]):
            ext = float(hb["high"][e["origin"]:e["i"] + 1].max() if d == 1 else hb["low"][e["origin"]:e["i"] + 1].min())
            px = m5["open"][kd] + (_spread(sym, int(m5["t"][kd]), ex) if d == -1 else 0.0)  # buys pay the ask
            out += _trade(sym, m5, ex, "D", -d, kd - 1, px, ext + d * 0.1 * a_h[e["i"]], near, 1.0, t_bos, hold=WAIT_DAYS)
        k = _fill(m5, sym, ex, idx(t_bos), idx(t_end), d, near, far)  # A
        if k is not None:
            out += _trade(sym, m5, ex, "A", d, k, near, stop, target_at(k), 1.0, t_bos, hold=hold_d)
        tap = _fill(m5, sym, ex, idx(t_bos), idx(t_end), d, near, far)  # B: tap = the same touch, then LTF BOS
        if tap is not None:
            t_tap = int(m5["t"][tap])
            le_b = next((x for x in le if x["d"] == d and t_tap < x["t"] <= min(t_tap + B_WINDOW * hs, t_end)), None)
            if le_b:
                ln = le_b["zone"][0] if d == 1 else le_b["zone"][1]
                kb = _fill(m5, sym, ex, idx(le_b["t"]), idx(t_end), d, ln, far)
                if kb is not None:
                    out += _trade(sym, m5, ex, "B", d, kb, ln, stop, target_at(kb), 1.0, t_bos, hold=hold_d)
        for x in le:  # C: counter-trend LTF breaks while the HTF trend holds, aimed at the HTF zone
            if x["d"] != -d or not (t_bos < x["t"] < t_next):
                continue
            ltop, lbot = x["zone"]
            ln, lfar = (lbot, ltop) if d == 1 else (ltop, lbot)
            if (ln - near) * d <= 0:
                continue  # already at/inside the HTF zone
            nx = next((y["t"] for y in le if y["t"] > x["t"]), t_next)
            kc = _fill(m5, sym, ex, idx(x["t"]), idx(min(nx, t_next)), -d, ln, lfar)
            if kc is not None:
                out += _trade(sym, m5, ex, "C", -d, kc, ln, lfar + d * 0.1 * a_h[e["i"]], near, 1.5, t_bos)
    for r in out:
        r["pair"] = pair
    return [r for r in out if r["fill_t"] >= t0]


def _selfcheck() -> None:
    # up leg, correction, close above the high = BOS up; zone at the base of the impulse
    hi = [10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26, 27, 28, 29,
          30, 29, 28, 27, 26, 25, 27, 29, 31, 33, 35]
    b = {"high": np.array(hi, float), "low": np.array(hi, float) - 2, "open": np.array(hi, float) - 1.5, "close": np.array(hi, float) - 0.5}
    b["close"][20:26] = b["low"][20:26] + 0.2  # bearish correction candles
    ev = structure(b)
    assert ev and ev[0]["d"] == 1, ev
    up = [e for e in ev if e["d"] == 1 and e["i"] > 25]
    assert up and up[0]["origin"] == 25, up  # protected low = the correction's low
    print("sflow selfcheck ok", up[0])


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", default="2026-07-19")
    ap.add_argument("--end", default="2026-10-18")
    ap.add_argument("--out", default="data/sflow_3m.csv")
    ap.add_argument("--selfcheck", action="store_true")
    ap.add_argument("--source", default="icm", choices=["icm", "fxcm"])
    ap.add_argument("--symbols", default=",".join(SYMBOLS))
    ap.add_argument("--zone-origin", default=ZONE_ORIGIN, choices=["extreme", "impulse", "jea"])
    ap.add_argument("--zone-life", default=ZONE_LIFE, choices=["next_bos", "touch"])
    ap.add_argument("--consol", action="store_true", help="no entries once the HTF is in no man's land")
    ap.add_argument("--pairs", default="H1/M5,H4/M15")
    ap.add_argument("--k", type=int, default=K, help="candles without a new extreme that confirm a swing")
    ap.add_argument("--min-breaks", type=int, default=1)
    ap.add_argument("--pullback", type=float, default=PULLBACK_ATR, help="min correction in ATR for a swing to count")
    ap.add_argument("--protect", default=PROTECT, choices=["lowest", "impulse"])
    a = ap.parse_args()
    if a.selfcheck:
        return _selfcheck()
    cfg = (a.zone_origin, a.zone_life, a.consol, a.k, a.min_breaks, a.pullback, a.protect)
    jobs = [(s, p, a.start, a.end, a.source, cfg) for p in a.pairs.split(",") for s in a.symbols.split(",")]
    with ProcessPoolExecutor(4) as pool:
        t = pd.DataFrame([r for rs in pool.map(run, jobs) for r in rs])
    t.to_csv(a.out, index=False)
    print(f"{a.start} .. {a.end}, {len(SYMBOLS)} pairs, net of costs -> {a.out}")
    for (pair, kind), g in t.groupby(["pair", "kind"]):
        tt = g.r.mean() / g.r.std() * np.sqrt(len(g)) if len(g) > 2 else 0
        print(f"  {pair:7} {kind:10} n={len(g):4}  avg {g.r.mean():+.3f}R  total {g.r.sum():+7.1f}R  t {tt:+.1f}  "
              f"win {np.mean(g.r > 0):.0%}  rr~{g.rr.median():.1f}")
    for pair, g in t[t.kind.isin(["A", "B"])].groupby("pair"):
        print(f"  {pair} A+B by symbol:", g.groupby("symbol").r.sum().round(1).to_dict())


if __name__ == "__main__":
    main()
