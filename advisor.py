"""Dad's advisory: KDJ(9,3,3) and MACD(12,26,9) on the month, week, day, 60-minute and 30-minute charts at once.

Advice only. Nothing here places or simulates an order.
A chart counts as "golden" while its fast line is above its slow line (K over D, DIF over DEA). The signal is
complete when all ten are golden together. The newest bar of each chart is unfinished, so a reading can still flip.
A bar is (timestamp, open, high, low, close, volume), oldest first.
"""
import datetime as dt
import json
import threading
import time
import urllib.parse

from feed import CN_TZ, YAHOO, Http, cn_code, is_cn

FRAMES = ("month", "week", "day", "60m", "30m")
MIN_BARS = 35  # MACD needs 26 + 9 bars before it means anything


# -------------------------------------------------------------- indicators

def kdj(bars, n=9):
    """(K, D) lists. K and D are 1/3-weight running averages that start at 50, as Chinese charting apps do."""
    ks, ds, k, d = [], [], 50.0, 50.0
    for i, b in enumerate(bars):
        w = bars[max(0, i - n + 1):i + 1]
        hi, lo = max(x[2] for x in w), min(x[3] for x in w)
        rsv = (b[4] - lo) / (hi - lo) * 100 if hi > lo else 50.0
        k = (2 * k + rsv) / 3
        d = (2 * d + k) / 3
        ks.append(k)
        ds.append(d)
    return ks, ds


def macd(bars, fast=12, slow=26, signal=9):
    """(DIF, DEA) lists."""
    difs, deas = [], []
    a = b = bars[0][4] if bars else 0.0
    dea = 0.0
    for x in bars:
        a += (x[4] - a) * 2 / (fast + 1)
        b += (x[4] - b) * 2 / (slow + 1)
        dea += (a - b - dea) * 2 / (signal + 1)
        difs.append(a - b)
        deas.append(dea)
    return difs, deas


def crossing(fast, slow):
    """Where the lines stand now. age = bars since the last cross, 0 meaning it happened on the newest bar."""
    above = [f > s for f, s in zip(fast, slow)]
    age = 0
    while age + 1 < len(above) and above[-2 - age] == above[-1]:
        age += 1
    return {"golden": above[-1], "age": age, "rising": fast[-1] > fast[-2]}


def advise(frames):
    """{frame: bars} -> {"cells": {(indicator, frame): reading or None}, "golden": n, "complete": bool}"""
    cells = {}
    for name in FRAMES:
        bars = frames.get(name) or []
        ok = len(bars) >= MIN_BARS
        cells["KDJ", name] = crossing(*kdj(bars)) if ok else None
        cells["MACD", name] = crossing(*macd(bars)) if ok else None
    golden = sum(1 for c in cells.values() if c and c["golden"])
    return {"cells": cells, "golden": golden, "complete": golden == len(cells)}


# -------------------------------------------------------------------- bars

def merge(bars, key):
    """Combine consecutive bars that share key(timestamp)."""
    out, last = [], object()
    for t, o, h, l, c, v in bars:
        k = key(t)
        if k == last:
            t0, o0, h0, l0, _, v0 = out[-1]
            out[-1] = (t0, o0, max(h0, h), min(l0, l), c, v0 + v)
        else:
            out.append((t, o, h, l, c, v))
            last = k
    return out


def _date(tz):
    return lambda t: dt.datetime.fromtimestamp(t, tz).date()


def scale(bars, factor):
    """Adjust prices for dividends. factor(timestamp) -> multiplier."""
    return [(t, o * f, h * f, l * f, c * f, v) for t, o, h, l, c, v in bars for f in (factor(t),)]


def frames_from(daily, half, tz):
    """All five charts from daily bars and 30-minute bars. Today's daily bar is built from the 30-minute ones."""
    date = _date(tz)
    first = {}
    for b in half:
        first.setdefault(date(b[0]), b[0])
    today = date(half[-1][0])
    day = [b for b in daily if date(b[0]) < today] + merge([b for b in half if date(b[0]) == today], date)
    return {
        "month": merge(day, lambda t: (date(t).year, date(t).month)),
        "week": merge(day, lambda t: date(t).isocalendar()[:2]),
        "day": day,
        "60m": merge(half, lambda t: (date(t), int(t - first[date(t)]) // 3600)),
        "30m": half,
    }


def _yahoo(http_, symbol, interval, rng):
    path = f"/v8/finance/chart/{urllib.parse.quote(symbol)}?interval={interval}&range={rng}"
    r = json.loads(http_.get(path))["chart"]["result"][0]
    got = r["meta"]["dataGranularity"]
    if got != interval:  # Yahoo silently returns coarser bars when a range is too long
        raise ValueError(f"asked for {interval} bars, got {got}")
    q = r["indicators"]["quote"][0]
    adj = (r["indicators"].get("adjclose") or [{}])[0].get("adjclose") or q["close"]
    rows = [(t, o, h, l, c, v or 0, a) for t, o, h, l, c, v, a in
            zip(r["timestamp"], q["open"], q["high"], q["low"], q["close"], q["volume"], adj)
            if None not in (o, h, l, c, a)]
    return r["meta"], rows


class YahooBars:
    """US and other non-China symbols."""

    def __init__(self):
        self.http, self.daily = Http(YAHOO), {}

    def frames(self, symbol):
        now = time.time()
        if now - self.daily.get(symbol, (0,))[0] > 3600:
            self.daily[symbol] = (now, _yahoo(self.http, symbol, "1d", "10y")[1])
        rows = self.daily[symbol][1]
        meta, half = _yahoo(self.http, symbol, "30m", "60d")
        tz = dt.timezone(dt.timedelta(seconds=meta["gmtoffset"]))
        date = _date(tz)
        factor = {date(r[0]): r[6] / r[4] for r in rows}
        daily = [(t, o * a / c, h * a / c, l * a / c, a, v) for t, o, h, l, c, v, a in rows]
        half = [r[:6] for r in half]
        # Yahoo ends the list with a marker at the last trade time; fold it into the bar it belongs to.
        if len(half) > 1:
            t, o, h, l, c, v = half[-1]
            end = meta["currentTradingPeriod"]["regular"]["end"]
            t0 = half[-2][0]
            if date(t) == date(t0) and (t - t0 < 1800 or t >= end):
                _, o0, h0, l0, _, v0 = half[-2]
                half[-2:] = [(t0, o0, max(h0, h), min(l0, l), c, v0 + v)]
        return frames_from(daily, scale(half, lambda t: factor.get(date(t), 1.0)), tz)


class TencentBars:
    """Shanghai and Shenzhen. Yahoo's intraday bars for these have gaps, so all five charts come from Tencent."""

    def __init__(self):
        self.long, self.short = Http("web.ifzq.gtimg.cn"), Http("ifzq.gtimg.cn")

    @staticmethod
    def _bars(rows, fmt):
        return [(dt.datetime.strptime(r[0], fmt).replace(tzinfo=CN_TZ).timestamp(),
                 float(r[1]), float(r[3]), float(r[4]), float(r[2]), float(r[5])) for r in rows]

    def frames(self, symbol):
        code, out, date = cn_code(symbol), {}, _date(CN_TZ)
        for name in ("month", "week", "day"):
            d = json.loads(self.long.get(f"/appstock/app/fqkline/get?param={code},{name},,,320,qfq"))["data"][code]
            out[name] = self._bars(d.get("qfq" + name) or d[name], "%Y-%m-%d")
        adjusted = {date(b[0]): b[4] for b in out["day"]}
        for name, key in (("60m", "m60"), ("30m", "m30")):
            d = json.loads(self.short.get(f"/appstock/app/kline/mkline?param={code},{key},,320"))["data"][code]
            bars = self._bars(d[key], "%Y%m%d%H%M")
            close = {date(b[0]): b[4] for b in bars}  # last bar of each day
            today = date(bars[-1][0])

            def factor(t):
                day = date(t)
                f = adjusted.get(day, close[day]) / close[day]
                return f if day != today and abs(f - 1) > 0.0005 else 1.0

            out[name] = scale(bars, factor)
        return out


# ------------------------------------------------------------------ worker

class Advisor:
    """Refreshes the advice for wanted() symbols on its own thread and calls on_update(symbol) after each one."""

    def __init__(self, wanted, is_open, on_update):
        self.wanted, self.is_open, self.on_update = wanted, is_open, on_update
        self.results, self.stop, self.wake = {}, False, threading.Event()
        self.sources = {True: TencentBars(), False: YahooBars()}
        self._tried = {}

    def start(self):
        threading.Thread(target=self._loop, daemon=True).start()
        return self

    def _loop(self):
        while not self.stop:
            for sym in self.wanted():
                if time.time() - self._tried.get(sym, 0) < (60 if self.is_open(sym) else 600):
                    continue
                self._tried[sym] = time.time()
                try:
                    res = {**advise(self.sources[is_cn(sym)].frames(sym)), "at": time.time(), "error": None}
                except Exception as e:  # keep the last reading and say it is old
                    res = {**self.results.get(sym, {"cells": {}, "golden": 0, "at": None}),
                           "complete": False, "error": str(e)[:60] or type(e).__name__}
                    self._tried[sym] -= 570 if not self.is_open(sym) else 30  # try again in 30 s
                self.results[sym] = res
                self.on_update(sym)
            self.wake.wait(5)
            self.wake.clear()
