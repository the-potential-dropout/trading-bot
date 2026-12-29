"""One rule, fixed before looking, tested on data never used before in this project.  python beat_index.py

Rule: hold the index only above its 200-day average (2% band), sized to 20% yearly volatility, up to 2x with borrowed money.
Decided at a close, traded at the NEXT close. Costs 3 bp per trade; borrowing costs T-bills + 1%; idle cash earns T-bills.
Price indices exclude dividends, so an approximate yield is added for both the rule and buy and hold. The T-bill rate is
the US one for every country, which is an approximation.
"""
import datetime as dt
import math
import sys
from concurrent.futures import ThreadPoolExecutor

from backtest import daily
from research import alpha, summary
from strategies import index_trend

COST, SPREAD = 0.0003, 0.01
FIRST = 1962
INDEX = {"^GSPC": ("S&P 500", 0.032), "^N225": ("Japan", 0.012), "^FTSE": ("UK", 0.035), "^GDAXI": ("Germany", 0.0),
         "^HSI": ("Hong Kong", 0.032), "^GSPTSE": ("Canada", 0.028), "^AXJO": ("Australia", 0.04)}  # the DAX includes dividends
EPOCH = dt.date(1970, 1, 1)


def day(b):
    return EPOCH + dt.timedelta(days=b[0] // 86400)


def weights(c):
    return index_trend([(0, x, x, x, x, 0) for x in c])


def excess(bars, w, rf, div):
    """Daily returns above T-bills: [(date, strategy, buy and hold, T-bill)]."""
    out = []
    for t in range(202, len(bars)):
        d, r = day(bars[t]), bars[t][4] / bars[t - 1][4] - 1
        f = rf(d)
        y = (0.018 / 0.032 * div if d.year >= 2000 else div) / 252
        held, before = w[t - 2], w[t - 3]
        s = held * (r + y - f) - max(0.0, held - 1) * SPREAD / 252 - abs(held - before) * COST
        out.append((d, s, r + y - f, f))
    return out


def growth(xs):
    return math.exp(sum(math.log1p(x) for x in xs) * 252 / len(xs)) - 1


def show(name, rows):
    s, b = [x[1] for x in rows], [x[2] for x in rows]
    a, beta, t = alpha(s, b)
    S, B = summary(s), summary(b)
    print(f"  {name:<22} return {growth([x[1] + x[3] for x in rows]):6.1%} vs {growth([x[2] + x[3] for x in rows]):6.1%}   "
          f"Sharpe {S['sharpe']:5.2f} vs {B['sharpe']:5.2f}   worst drop {S['dd']:6.1%} vs {B['dd']:6.1%}   alpha {a:5.1%} (t {t:4.1f})")


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    names = list(INDEX) + ["^IRX"]
    with ThreadPoolExecutor(6) as ex:
        data = dict(zip(names, ex.map(lambda s: daily(s, f"{FIRST}-01-02"), names)))
    bills = {day(b): b[4] / 100 / 252 for b in data["^IRX"]}
    last = [0.03 / 252]

    def rf(d):
        last[0] = bills.get(d, last[0])
        return last[0]

    rows = {}
    for s, (name, div) in INDEX.items():
        rows[s] = excess(data[s], weights([b[4] for b in data[s]]), rf, div)
        last[0] = 0.03 / 252
    print("rule vs buy and hold, after costs. FRESH = never used in this project")
    sp = rows["^GSPC"]
    show("S&P 1962-2004 FRESH", [x for x in sp if x[0].year < 2005])
    for a in range(1960, 2005, 10):
        show(f"  {max(a, FIRST)}-{min(a + 9, 2004)}", [x for x in sp if a <= x[0].year <= min(a + 9, 2004)])
    show("S&P 2005-now (seen)", [x for x in sp if x[0].year >= 2005])
    for s, (name, _) in list(INDEX.items())[1:]:
        show(f"{name} {rows[s][0][0].year}+ FRESH", rows[s])


if __name__ == "__main__":
    main()
