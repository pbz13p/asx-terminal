import math
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import study112 as s


def _d(vals, start="2016-01-01"):
    idx = pd.date_range(start, periods=len(vals), freq="D").strftime("%Y-%m-%d")
    return pd.DataFrame({"lr": np.log(vals), "hit": [0.5] * len(vals), "n": [50] * len(vals)}, index=idx)


def test_daily_medians_ratio_in_vol_units():
    P = pd.DataFrame({"date": ["a"] * 40, "f": [4.0] * 40, "y5": [1.0] * 40})
    d = s.daily_medians(P, "f")
    assert abs(math.exp(d.loc["a", "lr"]) - 2.0) < 1e-9 and d.loc["a", "hit"] == 0


def test_compare_and_verdict():
    vals = [1.0 + 0.01 * (i % 5) for i in range(200)]
    drops = set()
    for i in range(0, 200, 8):
        vals[i] = 1.5 + 0.01 * (i % 3)
    d = _d(vals)
    drops = set(d.index[::8])
    c = s.compare(d, drops, "2016-01-01", "2016-12-31")
    assert c["drop_days"] == 25 and c["drop_median_ratio"] >= 1.5 and c["t"] > 2
    assert s.verdict([c, c]) == "成立"
    flat = s.compare(_d([1.3] * 200 + [1.31]), drops, "2016-01-01", "2016-12-31")
    assert s.verdict([flat, flat]) in ("不是大跌特有", "样本不够")
    assert s.verdict([{"drop_days": 3}, c]) == "样本不够"
