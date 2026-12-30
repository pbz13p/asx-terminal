import math
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import study113 as s


def test_capture_drops_half_s2():
    s2col = pd.Series(np.nan, index=[10, 11])
    fit = lambda tr: ("m", 0.8)
    pred = lambda m, te: np.full(len(te), math.exp(1 + 0.4))   # volml returns exp(x + s2/2)
    _, p2 = s.capture((fit, pred), s2col)
    te = pd.DataFrame({"a": [1, 2]}, index=[10, 11])
    out = p2(fit(None), te)
    assert np.allclose(out, math.e) and (s2col == 0.8).all()


def test_metrics_and_verdict():
    n = 400
    dates = [f"2016-01-{1 + i % 20:02d}" for i in range(n)]
    # median forecast exactly right; mean version is x exp(s2/4) = x1.35 in vol units -> misses the 25% band
    s2 = 4 * math.log(1.35)
    P = pd.DataFrame({"date": dates, "f": [1.0] * n, "y5": [1.0] * n, "naive5": [2.0] * n})
    m = s.metrics(P, "f", pd.Series(s2, index=P.index), "2016-01-01", "2016-12-31")
    assert m["hit_median"] == 100.0 and m["hit_mean"] == 0.0
    assert abs(m["ratio_mean"] - 1.35) < 1e-3 and m["beat_median"] == 100.0
    assert s.verdict([m, m]) == "成立"
    bad = dict(m, hit_median=m["hit_mean"] + 4.9)
    assert s.verdict([m, bad]) == "不成立"
    assert s.verdict([{"rows": 0}, m]) == "样本不够"
