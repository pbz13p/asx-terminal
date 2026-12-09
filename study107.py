"""Round 107: 波动率预测误差诊断 (ROADMAP ranking #4, rules written 2026-12-09 before looking at any per-item result).

Why: the live track (voltrack.py) 5-day hit rate (forecast within +/-25% of realised) fell from 57.7% (2026-11-20
forecasts) to 45.7% (2026-11-27). Is it a whole-market bias, one group of stocks, or just noise?

Data: out/vol_track.json (the weekly forecasts already recorded, checked out from the results branch by study.yml);
realised vol recomputed exactly as voltrack.realised; price level and 20-day median traded value from data/eod at the
forecast date; market cap from out/study61_results.json "latest" (current, approximate).

Rules (fixed before running):
  Error      e = ln(forecast / realised) per item; e > 0 = forecast too high. Bias = median e.
  Groups     sector; price band (<A$0.10, 0.10-1, 1-10, >=10); market-cap tercile; forecast-vol tercile;
             forecast vs naive (model above / below past-20-day vol). Per week and pooled.
  Ceiling    best possible hit rate: for every item treat the forecast as the TRUE vol, simulate h daily returns
             (Student-t, 4 degrees of freedom, scaled to that vol; and normal), compute realised the same way;
             share within +/-25%. 2,000 draws per item. Tells how much of the miss is unavoidable 5-day noise.
  Verdict    整体偏差 (whole-market bias) if |bias| >= 0.10 in every scored week with the same sign.
             分组问题 (group problem) if some group with n >= 20 in every week has hit rate >= 15 points below the
             week's overall, in every scored week, same group.
             噪声为主 (mostly noise) if neither, and the week-to-week change in hit rate is within 2 binomial
             standard errors of the difference.
  Calibration one factor c = exp(-pooled median e) over all weeks scored by 2026-12-09, clipped to [0.7, 1.3],
             written ONCE into vol_track.json as "calib" (frozen). voltrack then also reports "hit_cal" (forecast x c)
             for weeks dated after the fit -- a shadow, out-of-sample number. The official hit rate stays unchanged.
Trials registered: 1 (one global factor; no per-group factors) -- research/trials.json.
Public Actions log prints only the verdict and rounded overall numbers; details go to the encrypted results file.
"""
import json
import math
import os
import statistics as st
from datetime import date
from pathlib import Path

import numpy as np

import study
import voltrack

FIT_BY = "2026-12-09"
BAND = voltrack.HIT_BAND


def px_and_value(code, day):
    f = study.CACHE / f"{code}.AU.json"
    if not f.exists():
        return None, None
    rows = [r for r in json.loads(f.read_text(encoding="utf-8")) if r[0] <= day]
    if not rows:
        return None, None
    tv = [r[4] * r[6] for r in rows[-20:] if r[4] and r[6]]
    return rows[-1][4], (st.median(tv) if tv else None)


def ceiling(items, h, rng, draws=2000):
    hits = {"t4": [], "normal": []}
    for it in items:
        sig = it["f"] / 100 / math.sqrt(252)
        for kind in hits:
            if kind == "t4":
                x = rng.standard_t(4, size=(draws, h)) * sig / math.sqrt(2.0)  # t4 variance = 2
            else:
                x = rng.standard_normal((draws, h)) * sig
            y = np.sqrt((x ** 2).sum(1) / h * 252) * 100
            hits[kind].append(float(np.mean(np.abs(it["f"] / y - 1) <= BAND)))
    return {k: round(100 * float(np.mean(v)), 1) for k, v in hits.items()}


def band(p):
    return None if p is None else "<0.10" if p < 0.10 else "0.10-1" if p < 1 else "1-10" if p < 10 else ">=10"


def terciles(vals):
    v = sorted(x for x in vals if x is not None)
    if len(v) < 3:
        return lambda x: None
    a, b = v[len(v) // 3], v[2 * len(v) // 3]
    return lambda x: None if x is None else "低" if x < a else "中" if x < b else "高"


def summarise(rows):
    if not rows:
        return None
    e = [r["e"] for r in rows]
    return {"n": len(rows), "hit": round(100 * sum(abs(r["f"] / r["y"] - 1) <= BAND for r in rows) / len(rows), 1),
            "bias": round(st.median(e), 3), "over_share": round(100 * sum(x > 0 for x in e) / len(e), 1)}


def main():
    T = voltrack.load()
    mcap = {}
    try:
        lat = json.loads(Path("out/study61_results.json").read_text(encoding="utf-8")).get("latest") or []
        mcap = {x["code"]: x.get("mcap") for x in lat}
    except Exception:
        pass
    rng = np.random.default_rng(107)
    out = {"round": 107, "fit_by": FIT_BY, "weeks": {}, "pooled": {}}
    cache = {}
    allrows = {5: [], 20: []}
    for day in sorted(T["weeks"]):
        W = T["weeks"][day]
        for h in voltrack.HORIZONS:
            rows = []
            for it in W["items"]:
                f, nv = it.get(f"vol{h}"), it.get(f"naive_vol{h}")
                y = voltrack.realised(it["code"], day, h, cache)
                if not f or y is None or y <= 0:
                    continue
                p, tv = px_and_value(it["code"], day)
                rows.append({"code": it["code"], "f": f, "nv": nv, "y": y, "e": math.log(f / y), "px": p, "tv": tv,
                             "sector": it.get("sector") or "?", "mcap": mcap.get(it["code"]), "week": day})
            if not rows:
                continue
            allrows[h] += rows
            groups = {}
            tm, tf = terciles([r["mcap"] for r in rows]), terciles([r["f"] for r in rows])
            for name, k in (("sector", lambda r: r["sector"]), ("price", lambda r: band(r["px"])),
                            ("mcap", lambda r: tm(r["mcap"])), ("fvol", lambda r: tf(r["f"])),
                            ("vs_naive", lambda r: None if not r["nv"] else "高于简单法" if r["f"] > r["nv"] else "低于简单法")):
                g = {}
                for r in rows:
                    g.setdefault(k(r), []).append(r)
                groups[name] = {str(a): summarise(b) for a, b in g.items() if a is not None}
            real_naive = [math.log(r["y"] / r["nv"]) for r in rows if r["nv"]]
            out["weeks"].setdefault(day, {})[str(h)] = {
                "overall": summarise(rows), "groups": groups, "ceiling": ceiling(rows, h, rng),
                "realised_vs_naive": round(st.median(real_naive), 3) if real_naive else None}
    # verdict on the 5-day horizon
    wk = [d for d in sorted(out["weeks"]) if "5" in out["weeks"][d]]
    verdict, why = "数据不足", "少于 2 周有 5 天结果"
    if len(wk) >= 2:
        b = [out["weeks"][d]["5"]["overall"]["bias"] for d in wk]
        if all(abs(x) >= 0.10 for x in b) and (all(x > 0 for x in b) or all(x < 0 for x in b)):
            verdict, why = "整体偏差", ("每周都偏高" if b[0] > 0 else "每周都偏低")
        else:
            bad = None
            for gname in ("sector", "price", "mcap", "fvol", "vs_naive"):
                keys = set.intersection(*[set(out["weeks"][d]["5"]["groups"][gname]) for d in wk])
                for k in keys:
                    if all((s := out["weeks"][d]["5"]["groups"][gname][k])["n"] >= 20 and
                           s["hit"] <= out["weeks"][d]["5"]["overall"]["hit"] - 15 for d in wk):
                        bad = f"{gname}={k}"
            if bad:
                verdict, why = "分组问题", bad
            else:
                a, c = out["weeks"][wk[-2]]["5"]["overall"], out["weeks"][wk[-1]]["5"]["overall"]
                p1, p2 = a["hit"] / 100, c["hit"] / 100
                se = math.sqrt(p1 * (1 - p1) / a["n"] + p2 * (1 - p2) / c["n"])
                z = (p2 - p1) / se if se else 0
                verdict, why = ("噪声为主", f"两周差 {100 * (p2 - p1):+.1f} 点 = {z:+.1f} 个标准误") if abs(z) <= 2 else \
                               ("未解释", f"两周差 {100 * (p2 - p1):+.1f} 点 = {z:+.1f} 个标准误，超出噪声，也不是整体或分组偏差")
    out["verdict"], out["why"] = verdict, why
    for h in voltrack.HORIZONS:
        if allrows[h]:
            out["pooled"][str(h)] = {"overall": summarise(allrows[h]), "ceiling": ceiling(allrows[h], h, rng, 500)}
    # frozen calibration factor (written once)
    if "calib" not in T and allrows[5]:
        med = st.median(r["e"] for r in allrows[5] if r["week"] <= FIT_BY)
        c = min(1.3, max(0.7, math.exp(-med)))
        T["calib"] = {"c": round(c, 3), "fit_weeks": wk, "fit_through": max(wk) if wk else FIT_BY,
                      "fixed": date.today().isoformat(), "note": "第 107 轮：整体校正系数，冻结；hit_cal 只算之后的周（样本外）"}
        voltrack.save(T)
    out["calib"] = T.get("calib")
    p = Path(os.environ.get("STUDY107_OUT", "out/study107_results.json"))
    p.write_text(json.dumps(out, ensure_ascii=False, default=float), encoding="utf-8")
    for d in wk:  # aggregates only (same level as the hit rates already in docs/progress.md)
        W5 = out["weeks"][d]["5"]
        print(f"[107] week {d}: {W5['overall']}, ceiling {W5['ceiling']}, realised/naive {W5['realised_vs_naive']}")
        for gname, G in W5["groups"].items():
            print(f"[107]   {gname}: " + "; ".join(f"{k} n{v['n']} hit{v['hit']} bias{v['bias']:+.2f}"
                                                   for k, v in sorted(G.items(), key=lambda kv: -kv[1]["n"]) if v["n"] >= 15))
    po = out["pooled"].get("5", {})
    print(f"[107] verdict {verdict}: {why}; pooled 5d bias {po.get('overall', {}).get('bias')}, "
          f"ceiling t4 {po.get('ceiling', {}).get('t4')}%, calib c {out['calib'] and out['calib']['c']}")


if __name__ == "__main__":
    main()
