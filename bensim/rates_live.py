"""RATES book (round 38, user OK 2026-11-18): hold each USD pair in the direction of the 20-business-day change of the
2-year yield gap (base minus quote), yields known before today. No chart rules.

  pairs    EURUSD, USDJPY, USDCAD      lots   0.3 each (research: 1 lot/pair max drawdown -$40k -> ~-$12k here)
  decide   once per FX day, first engine cycle from 18:00 New York (after the 17:00 rollover spread spike)
  orders   flip/close/open at market; disaster stop 2.5% away (never moved), no target -- the daily signal is the exit
  magic    770300: OUTSIDE the 7701xx range on purpose -> not blocked by / not blocking the other books' one-trade-
           per-pair rule, and not in their Friday close (the research holds over weekends). The engine's daily-loss
           flatten does not touch it either; its own risk = 3 x 0.3 lot x 2.5% disaster stop.
  switch   BENSIM_RATES=off | dry | live (default live).  Yields file: data/macro/yields_2y.csv (refreshed daily by flow).
Research: reports/round38/rates.py (2012-20 +$23k, 2021-26 untouched +$38k at 1 lot/pair, Sharpe 0.43, ICMarkets costs).
"""
from __future__ import annotations

import os
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from . import bridge
from .config import env

PAIRS = ("EURUSD", "USDJPY", "USDCAD")
LOTS, STOP_PCT, LOOK, MAGIC = 0.3, 2.5, 20, 770300
MODE = env("BENSIM_RATES", "live")  # .env or process env; 2026-11-24 set dry in .env until the user says live
YIELDS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "macro", "yields_2y.csv")
NY = ZoneInfo("America/New_York")


def signal(y: pd.DataFrame, sym: str, today) -> int:
    """+1 buy / -1 sell / 0 flat: sign of the 20-row change of (base - quote) 2y yield, rows dated before `today`."""
    gap = (y[sym[:3]] - y[sym[3:]]).ffill(limit=5)
    gap = gap[gap.index < pd.Timestamp(today)].dropna()
    if len(gap) <= LOOK:
        return 0
    return int(np.sign(gap.iloc[-1] - gap.iloc[-1 - LOOK]))


def step(now: float, halted: bool, dry_engine: bool, log, state) -> None:
    if MODE == "off":
        return
    dry = dry_engine or MODE != "live"
    ny = datetime.fromtimestamp(now, timezone.utc).astimezone(NY)
    if ny.hour < 18 or ny.weekday() == 5 or (ny.weekday() == 4 and ny.hour >= 17):
        return
    day = ny.date().isoformat()
    if state("rates_day") == day:
        return
    state("rates_day", day)
    y = pd.read_csv(YIELDS, index_col=0, parse_dates=True)
    pos = {p["symbol"]: p for p in bridge.positions() if p.get("magic") == MAGIC}
    for sym in PAIRS:
        want = 0 if halted else signal(y, sym, ny.date())
        p = pos.get(sym)
        have = 0 if p is None else (1 if p["type"] == 0 else -1)
        if have == want:
            log("INFO", f"RATES {sym}: keep {'BUY' if want > 0 else 'SELL' if want < 0 else 'flat'}")
            continue
        if p is not None:
            log("TRADE", f"RATES {sym}: close #{p['ticket']} ({p.get('profit', 0):+.2f}) -> signal {want:+d}: "
                         f"{bridge.close(p['ticket'], 'rates flip') if not dry else 'dry'}")
        if want:
            q = bridge.tick(sym)
            px = q["ask"] if want > 0 else q["bid"]
            sl = round(px * (1 - want * STOP_PCT / 100), int(q["digits"]))
            res = bridge.order(sym, "BUY" if want > 0 else "SELL", LOTS, sl, 0.0, MAGIC, f"rates {LOOK}d") if not dry else "dry"
            log("TRADE", f"RATES {sym} {'BUY' if want > 0 else 'SELL'} {LOTS} lots at ~{px} sl {sl}: {res}")


if __name__ == "__main__":
    idx = pd.bdate_range("2026-01-01", periods=30)
    y = pd.DataFrame({"EUR": np.linspace(2.0, 2.3, 30), "USD": 4.0, "JPY": 0.5, "CAD": np.linspace(3.5, 3.0, 30)}, index=idx)
    assert signal(y, "EURUSD", idx[-1]) == 1          # EUR-USD gap rising -> buy EURUSD
    assert signal(y, "USDCAD", idx[-1]) == 1          # USD-CAD gap rising (CAD falling) -> buy USDCAD
    assert signal(y, "USDJPY", idx[-1]) == 0          # flat gap -> no position
    assert signal(y, "EURUSD", idx[5]) == 0           # not enough history
    print("ok")
