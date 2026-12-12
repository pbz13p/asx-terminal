"""Round 109: 澳股小盘油气指数（Frank 2026-12-12）

The official energy index (AXEJ) is mostly Woodside + Santos; Frank wants an index of the small oil & gas names he
actually holds or watches (CND, PCL, IVZ, OMA ...), with the member lists.

Rules written 2026-12-12 BEFORE any output was seen:

WHO IS OIL & GAS   Per company and per quarter, from its own announcement headlines over the previous 24 months
    (data/ann, delisted companies included):
      og    = headlines with an oil/gas word (oil, gas, petroleum, LNG, hydrocarbon, spud, barrels, bopd, boe, mmscf,
              bcf, tcf, condensate, prospective/contingent resource(s), reservoir, permit codes EP/PEL/PPL/ATP/PL/WA-,
              "well" next to a number, e.g. "Musuma-1 well")
      other = headlines with another commodity word (gold, lithium, copper, nickel, uranium, coal, rare earth, graphite,
              iron ore, zinc, silver, vanadium, manganese, helium, hydrogen, assay, g/t, mineral resource, ore)
    A report / update headline (quarterly, activities, annual or half-year report, presentation, update) with no keyword
    counts by the first 4,000 characters of its stored text: >= 3 oil/gas words and >= 2 x the other-commodity words
    (first run used headlines only and missed CND / PCL, whose headlines rarely say "oil" or "gas").
    member when og >= 4 and og >= 2 x other. Company name containing Oil / Gas / Petroleum adds 3 to og.
    Coal seam gas counts as gas; helium and natural hydrogen do not (Frank asked for oil & gas).
    For companies still listed, ASX's own sector must also be Energy in every quarter (drops miners, power retailers
    and drilling-services firms that mention gas; changed after the first look at the quarterly winners).
SIZE    Market cap = raw close x shares on issue. Shares on issue come from the company's own documents:
      - top-20 holder tables in annual reports (total = sum of shares / sum of percent),
      - "shares on issue" / "ordinary shares quoted" lines in quarterlies, Appendix 2A/3B, reports (largest per doc),
      - today: ASX's company page (listed companies only).
    Between observations the last one carries forward; a consolidation detected in the raw price (round 80 rule)
    divides the carried shares by its ratio; before the first observation the first one is used (flagged).
    Two indices: cap < A$200m and cap < A$500m, 20-day average cap at the rebalance date.
TRADABLE   raw close >= 0.2c, average $ traded over the previous 20 trading days >= A$5,000, >= 60 days of history.
           (first run: median >= A$10,000 dropped thinly traded names like CND; changed before any index return was used)
REBALANCE  Quarter ends (Mar/Jun/Sep/Dec); members fixed until the next quarter end, effective the next session.
WEIGHTS    Equal (each member 1/n at the rebalance, then drifts) and cap-weighted (each member capped at 15%,
           excess spread pro rata). Delisted / suspended members keep their last price until the next rebalance.
PRICES     Adjusted closes, unadjusted consolidations fixed (study80.fix_consolidations), XJO calendar.
LEVELS     1000 at the first rebalance (2015-01-01 on). Compared with AXEJ (ASX 200 energy), AXSO (Small Ords) and
           AXJO. Reported: yearly returns, max drawdown, worst year, correlation with AXEJ, members per quarter, and
           today's member list with cap, price, 1 m / 3 m / 1 y returns and where each number came from.
"""
import gzip
import json
import os
import re
import time
from bisect import bisect_left, bisect_right
from collections import defaultdict
from pathlib import Path

import numpy as np

import study
import study80

OUT = Path(os.environ.get("STUDY109_OUT", "out/study109_results.json"))
ANN = study.DATA / "ann"
START = "2015-01-01"
CAPS = (200e6, 500e6)
MAXW = 0.15
EXCLUDE = {"SRJ", "ALI"}   # 2026-12-12 first look: SRJ engineering services, ALI a listed investment company

OG = re.compile(r"\b(oil|gas|petroleum|lng|hydrocarbons?|spud\w*|barrels?|bopd|boe\w*|mmscf\w*|bcf|tcf|condensate|"
                r"(prospective|contingent) resources?|reservoirs?|(ep|pel|ppl|atp|pl|ep[ap]?)\s?-?\d{2,4}|wa-\d+|"
                r"[a-z]+-\d+[a-z]?\s+(well|spud|drill\w*))\b", re.I)
OTHER = re.compile(r"\b(gold|lithium|copper|nickel|uranium|coal|rare earths?|ree|graphite|iron ore|zinc|silver|vanadium|"
                   r"manganese|helium|hydrogen|assays?|g/t|mineral resources?|ore|cobalt|tin|tungsten|mineral sands|potash|"
                   r"phosphate|antimony|bauxite|kaolin|platinum|pge|palladium)\b", re.I)
REPORT = re.compile(r"quarterly|activities|annual report|half[- ]year|presentation|update", re.I)
NAME_OG = re.compile(r"\b(oil|gas|petroleum)\b", re.I)
CSG = re.compile(r"coal seam gas|csg", re.I)
SH1 = re.compile(r"(?:shares|securities)\s+(?:currently\s+)?on\s+issue\D{0,60}?(\d{1,3}(?:,\d{3}){2,}|\d{7,11})", re.I)
SH2 = re.compile(r"(\d{1,3}(?:,\d{3}){2,}|\d{7,11})\s+(?:fully\s+paid\s+)?ordinary\s+shares?(?=[^.\n]{0,60}"
                 r"(on\s+issue|quoted|total|issued capital))", re.I)


def num(s):
    return int(s.replace(",", ""))


def doc_shares(text):
    if not text:
        return None
    v = [num(m.group(1)) for m in SH1.finditer(text)] + [num(m.group(1)) for m in SH2.finditer(text)]
    v = [x for x in v if 1e6 <= x <= 6e10]
    return max(v) if v else None


def top20_total(text):
    import study100
    try:
        s = study100.parse_top20(text)
    except Exception:
        return None
    if not s:
        return None
    sh = sum(r[1] for r in s["rows"])
    pc = sum(r[2] for r in s["rows"])
    if pc < 3 or sh <= 0:
        return None
    tot = sh / pc * 100
    return int(tot) if 1e6 <= tot <= 6e10 else None


def consolidations(rows):
    """(date, ratio) of unadjusted consolidations in the raw close -- same rule as study80.fix_consolidations."""
    out = []
    for i in range(1, len(rows)):
        a0, a1 = rows[i - 1][6], rows[i][6]
        if not a0 or a0 <= 0:
            continue
        r = a1 / a0
        if r < 3:
            continue
        vb = study80.med([x[5] for x in rows[max(0, i - 20):i]])
        va = study80.med([x[5] for x in rows[i:i + 5]])
        if vb > 0 and va / vb < 1.0:
            out.append((rows[i][0], r))
    return out


def quarter_ends(cal):
    out, seen = [], set()
    for i in range(len(cal) - 1):
        a, b = cal[i], cal[i + 1]
        if a[5:7] in ("03", "06", "09", "12") and a[:7] != b[:7] and a >= "2014-12-01":
            out.append(i)
    return out


def item_flags(it, docs):
    """(og, other) flags of one announcement: its headline, plus its stored text when there is one."""
    h = it.get("headline", "")
    g = bool(OG.search(h)) or bool(CSG.search(h))
    o = bool(OTHER.search(h)) and not CSG.search(h) and not g
    t = (docs.get(it.get("ids")) or {}).get("text", "") if not g and not o and REPORT.search(h) else ""
    if t:
        t = t[:4000]   # the first page or two says what the company does; whole texts took > 20 minutes
        ng, no = len(OG.findall(t)), len(OTHER.findall(t))
        g = ng >= 3 and ng >= 2 * no
        o = no >= 3 and no > ng
    return g, o


def classify(listed, name, day):
    """og / other counts over the 24 months up to `day` (listed is sorted by date and carries precomputed flags)."""
    lo = f"{int(day[:4]) - 2}{day[4:]}"
    og = other = 0
    for it in listed:
        d = it.get("date", "")[:10]
        if d <= lo:
            continue
        if d > day:
            break
        og += it["_g"]
        other += it["_o"]
    if NAME_OG.search(name or ""):
        og += 3
    return og, other


def load_names():
    try:
        rows = study.api("exchange-symbol-list/AU") + study.api("exchange-symbol-list/AU", delisted=1)
        return {r["Code"]: r.get("Name", "") for r in rows if r.get("Code")}
    except Exception:
        return {}


def current_info(code):
    try:
        import company   # header / key-statistics only (company.profile would also fetch the annual report PDF)
        info = company.asx_info(code)
        h, a, s = info.get("header") or {}, info.get("about") or {}, info.get("key-statistics") or {}
        P = company._pick
        return {"shares": P(s, "numOfShares", "sharesOnIssue", "sharesIssued") or P(h, "numOfShares"),
                "sector": P(h, "sector") or P(a, "sector"), "industry": P(h, "industryGroup", "industry") or P(a, "industry"),
                "name": P(h, "displayName", "name")}
    except Exception as e:
        return {"err": type(e).__name__}


def main():
    t0 = time.time()
    ax = study.load("AXJO.INDX")
    cal = [r[0] for r in ax]
    qe = quarter_ends(cal)
    names = load_names()
    today = cal[-1]
    co = {}   # code -> dict
    n_files = 0
    for f in sorted(ANN.glob("*.json.gz")):
        n_files += 1
        try:
            d = json.loads(gzip.decompress(f.read_bytes()))
        except Exception:
            continue
        code = d.get("code", f.name[:-8])
        listed = sorted((it for it in d.get("listed", []) if it.get("date")), key=lambda x: x["date"])
        if not listed:
            continue
        name = names.get(code, d.get("name", ""))
        docs = d.get("docs", {})
        for it in listed:
            it["_g"], it["_o"] = item_flags(it, docs)
        # quick screen: some oil/gas announcements at all
        if not NAME_OG.search(name) and sum(it["_g"] for it in listed) < 4:
            continue
        obs = []
        for it in listed:
            t = (docs.get(it.get("ids")) or {}).get("text", "")
            if not t:
                continue
            v = top20_total(t) if re.search(r"annual report", it.get("headline", ""), re.I) else None
            src = "top20"
            if v is None:
                v, src = doc_shares(t), "doc"
            if v:
                obs.append((it["date"][:10], v, src))
        co[code] = {"name": name, "listed": listed, "obs": obs}
    print(f"[109] {n_files} announcement files, {len(co)} oil/gas candidates, {time.time() - t0:.0f}s", flush=True)

    # prices
    px = {}
    for code in list(co):
        rows = study.load(code + ".AU")
        if len(rows) < 60:
            del co[code]
            continue
        rows = [r + (r[6] * r[5],) for r in rows]
        cons = consolidations(rows)
        rows, _ = study80.fix_consolidations(rows)
        rows = study80.to_calendar(rows, cal)
        px[code] = {"d": [r[0] for r in rows], "c": np.array([r[4] for r in rows]),
                    "raw": np.array([r[6] for r in rows]), "val": np.array([r[7] for r in rows]), "cons": cons}

    # today's shares for companies still trading
    live = [c for c in co if px[c]["d"][-1] >= cal[-5]]
    info = {}
    for c in live:
        info[c] = current_info(c)
        s = info[c].get("shares")
        if s:
            try:
                if int(float(s)) >= 1e6:   # ASX returned a negative / tiny share count for ALD (2026-12-12)
                    co[c]["obs"].append((today, int(float(s)), "asx"))
            except ValueError:
                pass
    print(f"[109] prices for {len(px)}, {len(live)} still trading, ASX info {time.time() - t0:.0f}s", flush=True)

    def shares_at(code, day):
        obs = sorted(co[code]["obs"])
        if not obs:
            return None, "none"
        # drop isolated outliers: > 3x away from both neighbours
        clean = []
        for k, o in enumerate(obs):
            nb = [obs[j][1] for j in (k - 1, k + 1) if 0 <= j < len(obs)]
            if nb and all(max(o[1], x) / min(o[1], x) > 3 for x in nb) and o[2] != "asx":
                continue
            clean.append(o)
        obs = clean or obs
        k = bisect_right([o[0] for o in obs], day) - 1
        if k < 0:
            return obs[0][1], "first-obs"
        s, d0 = obs[k][1], obs[k][0]
        for dc, r in px[code]["cons"]:   # consolidation after the observation: shares shrink by the same ratio
            if d0 < dc <= day:
                s = s / r
        return s, obs[k][2]

    # members per quarter
    members = {}   # qi -> {cap: [(code, mcap, src)]}; the last trading day too, for today's list (not used by the index)
    now = len(cal) - 1
    diag = {}
    for qi in qe + ([now] if now not in qe else []):
        day = cal[qi]
        if day < "2014-12-01":
            continue
        rows = []
        for code, c in co.items():
            p = px[code]
            i = bisect_right(p["d"], day) - 1
            if i < 60 or p["d"][i] < cal[max(0, qi - 5)]:
                continue
            og, oth = classify(c["listed"], c["name"], day)
            why = "excluded (services, not an explorer/producer)" if code in EXCLUDE else None
            if why:
                pass
            elif p["raw"][i] < 0.002 or np.mean(p["val"][i - 19:i + 1]) < 5000:
                why = "liquidity"
            elif og < 4 or og < 2 * oth:
                why = f"not oil/gas ({og} vs {oth})"
            if qi == now:
                diag[code] = why
            if why:
                continue
            if code in info and info[code].get("sector") and "energy" not in str(info[code]["sector"]).lower():
                diag[code] = f"ASX sector {info[code]['sector']}"
                continue
            sh, src = shares_at(code, day)
            if not sh or sh < 1e6:
                if qi == now:
                    diag[code] = "no shares"
                continue
            if qi == now:
                diag[code] = round(float(np.mean(p["raw"][i - 19:i + 1])) * sh / 1e6, 1)
            mcap = float(np.mean(p["raw"][i - 19:i + 1])) * sh
            rows.append((code, mcap, src, og, oth))
        members[qi] = {cap: [r for r in rows if r[1] < cap] for cap in CAPS}

    # index levels
    out_series = {}
    qdiag = {}
    for cap in CAPS:
        for wmode in ("eq", "cap"):
            lvl, dates = [], []
            level = 1000.0
            qlist = [q for q in qe if q in members and q != now]
            for k, qi in enumerate(qlist):
                end = qlist[k + 1] if k + 1 < len(qlist) else len(cal) - 1
                mem = members[qi][cap]
                if not mem:
                    continue
                if wmode == "eq":
                    w = np.ones(len(mem)) / len(mem)
                else:
                    w = np.array([m[1] for m in mem], float)
                    w = w / w.sum()
                    for _ in range(50 if len(w) * MAXW > 1 else 0):   # too few members to cap: plain cap weights
                        over = w > MAXW + 1e-12
                        if not over.any():
                            break
                        ex = (w[over] - MAXW).sum()
                        w[over] = MAXW
                        if (~over).sum() == 0 or w[~over].sum() <= 0:
                            break
                        w[~over] += ex * w[~over] / w[~over].sum()
                if wmode == "eq" and cap == CAPS[0]:   # diagnostics: each member's return over the quarter
                    qret = []
                    for code, *_ in mem:
                        p = px[code]
                        i0 = bisect_right(p["d"], cal[qi]) - 1
                        i1 = bisect_right(p["d"], cal[end]) - 1
                        qret.append((code, round(float(p["c"][i1] / p["c"][i0] - 1) * 100, 1)))
                    qret.sort(key=lambda x: -x[1])
                    qdiag[cal[qi]] = {"n": len(mem), "best": qret[:3], "worst": qret[-2:],
                                      "median": float(np.median([x[1] for x in qret]))}
                base = []
                for code, *_ in mem:
                    p = px[code]
                    i = bisect_right(p["d"], cal[qi]) - 1
                    base.append(p["c"][i])
                for t in range(qi + 1, end + 1):
                    day = cal[t]
                    v = 0.0
                    for (code, *_), wi, b in zip(mem, w, base):
                        p = px[code]
                        i = bisect_right(p["d"], day) - 1
                        v += wi * p["c"][i] / b
                    dates.append(day)
                    lvl.append(level * v)
                level = lvl[-1] if lvl else level
            out_series[f"{int(cap / 1e6)}_{wmode}"] = (dates, lvl)

    # benchmarks on the same dates
    bench = {}
    for sym in ("AXEJ.INDX", "AXSO.INDX", "AXJO.INDX"):
        r = study.load(sym)
        if r:
            bench[sym.split(".")[0]] = dict((x[0], x[4]) for x in r)

    def stats(dates, lvl):
        a = np.array(lvl)
        dd = float((a / np.maximum.accumulate(a) - 1).min())
        yr = {}
        for d, v in zip(dates, lvl):
            yr.setdefault(d[:4], [v, v])[1] = v
        prev, ys = 1000.0, {}
        for y in sorted(yr):
            ys[y] = round((yr[y][1] / prev - 1) * 100, 1)
            prev = yr[y][1]
        return {"maxdd": round(dd * 100, 1), "years": ys, "last": round(float(a[-1]), 1),
                "total": round((a[-1] / 1000 - 1) * 100, 1)}

    res = {"rules": __doc__, "built": time.strftime("%Y-%m-%d %H:%M"), "today": today, "candidates": len(co),
           "series": {}, "stats": {}, "bench": {}, "members": {}, "today_members": {}}
    for k, (dates, lvl) in out_series.items():
        res["series"][k] = [[d, round(v, 2)] for d, v in zip(dates, lvl)]
        res["stats"][k] = stats(dates, lvl) if lvl else None
        if lvl and "AXEJ" in bench:
            e = bench["AXEJ"]
            pairs = [(v, e[d]) for d, v in zip(dates, lvl) if d in e]
            a = np.diff(np.log([p[0] for p in pairs]))
            b = np.diff(np.log([p[1] for p in pairs]))
            res["stats"][k]["corr_axej"] = round(float(np.corrcoef(a, b)[0, 1]), 2)
    d0 = res["series"]["500_eq"][0][0] if res["series"].get("500_eq") else START
    for b, m in bench.items():
        ks = sorted(x for x in m if x >= d0)
        if ks:
            base = m[ks[0]]
            res["bench"][b] = [[x, round(m[x] / base * 1000, 2)] for x in ks]
            res["stats"][b] = stats(ks, [m[x] / base * 1000 for x in ks])
    for qi, mm in members.items():
        res["members"][cal[qi] + (" (today)" if qi == now else "")] = {str(int(cap / 1e6)): sorted([r[0] for r in mm[cap]]) for cap in CAPS}
    # today's list
    lastq = now
    for cap in CAPS:
        rows = []
        for code, mcap, src, og, oth in sorted(members[lastq][cap], key=lambda r: -r[1]):
            p = px[code]
            c = p["c"]

            def ret(n):
                return round((c[-1] / c[-1 - n] - 1) * 100, 1) if len(c) > n and c[-1 - n] > 0 else None
            sh_now, src_now = shares_at(code, today)
            rows.append({"code": code, "name": co[code]["name"], "mcap": round(mcap / 1e6, 1),
                         "mcap_last": round(p["raw"][-1] * sh_now / 1e6, 1) if sh_now else None,
                         "in_index_now": code in {r[0] for r in members[qe[-1]][cap]},
                         "price": float(p["raw"][-1]), "r1m": ret(21), "r3m": ret(63), "r1y": ret(250),
                         "shares_src": src_now, "og": og, "other": oth,
                         "industry": (info.get(code) or {}).get("industry")})
        res["today_members"][str(int(cap / 1e6))] = rows
    res["quarter"] = cal[qe[-1]]
    res["quarters"] = qdiag
    res["diag_today"] = {c: diag.get(c, "not trading / short history") for c in sorted(co)}
    res["names"] = {c: co[c]["name"] for c in co}
    res["coverage"] = {"with_shares": sum(1 for c in co.values() if c["obs"]),
                       "first_obs_used": sum(1 for mm in members.values() for r in mm[500e6] if r[2] == "first-obs")}
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(res, ensure_ascii=False, default=float), encoding="utf-8")
    for k, s in res["stats"].items():
        print(k, s and {x: s[x] for x in ("total", "maxdd", "last")}, flush=True)
    print(f"[109] done {time.time() - t0:.0f}s", flush=True)


if __name__ == "__main__":
    main()
