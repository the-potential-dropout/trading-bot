"""Search for a repeatable edge without fooling ourselves.  python research.py

Protocol: a fixed list of documented effects is tested on ETFs. The winner is picked on data before 2017 only, then judged
once on 2017 onward. Signals use a day's close and trade at the NEXT open. Costs are charged on turnover, idle cash earns
the T-bill rate, and Sharpe ratios are on returns above T-bills. The deflated Sharpe ratio (Bailey & Lopez de Prado, 2014)
discounts the winner for the number of variants tried.
"""
import datetime as dt
import math
import sys
from concurrent.futures import ThreadPoolExecutor
from statistics import NormalDist

from backtest import daily
from strategies import ann_vol, rsi, sma

ETFS = ["SPY", "QQQ", "IWM", "EFA", "EEM", "TLT", "IEF", "LQD", "GLD", "VNQ"]
EQUITY = ["SPY", "QQQ", "IWM", "EFA", "EEM"]
COST = 0.0003  # per side
CUT = dt.date(2017, 1, 1)
N01 = NormalDist()


def load():
    with ThreadPoolExecutor(6) as ex:
        raw = dict(zip(ETFS + ["^IRX"], ex.map(lambda s: daily(s, "2005-01-01"), ETFS + ["^IRX"])))
    day = lambda b: dt.datetime.fromtimestamp(b[0], dt.timezone.utc).date()
    maps = {s: {day(b): b for b in v} for s, v in raw.items()}
    dates = sorted(set.intersection(*(set(maps[s]) for s in ETFS)))
    bars = {s: [maps[s][d] for d in dates] for s in ETFS}
    rf, last = [], 0.0
    for d in dates:
        last = maps["^IRX"][d][4] / 100 / 252 if d in maps["^IRX"] else last
        rf.append(last)
    return dates, bars, rf


def run(weights, dates, bars, rf, cost=COST):
    """weights[s][t] is set at close t, traded at open t+1, held to open t+2. Returns excess daily returns by date."""
    out = []
    for t in range(1, len(dates) - 2):
        r = 0.0
        for s, w in weights.items():
            b = bars[s]
            if w[t]:
                r += w[t] * (b[t + 2][1] / b[t + 1][1] - 1 - rf[t])
            r -= abs(w[t] - w[t - 1]) * cost
        out.append((dates[t + 1], r))
    return out


def month_ends(dates):
    return [i + 1 < len(dates) and dates[i].month != dates[i + 1].month for i in range(len(dates))]


def variants(dates, bars):
    n = len(dates)
    C = {s: [b[4] for b in bars[s]] for s in ETFS}
    V = {s: ann_vol(C[s], 60) for s in ETFS}
    me = month_ends(dates)
    out = {}

    def monthly(pick):
        w = {s: [0.0] * n for s in ETFS}
        cur = {}
        for t in range(n):
            if t >= 260 and me[t]:
                cur = pick(t)
            for s, x in cur.items():
                w[s][t] = x
        return w

    def cap(ws):
        tot = sum(ws.values())
        return {s: x / max(1.0, tot) for s, x in ws.items()}

    for look in (63, 126, 252):
        for tv in (0.03, 0.05):
            out[f"trend, multi-asset, {look}d, risk {tv}"] = monthly(lambda t: cap(
                {s: tv / max(V[s][t], .02) for s in ETFS if C[s][t] > C[s][t - look]}))
        for k in (2, 3):
            out[f"momentum rotation, {look}d, top {k}"] = monthly(lambda t: {
                s: 1 / k for s in sorted(ETFS, key=lambda s: -C[s][t] / C[s][t - look])[:k] if C[s][t] > C[s][t - look]})
    MA = {s: sma(C[s], 200) for s in EQUITY}
    R2 = {s: rsi(C[s], 2) for s in EQUITY}
    ibs = {s: [(b[4] - b[3]) / (b[2] - b[3]) if b[2] > b[3] else 0.5 for b in bars[s]] for s in EQUITY}

    def revert(enter, leave, filt):
        w = {s: [0.0] * n for s in EQUITY}
        for s in EQUITY:
            on = False
            for t in range(200, n):
                ok = not filt or C[s][t] > MA[s][t]
                on = (ok and not leave(s, t)) if on else (ok and enter(s, t))
                w[s][t] = 0.2 if on else 0.0
        return w

    for filt in (True, False):
        tag = "above 200d avg" if filt else "no filter"
        for lo in (5, 10, 20):
            out[f"RSI2 dip < {lo}, {tag}"] = revert(lambda s, t: R2[s][t] < lo, lambda s, t: R2[s][t] > 65, filt)
        for lo in (0.1, 0.2):
            out[f"weak close (IBS < {lo}), {tag}"] = revert(lambda s, t: ibs[s][t] < lo, lambda s, t: ibs[s][t] > 0.7, filt)
    for a, b in ((1, 3), (2, 3), (4, 3)):
        on = [False] * n
        idx = [i for i in range(n) if me[i]]
        for i in idx:
            for k in range(i - a - 1, i + b - 1):
                if 0 <= k < n:
                    on[k] = True
        out[f"turn of month (-{a}, +{b})"] = {"SPY": [1.0 if x else 0.0 for x in on]}
    a, b = out["trend, multi-asset, 252d, risk 0.05"], out["RSI2 dip < 10, above 200d avg"]
    c = out["trend, multi-asset, 126d, risk 0.05"]
    for tag, tr_ in (("252d", a), ("126d", c)):
        for x in (0.5, 1.0):
            out[f"trend {tag} + RSI2 dip x{x}"] = {s: [min(1.0, p + x * q) for p, q in zip(tr_[s], b.get(s, [0.0] * n))] for s in ETFS}
    out["200d filter on equal-weight ETFs"] = {s: [0.1 if m and c > m else 0.0 for c, m in zip(C[s], sma(C[s], 200))] for s in ETFS}
    return out


def summary(r):
    n = len(r)
    m = sum(r) / n
    sd = math.sqrt(sum((x - m) ** 2 for x in r) / (n - 1)) or 1e-12
    eq = pk = 1.0
    dd = 0.0
    for x in r:
        eq *= 1 + x
        pk = max(pk, eq)
        dd = min(dd, eq / pk - 1)
    return {"n": n, "sr": m / sd, "sharpe": m / sd * math.sqrt(252), "ann": m * 252, "vol": sd * math.sqrt(252), "dd": dd,
            "skew": sum(((x - m) / sd) ** 3 for x in r) / n, "kurt": sum(((x - m) / sd) ** 4 for x in r) / n}


def alpha(y, x, lags=10):
    """Annual alpha to SPY, beta, and a Newey-West t-statistic for alpha."""
    n, mx, my = len(y), sum(x) / len(x), sum(y) / len(y)
    sxx = sum((v - mx) ** 2 for v in x)
    b = sum((u - mx) * (v - my) for u, v in zip(x, y)) / sxx
    a = my - b * mx
    g = [(1 / n - mx * (u - mx) / sxx) * (v - a - b * u) for u, v in zip(x, y)]
    var = sum(v * v for v in g) + 2 * sum((1 - L / (lags + 1)) * sum(g[i] * g[i - L] for i in range(L, n)) for L in range(1, lags + 1))
    return a * 252, b, a / math.sqrt(var)


def deflated(s, all_sr):
    k = len(all_sr)
    m = sum(all_sr) / k
    sd = math.sqrt(sum((x - m) ** 2 for x in all_sr) / (k - 1))
    sr0 = sd * ((1 - .5772156649) * N01.inv_cdf(1 - 1 / k) + .5772156649 * N01.inv_cdf(1 - 1 / (k * math.e)))
    den = math.sqrt(1 - s["skew"] * s["sr"] + (s["kurt"] - 1) / 4 * s["sr"] ** 2)
    return N01.cdf((s["sr"] - sr0) * math.sqrt(s["n"] - 1) / den)


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    dates, bars, rf = load()
    n = len(dates)
    print(f"{len(ETFS)} ETFs, {dates[0]} to {dates[-1]}, cost {COST * 1e4:.0f} bp per side, trades at the next open")
    start = dates[262]
    runs = {k: [x for x in run(w, dates, bars, rf) if x[0] >= start] for k, w in variants(dates, bars).items()}
    bench = {"SPY buy and hold": {"SPY": [1.0] * n}, "equal-weight ETFs": {s: [0.1] * n for s in ETFS}}
    bruns = {k: [x for x in run(w, dates, bars, rf) if x[0] >= start] for k, w in bench.items()}
    part = lambda r, late: [v for d, v in r if (d >= CUT) == late]
    spy = bruns["SPY buy and hold"]
    ins = {k: summary(part(r, False)) for k, r in runs.items()}
    order = sorted(ins, key=lambda k: -ins[k]["sharpe"])
    print(f"\nBEFORE 2017: {len(order)} variants, best first")
    for k in order[:12]:
        a, b, t = alpha(part(runs[k], False), part(spy, False))
        print(f"  {k:<44} Sharpe {ins[k]['sharpe']:5.2f}  alpha {a:6.1%} (t {t:4.1f})  beta {b:4.2f}  max DD {ins[k]['dd']:6.1%}")
    win = order[0]
    print(f"\nPicked before looking further: {win}")
    print(f"Deflated Sharpe (chance the edge is real after {len(order)} tries): {deflated(ins[win], [s['sr'] for s in ins.values()]):.1%}")
    print("\n2017 ONWARD (one look)")
    for k, r in [(win, runs[win])] + list(bruns.items()):
        s = summary(part(r, True))
        a, b, t = alpha(part(r, True), part(spy, True)) if r is not spy else (0, 1, 0)
        print(f"  {k:<44} Sharpe {s['sharpe']:5.2f}  excess/yr {s['ann']:6.1%}  vol {s['vol']:5.1%}  max DD {s['dd']:6.1%}"
              + (f"  alpha {a:6.1%} (t {t:4.1f})  beta {b:4.2f}" if k != "SPY buy and hold" else ""))
    outs = sorted(summary(part(r, True))["sharpe"] for r in runs.values())
    print(f"  all variants, 2017 onward: median Sharpe {outs[len(outs) // 2]:.2f}, best {outs[-1]:.2f}")


if __name__ == "__main__":
    main()
