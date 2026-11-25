# Research: what happens after a break (BOS / CHoCH), and can we predict the direction?

Started 2026-11-24/25. Scripts + results are copied here; the big data files stay where they were made (paths below).

## THE QUESTION (in one line)
A candle CLOSES through a level (a BOS = break with the trend, a CHoCH = first break against it).
**From that moment: does price go further in the break's direction (continuation), or turn back (reversal)?**
Measured as: does price travel 1 ATR (one normal candle) the break's way BEFORE it travels 1 ATR against it?
"Coin flip" = it does so only 48-49% of the time, the same as a random moment. The goal: find what makes it 55-70%.

## WHAT WE KNOW (facts, 2012-2026, 25 FX pairs + gold)
| Fact | 1H | 4H | Daily |
|---|---|---|---|
| Goes 1 ATR its way first (random = 50%) | 48-49% | 45-53% | 46-57% |
| Comes back to the broken level | 93-94% (next candle) | 85-90% | 80-92% |
| Typical deepest pull-back of the leg | ~112% | ~74% | ~60% |
| BOS: protected low taken | 64-67% | 33-47% | 24-43% |
| CHoCH: protected low taken | 42-44% | 16-22% | 0-19% |
| CHoCH confirmed by a BOS the same way | 66-68% | 65-70% | 58-72% |
Full per-period tables: `02_periods_and_timeframes/STRUCTURE_REFERENCE.md`.

## WHAT WAS TRIED (all checked on data they were not built on)
| # | Study | Result | Folder |
|---|---|---|---|
| 1 | What happens after 2,571 1H breaks (vs random moments) | direction = random; retest ~always; CHoCH holds better | 01 |
| 2 | BOS/CHoCH ML (22 features, 3 years) | AUC 0.51 -> fail | 01 |
| 3 | Market behaviour by 3y / 2y periods, 1H-1W | facts constant; momentum vs snap-back changes | 02 |
| 4 | Ideas A (CHoCH retest) / B (BOS sweep) + ML filter | fail on 2018-2023 | 03/ideas_A_B |
| 5 | 4H CHoCH strategy (zones, SL, TP) + ML | fail 2021-26; filled limits pick the bad cases | 03/choch_4h |
| 6 | Each period its own formula, 15M-1D, + mentor FVG/imbalance | 0/30 then 8/51 hold; FVG lead failed on 19 new pairs | 03/period_formulas |
| 7 | Direction + context (sessions, news, weekly/daily, HTF structure) | 1 pattern holds (1H CHoCH + news + beyond prev-day, 55%), faded 2024-26 | 04/context_study |
| 8 | Full model, 32 facts (volatility, rates, VIX, S&P, news...) | AUC 0.53 = rollover-hour artifact; real 0.51 | 04/full_model |
| 10 | Round 10 new factors: currency strength/SMT, news surprise, liquidity sweep, level touches, COT, Asia range, CB meetings | each moves direction <= 3 pts; model AUC 0.514 (no gain); confident calls 56-59% but few and ~0R after costs | 06_new_factors |
| 11 | ICT batch (midnight open, NDOG/NWOG, Judas/PO3, CISD, breaker, BPR, inducement, IPDA 40/60, weekly profile) + 1:2 / 1:3 RR | code checked by hand; NDOG look-ahead bug found + fixed; clean: ICT adds nothing (AUC 0.519); plain 1:2/1:3 all below break-even; only lead: 1H with-break 1:3 when model confident (+0.17 to +0.28R, t 2.3, ~600/240 trades) | 07_ict_batch |
| 12 | Pre-registered confirmation of the 1H with-break 1:3 lead on ICMarkets prices (2019-10..2026-10) | 52 trades, 27% win, -0.04R, AUC 0.508 -> FAIL; lead was chance | 08_confirm_1h_1to3 |
| 13 | Round 12 SMC 'room to run' (draw on liquidity, opposing HTF FVG, OB origin, leg FVGs, displacement, internal/15M structure, dealing range) | code checked (0 mismatches); adds nothing (AUC 0.515 vs 0.519) at 1:1 / 1:2 / 1:3 | 09_smc_round12 |
| 14 | USER IDEA: predict the 17:00 NY close (what the NDOG bug leaked) from known data | best honest result so far: AUC 0.539 (1H), confident calls +3.6 pips/trade after spread (t 2.8), 8/11 yrs; 4H +2.4 pips (t 2.4); driven mostly by buy/sell + pair + holding time = drift; needs ICM confirmation | 09_smc_round12/close17* |
| 15 | Pre-registered ICM confirmation of the 17:00-close rule (1H, p>=.60/<=.40, hold to 17:00 NY) | AUC 0.500 on ICM; 153 trades +2.6 pips t 0.78 (8 trades in 2022 = +431 pips; 2024 -330) -> FAIL; 4H -1.1 pips -> FAIL | 10_confirm_close17 |
| 9 | Structure facts applied to the live channel book | no change adopted; channel +202R on untouched 2012-21 | 05 |

## LESSONS (traps found on the way)
- A limit that fills is selected: it fills on the breaks that keep going against you (4H CHoCH low taken 19% overall, 41% once a 62% limit fills).
- More wins != more money: moving the target changes win% (33%-74%) but the average stays ~0.
- Best-of-many formulas look good in-sample and fail out of sample -> always check on unseen pairs / years.
- Rollover hours (20-23 UTC) create fake 'edges' on bid-only data -> always exclude / test without.
- LOOK-AHEAD: NDOG first used the same evening's gap (future) -> fake 70-84% accuracy. Every input must be printed BEFORE the break; predict_ict.py now has a LEAK ALARM (single-input AUC > 0.56).
- Risk/reward: 1:2 and 1:3 plain trades after a break land at break-even before costs; a bigger target does not by itself create an edge.

## BIG DATA FILES (not copied)
- `D:/trading/direction_full/events.csv` (52,944 breaks x 32 facts) | `D:/trading/choch_direction/events.csv`
- `D:/trading/regimes/tf_events.csv` | `D:/trading/period_formula/ev2_*.npz` | `D:/trading/structure_ml/after_break.csv`

## DONE (round 11): ICT items
midnight (true day) open, NDOG/NWOG gaps, Judas swing / Power of 3, CISD, breaker & mitigation blocks, BPR, inducement, IPDA 40/60-day ranges, weekly profile -> `07_ict_batch/`.

## WHERE WE STAND (2026-11-25, after 15 studies)
- Direction after a BOS/CHoCH could not be predicted on data the model had not seen: every honest score is 0.50-0.52 (coin flip = 0.50).
- Tested: structure, timeframes 15M-1W, periods, mentor zones (FVG/OB/OTE), sessions, news + surprises, volatility, interest rates, VIX/S&P,
  COT, currency strength/SMT, liquidity sweeps, all ICT items (midnight open, NDOG/NWOG, Judas/PO3, CISD, breakers, BPR, inducement,
  IPDA, weekly profile), SMC room-to-run, 1:1 / 1:2 / 1:3 targets, and the 17:00 close.
- Two leads looked real on FXCM and both FAILED the pre-registered check on ICMarkets prices (1H 1:3; 17:00 close).
- Two fake 'edges' were caught: rollover-hour spreads and an NDOG look-ahead bug (both now guarded: rollover excluded + leak alarm).
- What does work (passed untouched data): the channel book (live on both demos), RATES, crypto momentum.
