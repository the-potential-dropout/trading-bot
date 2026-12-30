"""moomoo overlay: an always-on-top panel that rides on the moomoo desktop window.

  python overlay.py              run the overlay
  python overlay.py --selftest   print quotes, their age, and analysis (no UI)
  python overlay.py --latency    measure every stage of the delay for 30 seconds
  python overlay.py --paper 60   paper-trade for 60 minutes with the selected strategies (simulated ledger)

The "click" is a DRY RUN: it shows where it would click in moomoo and sends no input.
"""
import collections
import ctypes
import ctypes.wintypes as wt
import json
import os
import socket
import statistics
import subprocess
import sys
import threading
import time

from advisor import EXTRA, FRAMES, Advisor
from analysis import analyze, evaluate_alerts
from feed import CN_SOURCES, YAHOO, Feed, Http, is_cn, yahoo_chart
from i18n import tr
from lookup import Unknown, find
from paper import CONFIG_PATH, FROZEN, HERE, PAPER_STATE, PROGRAM, first_run, load_config, run_paper
from strategies import STRATEGIES, market_of

TARGET_EXE = "moomoo.exe"
MAX_STOCKS = 20
NOTES = 1  # raise this when the caveats in i18n.py change, so everyone sees them again
APP_ID = "the-potential-dropout.trading-bot"  # ties the window, its taskbar button and the shortcut together


def save_config(cfg):
    tmp = CONFIG_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2, ensure_ascii=False)
    os.replace(tmp, CONFIG_PATH)


# ------------------------------------------------------- window tracking

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32
kernel32.OpenProcess.restype = wt.HANDLE
kernel32.CloseHandle.argtypes = [wt.HANDLE]
kernel32.QueryFullProcessImageNameW.argtypes = [wt.HANDLE, wt.DWORD, wt.LPWSTR, ctypes.POINTER(wt.DWORD)]
user32.IsWindow.argtypes = user32.IsIconic.argtypes = user32.IsWindowVisible.argtypes = [wt.HWND]
user32.GetWindowRect.argtypes = [wt.HWND, ctypes.POINTER(wt.RECT)]
user32.GetParent.argtypes, user32.GetParent.restype = [wt.HWND], wt.HWND
user32.GetWindowLongPtrW.argtypes, user32.GetWindowLongPtrW.restype = [wt.HWND, ctypes.c_int], ctypes.c_ssize_t
user32.SetWindowLongPtrW.argtypes = [wt.HWND, ctypes.c_int, ctypes.c_ssize_t]
user32.ShowWindow.argtypes = [wt.HWND, ctypes.c_int]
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


def already_running():
    """True if another panel is open. The mutex lives until this process ends."""
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateMutexW.restype = wt.HANDLE
    k.CreateMutexW(None, False, "Local\\" + APP_ID)
    return ctypes.get_last_error() == 183  # ERROR_ALREADY_EXISTS


# -------------------------------------------------------------------- UI

BG, FG, DIM, UP, DOWN, AMBER = "#14171c", "#e8eaed", "#8b929c", "#2ecc71", "#ff5a5f", "#f5a623"


def run_overlay(measure=0, script=None):
    """Run the panel. With measure=N, run N seconds and return the quote-received-to-painted times in ms.

    script(root, ui, actions) lets a test drive the panel.
    """
    import tkinter as tk
    import winsound

    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        pass
    ctypes.windll.winmm.timeBeginPeriod(1)  # 1 ms timers instead of the default ~16 ms

    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
    cfg = load_config()
    rules, items = cfg["rules"], cfg["watchlist"]
    root = tk.Tk()
    root.title("Trading Bot")
    root.iconbitmap(default=os.path.join(PROGRAM, "icon.ico"))
    scale = root.winfo_fpixels("1i") / 96.0  # the process is DPI-aware, so pixel sizes must be scaled by hand

    def px(n):
        return int(n * scale)

    def prof():
        return cfg["profiles"][cfg["active_profile"]]

    def T(key, **kw):
        return tr(prof()["lang"], key, **kw)

    UI = "Microsoft YaHei UI"  # has both Latin and Chinese glyphs
    W, PAD, SPARK_H = px(360), px(10), px(26)
    root.overrideredirect(True)
    root.attributes("-topmost", True)
    root.attributes("-alpha", 0.96)
    root.configure(bg=AMBER)
    # A borderless window gets no taskbar button unless it asks for one.
    root.update_idletasks()
    frame_hwnd = user32.GetParent(root.winfo_id())
    root.withdraw()
    user32.SetWindowLongPtrW(frame_hwnd, -20, user32.GetWindowLongPtrW(frame_hwnd, -20) & ~0x80 | 0x40000)  # APPWINDOW, not TOOLWINDOW
    root.deiconify()

    ui = {}                       # widgets of the current build; replaced when profile or language changes
    stats, log, last_fired = {}, [], {}
    painted = collections.deque(maxlen=5000)

    # ---- quotes arrive on worker threads and wake the UI thread at once (no polling timer)
    pending, plock = {}, threading.Lock()

    def on_update(sym, received):
        with plock:
            first = not pending
            if sym not in pending or pending[sym] is None:
                pending[sym] = received
        if first:
            try:
                root.event_generate("<<Quote>>", when="tail")
            except (tk.TclError, RuntimeError):
                pass  # window is closing

    def new_feed(old=None):
        """A feed for the current list. Threads of the old one wind down by themselves; its late quotes are ignored."""
        f = Feed([it["symbol"] for it in items], lambda s, t: on_update(s, t) if f is feed else None)
        for s in f.symbols:
            if old and s in old.data:
                f.data[s].update({k: old.data[s][k] for k in ("price", "prev_close", "currency", "ts", "volume", "period")})
        return f

    feed = new_feed()

    # ---- dad's advice arrives from its own thread
    def is_advice(sym):
        return prof()["strategies"].get(market_of(sym), "dad") == "dad"

    def on_advice(sym):
        with alock:
            advised.add(sym)
        try:
            root.event_generate("<<Advice>>", when="tail")
        except (tk.TclError, RuntimeError):
            pass

    advised, alock, was_complete = set(), threading.Lock(), {}
    advisor = Advisor(lambda: [it["symbol"] for it in list(items) if is_advice(it["symbol"])],
                      lambda s: s in feed.data and feed.is_open(s), on_advice)

    def flash(n=6):
        root.configure(bg=AMBER if n % 2 == 0 else "#ffffff")
        if n > 0:
            root.after(180, flash, n - 1)

    def add_log(text, alert=True):
        log.append(time.strftime("%H:%M:%S ") + text)
        del log[:-5]
        ui["log"].config(text="\n".join(reversed(log)), fg=FG)
        if alert:
            winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
            flash()

    def draw_spark(cv, closes, prev_close, color):
        cv.delete("all")
        if len(closes) < 2:
            return
        w, h = max(int(cv.winfo_width()), W - 2 * PAD), SPARK_H
        ref = prev_close or closes[0]
        lo, hi = min(min(closes), ref), max(max(closes), ref)
        span = (hi - lo) or 1
        ys = lambda v: 2 + (h - 4) * (1 - (v - lo) / span)
        cv.create_line(0, ys(ref), w, ys(ref), fill="#2a2f37", dash=(2, 3))
        pts = []
        for i, c in enumerate(closes):
            pts += [w * i / (len(closes) - 1), ys(c)]
        cv.create_line(*pts, fill=color, width=max(1.4, scale))

    def fmt(v, spec):
        return format(v, spec) if v is not None else "--"

    def tag_of(d):
        age = time.time() - d["ts"]
        return T("closed") if not d["open_now"] else T("live") if age < 90 else T("delayed", m=int(age // 60))

    def refresh(sym, received=None):
        if sym not in ui["rows"]:
            return  # just removed
        d, row = feed.view(sym), ui["rows"][sym]
        if d["price"] is None:
            if d["error"] and "cells" not in row:
                row["info"].config(text=T("data_error", e=d["error"][:40]), fg=DOWN)
            return
        st = feed.stats(sym) or analyze(d["price"], d["prev_close"], d["bars"])
        color = DIM if st["day_pct"] is None else UP if st["day_pct"] >= 0 else DOWN
        row["price"].config(text=f"{d['price']:,.2f}")
        row["chg"].config(text=fmt(st["day_pct"], "+.2f") + "%", fg=color)
        if received is not None:  # paint the price first; everything below can follow a moment later
            root.update_idletasks()
            painted.append((time.perf_counter() - received) * 1000)
        if "spark" in row:
            draw_spark(row["spark"], [b[4] for b in d["bars"]], d["prev_close"], color)
        tag = tag_of(d)
        vw = "--" if st["vwap"] is None else T("above" if d["price"] >= st["vwap"] else "below")
        if "cells" not in row:
            row["info"].config(fg=DIM, text=(f"{T(st['signal'])}  RSI {fmt(st['rsi'], '.0f')}  VWAP {vw}  "
                                             f"5m {fmt(st['mom5'], '+.2f')}%  {d['currency']}  {tag}"))
        if d["open_now"]:
            for key, vals in evaluate_alerts(row["item"], stats.get(sym), st, rules):
                if "cells" in row and key not in ("price_above", "price_below"):
                    continue  # the advisory screen alerts only on what was switched on
                now = time.time()
                if now - last_fired.get((sym, key), 0) >= rules["cooldown_seconds"]:
                    last_fired[(sym, key)] = now
                    add_log(T(key, s=sym, **vals))
        stats[sym] = st

    def show_advice(sym):
        row, res = ui["rows"].get(sym), advisor.results.get(sym)
        if not row or "cells" not in row:
            return
        if res is None:
            return row["info"].config(text=T("advice_wait"), fg=DIM)
        for key, lab in row["cells"].items():
            c = res["cells"].get(key)
            if c is None:
                lab.config(text="--", fg=DIM, bg=BG)
            else:
                fresh = c["golden"] and c["age"] <= 1
                lab.config(text=T("golden" if c["golden"] else "dead", n=c["age"], a="↑" if c["rising"] else "↓"),
                           fg=BG if fresh else UP if c["golden"] else DOWN, bg=UP if fresh else BG)
        if res["error"]:
            when = time.strftime("%H:%M", time.localtime(res["at"])) if res["at"] else None
            return row["info"].config(fg=DOWN, text=T("advice_old", t=when) if when else T("advice_never", e=res["error"]))
        if res["complete"]:
            text = T("advice_all")
        else:
            text = T("advice_n", n=res["golden"])
            missing = [T(f) + " " + i for f in FRAMES for i in ("KDJ", "MACD")
                       if not (res["cells"][i, f] and res["cells"][i, f]["golden"])]
            if len(missing) <= 3:
                text += "  " + T("advice_missing", m=", ".join(missing))
        row["info"].config(text=f"{text}  {tag_of(feed.view(sym))}  {time.strftime('%H:%M', time.localtime(res['at']))}",
                           fg=AMBER if res["complete"] else FG)

    def on_new_advice(_=None):
        with alock:
            todo = list(advised)
            advised.clear()
        for sym in todo:
            show_advice(sym)
            res = advisor.results.get(sym)
            if not res or res["error"] or not is_advice(sym):
                continue
            now = time.time()
            # Alert when the tenth cross arrives. Unfinished bars can flicker, so stay quiet for half an hour after.
            if res["complete"] and not was_complete.get(sym) and now - last_fired.get((sym, "advice"), 0) >= 1800:
                last_fired[(sym, "advice")] = now
                add_log(T("advice_alert", s=sym) + T("remind"))
            was_complete[sym] = res["complete"]
            for name, way in res["signals"].items():
                once = (sym, name, way, res["bar"])  # one alert per stock, event and day
                if prof().get("extra_alerts", {}).get(name) and once not in last_fired:
                    last_fired[once] = now
                    add_log(f"{sym}: " + T(name + ("+" if way > 0 else "-")))

    root.bind("<<Advice>>", on_new_advice)

    def on_quote(_=None):
        with plock:
            todo = dict(pending)
            pending.clear()
        for sym, received in todo.items():
            refresh(sym, received)

    root.bind("<<Quote>>", on_quote)

    # ---- follow the moomoo window
    state = {"hwnd": None, "off": [px(16), px(70)], "geo": None}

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
                root.attributes("-topmost", True)
            if r is None:
                geo, text, color = f"+{root.winfo_screenwidth() - W - px(24)}+{px(40)}", T("not_found"), DOWN
            else:
                geo, text, color = f"+{r[2] - W - state['off'][0]}+{r[1] + state['off'][1]}", T("attached"), UP
            if geo != state["geo"]:
                state["geo"] = geo
                root.geometry(geo)
            if ui["status"].cget("text") != text:
                ui["status"].config(text=text, fg=color)
        # every frame while attached; searching for the window is slower, so do that twice a second
        root.after(16 if state["hwnd"] else 500, follow)

    drag = {}

    def drag_start(e):
        drag["x"], drag["y"], drag["off"] = e.x_root, e.y_root, list(state["off"])

    def drag_move(e):
        state["off"] = [drag["off"][0] - (e.x_root - drag["x"]), drag["off"][1] + (e.y_root - drag["y"])]

    # ---- dry-run click
    def pick_target():
        r = moomoo_rect()
        if not isinstance(r, tuple):
            return add_log(T("no_window"), alert=False)
        sm = user32.GetSystemMetrics
        cap = tk.Toplevel(root)
        cap.overrideredirect(True)
        cap.attributes("-topmost", True)
        cap.attributes("-alpha", 0.3)
        cap.configure(bg="black", cursor="crosshair")
        cap.geometry(f"{sm(78)}x{sm(79)}+{sm(76)}+{sm(77)}")
        tk.Label(cap, text=T("pick"), bg="black", fg="white",
                 font=("Segoe UI", 18)).place(relx=0.5, rely=0.08, anchor="center")

        def chosen(e):
            fx = (e.x_root - r[0]) / (r[2] - r[0])
            fy = (e.y_root - r[1]) / (r[3] - r[1])
            cap.destroy()
            if not (0 <= fx <= 1 and 0 <= fy <= 1):
                return add_log(T("outside"), alert=False)
            cfg["click_target"] = {"fx": round(fx, 4), "fy": round(fy, 4)}
            save_config(cfg)
            add_log(T("target_set", x=f"{fx:.0%}", y=f"{fy:.0%}"), alert=False)

        cap.bind("<Button-1>", chosen)
        cap.bind("<Escape>", lambda e: cap.destroy())
        cap.focus_force()

    def dry_click():
        r = moomoo_rect()
        if not isinstance(r, tuple):
            return add_log(T("no_window"), alert=False)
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
        add_log(T("dry_text", x=x, y=y), alert=False)

    # ---- paper trading
    def read_paper():
        try:
            with open(PAPER_STATE, encoding="utf-8") as f:
                ps = json.load(f)
            return ps, time.time() < ps["ends"] and time.time() - ps["updated"] < 30
        except (OSError, ValueError, KeyError):
            return None, False

    def show_paper():
        ps, live = read_paper()
        root.after(1000, show_paper)
        if "paper" not in ui:
            return
        tax = (ps or {}).get("tax") if prof().get("tax") else None
        if tax:
            v = tax[tax["treatment"]]["after_tax_if_sold"]
            how = T("tax_" + tax["treatment"]) + (", " + T("tax_worst") if tax["worst_case"] else "")
            ui["tax"].config(text=T("tax_line", v=f"{v:+,.2f}", how=how), fg=UP if v >= 0 else DOWN)
        else:
            ui["tax"].config(text="")
        if ps:
            total = ps["total_pnl_usd"]
            ui["paper"].config(fg=UP if total >= 0 else DOWN, text=T(
                "paper", pnl=f"{total:+,.2f}", n=len(ps["trades"]),
                o=sum(1 for p in ps["positions"].values() if p["qty"]), state=T("running" if live else "ended")))
        else:
            ui["paper"].config(text=T("paper_none"), fg=DIM)

    def start_paper():
        if read_paper()[1]:
            return add_log(T("paper_busy"), alert=False)
        cmd = [sys.executable] if FROZEN else [sys.executable, os.path.join(PROGRAM, "overlay.py")]
        # The reset gives the exe's second copy its own unpacked files, so it survives this window closing.
        subprocess.Popen(cmd + ["--paper", "60"], cwd=HERE, env={**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"},
                         creationflags=subprocess.CREATE_NO_WINDOW)
        add_log(T("paper_started"), alert=False)

    # ---- the caveats of the advisory screen: shown on first use, and from a link after that
    def show_notes(_=None):
        if ui.get("notes") and ui["notes"].winfo_exists():
            return ui["notes"].lift()
        top = ui["notes"] = tk.Toplevel(root, bg=BG)
        top.title(T("notes_title"))
        top.attributes("-topmost", True)
        top.resizable(False, False)
        tk.Label(top, text=T("notes_title"), bg=BG, fg=AMBER, font=(UI, 13, "bold")).pack(anchor="w", padx=px(18), pady=(px(14), px(6)))
        words = T("notes").replace(" ", "\u00a0") if prof()["lang"] == "zh" else T("notes")  # or Chinese lines break at the few spaces
        tk.Label(top, text=words, bg=BG, fg=FG, font=(UI, 10), justify="left", wraplength=px(500)).pack(padx=px(18))

        def understood():
            prof()["notes_read"] = NOTES
            save_config(cfg)
            top.destroy()

        ui["notes_ok"] = tk.Button(top, text=T("notes_ok"), command=understood, bg=UP, fg="#06210f", relief="flat",
                                   font=(UI, 10, "bold"), padx=px(16), pady=px(4), cursor="hand2")
        ui["notes_ok"].pack(pady=px(14))
        top.update_idletasks()
        w, h = top.winfo_reqwidth(), top.winfo_reqheight()
        top.geometry(f"+{(root.winfo_screenwidth() - w) // 2}+{max(0, (root.winfo_screenheight() - h) // 2 - px(20))}")
        top.focus_force()

    # ---- the watchlist
    found = []

    def list_changed():
        nonlocal feed
        save_config(cfg)
        old, feed = feed, None
        old.stop = True
        feed = new_feed(old)
        build()
        feed.start()

    def say(key, **kw):
        ui["add_note"].config(text=T(key, **kw), fg=DIM)

    def add_stock(_=None):
        text = ui["add"].get().strip()
        if not text or text == T("add_hint"):
            return say("add_format")
        if len(items) >= MAX_STOCKS:
            return say("add_full", n=MAX_STOCKS)
        say("add_busy", s=text)

        def work():
            try:
                found.append((text, find(text), None))
            except Unknown as e:
                found.append((text, None, str(e)))
            except Exception:
                found.append((text, None, "add_failed"))
            try:
                root.event_generate("<<Found>>", when="tail")
            except (tk.TclError, RuntimeError):
                pass

        threading.Thread(target=work, daemon=True).start()

    def on_found(_=None):
        while found:
            text, item, problem = found.pop(0)
            if problem:
                say(problem, s=text)
            elif any(it["symbol"] == item["symbol"] for it in items):
                say("add_have", s=item["symbol"])
            else:
                items.append(item)
                list_changed()
                ui["list"].yview_moveto(1)
                say("add_done", s=item["symbol"], n=item["label_zh"] if prof()["lang"] == "zh" else item["label"])

    root.bind("<<Found>>", on_found)

    def remove_stock(sym):
        if len(items) == 1:
            return say("add_last")
        items[:] = [it for it in items if it["symbol"] != sym]
        for d in (advisor.results, advisor._tried, stats, was_complete):
            d.pop(sym, None)
        list_changed()
        say("add_removed", s=sym)

    # ---- menus and layout
    def set_profile(key):
        cfg["active_profile"] = key
        save_config(cfg)
        build()

    def set_extra(name):
        prof().setdefault("extra_alerts", {})[name] = ui["extra"][name].get()
        save_config(cfg)
        for s in list(advisor.results):
            on_advice(s)  # something that happened today should show at once

    def set_lang(lang):
        prof()["lang"] = lang
        save_config(cfg)
        build()

    def set_strategy(market, key):
        prof()["strategies"][market] = key
        save_config(cfg)  # a running paper test picks this up within a second
        build()
        add_log(T("deployed", market=T("market_" + market), name=T("strat_" + key)), alert=False)

    def menu(parent, text, choices, command):
        """A dropdown. choices is [(key, label)]."""
        b = tk.Menubutton(parent, text=text + "  ▾", bg="#232831", fg=FG, activebackground="#2f3641",
                          activeforeground=FG, relief="flat", font=(UI, 8), padx=px(6), pady=px(2), cursor="hand2", anchor="w")
        m = tk.Menu(b, tearoff=0, bg="#232831", fg=FG, activebackground="#3a4352", activeforeground=FG, font=(UI, 9))
        for key, label in choices:
            m.add_command(label=label, command=lambda k=key: command(k))
        b.config(menu=m)
        return b

    def build():
        if "frame" in ui:
            ui["frame"].destroy()
        frame = ui["frame"] = tk.Frame(root, bg=BG)
        frame.pack(padx=1, pady=1, fill="both", expand=True)

        head = tk.Frame(frame, bg=BG, cursor="fleur")
        head.pack(fill="x", padx=PAD, pady=(px(6), px(2)))
        title = tk.Label(head, text=T("title"), bg=BG, fg=FG, font=(UI, 10, "bold"))
        title.pack(side="left")
        close = tk.Label(head, text="✕", bg=BG, fg=DIM, font=(UI, 10), cursor="hand2")
        close.pack(side="right")
        close.bind("<Button-1>", lambda e: root.destroy())
        ui["status"] = tk.Label(head, text=T("looking"), bg=BG, fg=DIM, font=(UI, 8))
        ui["status"].pack(side="right", padx=px(6))
        for wdg in (head, title):
            wdg.bind("<Button-1>", drag_start)
            wdg.bind("<B1-Motion>", drag_move)

        bar = tk.Frame(frame, bg=BG)
        bar.pack(fill="x", padx=PAD, pady=px(2))
        tk.Label(bar, text=T("profile"), bg=BG, fg=DIM, font=(UI, 8)).pack(side="left")
        menu(bar, prof()["label"], [(k, p["label"]) for k, p in cfg["profiles"].items()], set_profile).pack(side="left", padx=px(6))
        menu(bar, "中文" if prof()["lang"] == "zh" else "English", [("en", "English"), ("zh", "中文")], set_lang).pack(side="right")
        names = [(k, T("strat_" + k)) for k in STRATEGIES]
        extra = tk.Menubutton(bar, text=T("extra") + "  ▾", bg="#232831", fg=FG, activebackground="#2f3641", activeforeground=FG,
                              relief="flat", font=(UI, 8), padx=px(6), pady=px(2), cursor="hand2")
        picks = tk.Menu(extra, tearoff=0, bg="#232831", fg=FG, activebackground="#3a4352", activeforeground=FG, selectcolor=UP, font=(UI, 9))
        ui["extra"] = {}
        for name in EXTRA:
            v = ui["extra"][name] = tk.BooleanVar(root, prof().get("extra_alerts", {}).get(name, False))
            picks.add_checkbutton(label=T("al_" + name), variable=v, command=lambda n=name: set_extra(n))
        extra.config(menu=picks)
        if any(is_advice(it["symbol"]) for it in items):
            extra.pack(side="right", padx=px(4))
        for mk in sorted({market_of(it["symbol"]) for it in items} - {"HK"}, reverse=True):  # Hong Kong is advice only
            line = tk.Frame(frame, bg=BG)
            line.pack(fill="x", padx=PAD, pady=px(1))
            tk.Label(line, text=f"{T('strategy')} {T('market_' + mk)}", bg=BG, fg=DIM, font=(UI, 8), width=13,
                     anchor="w").pack(side="left")
            cur = prof()["strategies"].get(mk, "dad")
            menu(line, T("strat_" + cur), names, lambda k, m=mk: set_strategy(m, k)).pack(side="left", fill="x", expand=True)

        add = tk.Frame(frame, bg=BG)
        add.pack(fill="x", padx=PAD, pady=(px(4), 0))
        tk.Button(add, text=T("add"), command=add_stock, bg="#232831", fg=FG, activebackground="#2f3641", activeforeground=FG,
                  relief="flat", font=(UI, 8), padx=px(8), pady=0, cursor="hand2").pack(side="right", padx=(px(4), 0))
        entry = ui["add"] = tk.Entry(add, bg="#232831", fg=DIM, insertbackground=FG, relief="flat", font=(UI, 9))
        entry.insert(0, T("add_hint"))
        entry.pack(side="left", fill="both", expand=True, ipady=px(2))

        def typing(_):
            if entry.get() == T("add_hint"):
                entry.delete(0, "end")
                entry.config(fg=FG)

        entry.bind("<Button-1>", lambda e: entry.focus_force())  # a borderless window is not focused by a click
        entry.bind("<FocusIn>", typing)
        entry.bind("<Return>", add_stock)
        ui["add_note"] = tk.Label(frame, text="", bg=BG, fg=DIM, font=(UI, 8), anchor="w")
        ui["add_note"].pack(fill="x", padx=PAD)

        # The list scrolls when it is taller than the screen.
        view = ui["list"] = tk.Canvas(frame, bg=BG, highlightthickness=0, width=W - 2)
        view.pack(fill="x")
        rows_frame = tk.Frame(view, bg=BG)
        view.create_window(0, 0, window=rows_frame, anchor="nw", width=W - 2)
        ui["rows"] = {}
        advice_only = all(is_advice(it["symbol"]) for it in items)
        for it in items:
            box = tk.Frame(rows_frame, bg=BG)
            box.pack(fill="x", padx=PAD, pady=px(2))
            top = tk.Frame(box, bg=BG)
            top.pack(fill="x")
            label = it.get("label_zh", it["label"]) if prof()["lang"] == "zh" else it["label"]
            gone = tk.Label(top, text="✕", bg=BG, fg="#4a515c", font=(UI, 7), cursor="hand2")
            gone.pack(side="right", padx=(px(3), 0))
            gone.bind("<Button-1>", lambda e, s=it["symbol"]: remove_stock(s))
            chg = tk.Label(top, text="", bg=BG, fg=DIM, font=("Consolas", 10), width=7, anchor="e")
            chg.pack(side="right")
            price = tk.Label(top, text="…", bg=BG, fg=FG, font=("Consolas", 11, "bold"), width=9, anchor="e")
            price.pack(side="right", padx=px(4))
            tk.Label(top, text=it["symbol"], bg=BG, fg=FG, font=(UI, 10, "bold")).pack(side="left")
            tk.Label(top, text=label, bg=BG, fg=DIM, font=(UI, 8)).pack(side="left", padx=px(4))  # last, so a long name is what gets cut
            row = ui["rows"][it["symbol"]] = {"item": it, "price": price, "chg": chg}
            if is_advice(it["symbol"]):
                grid = tk.Frame(box, bg=BG)
                grid.pack(fill="x")
                row["cells"] = {}
                for r, ind in enumerate(("", "KDJ", "MACD")):
                    tk.Label(grid, text=ind, bg=BG, fg=DIM, font=(UI, 8), anchor="w").grid(row=r, column=0, sticky="w")
                    for c, f in enumerate(FRAMES, 1):
                        lab = tk.Label(grid, text="--" if ind else T(f), bg=BG, fg=DIM, font=(UI, 8, "bold" if ind else "normal"))
                        lab.grid(row=r, column=c, sticky="ew", padx=1)
                        grid.columnconfigure(c, weight=1, uniform="frame")
                        if ind:
                            row["cells"][ind, f] = lab
            else:
                row["spark"] = tk.Canvas(box, width=W - 2 * PAD, height=SPARK_H, bg=BG, highlightthickness=0)
                row["spark"].pack(fill="x")
            info = tk.Label(box, text="", bg=BG, fg=DIM, font=(UI, 8), anchor="w")
            info.pack(fill="x")
            row["info"] = info
            show_advice(it["symbol"])

        tk.Frame(frame, bg="#2a2f37", height=1).pack(fill="x", padx=PAD, pady=(px(4), px(2)))
        tk.Label(frame, text=T("alerts"), bg=BG, fg=DIM, font=(UI, 7, "bold"), anchor="w").pack(fill="x", padx=PAD)
        ui["log"] = tk.Label(frame, text="\n".join(reversed(log)) or T("none_yet"), bg=BG, fg=FG if log else DIM,
                             font=(UI, 8), anchor="nw", justify="left", wraplength=W - 2 * PAD, height=5)
        ui["log"].pack(fill="x", padx=PAD)
        ui.pop("paper", None)
        if advice_only:  # nothing trades, so leave out the trading controls
            tk.Label(frame, text=T("legend"), bg=BG, fg=DIM, font=(UI, 7), anchor="w", justify="left",
                     wraplength=W - 2 * PAD).pack(fill="x", padx=PAD, pady=(px(4), 0))
        if any(is_advice(it["symbol"]) for it in items):
            link = tk.Label(frame, text=T("notes_title"), bg=BG, fg=AMBER, font=(UI, 8, "underline"), cursor="hand2", anchor="w")
            link.pack(fill="x", padx=PAD)
            link.bind("<Button-1>", show_notes)
            if prof().get("notes_read", 0) < NOTES:
                root.after(300, show_notes)
        else:
            ui["paper"] = tk.Label(frame, text="", bg=BG, fg=DIM, font=(UI, 8, "bold"), anchor="w")
            ui["paper"].pack(fill="x", padx=PAD, pady=(px(4), 0))
            ui["tax"] = tk.Label(frame, text="", bg=BG, fg=DIM, font=(UI, 8), anchor="w")
            if prof().get("tax"):
                ui["tax"].pack(fill="x", padx=PAD)
        btns = tk.Frame(frame, bg=BG)
        btns.pack(fill="x", padx=PAD, pady=(px(4), px(2)))
        for key, cmd in (("paper_start", start_paper), ("test_alert", lambda: add_log(T("test_text"))),
                         ("set_target", pick_target), ("dry_click", dry_click)):
            if advice_only and key != "test_alert":
                continue
            b = ui[key] = tk.Button(btns, text=T(key), command=cmd, bg="#232831", fg=FG, activebackground="#2f3641",
                                    activeforeground=FG, relief="flat", font=(UI, 8), padx=px(5), pady=px(2), cursor="hand2")
            b.pack(side="left", padx=(0, px(4)))
        tk.Label(frame, text=T("footer"), bg=BG, fg=DIM, font=(UI, 7), anchor="w").pack(fill="x", padx=PAD, pady=(0, px(4)))
        root.update_idletasks()
        tall = rows_frame.winfo_reqheight()
        view.config(height=1, scrollregion=(0, 0, W - 2, tall))
        root.update_idletasks()
        room = root.winfo_screenheight() - px(70 + 56) - frame.winfo_reqheight()  # below the title bar, above the taskbar
        view.config(height=min(tall, max(room, px(100))))
        root.unbind_all("<MouseWheel>")
        if tall > room:
            root.bind_all("<MouseWheel>", lambda e: view.yview_scroll(-1 if e.delta > 0 else 1, "units"))
            view.config(yscrollincrement=px(30))
        root.update_idletasks()
        root.geometry(f"{W}x{frame.winfo_reqheight() + 2}")
        for it in items:
            refresh(it["symbol"])
        advisor.wake.set()

    build()
    if script:
        script(root, ui, {"profile": set_profile, "lang": set_lang, "strategy": set_strategy, "log": log,
                          "add": add_stock, "remove": remove_stock, "extra": set_extra})
    follow()
    show_paper()
    feed.start()
    advisor.start()
    if measure:
        root.after(measure * 1000, root.destroy)
    root.mainloop()
    feed.stop = advisor.stop = True
    return list(painted)


# -------------------------------------------------------- checks and timing

def selftest():
    cfg = load_config()
    hwnd = find_moomoo()
    print("moomoo window:", _rect(hwnd) if hwnd else "NOT FOUND")
    feed = Feed([it["symbol"] for it in cfg["watchlist"]], lambda s, t: None).start()
    time.sleep(5)
    for it in cfg["watchlist"]:
        d = feed.view(it["symbol"])
        if d["price"] is None:
            print(f"{it['symbol']:<10} NO DATA: {d['error']}")
            continue
        st = analyze(d["price"], d["prev_close"], d["bars"])
        print(f"{it['symbol']:<10} {d['price']:>10,.2f} {d['currency']}  day {fmt_or(st['day_pct'], '+.2f')}%  bars {st['bars']}  "
              f"RSI {fmt_or(st['rsi'], '.0f')}  {st['signal']}  quote age {time.time() - d['ts']:,.1f} s via {d['source']}  "
              f"{'open' if d['open_now'] else 'closed'}")


def fmt_or(v, spec):
    return format(v, spec) if v is not None else "--"


def latency():
    """Time each stage against its floor, so what is left can be attributed."""
    def rtt(host, n=9):
        out = []
        for _ in range(n):
            t = time.perf_counter()
            socket.create_connection((host, 443), 5).close()
            out.append((time.perf_counter() - t) * 1000)
        return statistics.median(out)

    def timed(fn, n=15):
        fn()  # open the connection first
        out = []
        for _ in range(n):
            t = time.perf_counter()
            fn()
            out.append((time.perf_counter() - t) * 1000)
            time.sleep(0.1)
        return statistics.median(out)

    cfg = load_config()
    cn = [it["symbol"] for it in cfg["watchlist"] if is_cn(it["symbol"])] or ["600519.SS"]
    y = Http(YAHOO)
    print(f"Yahoo    network round trip {rtt(YAHOO):6.1f} ms   history request {timed(lambda: yahoo_chart(y, 'AAPL')):6.1f} ms")
    for name, (host, fetch) in CN_SOURCES.items():
        h = Http(host)
        print(f"{name.title():<8} network round trip {rtt(host):6.1f} ms   quote request   {timed(lambda: fetch(h, cn)):6.1f} ms")
    raw = run_overlay(measure=30)
    n = len(cfg["watchlist"])
    print("first paint of each symbol at startup:", ", ".join(f"{x:.1f}" for x in raw[:n]), "ms")
    got = sorted(raw[n:])
    if got:
        print(f"quote received -> price painted: median {statistics.median(got):.2f} ms, "
              f"95th pct {got[int(len(got) * .95)]:.2f} ms, max {got[-1]:.2f} ms ({len(got)} quotes)")


if __name__ == "__main__":
    if sys.stdout:
        sys.stdout.reconfigure(encoding="utf-8")
    first_run()
    if "--selftest" in sys.argv:
        selftest()
    elif "--latency" in sys.argv:
        latency()
    elif "--paper" in sys.argv:
        run_paper(float(sys.argv[sys.argv.index("--paper") + 1]))
    elif already_running():
        moomoo = find_moomoo()  # the panel hides with moomoo, so bringing moomoo back shows both
        if moomoo and user32.IsIconic(moomoo):
            user32.ShowWindow(moomoo, 9)
    else:
        run_overlay()
