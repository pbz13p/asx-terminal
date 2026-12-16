"""Round 110: ASX director on-market purchases x distance from the 52-week high (ROADMAP 量化方法追踪 #2).

Why: rounds 69 / 100 tested "a director bought on market" as ONE group (一般 / 无效). arXiv 2602.06198 (US microcaps)
says what separates useful purchases from useless ones is how far the price is from its 52-week high, then last month's
return, volatility and size. (Known to us only through our own note in research/quant_watch.md; the paper gives no
direction there, so every test below is two-sided.)

Rules (fixed 2026-12-16, before running; do not tune after seeing results):
  Event      headline has "director's interest"; text after "nature of change" says on-market + purchase/acquired/bought
             and no sale/disposal (round 100's E3) -- but the form's own printed example ("Example: on-market trade,
             off-market trade, ... participation in buy-back") is removed first, because it makes every notice look
             on-market. First event per company per 21 sessions.
  Entry      open of the first session after the notice date on which the stock trades (within 5 sessions).
  Exit       close 21 sessions later (main, ~30 calendar days) and 5 sessions later (one week).
  Universe   data/eod incl. delisted, consolidations fixed, ASX 200 calendar (no-trade days filled). Raw previous close
             >= A$0.01; 20-session median traded (before entry) A$100k-5M = "能买" tier (main: a A$5k position is <= 5%
             of a day); A$5k-100k = "太薄" tier (reported only, no verdict).
  Buckets    all measured at the close before entry.
             D distance from the highest close of the previous 250 sessions: D1 >= -10%, D2 -10..-30%, D3 -30..-60%, D4 < -60%
             M return over the previous 21 sessions: M1 < -10%, M2 -10..+10%, M3 > +10%
             V sd of the previous 60 daily returns: V1 < 3%, V2 3-5%, V3 > 5%
  Control    all other stock-days with the SAME entry date, SAME bucket and SAME tier, that trade that day and have no
             director purchase in the 63 sessions before entry. excess = event gross return - mean control gross return (both
             capped at +300%), so distance / momentum / volatility / size themselves are removed: what is left is the
             director.
  Costs      round 71 per side: 0.2% + one tick / price, on the event's net return.
  Periods    A = 2015-01 .. 2020-12, B = 2021-01 .. last day with a full window.
  Verdict    per bucket (main tier): 有效 = |t| of monthly-clustered excess >= 3 in BOTH periods, same sign, >= 100 events each,
             and mean net > 0 in both (for a positive signal); 一般 = |t| >= 2 in both, same sign; else 无效.
             < 100 events in a period = 不可信. Main question: the four D buckets at 21 sessions.
Trials registered: (4 D + 3 M + 3 V) x 2 horizons = 20.
Limits: controls may have a purchase of their own a few days later (dilutes the excess a little, towards zero); a delisted stock keeps its last traded price (21-session window); the archive does not cover every company.
"""
import gzip
import json
import math
import os
import re
from bisect import bisect_left, bisect_right
from collections import defaultdict
from pathlib import Path

import numpy as np

import study
import study80

START, SPLIT = "2015-01-01", "2021-01-01"
HS = (21, 5)
CAP = 3.0
EXAMPLE = re.compile(r"example.{0,20}on[- ]?\s*market trade.{0,220}?buy[- ]?\s*back", re.S)
CUTS = {"D": (4, lambda x: np.where(x >= -0.10, 0, np.where(x >= -0.30, 1, np.where(x >= -0.60, 2, 3)))),
        "M": (3, lambda x: np.where(x < -0.10, 0, np.where(x <= 0.10, 1, 2))),
        "V": (3, lambda x: np.where(x < 0.03, 0, np.where(x <= 0.05, 1, 2)))}
NAMES = {"D": ["离高点10%以内", "跌10-30%", "跌30-60%", "跌60%以上"], "M": ["上月跌>10%", "上月±10%", "上月涨>10%"],
         "V": ["波动<3%", "波动3-5%", "波动>5%"]}


def is_buy(text, strip=True):
    m = re.search(r"nature of change(.{0,700})", (text or "").lower(), re.S)
    if not m:
        return False
    seg = EXAMPLE.sub(" ", m.group(1))[:400] if strip else m.group(1)[:400]
    return bool(re.search(r"on[- ]\s*market", seg) and re.search(r"purchase|acqui|bought", seg)
                and not re.search(r"\bsale\b|\bsold\b|dispos", seg))


def purchases():
    """{code: sorted notice dates}; also counts what the printed example used to let through."""
    out, n_old, n_new, n_notice = defaultdict(set), 0, 0, 0
    for f in sorted((study.DATA / "ann").glob("*.json.gz")):
        try:
            d = json.loads(gzip.decompress(f.read_bytes()))
        except Exception:
            continue
        for doc in d.get("docs", {}).values():
            if not re.search(r"director'?s?'? interest", doc.get("headline", ""), re.I) or not doc.get("text"):
                continue
            n_notice += 1
            n_old += is_buy(doc["text"], strip=False)
            if is_buy(doc["text"]):
                n_new += 1
                out[d["code"]].add(doc["date"][:10])
    return {c: sorted(v) for c, v in out.items()}, {"notices": n_notice, "buys_old_rule": n_old, "buys": n_new,
                                                    "companies": len(out)}


def cost(p):
    return 0.002 + np.where(p < 0.10, 0.001, np.where(p < 2, 0.005, 0.01)) / p


def arrays(rows):
    """Per entry index i: tier (0 main, 1 thin, -1 none), bucket numbers, gross returns. Features use data up to i-1 only."""
    o = np.array([r[1] for r in rows], float); c = np.array([r[4] for r in rows], float)
    v = np.array([r[5] for r in rows], float); raw = np.array([r[6] for r in rows], float)
    tv = np.array([r[7] for r in rows], float)
    n = len(c)
    win = np.lib.stride_tricks.sliding_window_view
    nan = np.full(n, np.nan)
    med20, hi, r21, sd = nan.copy(), nan.copy(), nan.copy(), nan.copy()
    med20[20:] = np.median(win(tv, 20)[:-1], axis=1)
    hi[250:] = win(c, 250)[:-1].max(axis=1)
    prev = np.r_[np.nan, c[:-1]]
    r21[22:] = c[21:-1] / c[:-22] - 1
    ret = np.r_[0.0, c[1:] / c[:-1] - 1]
    sd[61:] = win(ret[1:], 60)[:-1].std(axis=1, ddof=1)
    feats = {"D": prev / hi - 1, "M": r21, "V": sd}
    ok = (v > 0) & (o > 0) & (np.r_[np.nan, raw[:-1]] >= 0.01) & ~np.isnan(hi) & ~np.isnan(sd)
    tier = np.where(ok & (med20 >= 1e5) & (med20 <= 5e6), 0, np.where(ok & (med20 >= 5e3) & (med20 < 1e5), 1, -1))
    bk = {k: CUTS[k][1](np.nan_to_num(feats[k])) for k in CUTS}
    return o, c, raw, tier, bk


def fwd(o, c, h, alive):
    """Gross return open i -> close i+h; a delisted stock keeps its last close, a living one with no full window is NaN."""
    n = len(c)
    j = np.arange(n) + h
    g = c[np.minimum(j, n - 1)] / np.where(o > 0, o, np.nan) - 1
    if alive:
        g[j > n - 1] = np.nan
    return g


def tstat(pairs):
    by = defaultdict(list)
    for d, x in pairs:
        by[d[:7]].append(x)
    m = np.array([np.mean(x) for x in by.values()])
    if len(m) < 3 or m.std(ddof=1) == 0:
        return None
    return round(float(m.mean() / (m.std(ddof=1) / math.sqrt(len(m)))), 2)


def summary(ev):
    """ev: list of (date, net, excess)."""
    if not ev:
        return {"n": 0}
    net = np.array([e[1] for e in sorted(ev)])
    w, l = net[net > 0], net[net <= 0]
    run = best = 0
    for x in net:
        run = run + 1 if x <= 0 else 0
        best = max(best, run)
    return {"n": len(net), "net": round(100 * float(net.mean()), 2), "median": round(100 * float(np.median(net)), 2),
            "hit": round(100 * len(w) / len(net), 1), "avg_win": round(100 * float(w.mean()), 1) if len(w) else None,
            "avg_loss": round(100 * float(l.mean()), 1) if len(l) else None, "max_losing_run": best,
            "top_win_share_of_gains": round(100 * float(w.max() / w.sum()), 1) if len(w) else None,
            "excess": round(100 * float(np.mean([e[2] for e in ev])), 2), "t": tstat([(e[0], e[2]) for e in ev])}


def verdict(a, b):
    if a["n"] < 100 or b["n"] < 100 or a["t"] is None or b["t"] is None:
        return "不可信"
    if a["t"] * b["t"] > 0 and min(abs(a["t"]), abs(b["t"])) >= 3 and (a["t"] < 0 or (a["net"] > 0 and b["net"] > 0)):
        return "有效"
    if a["t"] * b["t"] > 0 and min(abs(a["t"]), abs(b["t"])) >= 2:
        return "一般"
    return "无效"


def main():
    buys, counts = purchases()
    print("[110]", counts, flush=True)
    cal = [r[0] for r in study.load("AXJO.INDX")]
    cpos = {d: i for i, d in enumerate(cal)}
    files = sorted(study.CACHE.glob("*.AU.json"))
    csum = {(k, h): np.zeros((len(cal), 2, CUTS[k][0])) for k in CUTS for h in HS}
    cnum = {key: np.zeros_like(a) for key, a in csum.items()}
    events, matched = [], 0
    for fi, f in enumerate(files):
        rows = study.load(f.name[:-5])
        if len(rows) < 300 or rows[-1][0] < START:
            continue
        rows, _ = study80.fix_consolidations([r + (r[6] * r[5],) for r in rows])
        rows = study80.to_calendar(rows, cal)
        dates = [r[0] for r in rows]
        if len(rows) < 300:
            continue
        o, c, raw, tier, bk = arrays(rows)
        alive = dates[-1] >= cal[-10]
        g = {h: fwd(o, c, h, alive) for h in HS}
        code = f.name.split(".")[0]
        near = np.zeros(len(rows), bool)      # a director purchase in the last 63 sessions: not a control
        last = -10 ** 9
        for day in buys.get(code, []):
            i = bisect_right(dates, day)
            near[i:i + 63] = True
            e = next((j for j in range(i, min(i + 5, len(rows))) if rows[j][5] > 0), None)
            if e is None or dates[e] < START or e - last < 21:
                continue
            last = e
            if tier[e] < 0 or dates[e] not in cpos:
                continue
            matched += 1
            events.append((dates[e], int(tier[e]), {k: int(bk[k][e]) for k in CUTS},
                           {h: float(g[h][e]) for h in HS}, float(2 * cost(raw[e - 1]))))
        ci = np.array([cpos.get(d, -1) for d in dates])
        base = (tier >= 0) & ~near & (ci >= 0) & (np.array(dates) >= START)
        for k in CUTS:
            for h in HS:
                m = base & ~np.isnan(g[h])
                np.add.at(csum[k, h], (ci[m], tier[m], bk[k][m]), np.minimum(g[h][m], CAP))
                np.add.at(cnum[k, h], (ci[m], tier[m], bk[k][m]), 1)
        if fi % 500 == 0:
            print(f"[110] {fi}/{len(files)} events {len(events)}", flush=True)
    res = {"round": 110, "written": "2026-12-16", "extraction": counts, "events_usable": matched, "tests": {}}
    for h in HS:
        for k in CUTS:
            for b in range(CUTS[k][0]):
                for tr, tn in ((0, "能买"), (1, "太薄")):
                    per = {"A": [], "B": []}
                    for d, t, bb, gr, cst in events:
                        ci = cpos[d]
                        if t != tr or bb[k] != b or math.isnan(gr[h]) or cnum[k, h][ci, t, b] < 5:
                            continue
                        ctrl = csum[k, h][ci, t, b] / cnum[k, h][ci, t, b]
                        per["A" if d < SPLIT else "B"].append((d, gr[h] - cst, min(gr[h], CAP) - ctrl))
                    a, bb_ = summary(per["A"]), summary(per["B"])
                    r = {"A": a, "B": bb_}
                    if tr == 0:
                        r["verdict"] = verdict(a, bb_)
                    res["tests"][f"{h}d|{tn}|{NAMES[k][b]}"] = r
    out = Path(os.environ.get("STUDY110_OUT", "out/study110_results.json"))
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    for name, r in res["tests"].items():      # totals only (the same numbers go into ROADMAP); no stock names
        def s(x):
            return f"n{x['n']} net{x.get('net')} med{x.get('median')} hit{x.get('hit')} w{x.get('avg_win')} l{x.get('avg_loss')} run{x.get('max_losing_run')} top{x.get('top_win_share_of_gains')} ex{x.get('excess')} t{x.get('t')}"
        print(f"[110] {name}: A {s(r['A'])} | B {s(r['B'])} | {r.get('verdict', '-')}")


if __name__ == "__main__":
    main()
