"""Round 111: 核对工具 (data check, not a strategy; written 2026-12-19 before seeing the numbers).

Why: the 4th weekly volatility score (forecasts of 2026-12-11) came out at 28.3%, far below 45.5%. voltrack locks a score
the first time 5 sessions exist, and this one was locked ~9 hours after the Friday close, so the last bar might not have
been final. This script re-downloads the daily bars, re-scores every recorded week with the same voltrack code and compares.
It never changes out/vol_track.json.
Also checks research/weekly/<latest>.json (index, sector and mover figures from news sites) against EODHD, and looks for
splits / consolidations in the movers. Trials registered: 0.
The public Actions log prints only aggregates and OK / DIFF marks, never EODHD prices.
"""
import json
import math
import os
import statistics as st
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path

import study
import voltrack
from providers.eodhd import EodhdProvider

SECTOR = {"通信": "XTJ", "公用事业": "XUJ", "能源": "XEJ", "科技": "XIJ", "医疗": "XHJ", "工业": "XNJ", "原材料": "XMJ",
          "必需消费": "XSJ", "地产信托": "XPJ", "可选消费": "XDJ", "金融": "XFJ"}


def clean(bars):
    """API bars -> [(date, adjusted close)] with the same filter as voltrack.realised (no halted days)."""
    return [(r["date"], r["adjusted_close"]) for r in bars if (r.get("adjusted_close") or 0) > 0 and r.get("volume")]


def week_change(rows, base_day, last_day):
    """% change between two exact dates; rows = {date: price}. None when either day is missing."""
    a, b = rows.get(base_day), rows.get(last_day)
    return 100 * (b / a - 1) if a and b else None


def compare(said, real, tol):
    return "NO DATA" if real is None else "OK" if abs(said - real) <= tol else f"DIFF by {said - real:+.2f}"


def main():
    P = EodhdProvider()
    start = (date.today() - timedelta(days=60)).isoformat()

    def bars(sym):
        try:
            return P._get(f"eod/{sym}", **{"from": start})
        except Exception:
            return []
    T = voltrack.load()
    codes = sorted({it["code"] for W in T["weeks"].values() for it in W["items"]})
    with ThreadPoolExecutor(6) as ex:
        fresh = dict(zip(codes, ex.map(lambda c: clean(bars(f"{c}.AU")), codes)))
    old = {}
    for day in sorted(T["weeks"]):
        W = T["weeks"][day]
        for h in voltrack.HORIZONS:
            locked = (W.get("score") or {}).get(str(h))
            new = voltrack.score_items(W["items"], h, lambda c: voltrack.realised(c, day, h, fresh))
            if not new and not locked:
                continue
            e, changed = [], 0
            for it in W["items"]:
                y, y0 = voltrack.realised(it["code"], day, h, fresh), voltrack.realised(it["code"], day, h, old)
                if y and it.get(f"vol{h}"):
                    e.append(math.log(it[f"vol{h}"] / y))
                    changed += bool(y0 is None or abs(y0 / y - 1) > 0.01)
            print(f"[check] {day} h{h} locked {locked} | fresh {new} | median forecast/realised "
                  f"{math.exp(st.median(e)) if e else 0:.2f} | realised differs from cache: {changed}")
    print("[check] codes without fresh bars:", sum(1 for v in fresh.values() if not v))

    files = sorted(Path("research/weekly").glob("*.json"))
    f = files[-1]
    J = json.loads(f.read_text(encoding="utf-8"))
    last = os.environ.get("WEEK_END") or J["week_end"]
    # base = the previous week's last session (2026-12-26: a short week ends on a Thursday, so "last - 7 days" was wrong)
    prev = [json.loads(g.read_text(encoding="utf-8"))["week_end"] for g in files]
    prev = [d for d in prev if d < last]
    base = os.environ.get("WEEK_BASE") or (prev[-1] if prev else (date.fromisoformat(last) - timedelta(days=7)).isoformat())
    print(f"[week] {base} -> {last}")
    # weekly % change of every index and sector (percentages only, no index levels or prices in the public log)
    for label, code in [("ASX 200", "XJO"), ("小盘指数", "XSO")] + list(SECTOR.items()):
        rows = {r["date"]: r["close"] for r in bars(f"{P.INDEX_SYMBOLS[code]}.INDX") if r.get("close")}
        w = week_change(rows, base, last)
        print(f"[week] {label} {code}: {'NO DATA' if w is None else f'{w:+.2f}%'}")
    # biggest weekly moves among the volatility-tracked stocks (~200 larger names; percentages only)
    mv = []
    for c, rows in fresh.items():
        d = dict(rows)
        w = week_change(d, base, last)
        if w is not None:
            mv.append((w, c))
    mv.sort()
    print("[week] tracked stocks up most:", ", ".join(f"{c} {w:+.1f}%" for w, c in mv[::-1][:8]))
    print("[week] tracked stocks down most:", ", ".join(f"{c} {w:+.1f}%" for w, c in mv[:8]))
    if J["week_end"] != last:
        return
    for label, code, said in ([(s["name"], SECTOR[s["name"]], s["chg"]) for s in J.get("sectors") or [] if s["name"] in SECTOR]
                              + [(i["name"], i["code"], i["chg"]) for i in J.get("indices") or []]):
        rows = {r["date"]: r["close"] for r in bars(f"{P.INDEX_SYMBOLS[code]}.INDX") if r.get("close")}
        print(f"[weekly] {label} {code}: {compare(said, week_change(rows, base, last), 0.06)}")
    for m in J.get("movers") or []:
        b = [r for r in bars(f"{m['code']}.AU") if r.get("close")]
        raw, adj = {r["date"]: r["close"] for r in b}, {r["date"]: r.get("adjusted_close") for r in b}
        try:
            sp = [s["date"] for s in P._get(f"splits/{m['code']}.AU", **{"from": start}) or []]
        except Exception:
            sp = "unknown"
        wk = sorted(r["close"] * (r.get("volume") or 0) for r in b if base < r["date"] <= last)
        print(f"[weekly] {m['code']}: raw {compare(m['chg'], week_change(raw, base, last), 0.06)} | adjusted "
              f"{compare(m['chg'], week_change(adj, base, last), 0.06)} | price "
              f"{compare(m['price'], raw.get(last), 0.0051)} | splits {sp} | median day value over A$200k: "
              f"{bool(wk) and wk[len(wk) // 2] >= 200_000}")
    Path(os.environ.get("STUDY111_OUT", "out/study111_results.json")).write_text(json.dumps({"round": 111, "checked": f.name}), encoding="utf-8")


if __name__ == "__main__":
    main()
