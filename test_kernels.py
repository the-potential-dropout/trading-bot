"""Do the streaming kernels decide exactly what the batch rules decide, and how fast?  python test_kernels.py"""
import random
import statistics
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import analysis
import strategies as st
from backtest import SYMBOLS, daily
from feed import Feed
from kernels import STRATEGY_KERNELS, Graph, Session, Volatility
from paper import Engine

BATCH = {"sheng": st.trend_vol_dip, "breakout": st.breakout, "dip": st.dip_buyer, "vwap": st.vwap_trend, "index": st.index_trend}


def check_strategies():
    with ThreadPoolExecutor(6) as ex:
        data = dict(zip(SYMBOLS, ex.map(daily, SYMBOLS)))
    wrong = dict.fromkeys(BATCH, 0)
    total = 0
    for bars in data.values():
        g = Graph()
        ks = {k: g.get(c) for k, c in STRATEGY_KERNELS.items()}
        vol = g.get(Volatility)
        want, wv = {k: f(bars) for k, f in BATCH.items()}, st.ann_vol([b[4] for b in bars])
        for i, b in enumerate(bars):
            g.commit(b)
            total += 1
            for k in ks:
                wrong[k] += ks[k].weight != want[k][i]
            assert wv[i] is None or abs(vol.value - wv[i]) < 1e-9
    print(f"strategy decisions compared on {total:,} real daily bars, {len(data)} stocks. mismatches: {wrong}")
    return not any(wrong.values())


def minute_bars(n, rng):
    p, out = 100.0, []
    for i in range(n):
        q = round(p * (1 + rng.gauss(0, .001)), 2)
        out.append((i * 60, p, max(p, q), min(p, q), q, rng.randrange(0, 5000)))
        p = q
    return out


def check_stats():
    rng, n, ties = random.Random(7), 0, 0
    for _ in range(20):
        bars = minute_bars(150, rng)
        s = Session()
        for i, b in enumerate(bars):
            for _ in range(3):  # several quotes inside the forming bar
                c = round(b[4] * (1 + rng.gauss(0, .0005)), 2)
                live = b[:4] + (c, b[5])
                if i:
                    a, k = analysis.analyze(c, 99.5, bars[:i] + [live]), s.live(c, 99.5, live)
                    for f in a:
                        if f == "signal" and a[f] != k[f]:
                            # only acceptable when the price sits exactly on a threshold and rounding decides
                            assert any(a[x] is not None and abs(a[x] - y) < 1e-9 for x, y in (("sma20", c), ("vwap", c), ("rsi", 50))), (i, a, k)
                            ties += 1
                            continue
                        same = a[f] == k[f] if a[f] is None or isinstance(a[f], str) else abs(a[f] - k[f]) < 1e-6
                        assert same, (i, f, a[f], k[f])
                    n += 1
            s.commit(b)
    print(f"panel statistics compared on {n:,} live quotes: all match ({ties} exact ties decided by rounding)")


def us(fn, n=3000):
    x = []
    for _ in range(n):
        t = time.perf_counter_ns()
        fn()
        x.append((time.perf_counter_ns() - t) / 1000)
    return statistics.median(x)


def speed():
    bars = minute_bars(391, random.Random(1))
    s, last = Session(bars[:-1]), bars[-1]
    row = lambda name, a, b: print(f"  {name:<34}{a:>9.1f} us {b:>9.2f} us {a / b:>7.0f}x")
    print(f"  {'':<34}{'batch':>12} {'kernels':>12}")
    row("panel statistics, per quote", us(lambda: analysis.analyze(last[4], 100, bars), 300), us(lambda: s.live(last[4], 100, last)))
    k = s.strategy["vwap"]
    row("intraday strategy, per quote", us(lambda: st.vwap_trend(bars[:-1])[-1], 300), us(lambda: k.weight))
    g = Graph()
    for c in STRATEGY_KERNELS.values():
        g.get(c)
    for b in bars:
        g.commit(b)
    row("all 5 strategies, per closed bar", us(lambda: [f(bars) for f in BATCH.values()], 30), us(lambda: g.commit(last)))


def whole_path():
    """A quote through the real feed bookkeeping and engine: buy and sell on every other quote, hold in between."""
    f = Feed(["TEST"], None)
    f.is_open = lambda s: True
    eng = Engine(["TEST"], f.data, f.is_open, {"USD": 1.0}, 25_000.0)
    f.on_update = eng.on_quote
    f._set_bars("TEST", minute_bars(391, random.Random(2)), prev_close=100.0)
    ts = 391 * 60.0
    for i in range(4000):
        if i % 4 == 0:
            eng.set_target("TEST", "sheng", float(i % 8 == 0), 0.25)
        ts += 0.5
        f._tick("TEST", 100 + (i % 7) * .01, ts, "test", time.perf_counter(), bid=99.99, ask=100.01)
    p = eng.pos["TEST"]
    p["realized"], p["done"], held = -600.0, None, p["qty"]  # a loss past the 2% limit must block buys, never sells
    eng.totals()
    eng.set_target("TEST", "sheng", 2.0, 0.25)
    f._tick("TEST", 100, ts + 1, "test", None, bid=99.99, ask=100.01)
    assert eng.halted and p["qty"] == held, "loss limit did not block a buy"
    eng.set_target("TEST", "sheng", 0.0, 0.25)
    f._tick("TEST", 100.5, ts + 2, "test", None, bid=100.49, ask=100.51)
    assert p["qty"] == 0, "loss limit blocked a sell"
    print("  daily loss limit: blocks buys, still allows sells")
    for name, x in (("hold", eng.react_hold), ("fill", eng.react_fill)):
        x = sorted(x)
        print(f"  quote -> {name}: median {x[len(x) // 2] * 1000:6.1f} us   99th pct {x[int(len(x) * .99)] * 1000:6.1f} us   ({len(x)})")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    ok = check_strategies()
    check_stats()
    speed()
    whole_path()
    sys.exit(not ok)
