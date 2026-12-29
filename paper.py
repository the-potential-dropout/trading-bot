"""Paper trading on a simulated ledger. Nothing is ever sent to moomoo or any broker.

Buys fill at the ask and sells at the bid, every order pays the fees and taxes in costs.py, and open positions are
valued at the bid. Shanghai/Shenzhen rules are respected: lots of 100, and shares bought today cannot be sold today (T+1).
"""
import csv
import datetime as dt
import json
import os
import queue
import sys
import time

from costs import fees, fill_price, round_trip
from feed import CN_TZ, YAHOO, Feed, Http, is_cn, yahoo_chart
from strategies import STRATEGIES, ann_vol, market_of, worth_entering

HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(HERE, "config.json")
PAPER_STATE = os.path.join(HERE, "paper_state.json")
PAPER_TRADES = os.path.join(HERE, "paper_trades.csv")


def load_config():
    with open(CONFIG_PATH, encoding="utf-8") as f:
        return json.load(f)


def daily_state(http_, symbol, fn):
    """(weight, yearly volatility) from completed daily bars only (today's unfinished bar is dropped)."""
    _, bars = yahoo_chart(http_, symbol, "1d", "2y")
    tz = CN_TZ if is_cn(symbol) else dt.timezone(dt.timedelta(hours=-5))
    today = dt.datetime.now(tz).date()
    bars = [b for b in bars if dt.datetime.fromtimestamp(b[0], tz).date() < today]
    return (fn(bars)[-1] if fn else None), ann_vol([b[4] for b in bars])[-1]


def run_paper(minutes, alloc_usd=25_000.0):
    if sys.stdout:
        sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
    cfg, cfg_time = load_config(), os.path.getmtime(CONFIG_PATH)
    syms = [it["symbol"] for it in cfg["watchlist"] if not it["symbol"].startswith("^")]  # an index can't be traded
    updates, http_ = queue.Queue(), Http(YAHOO)
    fx = {"USD": 1.0, "CNY": yahoo_chart(http_, "CNY=X")[0]["regularMarketPrice"]}
    feed = Feed(syms, lambda s, t: updates.put((s, t))).start()
    pos = {s: {"qty": 0, "avg": 0.0, "last": None, "ccy": feed.data[s]["currency"], "realized": 0.0, "unrealized": 0.0,
               "fees": 0.0, "spread": 0.0, "vol": None, "note": "", "open_now": False, "strategy": "", "target": None, "done": None, "buy_day": None}
           for s in syms}
    trades, started = [], time.time()
    ends, react = started + minutes * 60, []

    def strategy_for(sym):
        prof = cfg["profiles"][cfg["active_profile"]]
        return prof["strategies"].get(market_of(sym), "dad")

    def retarget(sym):
        p, key = pos[sym], strategy_for(sym)
        spec = STRATEGIES[key]
        p["strategy"] = key
        w, p["vol"] = daily_state(http_, sym, spec["fn"] if spec["timeframe"] == "1d" else None)
        p["target"] = w

    def fill(sym, delta, d, received):
        p, side, mk = pos[sym], (1 if delta > 0 else -1), market_of(sym)
        price = fill_price(mk, side, d["price"], d["bid"], d["ask"], cfg.get("fees"))
        cost = fees(mk, side, abs(delta), price, cfg.get("fees"))
        p["fees"] += cost
        p["spread"] += abs(price - d["price"]) * abs(delta)  # already inside the fill price; tracked for the report
        gain = 0.0
        if delta > 0:
            p["avg"] = (p["avg"] * p["qty"] + price * delta) / (p["qty"] + delta)
            p["buy_day"] = dt.datetime.now(CN_TZ).date().isoformat()
        else:
            gain = (price - p["avg"]) * -delta
            p["realized"] += gain
        p["qty"] += delta
        if received is not None:
            react.append((time.perf_counter() - received) * 1000)
        row = [time.strftime("%Y-%m-%d %H:%M:%S"), sym, p["strategy"], "BUY" if delta > 0 else "SELL", abs(delta),
               round(price, 4), p["ccy"], round(cost, 2), round(gain, 2)]
        trades.append(row)
        with open(PAPER_TRADES, "a", encoding="utf-8", newline="") as f:
            csv.writer(f).writerow(row)
        print("TRADE", *row)

    def on_update(sym, received):
        d, p = feed.view(sym), pos[sym]
        price = d["price"]
        if price is None:
            return
        p.update(last=price, open_now=d["open_now"], ccy=d["currency"])
        spec = STRATEGIES[p["strategy"]]
        if spec["fn"] and d["open_now"]:
            w = p["target"]
            if spec["timeframe"] == "1m":
                w = spec["fn"](d["bars"][:-1])[-1] if len(d["bars"]) > 21 else None
            if w is not None and w != p["done"]:
                lot = 100 if is_cn(sym) else 1
                want = int(alloc_usd * w * fx[p["ccy"]] / price / lot) * lot
                delta = want - p["qty"]
                locked = delta < 0 and is_cn(sym) and p["buy_day"] == dt.datetime.now(CN_TZ).date().isoformat()
                if not locked:
                    rt = round_trip(market_of(sym), abs(delta), price, d["bid"], d["ask"], cfg.get("fees"))
                    if delta > 0 and not worth_entering(rt, p["vol"], spec["timeframe"]):
                        note = f"skipped buy: round trip costs {rt:.2%}, too much for this stock's normal move"
                        if p["note"][:12] != note[:12]:
                            print(sym, note)
                        p["note"] = note  # checked again on the next quote, in case the spread narrows
                    else:
                        if delta:
                            print(f"{sym} round-trip cost {rt:.3%}, bid {d['bid']} ask {d['ask']}")
                            fill(sym, delta, d, received)
                        p["done"], p["note"] = w, ""
        exit_at = fill_price(market_of(sym), -1, price, d["bid"], d["ask"], cfg.get("fees"))
        p["unrealized"] = (exit_at - p["avg"]) * p["qty"]
        p["exit_fees"] = fees(market_of(sym), -1, p["qty"], exit_at, cfg.get("fees"))

    def totals():
        """(before fees but after spread, after the fees paid so far)"""
        gross = sum((p["realized"] + p["unrealized"]) / fx[p["ccy"]] for p in pos.values())
        return gross, gross - sum(p["fees"] / fx[p["ccy"]] for p in pos.values())

    def snapshot():
        gross, net = totals()
        tmp = PAPER_STATE + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"started": started, "ends": ends, "updated": time.time(), "positions": pos, "trades": trades,
                           "gross_pnl_usd": round(gross, 2), "total_pnl_usd": round(net, 2)}, f, indent=1)
            os.replace(tmp, PAPER_STATE)
        except OSError:
            pass  # the overlay had it open; the next snapshot is a second away

    with open(PAPER_TRADES, "w", encoding="utf-8", newline="") as f:
        csv.writer(f).writerow("time,symbol,strategy,side,qty,price,currency,fees,realized_pnl".split(","))
    for s in syms:
        retarget(s)
    print(f"paper run: {minutes} min, {alloc_usd:,.0f} USD per symbol, profile {cfg['active_profile']}")
    print("targets:", ", ".join(f"{s} [{p['strategy']}] {p['target']}" for s, p in pos.items()))
    next_snap = next_log = 0.0
    next_target = time.time() + 600
    while time.time() < ends:
        try:
            on_update(*updates.get(timeout=0.5))
        except queue.Empty:
            pass
        now = time.time()
        if now >= next_snap:
            next_snap = now + 1
            snapshot()
            m = os.path.getmtime(CONFIG_PATH)
            if m != cfg_time or now >= next_target:  # a strategy picked in the menu takes effect here
                try:
                    cfg, cfg_time, next_target = load_config(), m, now + 600
                    for s in syms:
                        old = pos[s]["strategy"]
                        retarget(s)
                        if pos[s]["strategy"] != old:
                            pos[s]["done"] = None
                            print("strategy", s, old, "->", pos[s]["strategy"])
                except Exception as e:
                    next_target = now + 30
                    print("retarget failed:", e)
        if now >= next_log:
            next_log = now + 300
            gross, net = totals()
            print(time.strftime("%H:%M:%S"), f"gross {gross:+,.2f} net {net:+,.2f} USD |",
                  " | ".join(f"{s} {p['last']} qty {p['qty']} {'open' if p['open_now'] else 'closed'}" for s, p in pos.items()))
    feed.stop = True
    snapshot()
    gross, net = totals()
    print("\n=== PAPER RESULT ===")
    for s, p in pos.items():
        print(f"{s:<10} [{p['strategy']}] qty {p['qty']} @ {p['avg']:.2f} last {p['last']}  realized {p['realized']:+,.2f}"
              f"  unrealized {p['unrealized']:+,.2f}  fees {p['fees']:,.2f}  spread paid {p['spread']:,.2f} {p['ccy']}")
    leave = sum(p.get("exit_fees", 0.0) / fx[p["ccy"]] for p in pos.values())
    print(f"trades: {len(trades)}   BEFORE FEES: {gross:+,.2f} USD   NET P&L: {net:+,.2f} USD"
          f"   net if everything were sold now: {net - leave:+,.2f} USD")
    if react:
        print(f"quote received to simulated fill: {', '.join(f'{x:.2f}' for x in react[:10])} ms")
