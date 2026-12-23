"""Where a 4H / 12H / daily / weekly candle starts -- one rule for every bar builder (2026-11-24).

  utc (old default)  4H at 00/04/08/12/16/20 UTC, days at 00:00 UTC, weeks Monday 00:00 UTC.
  ny                 the FX trading day starts 17:00 New York (TradingView / OANDA / FXCM, what the mentors chart):
                     4H at 17/21/01/05/09/13 New York time (22/02/06/10/14/18 UTC in winter, 21/01/05/09/13/17 in
                     summer -- JeaFx's gold 4H candle at 18:00 UTC on 12 Dec 2024), days 17:00-17:00 NY, weeks from
                     Sunday 17:00 NY. Daylight saving handled per bar.
Switch: BENSIM_CANDLES=ny|utc (env or .env). 1H and smaller never change (whole-hour offsets).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .config import env

MODE = env("BENSIM_CANDLES", "utc").lower()
W1 = 7 * 86400
_NY_SECS = (14400, 28800, 43200, 86400, W1)


def ny_offset(t: np.ndarray) -> np.ndarray:
    """New York UTC offset in seconds (-18000 winter / -14400 summer) for each epoch second."""
    idx = pd.to_datetime(np.asarray(t, dtype=np.int64), unit="s", utc=True)
    return ((idx.tz_convert("America/New_York").tz_localize(None) - idx.tz_localize(None)).asi8 // 10**9).astype(np.int64)


def bar_key(t: np.ndarray, sec: int, mode: str | None = None) -> np.ndarray:
    """UTC start time of the sec-bar that each epoch second t belongs to."""
    t = np.asarray(t, dtype=np.int64)
    mode = MODE if mode is None else mode
    if mode != "ny" or sec not in _NY_SECS:
        return ((t - 4 * 86400) // sec) * sec + 4 * 86400 if sec == W1 else (t // sec) * sec  # W1: Monday (epoch = Thu)
    off = ny_offset(t)
    s = t + off + 7 * 3600  # "trading time": 17:00 New York -> 00:00
    k = ((s - 4 * 86400) // sec) * sec + 4 * 86400 if sec == W1 else (s // sec) * sec
    return k - 7 * 3600 - off


def bars(b: dict, sec: int, mode: str | None = None) -> dict:
    """Aggregate time-sorted OHLC bars into sec-bars (t = the bar's UTC start)."""
    key = bar_key(b["t"], sec, mode)
    s = np.r_[0, np.flatnonzero(np.diff(key)) + 1]
    e = np.r_[s[1:], len(key)]
    out = {"t": key[s], "high": np.maximum.reduceat(b["high"], s), "low": np.minimum.reduceat(b["low"], s),
           "close": b["close"][e - 1]}
    if "open" in b:
        out["open"] = b["open"][s]
    return out


def _selfcheck() -> None:
    # winter: 12 Dec 2024 18:00 UTC starts a NY 4H candle (13:00 NY); 16:00 UTC does not
    t = int(pd.Timestamp("2024-12-12 18:30", tz="UTC").timestamp())
    assert bar_key([t], 14400, "ny")[0] == pd.Timestamp("2024-12-12 18:00", tz="UTC").timestamp()
    assert bar_key([t], 14400, "utc")[0] == pd.Timestamp("2024-12-12 16:00", tz="UTC").timestamp()
    # summer: the daily candle starts 21:00 UTC (17:00 EDT)
    t2 = int(pd.Timestamp("2025-06-10 22:00", tz="UTC").timestamp())
    assert bar_key([t2], 86400, "ny")[0] == pd.Timestamp("2025-06-10 21:00", tz="UTC").timestamp()
    # the week starts Sunday 17:00 NY = 22:00 UTC in winter
    t3 = int(pd.Timestamp("2024-12-16 09:00", tz="UTC").timestamp())  # Monday
    assert bar_key([t3], W1, "ny")[0] == pd.Timestamp("2024-12-15 22:00", tz="UTC").timestamp()
    print("candles selfcheck ok")


if __name__ == "__main__":
    _selfcheck()
