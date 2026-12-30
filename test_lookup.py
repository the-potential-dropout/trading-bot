"""Checks for lookup.py. --live also looks real codes up."""
import sys

import lookup

for typed, want in {"600519": "600519.SS", "sh600519": "600519.SS", "600519.SH": "600519.SS", "300750": "300750.SZ", "000001": "000001.SZ",
                    "sh000001": "000001.SS", "510300": "510300.SS", "159915": "159915.SZ", "\uff16\uff10\uff10\uff15\uff11\uff19 ": "600519.SS",
                    "00700": "0700.HK", "700": "0700.HK", "hk00700": "0700.HK", "9988.HK": "9988.HK", "aapl": "AAPL", " brk.b": "BRK-B",
                    "^GSPC": "^GSPC", "ry.to": "RY.TO", "US.MSFT": "MSFT"}.items():
    assert lookup.to_symbol(typed) == want, (typed, lookup.to_symbol(typed))
for typed, why in {"830799": "add_beijing", "920002": "add_beijing", "bj430047": "add_beijing", "\u8305\u53f0": "add_format", "1234567": "add_format",
                   "AAPL&x=1": "add_format", "../x": "add_format"}.items():
    try:
        raise SystemExit(f"{typed} gave {lookup.to_symbol(typed)}")
    except lookup.Unknown as e:
        assert str(e) == why, (typed, str(e))
print("code formats passed")
if "--live" in sys.argv:
    sys.stdout.reconfigure(encoding="utf-8")
    for typed in ("NVDA", "BRK.B", "300750", "00700", "510300", "RY.TO", "ZZZZQ", "999999"):
        try:
            r = lookup.find(typed)
            print(f"{typed:>8} -> {r['symbol']:<10} {r['label']} / {r['label_zh']}")
        except lookup.Unknown as e:
            print(f"{typed:>8} -> {e}")
