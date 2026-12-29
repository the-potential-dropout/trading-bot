"""Selectable strategies. Long-only.

Each strategy maps bars -> a list of target weights (0..1), one per bar. The weight at index i uses
only bars[0..i], so the backtest and the live paper trader run exactly the same code.
A bar is (timestamp, open, high, low, close, volume).
"""
import math


def sma(x, n):
    out, s = [None] * len(x), 0.0
    for i, v in enumerate(x):
        s += v
        if i >= n:
            s -= x[i - n]
        if i >= n - 1:
            out[i] = s / n
    return out


def rsi(x, n):
    out, ag, al = [None] * len(x), 0.0, 0.0
    for i in range(1, len(x)):
        d = x[i] - x[i - 1]
        up, dn = max(d, 0.0), max(-d, 0.0)
        if i <= n:
            ag, al = ag + up / n, al + dn / n
        else:
            ag, al = (ag * (n - 1) + up) / n, (al * (n - 1) + dn) / n
        if i >= n:
            out[i] = 100.0 if al == 0 else 100 - 100 / (1 + ag / al)
    return out


def ann_vol(x, n=20, per_year=252):
    out = [None] * len(x)
    r = [0.0] + [math.log(x[i] / x[i - 1]) for i in range(1, len(x))]
    for i in range(n, len(x)):
        w = r[i - n + 1:i + 1]
        m = sum(w) / n
        out[i] = math.sqrt(sum((v - m) ** 2 for v in w) / (n - 1) * per_year)
    return out


def trend_vol_dip(bars, slow=200, band=0.02, target_vol=0.20, dip_rsi=10, exit_rsi=65):
    """Trend filter + volatility sizing + dip adds.

    Hold only while the close is above its long average (with a band to avoid whipsaw). Size the
    position down when the stock is volatile. Go to full size on a sharp dip inside the uptrend
    and drop back to normal size once it rebounds.
    """
    c = [b[4] for b in bars]
    ma, r2, vol = sma(c, slow), rsi(c, 2), ann_vol(c)
    out, up, dip, w = [], False, False, 0.0
    for i, p in enumerate(c):
        if ma[i] is None or vol[i] is None:
            out.append(0.0)
            continue
        up = p > ma[i] * (1 - band) if up else p > ma[i] * (1 + band)
        if not up:
            dip, w = False, 0.0
        else:
            dip = r2[i] < exit_rsi if dip else r2[i] < dip_rsi
            want = 1.0 if dip else min(1.0, target_vol / max(vol[i], 0.01))
            if w == 0 or abs(want - w) > 0.15 or want == 1.0:  # ignore small resizes to save costs
                w = want
        out.append(round(w, 3))
    return out


def breakout(bars, enter=55, leave=20):
    """Buy a new 55-day high, sell a new 20-day low."""
    out, on = [], False
    for i, b in enumerate(bars):
        if i >= enter:
            if not on and b[4] > max(x[2] for x in bars[i - enter:i]):
                on = True
            elif on and b[4] < min(x[3] for x in bars[i - leave:i]):
                on = False
        out.append(1.0 if on else 0.0)
    return out


def dip_buyer(bars, slow=200, buy=10, sell=65):
    """Buy sharp 2-day dips in an uptrend, sell the rebound."""
    c = [b[4] for b in bars]
    ma, r2 = sma(c, slow), rsi(c, 2)
    out, on = [], False
    for i, p in enumerate(c):
        if ma[i] is not None:
            on = (p > ma[i] and r2[i] < sell) if on else (p > ma[i] and r2[i] < buy)
        out.append(1.0 if on else 0.0)
    return out


def index_trend(bars, target=0.20, cap=2.0, band=0.02):
    """Hold only above the 200-day average, sized to 20% yearly volatility, up to 2x (borrowing above 1x).

    Meant for broad index funds. See beat_index.py for how it did on data it was not designed on.
    """
    c = [b[4] for b in bars]
    ma, vol, out, up, w = sma(c, 200), ann_vol(c), [], False, 0.0
    for i, p in enumerate(c):
        if ma[i] is not None and vol[i] is not None:
            up = p > ma[i] * (1 - band if up else 1 + band)
            want = min(cap, target / max(vol[i], 0.01)) if up else 0.0
            if want == 0 or w == 0 or abs(want - w) > 0.15:
                w = want
        out.append(w)
    return out


def vwap_trend(bars):
    """Intraday: in when price is above session VWAP and SMA20 with RSI > 50, out when all three flip."""
    c = [b[4] for b in bars]
    ma, r = sma(c, 20), rsi(c, 14)
    out, on, pv, v = [], False, 0.0, 0.0
    for i, p in enumerate(c):
        pv, v = pv + p * bars[i][5], v + bars[i][5]
        if ma[i] is not None and v > 0:
            votes = (p > pv / v) + (p > ma[i]) + (r[i] > 50)
            on = votes > 0 if on else votes == 3
        out.append(1.0 if on else 0.0)
    return out


STRATEGIES = {  # display names live in i18n.py as "strat_<key>"
    "sheng":    {"fn": trend_vol_dip, "timeframe": "1d"},
    "dad":      {"fn": None,          "timeframe": None},  # intentionally blank: never trades until rules are added
    "breakout": {"fn": breakout,      "timeframe": "1d"},
    "dip":      {"fn": dip_buyer,     "timeframe": "1d"},
    "vwap":     {"fn": vwap_trend,    "timeframe": "1m"},
    "index":    {"fn": index_trend,   "timeframe": "1d"},
}

MAX_COST_SHARE = 0.10  # an entry's round-trip cost may use up at most this share of the stock's typical move
HOLD_DAYS = {"1d": 10, "1m": 0.15}  # rough holding period used to size "typical move"


def worth_entering(round_trip_cost, yearly_vol, timeframe):
    """The fee and spread gate. Applies to buys only: selling to cut risk is never blocked by cost."""
    if yearly_vol is None:
        return False
    typical_move = yearly_vol * math.sqrt(HOLD_DAYS[timeframe] / 252)
    return round_trip_cost <= MAX_COST_SHARE * typical_move


def market_of(symbol):
    if symbol.endswith((".SS", ".SZ")):
        return "CN"
    return "HK" if symbol.endswith(".HK") else "US"
