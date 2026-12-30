package io.github.thepotentialdropout.tradingbot;

import java.io.*;
import java.net.*;
import java.nio.charset.Charset;
import java.time.*;
import java.util.*;
import org.json.*;

/** Market data from the public internet. Every source has a backup. Nothing comes from the moomoo app. */
final class Data {
    static final ZoneOffset CHINA = ZoneOffset.ofHours(8);
    private static final String[] YAHOO = {"https://query1.finance.yahoo.com", "https://query2.finance.yahoo.com"};
    private static final Map<String, Object[]> daily = new HashMap<>();  // symbol to {fetched at, Raw}

    static final class Snapshot {
        Map<String, List<Core.Bar>> frames;
        double price, previous;
        long quoted;      // when the price was made, in seconds
        boolean open;
        String date;      // of the newest daily bar, in the market's own time zone
    }

    private static final class Raw {
        ZoneOffset tz; long quoted, start, end; String name;
        List<Core.Bar> bars = new ArrayList<>();
        Map<LocalDate, Double> factor = new HashMap<>();  // dividend adjustment per day

        List<Core.Bar> adjusted() { return adjust(bars, factor, tz); }
    }

    static String get(String url, String charset) throws IOException {
        HttpURLConnection c = (HttpURLConnection) new URL(url).openConnection();
        c.setConnectTimeout(10_000);
        c.setReadTimeout(15_000);
        c.setRequestProperty("User-Agent", "Mozilla/5.0");
        try {
            if (c.getResponseCode() != 200) throw new IOException("HTTP " + c.getResponseCode());
            try (InputStream in = c.getInputStream()) {
                ByteArrayOutputStream out = new ByteArrayOutputStream();
                byte[] buf = new byte[16_384];
                for (int n; (n = in.read(buf)) > 0; ) out.write(buf, 0, n);
                return new String(out.toByteArray(), Charset.forName(charset));
            }
        } finally {
            c.disconnect();
        }
    }

    private static List<Core.Bar> adjust(List<Core.Bar> bars, Map<LocalDate, Double> factor, ZoneOffset tz) {
        List<Core.Bar> out = new ArrayList<>();
        for (Core.Bar b : bars) {
            Double f = factor.get(Core.date(b.t, tz));
            out.add(b.times(f == null ? 1 : f));
        }
        return out;
    }

    private static Raw yahoo(String symbol, String interval, String range) throws IOException, JSONException {
        String path = "/v8/finance/chart/" + URLEncoder.encode(symbol, "UTF-8") + "?interval=" + interval + "&range=" + range, text;
        try {
            text = get(YAHOO[0] + path, "UTF-8");
        } catch (IOException e) {
            text = get(YAHOO[1] + path, "UTF-8");
        }
        JSONObject r = new JSONObject(text).getJSONObject("chart").getJSONArray("result").getJSONObject(0), meta = r.getJSONObject("meta");
        if (!interval.equals(meta.getString("dataGranularity"))) throw new IOException("wrong bar size");
        Raw out = new Raw();
        out.tz = ZoneOffset.ofTotalSeconds(meta.getInt("gmtoffset"));
        out.quoted = meta.optLong("regularMarketTime");
        out.name = meta.optString("shortName", meta.optString("longName", symbol));
        JSONObject period = meta.optJSONObject("currentTradingPeriod");
        if (period != null) {
            out.start = period.getJSONObject("regular").getLong("start");
            out.end = period.getJSONObject("regular").getLong("end");
        }
        JSONArray t = r.optJSONArray("timestamp");
        JSONObject ind = r.getJSONObject("indicators"), q = ind.getJSONArray("quote").getJSONObject(0);
        JSONArray adj = ind.has("adjclose") ? ind.getJSONArray("adjclose").getJSONObject(0).optJSONArray("adjclose") : null;
        for (int i = 0; t != null && i < t.length(); i++) {
            double o = num(q, "open", i), h = num(q, "high", i), l = num(q, "low", i), c = num(q, "close", i), v = num(q, "volume", i);
            if (Double.isNaN(o + h + l + c)) continue;
            Core.Bar b = new Core.Bar(t.getLong(i), o, h, l, c, Double.isNaN(v) ? 0 : v);
            out.bars.add(b);
            if (adj != null && !adj.isNull(i)) out.factor.put(Core.date(b.t, out.tz), adj.getDouble(i) / c);
        }
        return out;
    }

    private static double num(JSONObject q, String key, int i) throws JSONException {
        JSONArray a = q.optJSONArray(key);
        return a == null || a.isNull(i) ? Double.NaN : a.getDouble(i);
    }

    private static synchronized Raw tenYears(String symbol) throws IOException, JSONException {
        Object[] have = daily.get(symbol);
        if (have == null || System.currentTimeMillis() - (Long) have[0] > 3_600_000) {
            have = new Object[]{System.currentTimeMillis(), yahoo(symbol, "1d", "10y")};
            daily.put(symbol, have);
        }
        return (Raw) have[1];
    }

    static Snapshot load(String symbol) throws IOException, JSONException {
        if (!Core.isCn(symbol)) return fromYahoo(symbol);
        try {
            return fromTencent(symbol);
        } catch (IOException | JSONException | RuntimeException e) {
            return fromBackup(symbol);
        }
    }

    private static Snapshot fromYahoo(String symbol) throws IOException, JSONException {
        Raw day = tenYears(symbol), raw = yahoo(symbol, "30m", "60d");
        List<Core.Bar> half = raw.bars;
        int n = half.size();
        if (n > 1) {  // the last entry is a marker at the last trade time: fold it into the bar it belongs to
            Core.Bar z = half.get(n - 1), y = half.get(n - 2);
            if (Core.date(z.t, raw.tz).equals(Core.date(y.t, raw.tz)) && (z.t - y.t < 1800 || z.t >= raw.end)) {
                half.remove(n - 1);
                half.set(n - 2, y.with(z));
            }
        }
        boolean hk = symbol.endsWith(".HK");
        if (hk) half = Core.hongKong(half, raw.tz);
        long now = System.currentTimeMillis() / 1000;
        return snapshot(Core.framesFrom(day.adjusted(), adjust(half, day.factor, raw.tz), raw.tz, hk ? 3600 : 0),
                raw.quoted, now >= raw.start && now < raw.end, raw.tz);
    }

    private static List<Core.Bar> rows(JSONArray a) throws JSONException {
        List<Core.Bar> out = new ArrayList<>();
        for (int i = 0; i < a.length(); i++) {
            JSONArray r = a.getJSONArray(i);
            out.add(new Core.Bar(chinaTime(r.getString(0)), r.getDouble(1), r.getDouble(3), r.getDouble(4), r.getDouble(2), r.getDouble(5)));
        }
        return out;
    }

    /** "2026-12-30", "202612301030" or "2026-12-30 10:30:00" */
    private static long chinaTime(String s) {
        String d = s.replaceAll("\\D", "");
        int hour = d.length() >= 12 ? Integer.parseInt(d.substring(8, 10)) : 0, minute = d.length() >= 12 ? Integer.parseInt(d.substring(10, 12)) : 0;
        return LocalDateTime.of(Integer.parseInt(d.substring(0, 4)), Integer.parseInt(d.substring(4, 6)), Integer.parseInt(d.substring(6, 8)), hour, minute)
                .toEpochSecond(CHINA);
    }

    private static Snapshot fromTencent(String symbol) throws IOException, JSONException {
        String code = Core.cnCode(symbol);
        Map<String, List<Core.Bar>> f = new HashMap<>();
        for (String name : new String[]{"month", "week", "day"}) {
            JSONObject d = new JSONObject(get("https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param=" + code + "," + name + ",,,320,qfq", "UTF-8"))
                    .getJSONObject("data").getJSONObject(code);
            f.put(name, rows(d.has("qfq" + name) ? d.getJSONArray("qfq" + name) : d.getJSONArray(name)));
        }
        Map<LocalDate, Double> adjusted = new HashMap<>();
        for (Core.Bar b : f.get("day")) adjusted.put(Core.date(b.t, CHINA), b.c);
        for (String[] k : new String[][]{{"60m", "m60"}, {"30m", "m30"}}) {
            List<Core.Bar> bars = rows(new JSONObject(get("https://ifzq.gtimg.cn/appstock/app/kline/mkline?param=" + code + "," + k[1] + ",,320", "UTF-8"))
                    .getJSONObject("data").getJSONObject(code).getJSONArray(k[1]));
            Map<LocalDate, Double> factor = new HashMap<>();
            for (Core.Bar b : bars) factor.put(Core.date(b.t, CHINA), b.c);  // ends as each day's close
            LocalDate today = Core.date(bars.get(bars.size() - 1).t, CHINA);
            for (Map.Entry<LocalDate, Double> e : factor.entrySet()) {
                Double a = adjusted.get(e.getKey());
                double x = a == null ? 1 : a / e.getValue();
                e.setValue(e.getKey().equals(today) || Math.abs(x - 1) <= 0.0005 ? 1 : x);
            }
            f.put(k[0], adjust(bars, factor, CHINA));
        }
        return china(f);
    }

    private static Snapshot fromBackup(String symbol) throws IOException, JSONException {
        Raw day = tenYears(symbol);
        JSONArray a = new JSONArray(get("https://quotes.sina.cn/cn/api/json_v2.php/CN_MarketDataService.getKLineData?symbol="
                + Core.cnCode(symbol) + "&scale=30&ma=no&datalen=320", "UTF-8"));
        List<Core.Bar> half = new ArrayList<>();
        for (int i = 0; i < a.length(); i++) {
            JSONObject r = a.getJSONObject(i);
            half.add(new Core.Bar(chinaTime(r.getString("day")), r.getDouble("open"), r.getDouble("high"), r.getDouble("low"), r.getDouble("close"), r.getDouble("volume")));
        }
        return china(Core.framesFrom(day.adjusted(), adjust(half, day.factor, CHINA), CHINA, 5400));
    }

    private static Snapshot china(Map<String, List<Core.Bar>> f) {
        OffsetDateTime now = OffsetDateTime.now(CHINA);
        int m = now.getHour() * 60 + now.getMinute();
        List<Core.Bar> half = f.get("30m");
        boolean traded = Core.date(half.get(half.size() - 1).t, CHINA).equals(now.toLocalDate());  // also rules out holidays
        boolean open = traded && (m >= 570 && m < 690 || m >= 780 && m < 900);
        return snapshot(f, open ? now.toEpochSecond() : Math.min(now.toEpochSecond(), half.get(half.size() - 1).t), open, CHINA);
    }

    private static Snapshot snapshot(Map<String, List<Core.Bar>> f, long quoted, boolean open, ZoneOffset tz) {
        Snapshot s = new Snapshot();
        List<Core.Bar> day = f.get("day");
        s.frames = f;
        s.price = day.get(day.size() - 1).c;
        s.previous = day.size() > 1 ? day.get(day.size() - 2).c : s.price;
        s.quoted = quoted;
        s.open = open;
        s.date = Core.date(day.get(day.size() - 1).t, tz).toString();
        return s;
    }

    /** {"symbol", "en", "zh"} for what a person typed. */
    static JSONObject find(String text) throws Core.Unknown, IOException, JSONException {
        String s = Core.toSymbol(text), zh = "", en;
        String code = Core.isCn(s) ? Core.cnCode(s) : s.endsWith(".HK") ? "hk0" + s.substring(0, s.length() - 3) : "us" + s.replace('-', '.');
        if (code.startsWith("hk0") && code.length() > 7) code = "hk" + code.substring(3);
        try {
            String[] f = get("https://qt.gtimg.cn/q=" + URLEncoder.encode(code, "UTF-8"), "GBK").split("~");
            if (f.length > 3 && Double.parseDouble(f[3]) > 0) zh = f[1];
        } catch (IOException | NumberFormatException e) {
            if (Core.isCn(s)) throw new IOException(e);
        }
        if (Core.isCn(s) && zh.isEmpty()) throw new Core.Unknown("add_unknown");
        try {
            Raw r = yahoo(s, "1d", "5d");
            if (r.bars.isEmpty() && !Core.isCn(s)) throw new Core.Unknown("add_unknown");
            en = r.name;
        } catch (IOException | JSONException e) {
            if (!Core.isCn(s)) {
                if (String.valueOf(e.getMessage()).contains("404")) throw new Core.Unknown("add_unknown");
                throw e;
            }
            en = zh;
        }
        return new JSONObject().put("symbol", s).put("en", en).put("zh", zh.isEmpty() ? en : zh);
    }
}
