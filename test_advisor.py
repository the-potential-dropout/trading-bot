"""Checks for advisor.py. The first part needs no network; --live also cross-checks real bars."""
import datetime as dt
import random
import sys

import advisor as a


def ema(x, n):  # written out as a weighted sum, independently of advisor.macd
    k = 2 / (n + 1)
    return [(1 - k) ** i * x[0] + sum(k * (1 - k) ** j * x[i - j] for j in range(i)) for i in range(len(x))]


def close_to(x, y):
    return all(abs(p - q) < 1e-7 for p, q in zip(x, y)) and len(x) == len(y)


def offline():
    rnd, p, bars = random.Random(1), 100.0, []
    for i in range(300):
        o, p = p, p * (1 + rnd.gauss(0, 0.02))
        bars.append((i * 86400, o, max(o, p) * 1.01, min(o, p) * 0.99, p, 1))
    c = [b[4] for b in bars]
    dif = [x - y for x, y in zip(ema(c, 12), ema(c, 26))]
    k = 2 / 10
    dea = [sum(k * (1 - k) ** j * dif[i - j] for j in range(i + 1)) for i in range(len(dif))]
    got = a.macd(bars)
    assert close_to(got[0], dif) and close_to(got[1], dea), "MACD"

    rsv = [100 * (c[i] - min(b[3] for b in bars[max(0, i - 8):i + 1])) /
           (max(b[2] for b in bars[max(0, i - 8):i + 1]) - min(b[3] for b in bars[max(0, i - 8):i + 1])) for i in range(300)]
    third = lambda x: [50 * (2 / 3) ** (i + 1) + sum((2 / 3) ** j / 3 * x[i - j] for j in range(i + 1)) for i in range(len(x))]
    got = a.kdj(bars)
    assert close_to(got[0], third(rsv)) and close_to(got[1], third(third(rsv))), "KDJ"

    assert a.crossing([1, 1, 3], [2, 2, 2]) == {"golden": True, "age": 0, "rising": True}
    assert a.crossing([1, 4, 3], [2, 2, 2]) == {"golden": True, "age": 1, "rising": False}
    assert a.crossing([3, 1, 1.5], [2, 2, 2]) == {"golden": False, "age": 1, "rising": True}

    # A steep, accelerating rise is golden everywhere; one falling chart must break the signal.
    up = [(i, 1.02 ** i, 1.02 ** i * 1.001, 1.02 ** i * .999, 1.02 ** i, 1) for i in range(200)]
    down = [(i, 1.02 ** -i, 1.02 ** -i * 1.001, 1.02 ** -i * .999, 1.02 ** -i, 1) for i in range(200)]
    up[-1] = up[-1][:2] + (up[-1][2] * 1.05, up[-1][3], up[-1][4] * 1.05, 1)
    r = a.advise({f: up for f in a.FRAMES})
    assert r["golden"] == 10 and r["complete"], r
    for f in a.FRAMES:
        assert not a.advise({**{g: up for g in a.FRAMES}, f: down})["complete"], f
        assert not a.advise({**{g: up for g in a.FRAMES}, f: up[:20]})["complete"], f"{f} too short"

    # Grouping: 13 half-hours a day make 7 hourly bars, the last one half length, and the day replaces the daily bar.
    t0 = dt.datetime(2026, 12, 28, 14, 30, tzinfo=dt.timezone.utc).timestamp()
    half = [(t0 + d * 86400 + i * 1800, 10, 11 + i, 9, 10 + i / 10, 5) for d in (0, 1) for i in range(13)]
    f = a.frames_from([(t0 - 86400 * 3, 1, 2, 1, 2, 9), (t0, 5, 6, 4, 5, 9), (t0 + 86400, 7, 7, 7, 7, 7)], half, dt.timezone.utc)
    assert len(f["60m"]) == 14 and f["60m"][6][5] == 5 and f["60m"][0][5] == 10
    assert len(f["day"]) == 3 and f["day"][-1][1:] == (10, 23, 9, 11.2, 65)
    assert len(f["week"]) == 2 and len(f["month"]) == 1
    # Extra alerts: each one fires on its event and only there.
    flat = [(i * 86400, 100 + i % 2, 101 + i % 2, 99 + i % 2, 100 + i % 2, 1000) for i in range(300)]
    assert "volume" not in a.signals(flat) and "year" not in a.signals(flat) and "boll" not in a.signals(flat)
    jump = flat + [(300 * 86400, 100, 131, 100, 130, 2000)]
    got = a.signals(jump)
    assert got["year"] == 1 and got["boll"] == 1 and got["volume"] == 1 and got["rsi"] == 1, got
    drop = a.signals(flat + [(300 * 86400, 100, 101, 69, 70, 1999)])
    assert drop["year"] == -1 and drop["boll"] == -1 and drop["rsi"] == -1 and "volume" not in drop, drop
    c = [b[4] for b in bars]
    for end in range(40, 300):
        got, m = a.signals(bars[:end]), lambda n, k: sum(c[k - n:k]) / n
        was, now = m(5, end - 1) > m(20, end - 1), m(5, end) > m(20, end)
        assert got.get("ma_short", 0) == now - was
        x = [a.crossing(*f(bars[:end])) for f in (a.macd, a.kdj)]
        assert [got.get(n, 0) for n in ("macd", "kdj")] == [0 if q["age"] else 1 if q["golden"] else -1 for q in x]
    ups, downs = [max(c[i] - c[i - 1], 0) for i in range(1, 60)], [max(c[i - 1] - c[i], 0) for i in range(1, 60)]
    au, ad = sum(ups[:14]) / 14, sum(downs[:14]) / 14
    for u, d in zip(ups[14:], downs[14:]):
        au, ad = (au * 13 + u) / 14, (ad * 13 + d) / 14
    assert abs(a.rsi(c[:60])[-1] - (100 - 100 / (1 + au / ad))) < 1e-9

    # Hong Kong: 11 half hours around lunch make 6 hourly bars, and the closing auction joins the last one.
    hk = dt.timezone(dt.timedelta(hours=8))
    t0 = dt.datetime(2026, 12, 29, 9, 30, tzinfo=hk).timestamp()
    half = a.hong_kong([(t0 + i * 1800, 1, 2, 1, 1, 1) for i in range(14)], hk)
    f = a.frames_from([], half, hk, 3600)
    assert len(half) == 11 and [b[5] for b in f["60m"]] == [2, 2, 2, 2, 2, 2], f["60m"]
    print("offline checks passed")


def live():
    y = a.YahooBars()
    t = a.TencentBars(y)
    for sym, src, per_day in (("AAPL", y, (7, 13)), ("MSFT", y, (7, 13)), ("^GSPC", y, (7, 13)), ("0700.HK", y, (6, 11)), ("600519.SS", t, (4, 8))):
        f = src.frames(sym)
        r = a.advise(f)
        tz = a.CN_TZ if src is t or sym.endswith("HK") else dt.timezone(dt.timedelta(hours=-5))
        stamp = lambda b: dt.datetime.fromtimestamp(b[0], tz).strftime("%m-%d %H:%M")
        for name, want in zip(("60m", "30m"), per_day):
            days = {}
            for b in f[name]:
                days.setdefault(a._date(tz)(b[0]), []).append(b)
            counts = [len(v) for v in list(days.values())[1:-1]]
            assert max(counts) == want and sum(n == want for n in counts) >= len(counts) - 3, (sym, name, counts)
        closes = {round(f[n][-1][4], 2) for n in a.FRAMES}
        assert max(closes) / min(closes) < 1.002, (sym, closes)
        gaps = [round((q[0] - p[0]) / 86400) for p, q in zip(f["month"], f["month"][1:])]
        assert max(gaps[-60:]) < 65, (sym, "month spacing", max(gaps[-60:]))
        print(f"{sym:<10} {r['golden']}/10  bars " + " ".join(f"{n}:{len(f[n])}(last {stamp(f[n][-1])})" for n in a.FRAMES))
        for ind in ("KDJ", "MACD"):
            print("   ", ind, " ".join(f"{n}:{'gold' if c['golden'] else 'dead'}{c['age']}{'^' if c['rising'] else 'v'}"
                                        for n in a.FRAMES for c in (r["cells"][ind, n],)))
    # Second opinion on Moutai: daily bars from Yahoo, dividend-adjusted by Yahoo, grouped here.
    rows = a._yahoo(y.hosts[0], "600519.SS", "1d", "10y")[1]
    daily = [(q[0], *(v * q[6] / q[4] for v in q[1:5]), q[5]) for q in rows]
    date = a._date(a.CN_TZ)
    for name, key in (("day", date), ("week", lambda s: date(s).isocalendar()[:2]), ("month", lambda s: (date(s).year, date(s).month))):
        b = a.merge(daily, key)
        ours = f[name]
        print(f"    {name}: Tencent K/D {a.kdj(ours)[0][-1]:.1f}/{a.kdj(ours)[1][-1]:.1f} DIF/DEA {a.macd(ours)[0][-1]:.2f}/{a.macd(ours)[1][-1]:.2f}"
              f" | Yahoo {a.kdj(b)[0][-1]:.1f}/{a.kdj(b)[1][-1]:.1f} {a.macd(b)[0][-1]:.2f}/{a.macd(b)[1][-1]:.2f}")
    # The backup sources must tell the same story as Tencent.
    main, spare = a.advise(f), t.backup("600519.SS")
    other = a.advise(spare)
    same = sum(1 for k in main["cells"] if other["cells"][k] and main["cells"][k]["golden"] == other["cells"][k]["golden"])
    print("    backup sources agree on", same, "of 10;  last 60m bars", [round(b[4], 2) for b in spare["60m"][-3:]], [round(b[4], 2) for b in f["60m"][-3:]])
    assert same >= 9


if __name__ == "__main__":
    offline()
    if "--live" in sys.argv:
        live()
