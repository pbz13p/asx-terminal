"""Round 112: 大跌之后波动率预测是不是系统性偏高 (ROADMAP ranking #7; rules written 2026-12-23 before any result).

Why: the 4th live week (forecasts made at the 2026-12-11 close, the day the ASX 200 fell 2.44%) had a median
forecast / realised of 1.55, and the 5-day hit rate fell to 28.3%. Guess: after a sharp market drop the model treats
short-term panic as lasting. Test it on long history, NOT on the 4 live weeks.

Data: data/eod cache (EODHD daily bars, adjusted). Universe = the live model's universe rule (volml.universe: top 200
by 60-day median value traded today). Note: today's top 200 over past years carries survivor bias for RETURNS; here we
only compare forecast with realised volatility, so it matters less, and it is the same set the live track scores.

Forecasts: volml's own feature builder and walk-forward (quarterly refit, embargo), from 2010 on:
  naive  past-20-day variance x 5
  HAR    volml.har_fit
  LGB    volml.lgb_fit with two simplifications forced by the cloud run: no announcement features (no ASX list
         download; days_since_* all 400) and no GARCH feature (left missing; LightGBM handles missing).
  Realised = volml target y5 (sum of squared daily log returns over the next 5 traded sessions).
  Ratio per stock-day = sqrt(forecast / realised) (volatility units, like the live track). Realised <= 0 dropped.

Rules (fixed before running):
  Drop day   ASX 200 (AXJO) close-to-close log return on the forecast day <= ln(0.98) (a fall of 2% or more).
  Statistic  per forecast date: cross-sectional median ratio (like one live week). Then, per group (drop days /
             other days) and period (2015-01-01..2020-12-31 and 2021-01-01 on), the median of those daily medians.
             Also: +/-25% hit rate; date-clustered t of mean log daily-median ratio, drop days minus other days.
  Verdict    成立 (holds) for a model if, in BOTH periods, drop-day median ratio >= 1.20 AND drop-day minus other-day
             difference in log median has t >= 2. If drop days >= 1.20 but other days are also high (t < 2): 不是大跌
             特有 (general bias, not drop-specific). Otherwise 不成立. Main model = LGB (closest to live); HAR and
             naive reported for reference. Need >= 20 drop days per period, else 样本不够.
  Only if 成立 would a correction be considered (a later round, out-of-sample weeks only). Nothing changes now.
Trials registered: 1 (one threshold, one horizon) -- research/trials.json.
Public Actions log prints only rounded group medians, counts and the verdict; nothing per stock.
"""
import json
import math
import os
import time
from pathlib import Path

import numpy as np
import pandas as pd

import study
import volml

START = "2010-01-01"
FIRST = "2011-07-01"
DROP = math.log(0.98)
PERIODS = (("2015-2020", "2015-01-01", "2020-12-31"), ("2021起", "2021-01-01", "9999-12-31"))
H = 5
MIN_DAYS = 20
MIN_STOCKS = 30


def market():
    xjo = [r for r in study.load("AXJO.INDX") if r[0] >= START]
    if not xjo:
        raise SystemExit("AXJO.INDX not in data/eod cache")
    cal = [r[0] for r in xjo]
    xc = pd.Series([r[4] for r in xjo], index=cal)
    mr = np.log(xc).diff()
    mkt = pd.DataFrame({"r": mr, "log_sd5": np.log(mr.rolling(5).std() + 1e-6),
                        "log_sd20": np.log(mr.rolling(20).std() + 1e-6)})
    return cal, mkt


def panel(codes, cal, mkt):
    from collections import Counter
    log, parts = Counter(), []
    for c in codes:
        df = volml.clean(c, START, cal, log)
        if df is None:
            continue
        F = volml.build_features(df, mkt, [])
        F = F[F.r.notna()]
        F["code"] = c
        parts.append(F)
    P = pd.concat(parts).reset_index().rename(columns={"index": "date"})
    return P[P.rv22.notna() & P.log_sd60.notna()].reset_index(drop=True)


def daily_medians(P, col):
    E = P[P[col].notna() & (P[f"y{H}"] > 0)]
    ratio = np.sqrt(E[col] / E[f"y{H}"])
    g = pd.DataFrame({"date": E.date, "lr": np.log(ratio), "hit": (ratio - 1).abs() <= 0.25})
    d = g.groupby("date").agg(lr=("lr", "median"), hit=("hit", "mean"), n=("lr", "size"))
    return d[d.n >= MIN_STOCKS]


def compare(d, drop_dates, lo, hi):
    s = d[(d.index >= lo) & (d.index <= hi)]
    a, b = s[s.index.isin(drop_dates)], s[~s.index.isin(drop_dates)]
    out = {"drop_days": len(a), "other_days": len(b)}
    if len(a) < 2 or len(b) < 2:
        return out
    diff = a.lr.mean() - b.lr.mean()
    se = math.sqrt(a.lr.var(ddof=1) / len(a) + b.lr.var(ddof=1) / len(b))
    out.update({"drop_median_ratio": round(math.exp(a.lr.median()), 3), "other_median_ratio": round(math.exp(b.lr.median()), 3),
                "drop_hit": round(100 * a.hit.mean(), 1), "other_hit": round(100 * b.hit.mean(), 1),
                "diff_log_mean": round(diff, 3), "t": round(diff / se, 2) if se > 0 else None})
    return out


def verdict(per):
    if any(p.get("drop_days", 0) < MIN_DAYS or "drop_median_ratio" not in p for p in per):
        return "样本不够"
    high = all(p["drop_median_ratio"] >= 1.20 for p in per)
    spec = all((p.get("t") or 0) >= 2 for p in per)
    return "成立" if high and spec else "不是大跌特有" if high else "不成立"


def main():
    t0 = time.time()
    codes = volml.universe(int(os.environ.get("S112_N", "200")), [])
    cal, mkt = market()
    drop_dates = set(mkt.index[mkt.r <= DROP])
    P = panel(codes, cal, mkt)
    print(f"[112] {P.code.nunique()} stocks, {len(P)} rows, drop days since {START}: {len(drop_dates)}, {time.time() - t0:.0f}s")
    P[f"naive{H}"] = P["rv20"] * H
    hf, hp = volml.har_fit(H)
    P[f"har{H}"] = volml.walk_forward_pooled(P, hf, hp, H, FIRST)
    print(f"[112] HAR done {time.time() - t0:.0f}s")
    P["log_garch_h"] = np.nan
    P["log_har_h"] = np.log(P[f"har{H}"] + 1e-10)
    feats = [f for f in volml.FEATURES if f in P]
    lf, lp = volml.lgb_fit(H, feats)
    sub = P[P[f"har{H}"].notna() | (P.date < FIRST)].copy()
    P[f"lgb{H}"] = volml.walk_forward_pooled(sub, lf, lp, H, FIRST).reindex(P.index)
    print(f"[112] LGB done {time.time() - t0:.0f}s")
    res = {"round": 112, "stocks": int(P.code.nunique()), "rows": int(len(P)), "drop_threshold": "AXJO <= -2%",
           "models": {}}
    for k in ("lgb", "har", "naive"):
        d = daily_medians(P, f"{k}{H}")
        per = [dict(period=n, **compare(d, drop_dates, lo, hi)) for n, lo, hi in PERIODS]
        res["models"][k] = {"periods": per, "verdict": verdict(per)}
        for p in per:
            print(f"[112] {k} {p['period']}: drop days {p['drop_days']} median ratio {p.get('drop_median_ratio')} "
                  f"(other {p.get('other_median_ratio')}), hit {p.get('drop_hit')}% vs {p.get('other_hit')}%, t {p.get('t')}")
        print(f"[112] {k} verdict: {res['models'][k]['verdict']}")
    # the live week for reference (2026-12-11), when the model's history reaches it
    for k in ("lgb", "har"):
        d = daily_medians(P, f"{k}{H}")
        if "2026-12-11" in d.index:
            res["models"][k]["2026-12-11"] = round(math.exp(d.loc["2026-12-11", "lr"]), 3)
    res["verdict"] = res["models"]["lgb"]["verdict"]
    res["minutes"] = round((time.time() - t0) / 60, 1)
    Path(os.environ.get("STUDY112_OUT", "out/study112_results.json")).write_text(json.dumps(res, ensure_ascii=False), encoding="utf-8")
    print(f"[112] main verdict (LGB): {res['verdict']}  {res['minutes']} min")


if __name__ == "__main__":
    main()
