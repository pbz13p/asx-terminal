"""Round 113: 波动率预测改报"中位数"（去掉 exp(s2/2) 修正）能不能提高命中率 (ROADMAP ranking #8; rules written
2026-12-30 before any result).

Why: round 112 found that on history the model's forecast is ~1.35-1.41x the realised volatility at the median, and its
+/-25% hit rate (~28-34%) is lower than the naive rule's (~35-38%). volml's HAR and LightGBM fit log(realised variance)
and then return exp(prediction + s2/2): the lognormal MEAN, pushed up by rare big moves. The live hit rate scores the
TYPICAL stock-week, which a median fits better. Guess: dropping the + s2/2 term fixes much of the gap.

Data / universe / forecasts: exactly round 112 (study112.market / panel; volml walk-forward, quarterly refit, from
2011-07; LGB without announcement and GARCH features). s2 is one number per quarterly refit, so the "median" version is
the mean version x exp(-s2/2) for that quarter: one fit gives both, nothing else changes.

Rules (fixed before running):
  Units   ratio = sqrt(forecast / realised 5-day variance) (volatility units, like voltrack). Realised <= 0 dropped.
  Hit     share of stock-days with |ratio - 1| <= 0.25 (voltrack HIT_BAND), pooled per period.
  Beat    share of stock-days where |log ratio| < |log naive ratio| (voltrack beat_naive), naive = rv20 x 5.
  Periods 2015-01-01..2020-12-31 and 2021-01-01 on.
  Verdict (main model LGB): 成立 if in BOTH periods hit(median) - hit(mean) >= 5.0 points AND
          beat(median) >= beat(mean) - 0.5 points (0.5 = rounding tolerance). Otherwise 不成立. HAR reported too.
          Also printed: median ratio of each version, and the date-clustered t of the daily hit difference.
  If 成立: a LATER change adds a shadow number to voltrack (forecast x frozen factor, out-of-sample weeks only); the
          official live number is not changed by this round. If 不成立: nothing changes.
Trials registered: 1 (one alternative, one horizon) -- research/trials.json.
Public Actions log prints only rounded period figures and the verdict; nothing per stock.
"""
import json
import math
import os
import time
from pathlib import Path

import numpy as np
import pandas as pd

import study112 as s112
import volml

H = 5
FIRST = s112.FIRST
PERIODS = s112.PERIODS
BAND = 0.25
MIN_GAIN = 5.0
BEAT_TOL = 0.5


def capture(fit_pred, s2col):
    """Wrap a volml (fit, pred) pair so pred returns exp(prediction) (the median) and records s2 per row."""
    fit, pred = fit_pred

    def pred2(m, te):
        s2 = m[1]
        s2col.loc[te.index] = s2
        return pred(m, te) * math.exp(-s2 / 2)
    return fit, pred2


def metrics(P, col, s2col, lo, hi):
    """Pooled hit / beat for the mean version (col x exp(s2/2)) and the median version (col)."""
    m = (P.date >= lo) & (P.date <= hi) & P[col].notna() & s2col.notna() & (P[f"y{H}"] > 0) & (P[f"naive{H}"] > 0)
    E = P[m]
    y = E[f"y{H}"]
    med = np.log(np.sqrt(E[col] / y))
    mean = med + s2col[m] / 4          # sqrt(exp(s2/2)) = exp(s2/4) in volatility units
    nv = np.abs(np.log(np.sqrt(E[f"naive{H}"] / y)))
    out = {"rows": int(len(E)), "days": int(E.date.nunique())}
    for name, lr in (("mean", mean), ("median", med)):
        out[f"hit_{name}"] = round(100 * float(((np.exp(lr) - 1).abs() <= BAND).mean()), 1)
        out[f"beat_{name}"] = round(100 * float((lr.abs() < nv).mean()), 1)
        out[f"ratio_{name}"] = round(float(np.exp(lr.median())), 3)
    hd = pd.DataFrame({"date": E.date, "d": ((np.exp(med) - 1).abs() <= BAND).astype(float)
                       - ((np.exp(mean) - 1).abs() <= BAND).astype(float)}).groupby("date").d.mean()
    out["t_hit_diff"] = round(float(hd.mean() / (hd.std(ddof=1) / math.sqrt(len(hd)))), 2) if len(hd) > 2 and hd.std() > 0 else None
    out["s2_median"] = round(float(s2col[m].median()), 3)
    return out


def verdict(per):
    if any("hit_mean" not in p for p in per):
        return "样本不够"
    ok = all(p["hit_median"] - p["hit_mean"] >= MIN_GAIN and p["beat_median"] >= p["beat_mean"] - BEAT_TOL for p in per)
    return "成立" if ok else "不成立"


def main():
    t0 = time.time()
    codes = volml.universe(int(os.environ.get("S113_N", "200")), [])
    cal, mkt = s112.market()
    P = s112.panel(codes, cal, mkt)
    print(f"[113] {P.code.nunique()} stocks, {len(P)} rows, {time.time() - t0:.0f}s")
    P[f"naive{H}"] = P["rv20"] * H
    s2h = pd.Series(np.nan, index=P.index)
    hf, hp = capture(volml.har_fit(H), s2h)
    P[f"har{H}"] = volml.walk_forward_pooled(P, hf, hp, H, FIRST)
    print(f"[113] HAR done {time.time() - t0:.0f}s")
    # LGB uses the MEAN HAR forecast as a feature, like the live model
    P["log_garch_h"] = np.nan
    P["log_har_h"] = np.log(P[f"har{H}"] * np.exp(s2h / 2) + 1e-10)
    feats = [f for f in volml.FEATURES if f in P]
    s2l = pd.Series(np.nan, index=P.index)
    lf, lp = capture(volml.lgb_fit(H, feats), s2l)
    sub = P[P[f"har{H}"].notna() | (P.date < FIRST)].copy()
    P[f"lgb{H}"] = volml.walk_forward_pooled(sub, lf, lp, H, FIRST).reindex(P.index)
    print(f"[113] LGB done {time.time() - t0:.0f}s")
    res = {"round": 113, "stocks": int(P.code.nunique()), "rows": int(len(P)), "models": {}}
    for k, s2 in (("lgb", s2l), ("har", s2h)):
        per = [dict(period=n, **metrics(P, f"{k}{H}", s2, lo, hi)) for n, lo, hi in PERIODS]
        res["models"][k] = {"periods": per, "verdict": verdict(per)}
        for p in per:
            print(f"[113] {k} {p['period']}: hit mean {p.get('hit_mean')}% -> median {p.get('hit_median')}% "
                  f"(t {p.get('t_hit_diff')}), beat naive {p.get('beat_mean')}% -> {p.get('beat_median')}%, "
                  f"median ratio {p.get('ratio_mean')} -> {p.get('ratio_median')}, s2 {p.get('s2_median')}")
        print(f"[113] {k} verdict: {res['models'][k]['verdict']}")
    nv = P[(P.date >= PERIODS[0][1]) & (P[f"y{H}"] > 0) & (P[f"naive{H}"] > 0)]
    r = np.sqrt(nv[f"naive{H}"] / nv[f"y{H}"])
    res["naive_hit"] = round(100 * float(((r - 1).abs() <= BAND).mean()), 1)
    res["verdict"] = res["models"]["lgb"]["verdict"]
    res["minutes"] = round((time.time() - t0) / 60, 1)
    print(f"[113] naive hit since 2015: {res['naive_hit']}%")
    Path(os.environ.get("STUDY113_OUT", "out/study113_results.json")).write_text(json.dumps(res, ensure_ascii=False), encoding="utf-8")
    print(f"[113] main verdict (LGB): {res['verdict']}  {res['minutes']} min")


if __name__ == "__main__":
    main()
