"""Round 106: per-stock overnight lag on ASX small caps (ROADMAP candidate #3, written 2026-12-02 before any result).

Why: round 17 (study17.py) showed that, for equal-weight BASKETS, the overnight move of US commodity ETFs is already
in the ASX open -- nothing left to trade intraday (only gold had a little catch-up). Small caps are thinner and less
watched, so a single stock might open without fully reflecting the US move and catch up during the day or next day.

Rules (fixed 2026-12-02, before running; do not tune after seeing results):
  Drivers    7 US ETFs, in AUD (AUDUSD close on the last forex day before the ASX date):
             SPY GLD SLV USO CPER LIT URA. US move for ASX day d = AUD return between the last two US closes before d.
  Universe   every ASX common stock in data/eod (delisted included), consolidations fixed (study80.fix_consolidations).
             Small & tradable on day d: raw prev close >= A$0.02, 20-session median traded value (raw close x volume,
             sessions before d) between A$100k (a A$5k position <= 5% of a day) and A$5m (above that = not small).
             Volume > 0 on d-1 and d.
  Beta       walk-forward, re-fit every calendar year from the 500 sessions before 1 Jan (>= 250 usable days):
             for each driver, OLS of the stock's 2-day reaction (close d-1 -> close d+1) on the US move;
             pick the driver with the largest t; keep the stock that year only if that t >= 3 and beta > 0.
  Signal     expected reaction E = beta x US move; gap g = open_d / close_{d-1} - 1; left-over L = E - g.
             Long only (ASX small caps cannot be shorted cheaply): enter at open d when the US move is >= 1.5 of its own
             trailing 250-day sd (sessions before d) AND L >= 2%.
  Exits      A: close d (same day).   B: close d+1.
  Costs      round 71 per side: 0.2% + one tick / price (tick 0.1c < 10c, 0.5c < $2, 1c above). Two sides.
  Control    same-day average open->exit return of all other small & tradable stocks with no signal (market drift).
  Periods    in-sample 2010-2018, out-of-sample 2019-01-01 .. 2025-11-28.
  Verdict    "成立" only if, out-of-sample, for exit A or B: >= 100 trades, mean net > 0 with date-clustered t >= 2,
             AND annualised Sharpe of the daily strategy (equal weight across that day's signals, 0 on no-signal days,
             x sqrt(252)) > 1. Otherwise "不成立" -- write one line and stop chasing (ROADMAP #3).
Trials registered: 2 (exits A, B) -- research/trials.json.
Also reported (diagnostic, not a verdict): pooled slope of open->close return on L (how much of the left-over is
caught up the same day), by period.
"""
import bisect
import json
import math
import os
from collections import defaultdict
from pathlib import Path

import numpy as np

import study
import study80

DRIVERS = ["SPY.US", "GLD.US", "SLV.US", "USO.US", "CPER.US", "LIT.US", "URA.US"]
START, SPLIT, END = "2010-01-01", "2019-01-01", "2025-11-29"
MINV, MAXV, MINP = 1e5, 5e6, 0.02
Z_MIN, L_MIN, T_MIN = 1.5, 0.02, 3.0


def cost(p):
    return 0.002 + ((0.001 if p < 0.10 else 0.005 if p < 2 else 0.01) / p if p > 0 else 1)


def us_moves(asx_days):
    """{driver: {asx_date: move}} and trailing 250-day sd before each date."""
    aud = {r[0]: r[4] for r in study.load("AUDUSD.FOREX")}
    ak = sorted(aud)
    out, sd = {}, {}
    for sym in DRIVERS:
        e = {r[0]: r[4] for r in study.load(sym)}
        ek = sorted(e)
        if len(ek) < 500:
            print("[106] driver missing", sym, len(ek), flush=True)
            continue

        def aud_px(j):
            k = bisect.bisect_right(ak, ek[j]) - 1
            return e[ek[j]] / aud[ak[k]] if k >= 0 else None
        mv = {}
        for d in asx_days:
            j = bisect.bisect_left(ek, d) - 1
            if j < 1:
                continue
            a, b = aud_px(j), aud_px(j - 1)
            if a and b:
                mv[d] = a / b - 1
        days = [d for d in asx_days if d in mv]
        vals = [mv[d] for d in days]
        s = {}
        for i, d in enumerate(days):
            if i >= 250:
                s[d] = float(np.std(vals[i - 250:i]))
        out[sym], sd[sym] = mv, s
    return out, sd


def fit(x, y):
    n = len(x)
    if n < 250:
        return None
    x, y = np.asarray(x), np.asarray(y)
    mx = x.mean()
    vx = ((x - mx) ** 2).sum()
    if vx <= 0:
        return None
    b = ((x - mx) * (y - y.mean())).sum() / vx
    res = y - y.mean() - b * (x - mx)
    se = math.sqrt((res ** 2).sum() / (n - 2) / vx)
    return b, (b / se if se > 0 else 0)


def stats(trades, lo, hi, ctrl):
    by = defaultdict(list)
    for d, net, c in trades:
        if lo <= d < hi:
            by[d].append(net - 0)
    n = sum(len(v) for v in by.values())
    if n == 0:
        return {"n": 0}
    daily = {d: sum(v) / len(v) for d, v in by.items()}
    x = np.array(list(daily.values()))
    t = x.mean() / (x.std(ddof=1) / math.sqrt(len(x))) if len(x) > 2 and x.std(ddof=1) > 0 else 0.0
    alld = [d for d in ctrl if lo <= d < hi]   # every trading day in the period with a tradable universe
    full = np.array([daily.get(d, 0.0) for d in alld])
    sharpe = full.mean() / full.std(ddof=1) * math.sqrt(252) if len(full) > 2 and full.std(ddof=1) > 0 else 0.0
    exc = [net - ctrl[d] for d, net, c in trades if lo <= d < hi and ctrl.get(d) is not None]
    allnet = [net for d, v in by.items() for net in v]
    return {"n": n, "days": len(by), "mean_net_pct": round(float(np.mean(allnet)) * 100, 3),
            "win_pct": round(100 * sum(1 for v in allnet if v > 0) / n, 1), "t_date": round(float(t), 2),
            "sharpe_ann": round(float(sharpe), 2), "excess_vs_market_pct": round(float(np.mean(exc)) * 100, 3) if exc else None,
            "best_pct": round(max(allnet) * 100, 1), "worst_pct": round(min(allnet) * 100, 1)}


def main():
    syms = ["AUDUSD.FOREX", "AXJOA.INDX"] + DRIVERS
    study.download(syms)
    idx = [r[0] for r in study.load("AXJOA.INDX")]
    asx_days = [d for d in idx if d >= "2007-01-01"]
    moves, sds = us_moves(asx_days)
    files = sorted(study.CACHE.glob("*.AU.json"))
    print("[106] stocks", len(files), "drivers", list(moves), flush=True)
    trades = {"A": [], "B": []}
    ctrl_sum = {"A": defaultdict(float), "B": defaultdict(float)}
    ctrl_n = {"A": defaultdict(int), "B": defaultdict(int)}
    slope = {"in": [[], []], "out": [[], []]}
    n_stock_years = n_kept = 0
    driver_use = defaultdict(int)
    for fi, f in enumerate(files):
        rows = study.load(f.name[:-5])
        if len(rows) < 300 or rows[-1][0] < START:
            continue
        rows, _ = study80.fix_consolidations([r + (r[6] * r[5],) for r in rows])
        D = [r[0] for r in rows]
        O = np.array([r[1] for r in rows]); C = np.array([r[4] for r in rows])
        V = np.array([r[5] for r in rows]); RAW = np.array([r[6] for r in rows]); TV = RAW * V
        n = len(D)
        year_fit = {}
        for i in range(21, n - 1):
            d = D[i]
            if d < START or d >= END:
                continue
            if V[i] <= 0 or V[i - 1] <= 0 or C[i - 1] <= 0 or O[i] <= 0:
                continue
            p0 = RAW[i - 1]
            mv20 = float(np.median(TV[i - 20:i]))
            if p0 < MINP or not (MINV <= mv20 <= MAXV):
                continue
            exitA = C[i] / O[i] - 1
            exitB = C[i + 1] / O[i] - 1
            for k, r in (("A", exitA), ("B", exitB)):
                ctrl_sum[k][d] += r; ctrl_n[k][d] += 1
            y = d[:4]
            if y not in year_fit:
                n_stock_years += 1
                j0 = bisect.bisect_left(D, f"{y}-01-01")
                lo = max(1, j0 - 500)
                best = None
                for sym, mv in moves.items():
                    xs, ys = [], []
                    for j in range(lo, min(j0, n - 1)):
                        m = mv.get(D[j])
                        if m is None or V[j] <= 0 or C[j - 1] <= 0:
                            continue
                        xs.append(m); ys.append(C[j + 1] / C[j - 1] - 1)
                    fr = fit(xs, ys)
                    if fr and (best is None or fr[1] > best[2]):
                        best = (sym, fr[0], fr[1])
                year_fit[y] = best if best and best[2] >= T_MIN and best[1] > 0 else None
                if year_fit[y]:
                    n_kept += 1
                    driver_use[year_fit[y][0]] += 1
            bf = year_fit[y]
            if not bf:
                continue
            sym, b, _ = bf
            m, s = moves[sym].get(d), sds[sym].get(d)
            if m is None or not s:
                continue
            g = O[i] / C[i - 1] - 1
            L = b * m - g
            per = "in" if d < SPLIT else "out"
            if abs(m) >= Z_MIN * s:
                slope[per][0].append(L); slope[per][1].append(exitA)
            if m >= Z_MIN * s and L >= L_MIN:
                c2 = 2 * cost(RAW[i])
                trades["A"].append((d, exitA - c2, exitA))
                trades["B"].append((d, exitB - c2, exitB))
        if fi % 500 == 0:
            print(f"[106] {fi}/{len(files)} stock-years {n_stock_years} kept {n_kept} signals {len(trades['A'])}", flush=True)
    res = {"round": 106, "written": "2026-12-02", "stock_years": n_stock_years, "stock_years_kept": n_kept,
           "driver_use": dict(driver_use), "exits": {}}
    for k in ("A", "B"):
        sig_days = defaultdict(lambda: [0.0, 0])
        for d, net, gross in trades[k]:
            sig_days[d][0] += gross; sig_days[d][1] += 1
        ctrl = {}
        for d, nn in ctrl_n[k].items():
            rest = nn - sig_days[d][1]
            if rest > 0:
                ctrl[d] = (ctrl_sum[k][d] - sig_days[d][0]) / rest
        res["exits"][k] = {"in_sample": stats(trades[k], START, SPLIT, ctrl), "out_of_sample": stats(trades[k], SPLIT, END, ctrl)}
    for per, (xs, ys) in slope.items():
        fr = fit(xs, ys) if len(xs) >= 250 else None
        res[f"catchup_slope_{per}"] = {"n": len(xs), "slope": round(fr[0], 3), "t_naive": round(fr[1], 1)} if fr else {"n": len(xs)}
    ok = [k for k in ("A", "B") if (o := res["exits"][k]["out_of_sample"]).get("n", 0) >= 100
          and o["mean_net_pct"] > 0 and o["t_date"] >= 2 and o["sharpe_ann"] > 1]
    res["verdict"] = "成立：" + ",".join(ok) if ok else "不成立"
    out = os.environ.get("STUDY106_OUT", "out/study106_results.json")
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    Path(out).write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print("[106] verdict:", res["verdict"])   # full numbers only in the encrypted file (public repo: Actions logs are public)


if __name__ == "__main__":
    main()
