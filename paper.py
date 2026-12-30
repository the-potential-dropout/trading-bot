"""Paper trading on a simulated ledger. Nothing is ever sent to moomoo or any broker.

Buys fill at the ask and sells at the bid, every order pays the fees and taxes in costs.py, and open positions are
valued at the bid. Shanghai/Shenzhen rules are respected: lots of 100, and shares bought today cannot be sold today (T+1).
"""
import csv
import ctypes
import datetime as dt
import gc
import json
import os
import queue
import shutil
import sys
import threading
import time

from costs import fees, fill_price, round_trip
from feed import CN_TZ, YAHOO, Feed, Http, is_cn, yahoo_chart
from kernels import daily_weight
from strategies import STRATEGIES, market_of, worth_entering
from taxes import new_ledgers, summary

PROGRAM = os.path.dirname(os.path.abspath(__file__))
FROZEN = getattr(sys, "frozen", False)  # True inside TradingBot.exe, which unpacks to a temporary folder on each start
HERE = os.path.join(os.environ["LOCALAPPDATA"], "Trading Bot") if FROZEN else PROGRAM  # settings and results live here
CONFIG_PATH = os.path.join(HERE, "config.json")
PAPER_STATE = os.path.join(HERE, "paper_state.json")
PAPER_TRADES = os.path.join(HERE, "paper_trades.csv")
TRADED_AS = {"^GSPC": "SPY"}  # an index cannot be bought, its fund can
BORROW_RATE = 0.06        # assumed yearly cost of positions above 1x
DAILY_LOSS_LIMIT = 0.02   # of total capital: past this, no new buys that day (sells always allowed)


def first_run():
    """Give TradingBot.exe its own settings file. On a Chinese Windows it starts in dad's profile."""
    if not FROZEN or os.path.exists(CONFIG_PATH):
        return
    os.makedirs(HERE, exist_ok=True)
    shutil.copyfile(os.path.join(PROGRAM, "config.json"), CONFIG_PATH)
    if ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0x3FF == 0x04:  # primary language: Chinese
        with open(CONFIG_PATH, encoding="utf-8") as f:
            text = f.read()
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            f.write(text.replace('"active_profile": "sheng"', '"active_profile": "dad"'))


def tradable(symbol):
    """The ledger knows US and mainland China shares. Indexes and other markets are watch-only."""
    if is_cn(symbol):
        return not symbol.startswith("000") or symbol.endswith(".SZ") and not symbol.startswith("399")
    return "." not in symbol and not symbol.startswith("^")


def load_config():
    with open(CONFIG_PATH, encoding="utf-8") as f:
        return json.load(f)


def daily_state(http_, symbol, strategy):
    """(weight, yearly volatility) from completed daily bars only (today's unfinished bar is dropped)."""
    _, bars = yahoo_chart(http_, symbol, "1d", "2y")
    tz = CN_TZ if is_cn(symbol) else dt.timezone(dt.timedelta(hours=-5))
    today = dt.datetime.now(tz).date()
    return daily_weight(strategy, [b for b in bars if dt.datetime.fromtimestamp(b[0], tz).date() < today])


class Engine:
    """Turns quotes into simulated fills.

    on_quote runs directly on the thread that received the quote. The target weight is already waiting (kernels.py), so a
    quote that changes nothing is dismissed with one comparison. Printing and file writes go to `events` for the main thread.
    """

    def __init__(self, syms, feed_data, is_open, fx, alloc_usd, overrides=None):
        self.data, self.is_open, self.fx, self.alloc, self.overrides = feed_data, is_open, fx, alloc_usd, overrides
        self.lock, self.events, self.trades = threading.Lock(), queue.SimpleQueue(), []
        self.react_fill, self.react_hold = [], []
        self.halted, self.day, self.day_start, self.clock = False, dt.date.today(), 0.0, time.time()
        self.pos = {s: {"qty": 0, "avg": 0.0, "last": None, "ccy": "CNY" if is_cn(s) else "USD", "realized": 0.0,
                        "unrealized": 0.0, "fees": 0.0, "spread": 0.0, "exit_fees": 0.0, "vol": None, "note": "",
                        "open_now": False, "strategy": "dad", "target": None, "done": None, "buy_day": None} for s in syms}

    def set_target(self, sym, strategy, weight, vol):
        with self.lock:
            p = self.pos[sym]
            if p["strategy"] != strategy:
                p["done"], p["note"] = None, ""
            p.update(strategy=strategy, target=weight, vol=vol)

    def on_quote(self, sym, received):
        with self.lock:
            d, p = self.data[sym], self.pos[sym]
            if d["price"] is None:
                return
            key = p["strategy"]
            w = p["target"]
            if key == "vwap":
                w = d["session"].strategy[key].weight if d["session"] and d["session"].g.bars > 20 else None
            traded = False
            if w is not None and w != p["done"] and self.is_open(sym):
                traded = self._rebalance(sym, p, w, d["price"], d["bid"], d["ask"])
            if received is not None:
                (self.react_fill if traded else self.react_hold).append((time.perf_counter() - received) * 1000)
            p["last"] = d["price"]

    def _rebalance(self, sym, p, w, last, bid, ask):
        market, cn = market_of(sym), is_cn(sym)
        lot = 100 if cn else 1
        delta = int(self.alloc * w * self.fx[p["ccy"]] / last / lot) * lot - p["qty"]
        if delta < 0 and cn and p["buy_day"] == dt.datetime.now(CN_TZ).date().isoformat():
            return False  # T+1: today's shares cannot be sold today
        if delta > 0:
            if self.halted:
                return False
            cost = round_trip(market, delta, last, bid, ask, self.overrides)
            if not worth_entering(cost, p["vol"], STRATEGIES[p["strategy"]]["timeframe"]):
                if not p["note"]:  # checked again on the next quote, in case the spread narrows
                    p["note"] = f"skipped buy: round trip costs {cost:.2%}, too much for this stock's normal move"
                    self.events.put(("note", sym, p["note"]))
                return False
        p["done"], p["note"] = w, ""
        if not delta:
            return False
        side = 1 if delta > 0 else -1
        price = fill_price(market, side, last, bid, ask, self.overrides)
        fee, gain = fees(market, side, abs(delta), price, self.overrides), 0.0
        p["fees"] += fee
        p["spread"] += abs(price - last) * abs(delta)  # already inside the fill price; tracked for the report
        if side > 0:
            p["avg"] = (p["avg"] * p["qty"] + price * delta) / (p["qty"] + delta)
            p["buy_day"] = dt.datetime.now(CN_TZ).date().isoformat()
        else:
            gain = (price - p["avg"]) * -delta
            p["realized"] += gain
        p["qty"] += delta
        self.events.put(("trade", [time.strftime("%Y-%m-%d %H:%M:%S"), sym, p["strategy"], "BUY" if side > 0 else "SELL",
                                   abs(delta), round(price, 4), p["ccy"], round(fee, 2), round(gain, 2)]))
        return True

    def totals(self):
        """Value everything at the bid: (after spread but before fees, after the fees paid so far) in US dollars."""
        gross = paid = 0.0
        with self.lock:
            now, today = time.time(), dt.date.today()
            years, self.clock = (now - self.clock) / 31_557_600, now
            for s, p in self.pos.items():
                d = self.data[s]
                p["open_now"] = self.is_open(s)
                if p["last"] is not None:
                    out = fill_price(market_of(s), -1, p["last"], d["bid"], d["ask"], self.overrides)
                    p["unrealized"] = (out - p["avg"]) * p["qty"]
                    borrowed = max(0.0, out * p["qty"] - self.alloc * self.fx[p["ccy"]])
                    p["fees"] += borrowed * BORROW_RATE * years
                    p["exit_fees"] = fees(market_of(s), -1, p["qty"], out, self.overrides)
                gross += (p["realized"] + p["unrealized"]) / self.fx[p["ccy"]]
                paid += p["fees"] / self.fx[p["ccy"]]
            net = gross - paid
            if today != self.day:
                self.day, self.day_start, self.halted = today, net, False
            if not self.halted and net - self.day_start < -DAILY_LOSS_LIMIT * self.alloc * len(self.pos):
                self.halted = True
                self.events.put(("note", "daily loss limit reached: no new buys today"))
        return gross, net


def run_paper(minutes, alloc_usd=25_000.0):
    if sys.stdout:
        sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
    cfg, cfg_time = load_config(), os.path.getmtime(CONFIG_PATH)
    syms = [TRADED_AS.get(it["symbol"], it["symbol"]) for it in cfg["watchlist"]]
    syms = [s for s in dict.fromkeys(syms) if tradable(s)]
    http_ = Http(YAHOO)
    fx = {"USD": 1.0, "CNY": yahoo_chart(http_, "CNY=X")[0]["regularMarketPrice"]}
    cad, ledgers = yahoo_chart(http_, "CAD=X")[0]["regularMarketPrice"], new_ledgers()
    feed = Feed(syms, None)
    eng = Engine(syms, feed.data, feed.is_open, fx, alloc_usd, cfg.get("fees"))
    feed.on_update = eng.on_quote
    pos, trades, started = eng.pos, eng.trades, time.time()
    ends = started + minutes * 60

    def retarget(sym):
        prof = cfg["profiles"][cfg["active_profile"]]
        key = prof["strategies"].get(market_of(sym), "dad")
        weight, vol = daily_state(http_, sym, key if STRATEGIES[key]["timeframe"] == "1d" else None)
        eng.set_target(sym, key, weight, vol)

    def tax_summary(net):
        """Tax estimate for the active profile, or None if it has no "tax" settings. Reads what totals() just computed."""
        settings = cfg["profiles"][cfg["active_profile"]].get("tax")
        if not settings:
            return None
        rate = {s: cad / fx[p["ccy"]] for s, p in pos.items()}
        leave = sum(p["exit_fees"] / fx[p["ccy"]] for p in pos.values())
        proceeds = {s: (p["avg"] * p["qty"] + p["unrealized"] - p["exit_fees"]) * rate[s] for s, p in pos.items() if p["qty"]}
        return summary(ledgers, proceeds, (net - leave) * cad, settings)

    def snapshot():
        gross, net = eng.totals()
        tmp = PAPER_STATE + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"started": started, "ends": ends, "updated": time.time(), "positions": pos, "trades": trades,
                           "gross_pnl_usd": round(gross, 2), "total_pnl_usd": round(net, 2), "usd_cad": cad,
                           "tax": tax_summary(net)}, f, indent=1)
            os.replace(tmp, PAPER_STATE)
        except OSError:
            pass  # the overlay had it open; the next snapshot is a second away

    def drain(timeout):
        """Report what the engine did. Runs here so file and console writes never delay a quote."""
        try:
            kind, *rest = eng.events.get(timeout=timeout)
        except queue.Empty:
            return
        if kind == "trade":
            trades.append(rest[0])
            _, sym, _, side, qty, price, ccy, fee, _ = rest[0]
            for ledger in ledgers.values():
                if side == "BUY":
                    ledger.buy(sym, qty, (qty * price + fee) * cad / fx[ccy])
                else:
                    ledger.sell(sym, qty, (qty * price - fee) * cad / fx[ccy])
            with open(PAPER_TRADES, "a", encoding="utf-8", newline="") as f:
                csv.writer(f).writerow(rest[0])
            print("TRADE", *rest[0])
        else:
            print(*rest)

    with open(PAPER_TRADES, "w", encoding="utf-8", newline="") as f:
        csv.writer(f).writerow("time,symbol,strategy,side,qty,price,currency,fees,realized_pnl".split(","))
    for s in syms:
        retarget(s)  # targets are ready before the first quote arrives
    sys.setswitchinterval(0.0005)  # a quote thread waits at most 0.5 ms for the interpreter, not 5 ms
    gc.collect()
    gc.freeze()
    feed.start()
    print(f"paper run: {minutes} min, {alloc_usd:,.0f} USD per symbol, profile {cfg['active_profile']}")
    print("targets:", ", ".join(f"{s} [{p['strategy']}] {p['target']}" for s, p in pos.items()))
    next_snap, next_log = 0.0, time.time() + 5
    next_target = time.time() + 600
    while time.time() < ends:
        drain(0.25)
        now = time.time()
        if now >= next_snap:
            next_snap = now + 1
            snapshot()
            m = os.path.getmtime(CONFIG_PATH)
            if m != cfg_time or now >= next_target:  # a strategy picked in the menu takes effect here
                try:
                    cfg, cfg_time, next_target = load_config(), m, now + 600
                    eng.overrides = cfg.get("fees")
                    cad = yahoo_chart(http_, "CAD=X")[0]["regularMarketPrice"]
                    for s in syms:
                        old = pos[s]["strategy"]
                        retarget(s)
                        if pos[s]["strategy"] != old:
                            print("strategy", s, old, "->", pos[s]["strategy"])
                except Exception as e:
                    next_target = now + 30
                    print("retarget failed:", e)
        if now >= next_log:
            next_log = now + 300
            gross, net = eng.totals()
            print(time.strftime("%H:%M:%S"), f"gross {gross:+,.2f} net {net:+,.2f} USD |",
                  " | ".join(f"{s} {p['last']} qty {p['qty']} {'open' if p['open_now'] else 'closed'}" for s, p in pos.items()))
    feed.stop = True
    while not eng.events.empty():
        drain(0.01)
    snapshot()
    gross, net = eng.totals()
    print("\n=== PAPER RESULT ===")
    for s, p in pos.items():
        print(f"{s:<10} [{p['strategy']}] qty {p['qty']} @ {p['avg']:.2f} last {p['last']}  realized {p['realized']:+,.2f}"
              f"  unrealized {p['unrealized']:+,.2f}  fees {p['fees']:,.2f}  spread paid {p['spread']:,.2f} {p['ccy']}")
    leave = sum(p.get("exit_fees", 0.0) / fx[p["ccy"]] for p in pos.values())
    print(f"trades: {len(trades)}   BEFORE FEES: {gross:+,.2f} USD   NET P&L: {net:+,.2f} USD"
          f"   net if everything were sold now: {net - leave:+,.2f} USD")
    tax = tax_summary(net)
    if tax:
        print(f"Quebec + federal tax estimate ({tax['year']}, {'top rate, worst case' if tax['worst_case'] else 'your income'}), CAD at {cad:.4f}:")
        for name in ("business", "capital"):
            t = tax[name]
            print(f"  as {name:<8} tax on closed trades {t['tax_on_closed']:,.2f}   if everything were sold now: tax {t['tax_if_sold']:,.2f},"
                  f" P&L AFTER TAX {t['after_tax_if_sold']:+,.2f} CAD{'   <- your setting' if name == tax['treatment'] else ''}")
    for name, x in (("a simulated fill", eng.react_fill), ("a decision to hold", eng.react_hold)):
        if x:
            x = sorted(x)
            print(f"bytes received to {name}: median {x[len(x) // 2] * 1000:.0f} us, worst {x[-1] * 1000:.0f} us ({len(x)})")
