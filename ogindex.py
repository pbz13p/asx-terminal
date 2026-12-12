"""小盘油气指数 (round 109, Frank 2026-12-12): serve the index built by study109.py (quick-results branch, encrypted) to
the terminal -- chart candles for the index codes, rows for the 行业页 board, and today's member lists.

Codes: OG200 / OG500 = equal weight, cap < A$200m / A$500m; OG200W / OG500W = cap-weighted (each member <= 15%).
The series is rebuilt by GitHub Actions after each day's prices; it only has closes, so each bar is flat (o = h = l = c).
"""
import threading
import time

CODES = {"OG200": ("200_eq", "小盘油气 2 亿以下（等权）"), "OG500": ("500_eq", "小盘油气 5 亿以下（等权）"),
         "OG200W": ("200_cap", "小盘油气 2 亿以下（市值加权）"), "OG500W": ("500_cap", "小盘油气 5 亿以下（市值加权）")}
_cache = {"t": 0, "data": None}
_lock = threading.Lock()


def load(fetch_result):
    with _lock:
        if _cache["data"] is None or time.time() - _cache["t"] > 1800:
            _cache["data"] = fetch_result("study109_results.json", branch="quick-results")
            _cache["t"] = time.time()
        return _cache["data"]


def candles(code, fetch_result):
    key = CODES[code][0]
    rows = (load(fetch_result).get("series") or {}).get(key) or []
    out, prev = [], None
    for d, v in rows:   # closes only: open = previous close, so each bar shows the day's move like an index candle
        o = v if prev is None else prev
        out.append({"t": d, "o": o, "h": max(o, v), "l": min(o, v), "c": v, "v": 0})
        prev = v
    return out


def quote(code, fetch_result):
    key = CODES[code][0]
    rows = (load(fetch_result).get("series") or {}).get(key) or []
    if len(rows) < 2:
        return None
    return {"code": code, "last": rows[-1][1], "prev": rows[-2][1], "open": rows[-2][1], "high": None, "low": None,
            "volume": 0, "time": None, "spark": [v for _, v in rows[-40:]]}


def board_rows(fetch_result):
    data = load(fetch_result)
    out = []

    def chg(rows, n):
        return round(100 * (rows[-1][1] / rows[-1 - n][1] - 1), 1) if len(rows) > n and rows[-1 - n][1] else None
    for code, (key, label) in CODES.items():
        rows = (data.get("series") or {}).get(key) or []
        if len(rows) < 30:
            continue
        ma = sum(v for _, v in rows[-200:]) / 200 if len(rows) >= 200 else None
        out.append({"group": "小盘", "code": code, "label": label, "gics": None, "asof": rows[-1][0], "last": round(rows[-1][1], 1),
                    "d1": chg(rows, 1), "w1": chg(rows, 5), "m1": chg(rows, 21), "m3": chg(rows, 63), "y1": chg(rows, 252),
                    "above200": (rows[-1][1] >= ma) if ma else None, "ma200_gap": round(100 * (rows[-1][1] / ma - 1), 1) if ma else None,
                    "custom": True})
    return out


def members(fetch_result):
    data = load(fetch_result)
    return {"today": data.get("today"), "quarter": data.get("quarter"), "built": data.get("built"),
            "lists": data.get("today_members") or {}, "stats": data.get("stats") or {}}
