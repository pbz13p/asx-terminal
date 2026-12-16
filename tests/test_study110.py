"""Round 110 on made-up data: planted +6% director effect must be found, a placebo must not; form example must not count."""
import gzip, json, os, sys, tempfile
from pathlib import Path
import numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import study, study110 as S

EX = "Nature of change Example: on-market trade, off-market trade, exercise of options, issue of securities under dividend reinvestment plan, participation in buy-back "


def run(effect):
    rng = np.random.default_rng(1)
    tmp = Path(tempfile.mkdtemp())
    study.DATA, study.CACHE = tmp, tmp / "eod"
    (tmp / "eod").mkdir(); (tmp / "ann").mkdir()
    cal = [str(d) for d in np.arange("2013-06-03", "2026-12-01", dtype="datetime64[D]") if np.is_busday(d)]
    (tmp / "eod/AXJO.INDX.json").write_text(json.dumps([[d, 1, 1, 1, 1, 1, 1] for d in cal]))
    for s in range(60):
        n = len(cal)
        r = rng.normal(0, 0.02, n)
        docs = {}
        for i in (range(400, n - 60, 120) if s < 30 else []):   # same dates, so no control is about to have its own purchase
            docs[str(i)] = {"headline": "Change of Director's Interest Notice", "date": cal[i], "text": EX + "On-market purchase"}
            r[i + 2:i + 12] += effect / 10
        c = np.exp(np.cumsum(r - 0.0002)); c = c / c[0]
        o = np.r_[c[0], c[:-1]]
        (tmp / f"eod/S{s:02d}.AU.json").write_text(json.dumps([[d, float(a), float(b), float(b), float(b), float(b), 1000000] for d, a, b in zip(cal, o, c)]))
        (tmp / f"ann/S{s:02d}.json.gz").write_bytes(gzip.compress(json.dumps({"code": f"S{s:02d}", "docs": docs}).encode()))
    os.environ["STUDY110_OUT"] = str(tmp / "o.json")
    S.main()
    return json.loads((tmp / "o.json").read_text())


assert S.is_buy(EX + "On-market purchase") and not S.is_buy(EX + "Shares acquired under placement")
assert S.is_buy(EX + "Shares acquired under placement", strip=False)      # what round 100's rule let through
assert not S.is_buy(EX + "on-market sale")
# no look-ahead: changing prices from the entry day on must not change features
hit = run(0.06)["tests"]
zero = run(0.0)["tests"]
k = "21d|能买|波动<3%"      # all events fall in this bucket; same seed, so noise cancels: the difference is the planted 6%
dif = [hit[k][p]["excess"] - zero[k][p]["excess"] for p in "AB"]
print("planted 6%, measured", dif, "zero-effect t", [zero[k][p]["t"] for p in "AB"])
assert all(5 < x < 7 for x in dif), dif
assert all(r["verdict"] in ("无效", "不可信") for k, r in zero.items() if "能买" in k)
rng = np.random.default_rng(2)
c = np.exp(np.cumsum(rng.normal(0, .02, 600)))
mk = lambda c: [("d", x, x, x, x, 1e6, x, 1e6 * x) for x in c]
a = S.arrays(mk(c)); c2 = c.copy(); c2[500:] *= 3; b = S.arrays(mk(c2))
assert all(a[4][k][500] == b[4][k][500] for k in a[4]) and a[3][500] == b[3][500]
print("ok")
