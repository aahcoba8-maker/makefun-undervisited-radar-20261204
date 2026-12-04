#!/usr/bin/env python3
"""Undervisited Radar: rank the next Roblox breakout.

Reads one snapshot JSON ({"snapshot_date": ..., "games": [...]}) from
/input/<id>.in (or a path given on the command line, or stdin) and writes
{"ranked": [...]} with at most 10 eligible game ids (visits < 25,000)
predicted to reach 100,000 total visits within 30 days after the snapshot,
likeliest first, to /output/<id>.out.

Method (fitted on the 12 public practice snapshots; see README):
  * per game, despike the 14-day series (fading-spike runs and single-day
    spikes are replaced by the pre-spike baseline), then take the current
    daily rate as the median of the last 7 days and the growth rate as a
    log-linear fit of log(daily + 1) over the days since release;
  * a small logistic model turns growth, level vs. the visits still needed
    to reach 100k, favorites share, session length and launch age into a
    breakout probability;
  * the week's platform drift (total daily visits, last 3 days vs first 3)
    and the number of established growing games set the pick threshold and
    identify weeks where nothing breaks out (empty list);
  * in quiet/normal weeks new launches are discounted: their hot first
    days usually fade, while steady older growers keep growing;
  * the list length is chosen to maximise the expected checker score.

Deterministic: no randomness, ties broken by game id. Stdlib only.
"""

import glob
import json
import math
import os
import sys

# --- Fitted logistic-regression model -------------------------------------
# Features, in order: g14, g7, acc, logr, favr, sess, launch, mid, oneday.
# Fit by plain gradient descent (L2 = 2.0) on the 2,325 eligible games of
# the 12 public practice snapshots (68 breakouts). Leave-one-snapshot-out
# validation of the whole pipeline scores 9.48 / 13 on the practice set.
W = [0.65183, 0.526238, -0.29973, 1.122571, 0.358164, 0.24277,
     -0.272752, -0.238348, 0.347569]
B = -4.840669
MU = [0.004592, 0.004713, -0.000448, -3.374735, 0.052467, 13.89871,
      0.127312, 0.140645, 0.022366]
SD = [0.068201, 0.073498, 0.033789, 1.331564, 0.029847, 7.748136,
      0.333322, 0.347655, 0.147869]

# --- Tuned constants --------------------------------------------------------
LAUNCH_GCAP = 0.15     # cap the fitted growth slope of new launches (<=4d)
THR_BASE = 0.20        # pick threshold, quiet/normal week
THR_VIRAL = 0.10       # pick threshold, viral week (drift > 1.40)
THR_NOBREAK = 0.85     # pick threshold, week judged to have no breakouts
DRIFT_LO = 1.08        # below this, with few old growers: no-breakout week
DRIFT_HI = 1.40        # above this: viral week
PEN_DRIFT_HI = 1.40    # below this, discount new launches
LAUNCH_KEEP = 0.40     # launch probability multiplier in quiet/normal weeks
OLD_G10_MAX = 2        # old growers allowed in a no-breakout week
W_DISCOUNT = [1.0 / math.log2(i + 2) for i in range(10)]  # checker weights


def median(xs):
    xs = sorted(xs)
    n = len(xs)
    if n == 0:
        return 0.0
    if n % 2:
        return float(xs[n // 2])
    return (xs[n // 2 - 1] + xs[n // 2]) / 2.0


def loglin(d):
    """Slope of a least-squares fit of log(v + 1) against day index."""
    n = len(d)
    if n < 2:
        return 0.0
    sx = sy = sxx = sxy = 0.0
    for i, v in enumerate(d):
        y = math.log(v + 1)
        sx += i
        sy += y
        sxx += i * i
        sxy += i * y
    den = n * sxx - sx * sx
    if den == 0:
        return 0.0
    return (n * sxy - sx * sy) / den


def despike_fading(d):
    """Replace a fading spike run with the pre-spike baseline.

    Spike archetype: flat ~100/day, then one huge day (e.g. 4,000+) that
    decays over the following days. The peak sits inside the last 7 days
    and every day after it falls to < 85% of the day before. The whole
    elevated run is then replaced by the median of the days before it.
    """
    d = list(d)
    n = len(d)
    if n < 5:
        return d
    window = d[-7:]
    peak_rel = max(range(len(window)), key=lambda i: window[i])
    peak_abs = n - 7 + peak_rel
    if peak_abs >= n - 1:
        return d  # still rising: peak is the last day
    after = d[peak_abs + 1:]
    if len(after) < 2:
        return d
    dec = 0
    for a, b in zip(d[peak_abs:], d[peak_abs + 1:]):
        if b < 0.85 * a:
            dec += 1
    if dec < max(1, len(after) - 1):
        return d
    pre = d[:max(0, peak_abs - 6)]
    base = median(pre) if pre else 0.0
    if base <= 0:
        base = median([x for x in d[:peak_abs] if x > 0])
    if base > 0 and d[peak_abs] > 3 * base:
        start = peak_abs
        while start > 0 and d[start - 1] > 2.5 * base:
            start -= 1
        for i in range(start, n):
            d[i] = base
    return d


def despike_single(d):
    """Replace a single day > 2.5x the median of its neighbours."""
    d = list(d)
    for i, v in enumerate(d):
        neigh = [d[j] for j in (i - 2, i - 1, i + 1, i + 2)
                 if 0 <= j < len(d)]
        m = median(neigh) if neigh else 0.0
        if m > 0 and v > 2.5 * m:
            d[i] = m
    return d


def game_features(g):
    """Return (feature vector, is_launch, g14) for one eligible game."""
    d = list(g.get("daily_visits") or [])
    rel = g.get("days_since_release") or 1
    if rel < 1:
        rel = 1
    if rel < len(d):
        d = d[-rel:]
    d = despike_single(despike_fading(d))
    cur = median(d[-7:]) if d else 0.0
    g14 = loglin(d)
    g7 = loglin(d[-7:]) if len(d) >= 4 else g14
    visits = g.get("visits") or 0
    need = (100000 - visits) / 30.0
    ratio = cur / need if need > 0 else 0.0
    favr = (g.get("favorites") or 0) / visits if visits else 0.0
    sess = g.get("avg_session_min") or 0.0
    dsr = g.get("days_since_release") or 1
    launch = 1.0 if dsr <= 4 else 0.0
    if launch:
        g14 = min(g14, LAUNCH_GCAP)
        g7 = min(g7, LAUNCH_GCAP)
    ndays = sum(1 for v in d if v > 0)
    feats = [
        min(max(g14, -0.1), 0.4),
        min(max(g7, -0.1), 0.4),
        min(max(g7 - g14, -0.2), 0.3),
        math.log(max(ratio, 0.005)),
        favr,
        sess,
        launch,
        1.0 if 5 <= dsr <= 14 else 0.0,
        1.0 if ndays == 1 else 0.0,
    ]
    return feats, launch, g14


def breakout_prob(feats):
    z = B
    for wi, xi, mu, sd in zip(W, feats, MU, SD):
        z += wi * (xi - mu) / sd
    if z > 30:
        return 1.0
    if z < -30:
        return 0.0
    return 1.0 / (1.0 + math.exp(-z))


def week_stats(games):
    """(platform drift, # old eligible games growing > 0.10/day)."""
    # Series length actually present (hidden snapshots: 14; the brief's
    # example: 7). Never index past the shortest series.
    lens = [len(g.get("daily_visits") or []) for g in games]
    n_days = min(lens) if lens else 0
    if n_days >= 6:
        totals = [0.0] * n_days
        for g in games:
            for i, v in enumerate((g.get("daily_visits") or [])[:n_days]):
                totals[i] += v
        first = sum(totals[:3]) / 3.0
        last = sum(totals[-3:]) / 3.0
        drift = last / first if first > 0 else 1.0
    else:
        drift = 1.0
    old_g10 = 0
    for g in games:
        if (g.get("visits") or 0) >= 25000:
            continue
        if (g.get("days_since_release") or 1) <= 14:
            continue
        _, _, g14 = game_features(g)
        if g14 > 0.10:
            old_g10 += 1
    return drift, old_g10


def best_length(all_p, cand_p):
    """List length (0..len(cand)) maximising the expected checker score.

    Expected number of breakouts E[T] = sum of all probabilities (capped
    at 10); the denominator for a list of length n covers max(n, E[T])
    rank weights, the numerator the probability-weighted weights.
    """
    n_t = min(10, max(1, round(sum(all_p))))
    best_n, best_v = 0, 0.0
    for n in range(0, min(10, len(cand_p)) + 1):
        gain = sum(cand_p[i] * W_DISCOUNT[i] for i in range(n))
        denom = sum(W_DISCOUNT[i] for i in range(max(n, n_t)))
        v = gain / denom if denom else 0.0
        if v > best_v:
            best_v, best_n = v, n
    return best_n, best_v


def forecast(snapshot):
    games = snapshot.get("games") or []
    drift, old_g10 = week_stats(games)
    if drift < DRIFT_LO and old_g10 <= OLD_G10_MAX:
        thr = THR_NOBREAK
    elif drift > DRIFT_HI:
        thr = THR_VIRAL
    else:
        thr = THR_BASE
    scored = []
    for g in games:
        if (g.get("visits") or 0) >= 25000:
            continue
        feats, launch, _ = game_features(g)
        p = breakout_prob(feats)
        if launch and drift < PEN_DRIFT_HI:
            p *= LAUNCH_KEEP
        scored.append((p, str(g.get("id"))))
    scored.sort(key=lambda t: (-t[0], t[1]))
    cand = [(p, gid) for p, gid in scored if p >= thr]
    if not cand:
        return []
    all_p = [p for p, _ in scored]
    p_none = 1.0
    for p in all_p:
        p_none *= (1.0 - p)
    n, value = best_length(all_p, [p for p, _ in cand])
    if p_none > value:
        return []
    return [gid for _, gid in cand[:n]]


def resolve_input():
    """Return (snapshot dict, case id)."""
    if len(sys.argv) > 1:
        path = sys.argv[1]
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data, os.path.splitext(os.path.basename(path))[0]
    candidates = sorted(glob.glob("/input/*.in"))
    if candidates:
        path = candidates[0]
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data, os.path.splitext(os.path.basename(path))[0]
    data = json.load(sys.stdin)
    return data, "answer"


def main():
    snapshot, case_id = resolve_input()
    picks = forecast(snapshot)
    out_dir = os.environ.get("MAKEFUN_OUTPUT_DIR", "/output")
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, case_id + ".out")
    with open(out_path, "w", encoding="utf-8") as fh:
        fh.write(json.dumps({"ranked": picks}))


if __name__ == "__main__":
    main()
