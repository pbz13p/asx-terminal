"""Round 108: 小票起飞前，是不是要先砸到多年最低点？(Frank 2026-12-11, asked after CND fell to ~1.5c)

Rules written 2026-12-11 BEFORE looking at any result (nothing below changes after the output is seen):

DATA   Every ASX stock in data/eod incl. delisted, 2008-> . Same cleaning as round 80: study80.fix_consolidations
       (unadjusted consolidations) and study80.to_calendar (no-trade days filled on the XJO calendar).
RUN    A "take-off" (起飞) = day i whose close L is the lowest close of the next 60 trading days, and the highest close
       within the next 250 trading days is >= 5 x L (also report >= 10 x). Tradable: median $ traded over the 21 days
       around the peak >= $10,000, and raw close at i >= $0.002. One run per stock at a time: after a run is found,
       the search restarts the day after its peak. Needs >= 756 trading days (3 years) of history before i.
LOW    Where the launch low sat, using only data before i:
         r3 = L / lowest close of the previous 756 days (3-year low);  rall = L / lowest close since listing.
       "at 3-year low" = r3 <= 1.05; "near" = r3 <= 1.20; "all-time low" = rall <= 1.05.
       dd3 = L / highest close of the previous 756 days - 1 (drawdown from the 3-year high).
BASE   Reverse question (most lows never take off): month-end stock snapshots 2008-> with >= 3 years history and
       median $ traded (prev 60 days) >= $1,000: P(5x within 250 days) and P(10x) when at/near the 3-year low vs not.
       Same tradability rule at the peak.
SPLIT  By era: 2008-2019, 2020-2021 (boom), 2022->. Labels only for months with 250 days of future data.
ROBUST (added 2026-12-11 at Frank's request, after the first output: "price consolidation 要去掉"): round-80 fix only
       rescales overnight jumps >= 3x with collapsing volume. Smaller (1-for-2) or volume-ambiguous consolidations could
       still fake a "run". Strict version drops every run that contains ANY one-day close-to-close rise >= 2x between
       the low and the peak, and drops base-rate snapshots whose next 250 days contain such a day. Reported alongside.
HORIZON (added 2026-12-11 at Frank's request): same rules repeated with the run window and the base-rate window
       set to 1, 2, 3 and 5 years (250 / 500 / 750 / 1250 trading days). Reported per horizon under "by_horizon".
Trials registered: 1 (descriptive; thresholds fixed above, no tuning).
Public log prints only progress; results go to the encrypted file.
"""
import json
import os
from pathlib import Path

import numpy as np

import study
import study80

OUT = Path(os.environ.get("STUDY108_OUT", "out/study108_results.json"))
H3, H12, LOOK = 756, 250, 60


def era(d):
    return "2008-2019" if d < "2020" else ("2020-2021" if d < "2022" else "2022+")


def tradable_peak(val, j):
    w = val[max(0, j - 10):j + 11]
    return len(w) and float(np.median(w)) >= 10_000


def pct(a, b):
    return round(100 * a / b, 1) if b else None


def run_h(H12):
    files = sorted(study.CACHE.glob("*.AU.json"))
    cal = [r[0] for r in study.load("AXJO.INDX")]
    last = cal[-1]
    print("[108] stocks", len(files), "last day", last, flush=True)
    runs = []
    base = {}   # (era, state) -> [n, n5, n10]
    for n, f in enumerate(files):
        rows = study.load(f.name[:-5])
        if len(rows) < H3 + 60:
            continue
        rows = [r + (r[6] * r[5],) for r in rows]
        rows, _ = study80.fix_consolidations(rows)
        rows = study80.to_calendar(rows, cal)
        code = f.name[:-8]
        d = [r[0] for r in rows]
        c = np.array([r[4] for r in rows], dtype=float)
        raw = np.array([r[6] for r in rows], dtype=float)
        val = np.array([r[7] for r in rows], dtype=float)
        N = len(c)
        runmin = np.minimum.accumulate(c)
        # ---- take-offs
        i = H3
        while i < N - 1:
            L = c[i]
            if raw[i] < 0.002 or L <= 0:
                i += 1
                continue
            nxt = c[i:i + LOOK + 1]
            if L > nxt.min():
                i += 1
                continue
            fut = c[i + 1:i + H12 + 1]
            if not len(fut):
                break
            j = int(np.argmax(fut)) + i + 1
            mult = c[j] / L
            if mult >= 5 and tradable_peak(val, j):
                prev = c[i - H3:i]
                seg = c[i:j + 1]
                jump = float(np.max(seg[1:] / seg[:-1])) if len(seg) > 1 else 1.0
                runs.append({"jump1d": round(jump, 2), "code": code, "low_day": d[i], "peak_day": d[j], "mult": round(float(mult), 1),
                             "r3": round(float(L / prev.min()), 3), "rall": round(float(L / runmin[i - 1]), 3),
                             "dd3": round(float(L / prev.max() - 1), 3), "era": era(d[i])})
                i = j + 1
            else:
                i += 1
        # ---- base rates at month-ends
        for k in study80.month_ends(d):
            if k < H3 or k + H12 >= N or d[k] < "2008":
                continue
            if float(np.median(val[max(0, k - 60):k])) < 1_000 or raw[k] < 0.002:
                continue
            r3 = c[k] / c[k - H3:k].min()
            state = "at_low" if r3 <= 1.05 else ("near_low" if r3 <= 1.20 else "other")
            fut = c[k + 1:k + H12 + 1]
            j = int(np.argmax(fut)) + k + 1
            m = c[j] / c[k]
            ok = tradable_peak(val, j)
            seg = c[k:k + H12 + 1]
            strict_ok = float(np.max(seg[1:] / seg[:-1])) < 2.0
            for tag, use in (("", True), ("strict|", strict_ok)):
                if not use:
                    continue
                b = base.setdefault(tag + era(d[k]) + "|" + state, [0, 0, 0])
                b[0] += 1
                b[1] += 1 if (m >= 5 and ok) else 0
                b[2] += 1 if (m >= 10 and ok) else 0
        if n % 300 == 0:
            print("[108]", n, "/", len(files), flush=True)

    def summ(rs):
        if not rs:
            return {"n": 0}
        r3 = np.array([r["r3"] for r in rs])
        rall = np.array([r["rall"] for r in rs])
        dd = np.array([r["dd3"] for r in rs])
        return {"n": len(rs), "at_3y_low_pct": pct((r3 <= 1.05).sum(), len(rs)),
                "near_3y_low_pct": pct((r3 <= 1.20).sum(), len(rs)),
                "all_time_low_pct": pct((rall <= 1.05).sum(), len(rs)),
                "median_r3": round(float(np.median(r3)), 2), "median_dd_from_3y_high_pct": round(float(np.median(dd)) * 100, 1),
                "r3_quartiles": [round(float(x), 2) for x in np.percentile(r3, [25, 50, 75])]}

    out = {"round": 108, "built": last, "rules": __doc__,
           "runs_5x": summ(runs), "runs_10x": summ([r for r in runs if r["mult"] >= 10]),
           "by_era_5x": {e: summ([r for r in runs if r["era"] == e]) for e in ("2008-2019", "2020-2021", "2022+")},
           "base_rates": {k: {"n": v[0], "p5x_pct": pct(v[1], v[0]), "p10x_pct": pct(v[2], v[0])} for k, v in sorted(base.items())},
           "strict_runs_5x": summ([r for r in runs if r["jump1d"] < 2.0]),
           "strict_runs_10x": summ([r for r in runs if r["jump1d"] < 2.0 and r["mult"] >= 10]),
           "runs_with_2x_day": sum(1 for r in runs if r["jump1d"] >= 2.0),
           "examples": sorted(runs, key=lambda r: -r["mult"])[:40]}
    pooled = {}
    for k, v in base.items():
        parts = k.split("|")
        s = ("strict|" if parts[0] == "strict" else "") + parts[-1]
        p = pooled.setdefault(s, [0, 0, 0])
        for t in range(3):
            p[t] += v[t]
    out["base_pooled"] = {s: {"n": v[0], "p5x_pct": pct(v[1], v[0]), "p10x_pct": pct(v[2], v[0])} for s, v in pooled.items()}
    print("[108] done H", H12, "runs", len(runs), flush=True)
    return out


def main():
    out = run_h(250)
    out["by_horizon"] = {}
    for h in (250, 500, 750, 1250):
        o = out if h == 250 else run_h(h)
        out["by_horizon"][str(h)] = {k: o[k] for k in ("runs_5x", "runs_10x", "strict_runs_5x", "strict_runs_10x", "base_pooled")}
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
