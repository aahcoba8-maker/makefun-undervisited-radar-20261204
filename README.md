# Undervisited Radar: Rank the Next Roblox Breakout

[![make.fun](https://make.fun/badge/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4.svg)](https://make.fun/bounty/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4)
[![rank](https://make.fun/badge/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4/aahcoba8-maker/makefun-undervisited-radar-20261204/rank.svg)](https://make.fun/bounty/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4)
[![reward](https://make.fun/badge/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4/aahcoba8-maker/makefun-undervisited-radar-20261204/reward.svg)](https://make.fun/bounty/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4)

A forecaster for the make.fun bounty
[Undervisited Radar: Rank the Next Roblox Breakout](https://make.fun/bounty/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4).
Given one snapshot of Roblox games, it ranks the eligible games
(`visits < 25,000`) most likely to pass 100,000 total visits within the
30 days after the snapshot.

## Usage

```sh
python3 main.py [snapshot.json]
```

* With a path argument, it reads that snapshot.
* Without one, it reads the single `/input/*.in` file, or stdin as a
  fallback.
* It writes `{"ranked": [...]}` (at most 10 game ids, likeliest first) to
  `$MAKEFUN_OUTPUT_DIR/<id>.out` (default `/output`).

Python 3.13, standard library only, no network. A run takes ~0.1 s.
Output is fully deterministic: no randomness anywhere, ties broken by
game id, so two runs write identical bytes.

## Method

1. **Despike.** Two spike archetypes are removed before any fitting:
   a single day above 2.5x the median of its neighbours, and a fading
   spike run — a huge day followed by steady ~40% daily decay — which is
   replaced by the pre-spike baseline. Spike games look hot and then
   collapse; without this step they dominate the ranking.
2. **Current rate and growth.** Current daily rate is the median of the
   last 7 days (not the mean, not the last day). Growth is the slope of a
   log-linear fit of `log(daily + 1)` over the days since release, fitted
   over 14 days and over the last 7 days. New launches (≤ 4 days old)
   have their fitted slope capped at 0.15/day: their ramps are mostly
   noise.
3. **Breakout probability.** A small logistic model (9 features, fitted
   on the 12 public practice snapshots) combines growth, the current
   rate relative to the visits still needed to reach 100k, the
   favorites share, session length, launch age, and a one-day-history
   flag. Staying power (favorites, session length) is a small adjuster,
   as the brief suggests — it separates, but weakly.
4. **Week type.** Platform drift (total daily visits, last 3 days vs
   first 3) and the number of established games growing faster than
   0.10/day set the threshold: viral weeks get a low bar and up to 10
   picks; quiet/normal weeks a higher bar; a week with drift below 1.08
   and at most 2 established growers is judged a no-breakout week and
   returns an empty list (any pick in such a week scores 0).
5. **Launch discount.** In quiet/normal weeks (drift < 1.40) new
   launches are discounted (probability × 0.4): their hot first days
   usually fade, while steady older growers keep growing. In viral
   weeks launches are left alone — they really do break out there.
6. **List length.** The length (0–10) is chosen to maximise the
   expected checker score under the model's own probabilities, trading
   the gain of an extra pick against the denominator it adds. The list
   is never padded to 10.

## Practice results

Scored with the kit checker on the 13 public examples
(`node examples/reference/checker/pack/main.ts`):

| case | score | bar | result |
| ---- | ----- | --- | ------ |
| ex1  | 1.00  | 1.0 | pass — `["g114"]` exactly |
| p01  | 0.39  | 0.4 | just under (2-breakout week, 1 pick right) |
| p02  | 0.47  | 0.4 | pass |
| p03  | 0.77  | 0.4 | pass |
| p04  | 0.51  | 0.4 | pass |
| p05  | 0.62  | 0.4 | pass |
| p06  | 0.66  | 0.4 | pass |
| p07  | 0.65  | 0.4 | pass |
| p08  | 0.80  | 0.4 | pass |
| p09  | 0.79  | 0.4 | pass |
| p10  | 1.00  | 0.4 | pass — empty list, no-breakout week |
| p11  | 1.00  | 0.4 | pass — empty list, no-breakout week |
| p12  | 1.00  | 0.4 | pass — empty list, no-breakout week |

11 of 12 practice snapshots pass at the 0.4 bar (92 of 100 dev
points). Leave-one-snapshot-out validation of the whole pipeline
(refit on 11 snapshots, graded on the held-out one) totals 9.48/13,
close to the in-sample 9.66/13, so the model is not overfit to any
single week.

## Known limits

* A few games are flat at the snapshot and only start rising inside
  the 30 days after it. Nothing in the snapshot shows that; those are
  accepted misses.
* Quiet weeks have only 2–4 breakouts and the top of the ranking is
  noisy — a near-miss (e.g. a game finishing at 86,750 visits) can sit
  above a true breakout. The list-length rule limits the damage.
* Names, creators, ids and dates carry no signal and are never used.

## License

MIT — see `LICENSE`.
