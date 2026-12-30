"""Low-latency quotes, standard library only.

US and other symbols: Yahoo's push stream (WebSocket). Shanghai/Shenzhen: Sina and Tencent are raced over warm
connections and the first to show a new trade wins, because Yahoo's Shanghai data can lag by many minutes.
History bars come over HTTP on reused connections. Every tick carries its receive time so delay can be measured.
"""
import base64
import datetime as dt
import http.client
import json
import os
import socket
import ssl
import struct
import threading
import time
import urllib.parse

from kernels import Session

UA = {"User-Agent": "Mozilla/5.0"}
YAHOO = "query1.finance.yahoo.com"
TENCENT = "qt.gtimg.cn"
STREAM = "streamer.finance.yahoo.com"
CN_TZ = dt.timezone(dt.timedelta(hours=8))
CN_POLL = 0.2           # seconds between requests to each source while Shanghai is open (it publishes about every 3 s)
CN_WORKERS = 2          # staggered connections per source, so one slow reply does not delay the next quote


def is_cn(symbol):
    return symbol.endswith((".SS", ".SZ"))


def cn_code(symbol):
    return ("sh" if symbol.endswith(".SS") else "sz") + symbol[:6]


def cn_open(now=None):
    t = dt.datetime.fromtimestamp(now or time.time(), CN_TZ)
    m = t.hour * 60 + t.minute
    return t.weekday() < 5 and (570 <= m < 690 or 780 <= m < 900)


_days = {}


def cn_epoch(date, clock):
    """Timestamp from "20261229" and "131022". The date part is cached; strptime would cost more than the strategy."""
    if date not in _days:
        _days[date] = dt.datetime.strptime(date, "%Y%m%d").replace(tzinfo=CN_TZ).timestamp()
    return _days[date] + int(clock[:2]) * 3600 + int(clock[2:4]) * 60 + int(clock[4:6])


class Http:
    """One kept-alive HTTPS connection; reconnects once if the server dropped it."""

    def __init__(self, host):
        self.host, self.conn, self.received = host, None, 0.0

    def get(self, path, headers=UA):
        for attempt in (0, 1):
            try:
                if self.conn is None:
                    self.conn = http.client.HTTPSConnection(self.host, timeout=8)
                self.conn.request("GET", path, headers=headers)
                r = self.conn.getresponse()
                body = r.read()
                self.received = time.perf_counter()  # before any parsing
                if r.status != 200:
                    raise OSError(f"HTTP {r.status} from {self.host}")
                return body
            except (http.client.HTTPException, OSError):
                if self.conn:
                    self.conn.close()
                self.conn = None
                if attempt:
                    raise


def yahoo_chart(http_, symbol, interval="1m", rng="1d"):
    path = f"/v8/finance/chart/{urllib.parse.quote(symbol)}?interval={interval}&range={rng}"
    res = json.loads(http_.get(path))["chart"]["result"][0]
    q, meta = res["indicators"]["quote"][0], res["meta"]
    bars = [(t, o, h, l, c, v or 0)
            for t, o, h, l, c, v in zip(res.get("timestamp") or [], q.get("open") or [], q.get("high") or [],
                                        q.get("low") or [], q.get("close") or [], q.get("volume") or [])
            if None not in (o, h, l, c)]
    return meta, bars


def tencent_quotes(http_, symbols):
    """{symbol: (price, prev_close, exchange_timestamp, volume_in_lots, best_bid, best_ask)}"""
    text = http_.get("/q=" + ",".join(cn_code(s) for s in symbols)).decode("gbk", "replace")
    out, by_code = {}, {cn_code(s): s for s in symbols}
    for part in text.split(";"):
        if "~" not in part:
            continue
        code, f = part.split("=")[0].strip()[2:], part.split("~")
        if code in by_code and float(f[3]) > 0:
            ts = cn_epoch(f[30][:8], f[30][8:])
            out[by_code[code]] = (float(f[3]), float(f[4]), ts, int(float(f[6])), float(f[9]), float(f[19]))
    return out


def sina_quotes(http_, symbols):
    """Same shape as tencent_quotes."""
    text = http_.get("/list=" + ",".join(cn_code(s) for s in symbols),
                     {**UA, "Referer": "https://finance.sina.com.cn"}).decode("gbk", "replace")
    out, by_code = {}, {cn_code(s): s for s in symbols}
    for line in text.splitlines():
        code, f = line.split("=")[0][-8:], line.split('"')[1].split(",") if '"' in line else []
        if code in by_code and len(f) > 31 and float(f[3]) > 0:
            ts = cn_epoch(f[30].replace("-", ""), f[31].replace(":", ""))
            out[by_code[code]] = (float(f[3]), float(f[2]), ts, int(float(f[8]) / 100 + 0.5), float(f[6]), float(f[7]))
    return out


CN_SOURCES = {"sina": ("hq.sinajs.cn", sina_quotes), "tencent": (TENCENT, tencent_quotes)}


def cn_minutes(http_, symbol):
    code = cn_code(symbol)
    d = json.loads(http_.get(f"/appstock/app/minute/query?code={code}"))["data"][code]["data"]
    day, bars, last = dt.datetime.strptime(d["date"], "%Y%m%d").replace(tzinfo=CN_TZ), [], 0.0
    for line in d["data"]:
        f = line.split()
        p, v = float(f[1]), float(f[2])
        ts = (day + dt.timedelta(hours=int(f[0][:2]), minutes=int(f[0][2:]))).timestamp()
        bars.append((ts, p, p, p, p, max(v - last, 0) * 100))
        last = v
    return bars


def _varint(b, i):
    v = sh = 0
    while True:
        x = b[i]
        i += 1
        v |= (x & 127) << sh
        sh += 7
        if x < 128:
            return v, i


def decode_tick(raw):
    """Yahoo's protobuf price message -> (symbol, price, timestamp)."""
    i, out = 0, {}
    while i < len(raw):
        key, i = _varint(raw, i)
        fn, wt = key >> 3, key & 7
        if wt == 0:
            out[fn], i = _varint(raw, i)
        elif wt == 5:
            out[fn], i = struct.unpack("<f", raw[i:i + 4])[0], i + 4
        elif wt == 1:
            out[fn], i = struct.unpack("<d", raw[i:i + 8])[0], i + 8
        else:
            n, i = _varint(raw, i)
            out[fn], i = raw[i:i + n], i + n
    ts = out.get(3, 0)
    ts = ((ts >> 1) ^ -(ts & 1)) / 1000
    return out.get(1, b"").decode(), out.get(2), ts


class Feed:
    """Keeps self.data[symbol] current and calls on_update(symbol, received_at) from worker threads."""

    def __init__(self, symbols, on_update):
        self.symbols, self.on_update = list(symbols), on_update
        self.lock, self.stop = threading.Lock(), False
        self.data = {s: {"price": None, "prev_close": None, "currency": "CNY" if is_cn(s) else "USD", "bars": [], "session": None,
                         "ts": 0.0, "bid": None, "ask": None, "volume": -1, "period": (0, 0), "source": "", "error": None} for s in symbols}

    def start(self):
        cn = [s for s in self.symbols if is_cn(s)]
        other = [s for s in self.symbols if not is_cn(s)]
        jobs = [(self._history, (s,)) for s in self.symbols]
        if cn:
            jobs += [(self._cn_loop, (cn, src, k)) for src in CN_SOURCES for k in range(CN_WORKERS)]
        if other:
            jobs.append((self._stream_loop, (other,)))
        for fn, args in jobs:
            threading.Thread(target=fn, args=args, daemon=True).start()
        return self

    def is_open(self, symbol):
        now = time.time()
        if is_cn(symbol):  # the clock does not know holidays, so also require a fresh quote
            return cn_open(now) and now - self.data[symbol]["ts"] < 60
        a, b = self.data[symbol]["period"]
        return a <= now < b

    def view(self, symbol):
        with self.lock:
            d = self.data[symbol]
            return {**d, "bars": list(d["bars"]), "open_now": self.is_open(symbol)}

    def stats(self, symbol):
        """Live statistics from the kernel graph, or None before the first bars arrive."""
        with self.lock:
            d = self.data[symbol]
            if d["session"] is None or d["price"] is None:
                return None
            return d["session"].live(d["price"], d["prev_close"], d["bars"][-1])

    def _set_bars(self, symbol, bars, **fields):
        """Swap in corrected history. The graph is rebuilt off to the side, and only if a closed bar changed."""
        d = self.data[symbol]
        old = d["bars"]
        same = d["session"] is not None and len(old) == len(bars) and old[:-1] == bars[:-1]
        session = d["session"] if same else Session(bars[:-1]) if bars else None
        with self.lock:
            d.update(fields, bars=bars, session=session)

    def _tick(self, symbol, price, ts, source, received, prev=None, volume=None, bid=None, ask=None):
        with self.lock:
            d = self.data[symbol]
            if prev:
                d["prev_close"] = prev
            if volume is not None:
                # Sources disagree on timestamps by seconds, but the day's volume only grows, so it orders the race.
                if volume < d["volume"] and dt.datetime.fromtimestamp(ts, CN_TZ).date() > dt.datetime.fromtimestamp(d["ts"], CN_TZ).date():
                    d["volume"], d["ts"] = -1, 0.0  # new trading day
                if volume <= d["volume"]:
                    d["ts"] = max(d["ts"], ts)
                    return
                d["volume"], ts = volume, max(ts, d["ts"])
            elif ts < d["ts"] or (ts == d["ts"] and price == d["price"]):
                return
            d.update(price=price, ts=ts, source=source, bid=bid, ask=ask, error=None)
            bars = d["bars"]
            if bars:
                minute = int(ts // 60) * 60
                if minute > bars[-1][0]:
                    d["session"].commit(bars[-1])  # the bar just closed: strategies update here
                    bars.append((minute, price, price, price, price, 0))
                else:
                    t, o, h, l, _, v = bars[-1]
                    bars[-1] = (t, o, max(h, price), min(l, price), price, v)
        self.on_update(symbol, received)

    def _history(self, symbol):
        """Seed and periodically correct the 1-minute bars; also the fallback price if the push stream is down."""
        http_ = Http("web.ifzq.gtimg.cn" if is_cn(symbol) else YAHOO)
        while not self.stop:
            try:
                if is_cn(symbol):
                    bars = cn_minutes(http_, symbol)
                    self._set_bars(symbol, bars)
                else:
                    meta, bars = yahoo_chart(http_, symbol)
                    got = http_.received
                    reg = (meta.get("currentTradingPeriod") or {}).get("regular") or {}
                    self._set_bars(symbol, bars, period=(reg.get("start", 0), reg.get("end", 0)),
                                   currency=meta.get("currency") or self.data[symbol]["currency"],
                                   prev_close=meta.get("chartPreviousClose") or meta.get("previousClose"))
                    self._tick(symbol, meta["regularMarketPrice"], meta["regularMarketTime"], "http", got)
                self.on_update(symbol, None)
            except Exception as e:
                self.data[symbol]["error"] = str(e)[:60]
                self.on_update(symbol, None)
            time.sleep(15 if self.is_open(symbol) else 60)

    def _cn_loop(self, symbols, source, k):
        host, fetch = CN_SOURCES[source]
        http_ = Http(host)
        time.sleep(k * CN_POLL / CN_WORKERS)
        while not self.stop:
            t0 = time.perf_counter()
            try:
                quotes = fetch(http_, symbols)
                got = http_.received
                for s, (p, prev, ts, vol, bid, ask) in quotes.items():
                    self._tick(s, p, ts, source, got, prev, vol, bid, ask)
            except Exception as e:
                for s in symbols:
                    self.data[s]["error"] = str(e)[:60]
                time.sleep(1)
            gap = CN_POLL * CN_WORKERS if cn_open() else 5
            time.sleep(max(0.0, gap - (time.perf_counter() - t0)))

    def _stream_loop(self, symbols):
        wait = 0.5
        while not self.stop:
            try:
                for (sym, price, ts), got in stream_ticks(symbols):
                    if self.stop:
                        return
                    wait = 0.5
                    # Outside regular hours the stream carries overnight trades; those are not the session price.
                    if sym in self.data and price and self.is_open(sym):
                        self._tick(sym, price, ts, "stream", got)
            except Exception:
                pass
            time.sleep(wait)
            wait = min(wait * 2, 30)


def _send_frame(sock, opcode, payload):
    mask = os.urandom(4)
    n = len(payload)
    head = bytes([0x80 | opcode]) + (bytes([0x80 | n]) if n < 126 else bytes([0xFE]) + struct.pack(">H", n))
    sock.sendall(head + mask + bytes(x ^ mask[i % 4] for i, x in enumerate(payload)))


def stream_ticks(symbols):
    """Yield ((symbol, price, timestamp), received_at) as Yahoo pushes them. Returns or raises when the connection ends."""
    raw = socket.create_connection((STREAM, 443), 8)
    raw.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    sock = ssl.create_default_context().wrap_socket(raw, server_hostname=STREAM)
    sock.settimeout(60)
    try:
        key = base64.b64encode(os.urandom(16)).decode()
        sock.sendall((f"GET /?version=2 HTTP/1.1\r\nHost: {STREAM}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                      f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\nOrigin: https://finance.yahoo.com\r\n"
                      f"User-Agent: Mozilla/5.0\r\n\r\n").encode())
        f = sock.makefile("rb")
        if b" 101 " not in f.readline():
            raise OSError("stream refused")
        while f.readline() not in (b"\r\n", b""):
            pass
        _send_frame(sock, 1, json.dumps({"subscribe": list(symbols)}).encode())
        while True:
            h = f.read(2)
            if len(h) < 2:
                return
            op, n = h[0] & 15, h[1] & 127
            if n == 126:
                n = struct.unpack(">H", f.read(2))[0]
            elif n == 127:
                n = struct.unpack(">Q", f.read(8))[0]
            body = f.read(n)
            got = time.perf_counter()
            if op == 8:
                return
            if op == 9:
                _send_frame(sock, 10, body)
            elif op == 1:
                msg = json.loads(body).get("message")
                if msg:
                    yield decode_tick(base64.b64decode(msg)), got
    finally:
        sock.close()
