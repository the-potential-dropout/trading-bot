"""Streaming kernels: small indicators linked into one graph per symbol, so nothing is recalculated from history.

    price change --> RSI(2), RSI(14) --+
    log return ----> volatility -------+--> strategy kernels --> target weight, ready before the next quote
    close ---------> SMA(n) -----------+
    price*volume --> session VWAP -----+

Work is split by when it is needed. commit(bar) runs once when a bar closes: it updates every kernel in dependency order
and prepares constants for the next bar. live(price) runs on every quote and only combines those constants, so its cost
does not grow with history. A kernel used by several strategies exists once and is shared.

The batch versions in strategies.py and analysis.py define the correct answers; test_kernels.py checks these against them.
"""
import math
from collections import deque


class Graph:
    """Kernels in dependency order. Asking twice for the same kernel returns the same one."""

    def __init__(self):
        self.nodes, self.order, self.bars = {}, [], 0

    def get(self, cls, *params):
        key = (cls, params)
        if key not in self.nodes:
            node = cls(self, *params)  # its constructor asks for the kernels it depends on, so they come first
            self.nodes[key] = node
            self.order.append(node.commit)
        return self.nodes[key]

    def commit(self, bar):
        self.bars += 1
        for step in self.order:
            step(bar)


class Change:
    """Close-to-close up and down moves."""

    def __init__(self, g):
        self.last, self.up, self.down, self.count = None, 0.0, 0.0, 0

    def commit(self, bar):
        c = bar[4]
        if self.last is not None:
            d = c - self.last
            self.up, self.down = (d, 0.0) if d > 0 else (0.0, -d)
            self.count += 1
        self.last = c


class Sma:
    def __init__(self, g, n):
        self.n, self.win, self.sum, self.value = n, deque(), 0.0, None
        self.head = None  # sum of the newest n-1 closes: one addition completes a live average

    def commit(self, bar):
        c, win = bar[4], self.win
        self.sum += c
        win.append(c)
        if len(win) > self.n:
            self.sum -= win.popleft()
        if len(win) == self.n:
            self.value = self.sum / self.n
            self.head = self.sum - win[0]
        elif len(win) == self.n - 1:
            self.head = self.sum

    def live(self, price):
        return None if self.head is None else (self.head + price) / self.n


class Rsi:
    def __init__(self, g, n):
        self.ch, self.n, self.ag, self.al, self.value = g.get(Change), n, 0.0, 0.0, None

    def _next(self, i, up, down):
        n = self.n
        if i <= n:
            return self.ag + up / n, self.al + down / n
        return (self.ag * (n - 1) + up) / n, (self.al * (n - 1) + down) / n

    def commit(self, bar):
        ch = self.ch
        if ch.count:
            self.ag, self.al = self._next(ch.count, ch.up, ch.down)
            if ch.count >= self.n:
                self.value = 100.0 if self.al == 0 else 100 - 100 / (1 + self.ag / self.al)

    def live(self, price):
        ch = self.ch
        if ch.last is None or ch.count + 1 < self.n:
            return None
        d = price - ch.last
        ag, al = self._next(ch.count + 1, d if d > 0 else 0.0, -d if d < 0 else 0.0)
        return 100.0 if al == 0 else 100 - 100 / (1 + ag / al)


class Volatility:
    """Yearly volatility from the last n log returns."""

    def __init__(self, g, n=20, per_year=252):
        self.k, self.win, self.last, self.value = per_year, deque(maxlen=n), None, None

    def commit(self, bar):
        c, win = bar[4], self.win
        if self.last is not None:
            win.append(math.log(c / self.last))
            n = win.maxlen
            if len(win) == n:
                m = sum(win) / n
                self.value = math.sqrt(sum((v - m) ** 2 for v in win) / (n - 1) * self.k)
        self.last = c


class Vwap:
    def __init__(self, g):
        self.pv, self.v, self.value = 0.0, 0.0, None

    def commit(self, bar):
        self.pv += bar[4] * bar[5]
        self.v += bar[5]
        if self.v > 0:
            self.value = self.pv / self.v

    def live(self, price, volume):
        v = self.v + volume
        return (self.pv + price * volume) / v if v > 0 else None


class Channel:
    """Highest high and lowest low of the n bars BEFORE the newest one. col 2 = high, 3 = low."""

    def __init__(self, g, n, col):
        self.n, self.col, self.i, self.q, self.value = n, col, 0, deque(), None
        self.sign = 1 if col == 2 else -1

    def commit(self, bar):
        q, x = self.q, bar[self.col] * self.sign
        self.value = q[0][1] * self.sign if q else None
        while q and q[-1][1] <= x:
            q.pop()
        q.append((self.i, x))
        self.i += 1
        if q[0][0] < self.i - self.n:
            q.popleft()


class Spike:
    """How unusual the live bar's return is against the last 60, and the 5-bar momentum."""

    def __init__(self, g):
        self.closes, self.rets, self.mean, self.sd = deque(maxlen=5), deque(maxlen=60), 0.0, 0.0

    def commit(self, bar):
        c, r = bar[4], self.rets
        if self.closes:
            r.append(c / self.closes[-1] - 1)
            self.mean = m = sum(r) / len(r)
            self.sd = math.sqrt(sum((x - m) ** 2 for x in r) / len(r))
        self.closes.append(c)

    def live(self, price):
        z = (price / self.closes[-1] - 1 - self.mean) / self.sd if len(self.rets) >= 20 and self.sd > 0 else None
        return z, (price / self.closes[0] - 1) * 100 if len(self.closes) == 5 else None


# ---- strategy kernels: the same rules as strategies.py, one bar at a time. weight is always ready to read.

class TrendVolDip:
    def __init__(self, g, slow=200, band=0.02, target_vol=0.20, dip_rsi=10, exit_rsi=65):
        self.ma, self.rsi, self.vol = g.get(Sma, slow), g.get(Rsi, 2), g.get(Volatility)
        self.lo, self.hi, self.tv, self.enter, self.leave = 1 - band, 1 + band, target_vol, dip_rsi, exit_rsi
        self.up, self.dip, self.w, self.weight = False, False, 0.0, 0.0

    def commit(self, bar):
        ma, vol = self.ma.value, self.vol.value
        if ma is None or vol is None:
            return
        self.up = bar[4] > ma * (self.lo if self.up else self.hi)
        if not self.up:
            self.dip, self.w = False, 0.0
        else:
            self.dip = self.rsi.value < (self.leave if self.dip else self.enter)
            want = 1.0 if self.dip else min(1.0, self.tv / max(vol, 0.01))
            if self.w == 0 or abs(want - self.w) > 0.15 or want == 1.0:
                self.w = want
        self.weight = round(self.w, 3)


class IndexTrend:
    def __init__(self, g, target=0.20, cap=2.0, band=0.02):
        self.ma, self.vol, self.target, self.cap = g.get(Sma, 200), g.get(Volatility), target, cap
        self.lo, self.hi, self.up, self.weight = 1 - band, 1 + band, False, 0.0

    def commit(self, bar):
        ma, vol = self.ma.value, self.vol.value
        if ma is None or vol is None:
            return
        self.up = bar[4] > ma * (self.lo if self.up else self.hi)
        want = min(self.cap, self.target / max(vol, 0.01)) if self.up else 0.0
        if want == 0 or self.weight == 0 or abs(want - self.weight) > 0.15:
            self.weight = want


class Breakout:
    def __init__(self, g, enter=55, leave=20):
        self.g, self.n, self.top, self.bottom, self.weight = g, enter, g.get(Channel, enter, 2), g.get(Channel, leave, 3), 0.0

    def commit(self, bar):
        if self.g.bars > self.n:
            if not self.weight:
                if bar[4] > self.top.value:
                    self.weight = 1.0
            elif bar[4] < self.bottom.value:
                self.weight = 0.0


class DipBuyer:
    def __init__(self, g, slow=200, buy=10, sell=65):
        self.ma, self.rsi, self.buy, self.sell, self.weight = g.get(Sma, slow), g.get(Rsi, 2), buy, sell, 0.0

    def commit(self, bar):
        if self.ma.value is not None:
            self.weight = float(bar[4] > self.ma.value and self.rsi.value < (self.sell if self.weight else self.buy))


class VwapTrend:
    def __init__(self, g):
        self.ma, self.rsi, self.vwap, self.weight = g.get(Sma, 20), g.get(Rsi, 14), g.get(Vwap), 0.0

    def commit(self, bar):
        ma, vw = self.ma.value, self.vwap.value
        if ma is not None and vw is not None:
            p = bar[4]
            votes = (p > vw) + (p > ma) + (self.rsi.value > 50)
            self.weight = float(votes > 0 if self.weight else votes == 3)


STRATEGY_KERNELS = {"sheng": TrendVolDip, "breakout": Breakout, "dip": DipBuyer, "vwap": VwapTrend, "index": IndexTrend}


class Session:
    """The one-minute graph of one symbol: panel statistics and intraday strategies share the same kernels."""

    def __init__(self, bars=()):
        g = self.g = Graph()
        self.sma, self.rsi, self.vwap, self.spike = g.get(Sma, 20), g.get(Rsi, 14), g.get(Vwap), g.get(Spike)
        self.strategy = {"vwap": g.get(VwapTrend)}
        for b in bars:
            g.commit(b)
        self.commit = g.commit

    def live(self, price, prev_close, bar):
        """Statistics for the bar still forming; same fields as analysis.analyze()."""
        c = bar[4]
        z, mom = self.spike.live(c)
        ma, r, vw = self.sma.live(c), self.rsi.live(c), self.vwap.live(c, bar[5])
        up = (vw is not None and price > vw) + (ma is not None and price > ma) + (r is not None and r > 50)
        n = (vw is not None) + (ma is not None) + (r is not None)
        return {"price": price, "bars": self.g.bars + 1, "day_pct": (price / prev_close - 1) * 100 if prev_close else None,
                "sma20": ma, "rsi": r, "vwap": vw, "mom5": mom, "z": z,
                "signal": "n/a" if not n else "Bullish" if up == n else "Bearish" if up == 0 else "Mixed"}


def daily_weight(strategy, bars):
    """(target weight or None, yearly volatility) after the last of these daily bars."""
    g = Graph()
    vol = g.get(Volatility)
    s = g.get(STRATEGY_KERNELS[strategy]) if strategy in STRATEGY_KERNELS else None
    for b in bars:
        g.commit(b)
    return (s.weight if s else None), vol.value
