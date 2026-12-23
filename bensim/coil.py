"""COIL -- our data-derived 'a big move is about to start' state (research: D:/trading/RESEARCH_break_direction, studies 21-24).
Live use (2026-11-25, user GO): the channel book SKIPS a limit fill when COIL is true at the fill moment (FX only; the rule was
tested on FX, not gold). Passed a pre-registered check on a never-used dataset: COIL channel trades -0.155 R; skipping them
+6.9 R -> +74.5 R; live markets 2021-26 +198 R -> +208 R.

COIL at time t (closed candles only):
  ratio6  mean 1H range of the last 6 closed 1H candles / mean 1H range of the candles 25-48 h back   < 0.70
  yday    range of the last CLOSED New-York day / daily ATR(14)                                       < 0.90
  hour    UTC hour of t in 04..09
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import candles
from .strategy import atr

RATIO_MAX, YDAY_MAX, HOURS = 0.70, 0.90, range(4, 10)


def ratio6(h: np.ndarray, l: np.ndarray, i: int) -> float:
    if i < 48:
        return float("nan")
    r = h - l
    b = r[i - 47:i - 23].mean()
    return float(r[i - 5:i + 1].mean() / b) if b > 0 else float("nan")


def coil_at(h1: dict, t: int) -> dict:
    """h1 = closed 1H bars (UTC starts, keys t/open/high/low/close). Returns {coil, ratio6, yday, hour}; coil False if unknown."""
    i = int(np.searchsorted(h1["t"] + 3600, t, side="right")) - 1          # last 1H candle CLOSED by t
    out = {"coil": False, "ratio6": float("nan"), "yday": float("nan"), "hour": pd.Timestamp(int(t), unit="s").hour}
    if i < 48 or t - (int(h1["t"][i]) + 3600) > 7200:                       # not enough history, or stale feed
        return out
    out["ratio6"] = ratio6(h1["high"], h1["low"], i)
    d1 = candles.bars(h1, 86400, "ny")
    ad = atr(d1)
    k = int(np.searchsorted(d1["t"] + 86400, t, side="right")) - 1          # last New-York day CLOSED by t
    if k >= 15 and np.isfinite(ad[k]) and ad[k] > 0:
        out["yday"] = float((d1["high"][k] - d1["low"][k]) / ad[k])
    out["coil"] = bool(out["ratio6"] < RATIO_MAX and out["yday"] < YDAY_MAX and out["hour"] in HOURS)
    return out


def _selftest() -> None:
    h = np.r_[np.full(25, 2.0), np.full(24, 1.0)]
    assert abs(ratio6(h, np.zeros(49), 48) - 0.5) < 1e-9 and np.isnan(ratio6(h, np.zeros(49), 47))
    print("coil selftest ok")


if __name__ == "__main__":
    _selftest()
