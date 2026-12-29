"""How should losses be cut?  python losses.py

Takes the rule in beat_index.py unchanged and adds one loss-cutting method at a time, on 7 stock indices. Every method listed
here is reported, good or bad. A stopped position may re-enter only after a new 20-day high or a fresh trend signal.
"""
import sys
from concurrent.futures import ThreadPoolExecutor

from backtest import daily
from beat_index import FIRST, INDEX, day, excess, growth, weights
from research import alpha, summary
from strategies import ann_vol


def with_stop(bars, base, kind):
    c = [b[4] for b in bars]
    vol, out, on, entry, peak, stopped = ann_vol(c), [], False, 0.0, 0.0, False
    for i, w in enumerate(base):
        p = c[i]
        if w == 0:
            on = stopped = False
        elif stopped and p >= max(c[max(0, i - 20):i + 1]):
            stopped = False
        if w and not stopped and not on:
            on, entry, peak = True, p, p
        if on:
            peak = max(peak, p)
            day_sd = (vol[i] or 0.16) / 252 ** 0.5
            hit = {"fixed 5%": p < entry * .95, "fixed 10%": p < entry * .90, "trailing 10%": p < peak * .90,
                   "trailing 5 daily moves": p < peak * (1 - 5 * day_sd)}.get(kind, False)
            if hit:
                on, stopped = False, True
        out.append(w if on else 0.0)
    return out


def brake(rows, limit=0.15):
    """Halve all positions while the account is more than `limit` below its high, judged on the unbraked account."""
    out, eq, pk = [], 1.0, 1.0
    prev = 1.0
    for d, s, b, f in rows:
        scale = 0.5 if eq < pk * (1 - limit) else 1.0
        out.append((d, s * prev, b, f))
        prev = scale  # acts one day later
        eq *= 1 + s + f
        pk = max(pk, eq)
    return out


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    names = list(INDEX) + ["^IRX"]
    with ThreadPoolExecutor(6) as ex:
        data = dict(zip(names, ex.map(lambda s: daily(s, f"{FIRST}-01-02"), names)))
    bills = {day(b): b[4] / 100 / 252 for b in data["^IRX"]}

    def rate():
        last = [0.03 / 252]

        def rf(d):
            last[0] = bills.get(d, last[0])
            return last[0]
        return rf

    base = {s: weights([b[4] for b in data[s]]) for s in INDEX}
    print("average of 7 indices, after costs")
    keep = None
    for kind in ("trend exit + volatility sizing only", "fixed 5%", "fixed 10%", "trailing 10%", "trailing 5 daily moves", "account brake at -15%", "no sizing, no exit (buy and hold)"):
        res = []
        for s, (_, div) in INDEX.items():
            w = [1.0] * len(base[s]) if kind.startswith("no sizing") else with_stop(data[s], base[s], kind)
            r = excess(data[s], w, rate(), div)
            res.append(brake(r) if "brake" in kind else r)
        keep = keep or res
        st = [summary([x[1] for x in r]) for r in res]
        g = [growth([x[1] + x[3] for x in r]) for r in res]
        n = len(res)
        print(f"  {kind:<38} return {sum(g) / n:5.1%}   Sharpe {sum(x['sharpe'] for x in st) / n:4.2f}   average worst drop {sum(x['dd'] for x in st) / n:6.1%}   worst of all {min(x['dd'] for x in st):6.1%}")

    by_day = {}
    for r in keep:
        for d, s, b, f in r:
            by_day.setdefault(d, []).append((s, b, f))
    sp = {x[0]: x[2] for x in keep[0]}
    days = sorted(d for d in by_day if d.year >= 1994 and d in sp)
    mix = [(d, sum(x[0] for x in by_day[d]) / 7, sum(x[1] for x in by_day[d]) / 7, by_day[d][0][2]) for d in days]
    bench = [sp[d] for d in days]
    print(f"\nthe rule spread equally over all 7 countries, {days[0].year} to now, against the S&P 500 with dividends")
    for name, x in (("rule, 7 countries", [m[1] for m in mix]), ("hold, 7 countries", [m[2] for m in mix]), ("S&P 500", bench)):
        s = summary(x)
        t = alpha(x, bench) if name != "S&P 500" else None
        print(f"  {name:<20} return {growth([a + m[3] for a, m in zip(x, mix)]):5.1%}   Sharpe {s['sharpe']:4.2f}   vol {s['vol']:5.1%}   worst drop {s['dd']:6.1%}"
              + (f"   alpha {t[0]:5.1%} (t {t[2]:3.1f})   beta {t[1]:.2f}" if t else ""))


if __name__ == "__main__":
    main()
