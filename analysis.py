"""Intraday statistics and alert rules. Bars are (timestamp, open, high, low, close, volume)."""
import math


def _rsi(closes, n=14):
    if len(closes) <= n:
        return None
    gains = losses = 0.0
    for i in range(1, n + 1):
        d = closes[i] - closes[i - 1]
        gains += max(d, 0)
        losses += max(-d, 0)
    ag, al = gains / n, losses / n
    for i in range(n + 1, len(closes)):
        d = closes[i] - closes[i - 1]
        ag = (ag * (n - 1) + max(d, 0)) / n
        al = (al * (n - 1) + max(-d, 0)) / n
    if al == 0:
        return 100.0
    return 100 - 100 / (1 + ag / al)


def analyze(price, prev_close, bars):
    """Reference version of kernels.Session.live(): intraday stats from 1-minute bars, recalculated in full. Any field may be None when there is too little data."""
    closes = [b[4] for b in bars]
    s = {"price": price, "bars": len(bars), "day_pct": None, "sma20": None, "rsi": None,
         "vwap": None, "mom5": None, "z": None, "signal": "n/a"}
    if price is None:
        return s
    if prev_close:
        s["day_pct"] = (price / prev_close - 1) * 100
    if len(closes) >= 20:
        s["sma20"] = sum(closes[-20:]) / 20
    s["rsi"] = _rsi(closes)
    vol = sum(b[5] for b in bars)
    if vol > 0:
        s["vwap"] = sum(b[4] * b[5] for b in bars) / vol
    if len(closes) >= 6:
        s["mom5"] = (closes[-1] / closes[-6] - 1) * 100
    rets = [closes[i] / closes[i - 1] - 1 for i in range(1, len(closes))][-61:]
    if len(rets) >= 21:
        base = rets[:-1]
        mean = sum(base) / len(base)
        sd = math.sqrt(sum((r - mean) ** 2 for r in base) / len(base))
        if sd > 0:
            s["z"] = (rets[-1] - mean) / sd
    votes = [price > s[k] for k in ("vwap", "sma20") if s[k] is not None]
    if s["rsi"] is not None:
        votes.append(s["rsi"] > 50)
    if votes:
        up = sum(votes)
        s["signal"] = "Bullish" if up == len(votes) else "Bearish" if up == 0 else "Mixed"
    return s


def evaluate_alerts(item, prev, cur, rules):
    """Edge-triggered rules: fire when a condition becomes true between prev and cur.

    Returns [(rule, {text values})]; the wording lives in i18n.py.
    """
    out = []
    if prev is None or cur["price"] is None or prev["price"] is None:
        return out
    p0, p1 = prev["price"], cur["price"]

    def crossed_up(a0, a1, level):
        return a0 is not None and a1 is not None and level is not None and a0 < level <= a1

    def crossed_down(a0, a1, level):
        return a0 is not None and a1 is not None and level is not None and a0 > level >= a1

    if crossed_up(p0, p1, item.get("above")):
        out.append(("price_above", {"v": item["above"]}))
    if crossed_down(p0, p1, item.get("below")):
        out.append(("price_below", {"v": item["below"]}))
    m0, m1, lim = prev["mom5"], cur["mom5"], rules["move_5m_pct"]
    if m1 is not None and abs(m1) >= lim and (m0 is None or abs(m0) < lim):
        out.append(("move_5m", {"v": f"{m1:+.2f}%"}))
    if crossed_up(prev["rsi"], cur["rsi"], rules["rsi_overbought"]):
        out.append(("rsi_high", {"v": f"{cur['rsi']:.0f}"}))
    if crossed_down(prev["rsi"], cur["rsi"], rules["rsi_oversold"]):
        out.append(("rsi_low", {"v": f"{cur['rsi']:.0f}"}))
    if prev["vwap"] and cur["vwap"]:
        if p0 < prev["vwap"] and p1 >= cur["vwap"]:
            out.append(("vwap_up", {}))
        elif p0 > prev["vwap"] and p1 <= cur["vwap"]:
            out.append(("vwap_down", {}))
    if cur["z"] is not None and abs(cur["z"]) >= rules["spike_zscore"] and cur["bars"] != prev["bars"]:
        out.append(("spike", {"v": f"{cur['z']:+.1f}"}))
    d0, d1, dl = prev["day_pct"], cur["day_pct"], rules["day_move_pct"]
    if d1 is not None and d0 is not None and abs(d1) >= dl > abs(d0):
        out.append(("day_move", {"v": f"{d1:+.2f}%"}))
    return out
