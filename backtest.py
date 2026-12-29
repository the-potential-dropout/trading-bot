"""Backtest the daily strategies.  python backtest.py

Signals form at one close and earn from the next close-to-close move; fees, taxes and spread (costs.py) are charged on
every change.
Uses split- and dividend-adjusted daily prices. Idle cash earns nothing.
"""
import datetime as dt
import json
import math
import sys
import urllib.parse
import urllib.request

from costs import backtest_cost
from i18n import tr
from strategies import STRATEGIES, market_of, trend_vol_dip

SYMBOLS = ["AAPL", "MSFT", "SPY", "600519.SS",                       # the watchlist (SPY stands in for the index)
           "INTC", "GE", "KO", "XOM", "BA", "C", "T", "F",           # deliberately not just winners
           "601318.SS", "600036.SS", "000002.SZ", "601857.SS"]
SPLIT = dt.datetime(2017, 1, 1, tzinfo=dt.timezone.utc).timestamp()


def daily(symbol, start="2005-01-01"):
    p1 = int(dt.datetime.fromisoformat(start + "T00:00:00+00:00").timestamp())
    url = (f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(symbol)}"
           f"?interval=1d&period1={p1}&period2={int(dt.datetime.now().timestamp())}")
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=20) as r:
        res = json.load(r)["chart"]["result"][0]
    q, adj = res["indicators"]["quote"][0], res["indicators"]["adjclose"][0]["adjclose"]
    out = []
    for t, o, h, l, c, v, a in zip(res["timestamp"], q["open"], q["high"], q["low"], q["close"], q["volume"], adj):
        if None in (o, h, l, c, a) or c <= 0 or a <= 0:
            continue
        k = a / c
        out.append((t, o * k, h * k, l * k, a, v or 0))
    return out


def stats(bars, w, market, lo, hi):
    eq, peak, dd, rets, turn = 1.0, 1.0, 0.0, [], 0.0
    for i in range(1, len(bars)):
        if not lo <= bars[i][0] < hi:
            continue
        prev = w[i - 2] if i > 1 else 0.0
        r = w[i - 1] * (bars[i][4] / bars[i - 1][4] - 1) - backtest_cost(market, w[i - 1] - prev)
        turn += abs(w[i - 1] - prev)
        eq *= 1 + r
        peak = max(peak, eq)
        dd = min(dd, eq / peak - 1)
        rets.append(r)
    if len(rets) < 250:
        return None
    m = sum(rets) / len(rets)
    sd = math.sqrt(sum((r - m) ** 2 for r in rets) / len(rets))
    return {"cagr": eq ** (252 / len(rets)) - 1, "sharpe": m / sd * math.sqrt(252) if sd else 0.0,
            "dd": dd, "turn": turn / len(rets) * 252}


def row(name, data, fn, lo, hi, syms):
    s = [stats(data[x], fn(data[x]), market_of(x), lo, hi) for x in syms]
    s = [x for x in s if x]
    avg = lambda k: sum(x[k] for x in s) / len(s)
    print(f"  {name:<34} CAGR {avg('cagr'):>6.1%}  Sharpe {avg('sharpe'):>5.2f}  max drawdown {avg('dd'):>6.1%}"
          f"  turnover {avg('turn'):>5.1f}x/yr")
    return avg("sharpe")


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    data = {}
    for s in SYMBOLS:
        try:
            data[s] = daily(s)
        except Exception as e:
            print("skipped", s, e)
    syms = list(data)
    hold = lambda b: [1.0] * len(b)
    if "--tune" in sys.argv:
        print("TUNING on data before 2017 only")
        for slow in (100, 150, 200, 250):
            for tv in (0.15, 0.20, 0.25):
                for dip in (0, 5, 10):
                    row(f"slow {slow} vol {tv} dip {dip}", data,
                        lambda b: trend_vol_dip(b, slow=slow, target_vol=tv, dip_rsi=dip), 0, SPLIT, syms)
        return
    for title, lo, hi in (("BEFORE 2017 (used for design)", 0, SPLIT), ("2017 ONWARD (never used for design)", SPLIT, 9e12)):
        for group, ss in (("all symbols", syms), ("watchlist", [s for s in syms if s in SYMBOLS[:4]])):
            print(f"{title}, average over {len(ss)} {group}")
            row("Buy and hold", data, hold, lo, hi, ss)
            for k, v in STRATEGIES.items():
                if v["timeframe"] == "1d":
                    row(tr("en", "strat_" + k), data, v["fn"], lo, hi, ss)


if __name__ == "__main__":
    main()
