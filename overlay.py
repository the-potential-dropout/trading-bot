"""moomoo overlay: an always-on-top panel that rides on the moomoo desktop window.

  python overlay.py             run the overlay
  python overlay.py --selftest  fetch quotes, print analysis, replay the alert rules (no UI)
  python overlay.py --paper 60  paper-trade the watchlist for 60 minutes (simulated ledger, no orders sent)

Quotes come from Yahoo Finance's public chart endpoint (1-minute bars).
The "click" is a DRY RUN: it shows where it would click in moomoo and sends no input.
"""
import ctypes
import ctypes.wintypes as wt
import json
import math
import os
import queue
import sys
import threading
import time
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(HERE, "config.json")
PAPER_STATE = os.path.join(HERE, "paper_state.json")
PAPER_TRADES = os.path.join(HERE, "paper_trades.csv")
TARGET_EXE = "moomoo.exe"


def load_config():
    with open(CONFIG_PATH, encoding="utf-8") as f:
        return json.load(f)


def save_config(cfg):
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2, ensure_ascii=False)


# ---------------------------------------------------------------- quotes

def fetch_quote(symbol):
    """Return today's 1-minute bars and metadata for one symbol."""
    url = ("https://query1.finance.yahoo.com/v8/finance/chart/"
           + urllib.parse.quote(symbol) + "?interval=1m&range=1d")
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=10) as r:
        res = json.load(r)["chart"]["result"][0]
    meta = res["meta"]
    q = res["indicators"]["quote"][0]
    bars = [(t, c, v or 0)
            for t, c, v in zip(res.get("timestamp") or [], q.get("close") or [], q.get("volume") or [])
            if c is not None]
    period = (meta.get("currentTradingPeriod") or {}).get("regular") or {}
    now = time.time()
    return {
        "symbol": symbol,
        "price": meta.get("regularMarketPrice"),
        "prev_close": meta.get("chartPreviousClose") or meta.get("previousClose"),
        "currency": meta.get("currency", ""),
        "open_now": bool(period) and period.get("start", 0) <= now < period.get("end", 0),
        "bars": bars,
    }


# -------------------------------------------------------------- analysis

def _rsi(closes, n=14):
    if len(closes) <= n:
        return None
    gains = losses = 0.0
    for i in range(1, n + 1):
        d = closes[i] - closes[i - 1]
        gains += max(d, 0)
        losses += max(-d, 0)
    ag, al = gains / n, losses / n
    for i in range(n + 1, len(closes)):
        d = closes[i] - closes[i - 1]
        ag = (ag * (n - 1) + max(d, 0)) / n
        al = (al * (n - 1) + max(-d, 0)) / n
    if al == 0:
        return 100.0
    return 100 - 100 / (1 + ag / al)


def analyze(price, prev_close, bars):
    """Intraday stats from 1-minute bars. Any field may be None when there is too little data."""
    closes = [b[1] for b in bars]
    s = {"price": price, "bars": len(bars), "day_pct": None, "sma20": None, "rsi": None,
         "vwap": None, "mom5": None, "z": None, "signal": "n/a"}
    if price is None:
        return s
    if prev_close:
        s["day_pct"] = (price / prev_close - 1) * 100
    if len(closes) >= 20:
        s["sma20"] = sum(closes[-20:]) / 20
    s["rsi"] = _rsi(closes)
    vol = sum(b[2] for b in bars)
    if vol > 0:
        s["vwap"] = sum(b[1] * b[2] for b in bars) / vol
    if len(closes) >= 6:
        s["mom5"] = (closes[-1] / closes[-6] - 1) * 100
    rets = [closes[i] / closes[i - 1] - 1 for i in range(1, len(closes))][-61:]
    if len(rets) >= 21:
        base = rets[:-1]
        mean = sum(base) / len(base)
        sd = math.sqrt(sum((r - mean) ** 2 for r in base) / len(base))
        if sd > 0:
            s["z"] = (rets[-1] - mean) / sd
    votes = [price > s[k] for k in ("vwap", "sma20") if s[k] is not None]
    if s["rsi"] is not None:
        votes.append(s["rsi"] > 50)
    if votes:
        up = sum(votes)
        s["signal"] = "Bullish" if up == len(votes) else "Bearish" if up == 0 else "Mixed"
    return s


def evaluate_alerts(item, prev, cur, rules):
    """Edge-triggered rules: fire when a condition becomes true between prev and cur."""
    out = []
    if prev is None or cur["price"] is None or prev["price"] is None:
        return out
    name, p0, p1 = item["symbol"], prev["price"], cur["price"]

    def crossed_up(a0, a1, level):
        return a0 is not None and a1 is not None and level is not None and a0 < level <= a1

    def crossed_down(a0, a1, level):
        return a0 is not None and a1 is not None and level is not None and a0 > level >= a1

    if crossed_up(p0, p1, item.get("above")):
        out.append(("price_above", f"{name} crossed above {item['above']}"))
    if crossed_down(p0, p1, item.get("below")):
        out.append(("price_below", f"{name} crossed below {item['below']}"))
    m0, m1, lim = prev["mom5"], cur["mom5"], rules["move_5m_pct"]
    if m1 is not None and abs(m1) >= lim and (m0 is None or abs(m0) < lim):
        out.append(("move_5m", f"{name} moved {m1:+.2f}% in 5 min"))
    if crossed_up(prev["rsi"], cur["rsi"], rules["rsi_overbought"]):
        out.append(("rsi_high", f"{name} RSI overbought ({cur['rsi']:.0f})"))
    if crossed_down(prev["rsi"], cur["rsi"], rules["rsi_oversold"]):
        out.append(("rsi_low", f"{name} RSI oversold ({cur['rsi']:.0f})"))
    if prev["vwap"] and cur["vwap"]:
        if p0 < prev["vwap"] and p1 >= cur["vwap"]:
            out.append(("vwap_up", f"{name} crossed above VWAP"))
        elif p0 > prev["vwap"] and p1 <= cur["vwap"]:
            out.append(("vwap_down", f"{name} crossed below VWAP"))
    if cur["z"] is not None and abs(cur["z"]) >= rules["spike_zscore"] and cur["bars"] != prev["bars"]:
        out.append(("spike", f"{name} 1-min spike ({cur['z']:+.1f} sigma)"))
    d0, d1, dl = prev["day_pct"], cur["day_pct"], rules["day_move_pct"]
    if d1 is not None and d0 is not None and abs(d1) >= dl > abs(d0):
        out.append(("day_move", f"{name} is {d1:+.2f}% on the day"))
    return out


# ------------------------------------------------------- window tracking

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32
kernel32.OpenProcess.restype = wt.HANDLE
kernel32.CloseHandle.argtypes = [wt.HANDLE]
kernel32.QueryFullProcessImageNameW.argtypes = [wt.HANDLE, wt.DWORD, wt.LPWSTR, ctypes.POINTER(wt.DWORD)]
user32.IsWindow.argtypes = user32.IsIconic.argtypes = user32.IsWindowVisible.argtypes = [wt.HWND]
user32.GetWindowRect.argtypes = [wt.HWND, ctypes.POINTER(wt.RECT)]
_ENUM = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)


def _exe_name(pid):
    h = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return ""
    buf, n = ctypes.create_unicode_buffer(520), wt.DWORD(520)
    ok = kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n))
    kernel32.CloseHandle(h)
    return os.path.basename(buf.value).lower() if ok else ""


def _rect(hwnd):
    r = wt.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(r))
    return r.left, r.top, r.right, r.bottom


def find_moomoo():
    """Largest visible titled top-level window owned by moomoo.exe, or None."""
    best = [None, 0]

    def cb(hwnd, _):
        if user32.IsWindowVisible(hwnd) and user32.GetWindowTextLengthW(hwnd) > 0:
            pid = wt.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if _exe_name(pid.value) == TARGET_EXE:
                l, t, r, b = _rect(hwnd)
                area = (r - l) * (b - t)
                if area > best[1] or best[0] is None:
                    best[0], best[1] = hwnd, area
        return True

    user32.EnumWindows(_ENUM(cb), 0)
    return best[0]


# -------------------------------------------------------------------- UI

BG, FG, DIM, UP, DOWN, AMBER = "#14171c", "#e8eaed", "#8b929c", "#2ecc71", "#ff5a5f", "#f5a623"


def run_overlay():
    import tkinter as tk
    import winsound

    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        pass

    cfg = load_config()
    rules = cfg["rules"]
    items = cfg["watchlist"]
    inbox = queue.Queue()

    def poller():
        while True:
            for it in items:
                try:
                    inbox.put((it["symbol"], fetch_quote(it["symbol"]), None))
                except Exception as e:
                    inbox.put((it["symbol"], None, str(e)))
            time.sleep(cfg["poll_seconds"])

    threading.Thread(target=poller, daemon=True).start()

    root = tk.Tk()
    scale = root.winfo_fpixels("1i") / 96.0  # the process is DPI-aware, so pixel sizes must be scaled by hand

    def px(n):
        return int(n * scale)

    W, PAD, SPARK_H = px(360), px(10), px(26)
    root.overrideredirect(True)
    root.attributes("-topmost", True)
    root.attributes("-alpha", 0.94)
    root.configure(bg=AMBER)
    frame = tk.Frame(root, bg=BG)
    frame.pack(padx=1, pady=1, fill="both", expand=True)

    head = tk.Frame(frame, bg=BG, cursor="fleur")
    head.pack(fill="x", padx=PAD, pady=(8, 4))
    tk.Label(head, text="moomoo overlay", bg=BG, fg=FG, font=("Segoe UI Semibold", 10)).pack(side="left")
    close = tk.Label(head, text="✕", bg=BG, fg=DIM, font=("Segoe UI", 10), cursor="hand2")
    close.pack(side="right")
    close.bind("<Button-1>", lambda e: root.destroy())
    status = tk.Label(head, text="looking for moomoo…", bg=BG, fg=DIM, font=("Segoe UI", 8))
    status.pack(side="right", padx=8)

    rows = {}
    for it in items:
        box = tk.Frame(frame, bg=BG)
        box.pack(fill="x", padx=PAD, pady=3)
        top = tk.Frame(box, bg=BG)
        top.pack(fill="x")
        tk.Label(top, text=it["symbol"], bg=BG, fg=FG, font=("Segoe UI Semibold", 10)).pack(side="left")
        tk.Label(top, text=it["label"], bg=BG, fg=DIM, font=("Segoe UI", 8)).pack(side="left", padx=6)
        chg = tk.Label(top, text="", bg=BG, fg=DIM, font=("Consolas", 10))
        chg.pack(side="right")
        price = tk.Label(top, text="…", bg=BG, fg=FG, font=("Consolas", 11, "bold"))
        price.pack(side="right", padx=8)
        spark = tk.Canvas(box, width=W - 2 * PAD, height=SPARK_H, bg=BG, highlightthickness=0)
        spark.pack(fill="x")
        info = tk.Label(box, text="", bg=BG, fg=DIM, font=("Consolas", 8), anchor="w")
        info.pack(fill="x")
        rows[it["symbol"]] = {"item": it, "price": price, "chg": chg, "spark": spark, "info": info, "stats": None}

    tk.Frame(frame, bg="#2a2f37", height=1).pack(fill="x", padx=PAD, pady=(6, 4))
    tk.Label(frame, text="ALERTS", bg=BG, fg=DIM, font=("Segoe UI", 7, "bold"), anchor="w").pack(fill="x", padx=PAD)
    log_lbl = tk.Label(frame, text="none yet", bg=BG, fg=DIM, font=("Consolas", 8), anchor="w",
                       justify="left", wraplength=W - 2 * PAD)
    log_lbl.pack(fill="x", padx=PAD)
    log, last_fired = [], {}

    def flash(n=6):
        root.configure(bg=AMBER if n % 2 == 0 else "#ffffff")
        if n > 0:
            root.after(180, flash, n - 1)

    def add_log(text, alert=True):
        log.append(time.strftime("%H:%M:%S ") + text)
        del log[:-6]
        log_lbl.config(text="\n".join(reversed(log)), fg=FG)
        if alert:
            winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
            flash()

    def fire(key, text):
        now = time.time()
        if now - last_fired.get(key, 0) >= rules["cooldown_seconds"]:
            last_fired[key] = now
            add_log(text)

    def draw_spark(cv, closes, prev_close, color):
        cv.delete("all")
        if len(closes) < 2:
            return
        w, h = int(cv.winfo_width()) or W - 2 * PAD, SPARK_H
        lo, hi = min(closes + [prev_close or closes[0]]), max(closes + [prev_close or closes[0]])
        span = (hi - lo) or 1
        ys = lambda v: 2 + (h - 4) * (1 - (v - lo) / span)
        if prev_close:
            cv.create_line(0, ys(prev_close), w, ys(prev_close), fill="#2a2f37", dash=(2, 3))
        pts = []
        for i, c in enumerate(closes):
            pts += [w * i / (len(closes) - 1), ys(c)]
        cv.create_line(*pts, fill=color, width=max(1.4, scale))

    def fmt(v, spec):
        return format(v, spec) if v is not None else "--"

    def pump():
        while True:
            try:
                sym, data, err = inbox.get_nowait()
            except queue.Empty:
                break
            row = rows[sym]
            if err or data["price"] is None:
                row["info"].config(text="data error: " + (err or "no price")[:44], fg=DOWN)
                continue
            st = analyze(data["price"], data["prev_close"], data["bars"])
            color = DIM if st["day_pct"] is None else UP if st["day_pct"] >= 0 else DOWN
            row["price"].config(text=f"{data['price']:,.2f}")
            row["chg"].config(text=fmt(st["day_pct"], "+.2f") + "%", fg=color)
            draw_spark(row["spark"], [b[1] for b in data["bars"]], data["prev_close"], color)
            vw = "--" if st["vwap"] is None else ("above" if data["price"] >= st["vwap"] else "below")
            row["info"].config(fg=DIM, text=(
                f"{st['signal']:<8} RSI {fmt(st['rsi'], '.0f'):>3}  VWAP {vw:<5} "
                f"5m {fmt(st['mom5'], '+.2f')}%  {data['currency']} {'LIVE' if data['open_now'] else 'closed'}"))
            for key, text in evaluate_alerts(row["item"], row["stats"], st, rules):
                fire((sym, key), text)
            row["stats"] = st
        root.after(300, pump)

    # ---- follow the moomoo window
    state = {"hwnd": None, "off": [px(16), px(70)]}

    def moomoo_rect():
        h = state["hwnd"]
        if not h or not user32.IsWindow(h):
            h = state["hwnd"] = find_moomoo()
        if not h:
            return None
        return "min" if user32.IsIconic(h) else _rect(h)

    def follow():
        r = moomoo_rect()
        if r == "min":
            root.withdraw()
        else:
            if root.state() == "withdrawn":
                root.deiconify()
            if r is None:
                status.config(text="moomoo not found", fg=DOWN)
                root.geometry(f"+{root.winfo_screenwidth() - W - px(24)}+{px(40)}")
            else:
                status.config(text="● attached to moomoo", fg=UP)
                root.geometry(f"+{r[2] - W - state['off'][0]}+{r[1] + state['off'][1]}")
            root.attributes("-topmost", True)
        root.after(150, follow)

    drag = {}

    def drag_start(e):
        drag["x"], drag["y"], drag["off"] = e.x_root, e.y_root, list(state["off"])

    def drag_move(e):
        state["off"] = [drag["off"][0] - (e.x_root - drag["x"]), drag["off"][1] + (e.y_root - drag["y"])]

    for wdg in (head, *head.winfo_children()[:1]):
        wdg.bind("<Button-1>", drag_start)
        wdg.bind("<B1-Motion>", drag_move)

    # ---- dry-run click
    def pick_target():
        r = moomoo_rect()
        if not isinstance(r, tuple):
            return add_log("moomoo window not available", alert=False)
        sm = user32.GetSystemMetrics
        cap = tk.Toplevel(root)
        cap.overrideredirect(True)
        cap.attributes("-topmost", True)
        cap.attributes("-alpha", 0.3)
        cap.configure(bg="black", cursor="crosshair")
        cap.geometry(f"{sm(78)}x{sm(79)}+{sm(76)}+{sm(77)}")
        tk.Label(cap, text="Click the spot in moomoo to target  (Esc to cancel)", bg="black", fg="white",
                 font=("Segoe UI", 18)).place(relx=0.5, rely=0.08, anchor="center")

        def chosen(e):
            fx = (e.x_root - r[0]) / (r[2] - r[0])
            fy = (e.y_root - r[1]) / (r[3] - r[1])
            cap.destroy()
            if not (0 <= fx <= 1 and 0 <= fy <= 1):
                return add_log("target was outside moomoo; kept old one", alert=False)
            cfg["click_target"] = {"fx": round(fx, 4), "fy": round(fy, 4)}
            save_config(cfg)
            add_log(f"click target set to {fx:.0%}, {fy:.0%} of the window", alert=False)

        cap.bind("<Button-1>", chosen)
        cap.bind("<Escape>", lambda e: cap.destroy())
        cap.focus_force()

    def dry_click():
        r = moomoo_rect()
        if not isinstance(r, tuple):
            return add_log("moomoo window not available", alert=False)
        t = cfg["click_target"]
        x = int(r[0] + t["fx"] * (r[2] - r[0]))
        y = int(r[1] + t["fy"] * (r[3] - r[1]))
        size = px(72)
        mk = tk.Toplevel(root)
        mk.overrideredirect(True)
        mk.attributes("-topmost", True)
        mk.attributes("-transparentcolor", "magenta")
        mk.geometry(f"{size}x{size}+{x - size // 2}+{y - size // 2}")
        cv = tk.Canvas(mk, width=size, height=size, bg="magenta", highlightthickness=0)
        cv.pack()

        def pulse(i=0):
            if i >= 18:
                return mk.destroy()
            cv.delete("all")
            rad = px(8 + (i % 6) * 5)
            c = size // 2
            cv.create_oval(c - rad, c - rad, c + rad, c + rad, outline=DOWN, width=3)
            cv.create_line(c - 6, c, c + 6, c, fill=DOWN, width=2)
            cv.create_line(c, c - 6, c, c + 6, fill=DOWN, width=2)
            mk.after(90, pulse, i + 1)

        pulse()
        # Deliberately no SendInput / mouse_event here: this build only shows the target.
        add_log(f"DRY RUN: would click moomoo at ({x}, {y}); no input sent", alert=False)

    paper_lbl = tk.Label(frame, text="", bg=BG, fg=DIM, font=("Consolas", 8), anchor="w")
    paper_lbl.pack(fill="x", padx=PAD, pady=(6, 0))

    def show_paper():
        try:
            with open(PAPER_STATE, encoding="utf-8") as f:
                ps = json.load(f)
            total = ps["total_pnl_usd"]
            live = "running" if time.time() < ps["ends"] and time.time() - ps["updated"] < 60 else "ended"
            paper_lbl.config(fg=UP if total >= 0 else DOWN, text=(
                f"PAPER P&L {total:+,.2f} USD  {len(ps['trades'])} trades  "
                f"{sum(1 for p in ps['positions'].values() if p['qty'])} open  ({live})"))
        except (OSError, ValueError, KeyError):
            paper_lbl.config(text="PAPER P&L: no run yet", fg=DIM)
        root.after(2000, show_paper)

    show_paper()

    btns = tk.Frame(frame, bg=BG)
    btns.pack(fill="x", padx=PAD, pady=(6, 10))
    for text, cmd in (("Test alert", lambda: add_log("TEST alert: AAPL crossed above 999")),
                      ("Set click target", pick_target),
                      ("Dry-run click", dry_click)):
        tk.Button(btns, text=text, command=cmd, bg="#232831", fg=FG, activebackground="#2f3641",
                  activeforeground=FG, relief="flat", font=("Segoe UI", 8), padx=8, pady=3,
                  cursor="hand2").pack(side="left", padx=(0, 6))

    root.geometry(f"{W}x{root.winfo_reqheight()}")
    root.update_idletasks()
    root.geometry(f"{W}x{frame.winfo_reqheight() + 2}")
    follow()
    pump()
    root.mainloop()


# -------------------------------------------------------------- selftest

def selftest():
    sys.stdout.reconfigure(encoding="utf-8")
    cfg = load_config()
    hwnd = find_moomoo()
    print("moomoo window:", _rect(hwnd) if hwnd else "NOT FOUND")
    for it in cfg["watchlist"]:
        try:
            d = fetch_quote(it["symbol"])
        except Exception as e:
            print(f"{it['symbol']:<10} FETCH FAILED: {e}")
            continue
        st = analyze(d["price"], d["prev_close"], d["bars"])
        print(f"{it['symbol']:<10} {d['price']:>10,.2f} {d['currency']:<3} "
              f"day {st['day_pct'] if st['day_pct'] is None else round(st['day_pct'], 2)}%  "
              f"bars {st['bars']}  RSI {st['rsi'] and round(st['rsi'])}  "
              f"VWAP {st['vwap'] and round(st['vwap'], 2)}  5m {st['mom5'] and round(st['mom5'], 2)}%  "
              f"{st['signal']}  {'LIVE' if d['open_now'] else 'closed'}")
        prev, fired = None, []
        for i in range(2, len(d["bars"]) + 1):
            cur = analyze(d["bars"][i - 1][1], d["prev_close"], d["bars"][:i])
            fired += [(d["bars"][i - 1][0], text) for _, text in evaluate_alerts(it, prev, cur, cfg["rules"])]
            prev = cur
        print(f"           replay of the session's bars -> {len(fired)} alerts")
        for ts, text in fired[:4]:
            print("            ", time.strftime("%H:%M", time.localtime(ts)), text)


# ---------------------------------------------------------- paper trading

def run_paper(minutes, alloc_usd=25_000.0):
    """Simulated ledger only: fills at the last quoted price, no fees, nothing is sent to moomoo.

    Demo rule per symbol: buy when the signal turns Bullish (price above VWAP and SMA20, RSI > 50),
    sell when it turns Bearish. Trades only while that symbol's market is open.
    """
    sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
    cfg = load_config()
    items = [it for it in cfg["watchlist"] if not it["symbol"].startswith("^")]  # an index can't be traded
    pos = {it["symbol"]: {"qty": 0, "avg": 0.0, "last": None, "ccy": "USD", "realized": 0.0,
                          "unrealized": 0.0, "open_now": False, "signal": "n/a"} for it in items}
    fx, trades = {"USD": 1.0}, []
    started = time.time()
    ends = started + minutes * 60
    with open(PAPER_TRADES, "w", encoding="utf-8") as f:
        f.write("time,symbol,side,qty,price,currency,realized_pnl\n")

    def rate(ccy):  # units of ccy per 1 USD
        if ccy not in fx:
            fx[ccy] = fetch_quote(ccy + "=X")["price"]
        return fx[ccy]

    def trade(sym, side, qty, price, ccy, realized=0.0):
        row = [time.strftime("%Y-%m-%d %H:%M:%S"), sym, side, qty, round(price, 4), ccy, round(realized, 2)]
        trades.append(row)
        with open(PAPER_TRADES, "a", encoding="utf-8") as f:
            f.write(",".join(map(str, row)) + "\n")
        print("TRADE", *row)

    def snapshot():
        total = sum((p["realized"] + p["unrealized"]) / rate(p["ccy"]) for p in pos.values())
        with open(PAPER_STATE, "w", encoding="utf-8") as f:
            json.dump({"started": started, "ends": ends, "updated": time.time(), "fx": fx,
                       "alloc_usd": alloc_usd, "positions": pos, "trades": trades,
                       "total_pnl_usd": round(total, 2)}, f, indent=1)
        return total

    print(f"paper run: {minutes} min, {alloc_usd:,.0f} USD per symbol, symbols {list(pos)}")
    tick = 0
    while time.time() < ends:
        for it in items:
            sym, p = it["symbol"], pos[it["symbol"]]
            try:
                d = fetch_quote(sym)
                if d["price"] is None:
                    continue
                st = analyze(d["price"], d["prev_close"], d["bars"])
                price, ccy = d["price"], d["currency"] or "USD"
                p.update(last=price, ccy=ccy, open_now=d["open_now"], signal=st["signal"])
                if d["open_now"]:
                    if p["qty"] == 0 and st["signal"] == "Bullish":
                        lot = 100 if sym.endswith((".SS", ".SZ")) else 1
                        qty = int(alloc_usd * rate(ccy) / price / lot) * lot
                        if qty > 0:
                            p.update(qty=qty, avg=price)
                            trade(sym, "BUY", qty, price, ccy)
                    elif p["qty"] > 0 and st["signal"] == "Bearish":
                        gain = (price - p["avg"]) * p["qty"]
                        p["realized"] += gain
                        trade(sym, "SELL", p["qty"], price, ccy, gain)
                        p.update(qty=0, avg=0.0)
                p["unrealized"] = (price - p["avg"]) * p["qty"] if p["qty"] else 0.0
            except Exception as e:
                print("fetch error", sym, e)
        total = snapshot()
        if tick % 30 == 0:
            print(time.strftime("%H:%M:%S"), f"P&L {total:+,.2f} USD |",
                  " | ".join(f"{s} {p['signal']} qty {p['qty']} {'LIVE' if p['open_now'] else 'closed'}"
                             for s, p in pos.items()))
        tick += 1
        time.sleep(max(0, min(cfg["poll_seconds"], ends - time.time())))

    total = snapshot()
    print("\n=== PAPER RESULT ===")
    for s, p in pos.items():
        print(f"{s:<10} realized {p['realized']:+,.2f} {p['ccy']}  unrealized {p['unrealized']:+,.2f} {p['ccy']}"
              f"  open qty {p['qty']} @ {p['avg']}  last {p['last']}")
    print(f"trades: {len(trades)}   TOTAL P&L: {total:+,.2f} USD")


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        selftest()
    elif "--paper" in sys.argv:
        run_paper(float(sys.argv[sys.argv.index("--paper") + 1]))
    else:
        run_overlay()
