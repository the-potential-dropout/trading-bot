"""Checks that the Android port (android/src/Core.java) makes the same readings as advisor.py on real bars.

Needs a JDK: python test_android.py "C:\\Program Files\\Android\\Android Studio\\jbr"
"""
import datetime as dt
import os
import subprocess
import sys
import tempfile

import advisor as a
import lookup

jdk = os.path.join(sys.argv[1] if len(sys.argv) > 1 else os.environ["JAVA_HOME"], "bin")
here = os.path.dirname(os.path.abspath(__file__))
out, want, cases = tempfile.mkdtemp(), [], []
codes = ["600519", "sh600519", "600519.SH", "300750", "000001", "sh000001", "510300", "１５９９１５", "830799", "bj430047", "茅台", "1234567", "00700",
         "700", "hk00700", "9988.HK", "aapl", " brk.b", "^GSPC", "ry.to", "US.MSFT", "AAPL&x=1", "../x"]
for c in codes:
    cases.append("S|" + c)
    try:
        want.append(lookup.to_symbol(c))
    except lookup.Unknown as e:
        want.append(str(e))

yahoo = a.YahooBars()
pack = lambda bars: ";".join(",".join([str(int(b[0]))] + [repr(float(x)) for x in b[1:]]) for b in bars)
for sym, lunch in (("AAPL", 0), ("^GSPC", 0), ("0700.HK", 3600), ("600519.SS", 5400)):
    meta, half = yahoo._get(sym, "30m", "60d")
    tz = dt.timezone(dt.timedelta(seconds=meta["gmtoffset"]))
    half = [r[:6] for r in half]
    daily = a.dividend_adjusted(yahoo.adjusted(sym))
    cases.append(f"B|{pack(daily)}|{pack(half)}")
    date = a._date(tz)
    for nh in range(40, len(half) + 1, 23):
        nd = sum(1 for b in daily if date(b[0]) <= date(half[nh - 1][0]))
        f = a.frames_from(daily[:nd], half[:nh], tz, lunch)
        r = a.advise(f)
        cell = lambda c: "null" if c is None else f"{'G' if c['golden'] else 'D'}{c['age']}{'^' if c['rising'] else 'v'}"
        want.append(" ".join(cell(r["cells"][i, n]) for i in ("KDJ", "MACD") for n in a.FRAMES)
                    + " {" + ", ".join(f"{k}={v}" for k, v in sorted(r["signals"].items())) + "} " + " ".join(str(len(f[n])) for n in a.FRAMES))
        cases.append(f"C|{nd}|{nh}|{meta['gmtoffset']}|{lunch}")
    # The extra alerts are rare, so step through years of days with one fixed set of 30-minute bars left out.
    for nd in range(20, len(daily), 9):
        one = [daily[nd]]
        f = a.frames_from(daily[:nd], one, tz, lunch)
        cases.append(f"D|{nd}")
        want.append((f, a.advise(f)))
# D cases need their own bars, so expand them into B + C pairs.
lines, expect, current = [], [], None
w = iter(want)
for c in cases:
    if c.startswith("B|"):
        current = c.split("|")
        lines.append(c)
        days = current[1].split(";")
    elif c.startswith("D|"):
        nd = int(c[2:])
        f, r = next(w)
        lines.append(f"B|{';'.join(days[:nd])}|{days[nd]}")
        lines.append(f"C|{nd}|1|{off}|{lun}")
        cell = lambda c: "null" if c is None else f"{'G' if c['golden'] else 'D'}{c['age']}{'^' if c['rising'] else 'v'}"
        expect.append(" ".join(cell(r["cells"][i, n]) for i in ("KDJ", "MACD") for n in a.FRAMES)
                      + " {" + ", ".join(f"{k}={v}" for k, v in sorted(r["signals"].items())) + "} " + " ".join(str(len(f[n])) for n in a.FRAMES))
    else:
        if c.startswith("C|"):
            off, lun = c.split("|")[3:]
        lines.append(c)
        expect.append(next(w))

src, got = os.path.join(out, "cases.txt"), os.path.join(out, "got.txt")
with open(src, "w", encoding="utf-8") as f:
    f.write("\n".join(lines) + "\n")
base = os.path.join(here, "android")
subprocess.run([os.path.join(jdk, "javac"), "-encoding", "UTF-8", "-d", out,
                os.path.join(base, "src/Core.java"), os.path.join(base, "test/CoreTest.java")], check=True)
subprocess.run([os.path.join(jdk, "java"), "-Xmx300m", "-cp", out, "io.github.thepotentialdropout.tradingbot.CoreTest", src, got], check=True)
with open(got, encoding="utf-8") as f:
    result = f.read().splitlines()
bad = [(e, g) for e, g in zip(expect, result) if e != g]
kinds = {k for e in expect for k in a.EXTRA for d in ("=1", "=-1") if k + d in e}
print(f"Java and Python agree on {len(expect) - len(bad)} of {len(expect)} cases; extra alerts seen: {len(kinds)} of {len(a.EXTRA)} kinds")
assert len(result) == len(expect) and not bad, bad[:3]
