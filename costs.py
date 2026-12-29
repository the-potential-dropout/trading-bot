"""What a trade really costs: broker fees, taxes and the bid/ask spread. Defaults can be overridden under "fees" in config.json.

US: moomoo Canada's published schedule, checked 2026-12-29 (moomoo.com/ca/support/topic10_122): commission
$0.0049/share (min $0.99) + platform fee $0.005/share (min $1.00) on both sides, SEC fee on sells.
CN: China's statutory and exchange charges plus an ASSUMED 0.03% broker commission (min 5 CNY). moomoo Canada's fee pages
do not list A-shares, so set these to whatever your broker charges.
"""

FEES = {
    "US": {"per_share": [[0.0049, 0.99], [0.005, 1.00]], "pct": 0.0, "pct_min": 0.0,
           "buy_tax": 0.0, "sell_tax": 0.0000206, "half_spread": 0.0001},
    "CN": {"per_share": [], "pct": 0.0003, "pct_min": 5.0,
           # transfer 0.001% + handling 0.00341% + regulatory 0.002% both ways; stamp duty 0.05% on sells
           "buy_tax": 0.0000641, "sell_tax": 0.0005641, "half_spread": 0.0002},
}


def schedule(market, overrides=None):
    base = FEES.get(market, FEES["US"])
    mine = overrides.get(market) if overrides else None
    return {**base, **mine} if mine else base


def fees(market, side, qty, price, overrides=None):
    """Fees and taxes in the traded currency for one order. side is +1 to buy, -1 to sell."""
    if not qty:
        return 0.0
    f, value = schedule(market, overrides), qty * price
    total = sum(max(rate * qty, least) for rate, least in f["per_share"])
    if f["pct"]:
        total += max(f["pct"] * value, f["pct_min"])
    return total + value * (f["buy_tax"] if side > 0 else f["sell_tax"])


def fill_price(market, side, last, bid=None, ask=None, overrides=None):
    """Buys pay the ask, sells get the bid. Without a live book, assume a half-spread around the last price."""
    if bid and ask and 0 < bid <= ask:
        return ask if side > 0 else bid
    return last * (1 + side * schedule(market, overrides)["half_spread"])


def round_trip(market, qty, last, bid=None, ask=None, overrides=None):
    """Buy now and sell straight away: total loss as a fraction of the position."""
    if not qty:
        return 0.0
    b, s = (fill_price(market, k, last, bid, ask, overrides) for k in (1, -1))
    return ((b - s) * qty + fees(market, 1, qty, b, overrides) + fees(market, -1, qty, s, overrides)) / (qty * last)


def backtest_cost(market, change, order=25_000.0):
    """Cost of changing the weight by `change`, as a fraction of the account, for a position of `order` US dollars."""
    if abs(change) < 1e-9:
        return 0.0
    scale, price = (7.0, 50.0) if market == "CN" else (1.0, 50.0)
    qty = abs(change) * order * scale / price
    side = 1 if change > 0 else -1
    return (fees(market, side, qty, price) + schedule(market)["half_spread"] * qty * price) / (order * scale)
