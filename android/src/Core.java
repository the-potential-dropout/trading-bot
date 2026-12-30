package io.github.thepotentialdropout.tradingbot;

import java.text.Normalizer;
import java.time.Instant;
import java.time.LocalDate;
import java.time.ZoneOffset;
import java.time.temporal.IsoFields;
import java.util.*;
import java.util.function.LongFunction;
import java.util.regex.*;

/** The rules, ported from advisor.py and lookup.py. No Android classes here, so a desktop test can compare the two. */
final class Core {
    static final String[] FRAMES = {"month", "week", "day", "60m", "30m"};
    static final String[] EXTRA = {"macd", "kdj", "ma_short", "ma_long", "rsi", "boll", "volume", "year"};
    static final int MIN_BARS = 35;

    static final class Bar {
        final long t; final double o, h, l, c, v;
        Bar(long t, double o, double h, double l, double c, double v) { this.t = t; this.o = o; this.h = h; this.l = l; this.c = c; this.v = v; }
        Bar with(Bar b) { return new Bar(t, o, Math.max(h, b.h), Math.min(l, b.l), b.c, v + b.v); }
        Bar times(double f) { return f == 1 ? this : new Bar(t, o * f, h * f, l * f, c * f, v); }
    }

    static final class Cell {
        boolean golden, rising; int age;
        @Override public String toString() { return (golden ? "G" : "D") + age + (rising ? "^" : "v"); }
    }

    // ------------------------------------------------------------ indicators

    static double[][] kdj(List<Bar> bars) {
        double[] ks = new double[bars.size()], ds = new double[bars.size()];
        double k = 50, d = 50;
        for (int i = 0; i < ks.length; i++) {
            double hi = Double.NEGATIVE_INFINITY, lo = Double.POSITIVE_INFINITY;
            for (int j = Math.max(0, i - 8); j <= i; j++) { hi = Math.max(hi, bars.get(j).h); lo = Math.min(lo, bars.get(j).l); }
            double rsv = hi > lo ? (bars.get(i).c - lo) / (hi - lo) * 100 : 50;
            k = (2 * k + rsv) / 3;
            d = (2 * d + k) / 3;
            ks[i] = k; ds[i] = d;
        }
        return new double[][]{ks, ds};
    }

    static double[][] macd(List<Bar> bars) {
        double[] difs = new double[bars.size()], deas = new double[bars.size()];
        double a = bars.isEmpty() ? 0 : bars.get(0).c, b = a, dea = 0;
        for (int i = 0; i < difs.length; i++) {
            double c = bars.get(i).c;
            a += (c - a) * 2 / 13;
            b += (c - b) * 2 / 27;
            dea += (a - b - dea) * 2 / 10;
            difs[i] = a - b; deas[i] = dea;
        }
        return new double[][]{difs, deas};
    }

    static Cell crossing(double[][] lines) {
        double[] f = lines[0], s = lines[1];
        int n = f.length;
        Cell c = new Cell();
        c.golden = f[n - 1] > s[n - 1];
        while (c.age + 1 < n && (f[n - 2 - c.age] > s[n - 2 - c.age]) == c.golden) c.age++;
        c.rising = f[n - 1] > f[n - 2];
        return c;
    }

    /** Ten readings: KDJ then MACD, each month to 30m. null where there is too little history. */
    static Cell[] advise(Map<String, List<Bar>> frames) {
        Cell[] out = new Cell[10];
        for (int i = 0; i < 5; i++) {
            List<Bar> bars = frames.get(FRAMES[i]);
            if (bars == null || bars.size() < MIN_BARS) continue;
            out[i] = crossing(kdj(bars));
            out[i + 5] = crossing(macd(bars));
        }
        return out;
    }

    static int golden(Cell[] cells) {
        int n = 0;
        for (Cell c : cells) if (c != null && c.golden) n++;
        return n;
    }

    static double[] rsi(double[] c, int n) {
        double[] out = new double[c.length];
        Arrays.fill(out, Double.NaN);
        double up = 0, down = 0;
        for (int i = 1; i < c.length; i++) {
            double d = c[i] - c[i - 1];
            int w = Math.min(i, n);
            up += (Math.max(d, 0) - up) / w;
            down += (Math.max(-d, 0) - down) / w;
            if (i >= n) out[i] = up + down > 0 ? 100 * up / (up + down) : 50;
        }
        return out;
    }

    private static double mean(double[] c, int n, int back) {
        double s = 0;
        for (int i = c.length - back - n; i < c.length - back; i++) s += c[i];
        return s / n;
    }

    private static double band(double[] c, int back) {
        double m = mean(c, 20, back), s = 0;
        for (int i = c.length - back - 20; i < c.length - back; i++) s += (c[i] - m) * (c[i] - m);
        double sd = Math.sqrt(s / 20);
        return sd > 0 ? (c[c.length - 1 - back] - m) / sd : 0;
    }

    private static void flip(Map<String, Integer> out, String name, boolean before, boolean now) {
        if (before != now) out.put(name, now ? 1 : -1);
    }

    /** What happened between the previous daily bar and the newest one: alert name to +1 or -1. */
    static Map<String, Integer> signals(List<Bar> day) {
        Map<String, Integer> out = new TreeMap<>();
        int n = day.size();
        double[] c = new double[n];
        for (int i = 0; i < n; i++) c[i] = day.get(i).c;
        if (n > MIN_BARS) {
            double[][] m = macd(day), k = kdj(day);
            flip(out, "macd", m[0][n - 2] > m[1][n - 2], m[0][n - 1] > m[1][n - 1]);
            flip(out, "kdj", k[0][n - 2] > k[1][n - 2], k[0][n - 1] > k[1][n - 1]);
            double[] r = rsi(c, 14);
            if (r[n - 2] < 70 && r[n - 1] >= 70) out.put("rsi", 1);
            else if (r[n - 2] > 30 && r[n - 1] <= 30) out.put("rsi", -1);
            double a = band(c, 1), b = band(c, 0);
            if (a <= 2 && b > 2) out.put("boll", 1);
            else if (a >= -2 && b < -2) out.put("boll", -1);
            double usual = 0;
            for (int i = n - 21; i < n - 1; i++) usual += day.get(i).v / 20;
            if (usual > 0 && day.get(n - 1).v >= 2 * usual) out.put("volume", 1);
        }
        if (n > 20) flip(out, "ma_short", mean(c, 5, 1) > mean(c, 20, 1), mean(c, 5, 0) > mean(c, 20, 0));
        if (n > 200) flip(out, "ma_long", mean(c, 50, 1) > mean(c, 200, 1), mean(c, 50, 0) > mean(c, 200, 0));
        if (n > 250) {
            double hi = Double.NEGATIVE_INFINITY, lo = Double.POSITIVE_INFINITY;
            for (int i = n - 251; i < n - 1; i++) { hi = Math.max(hi, day.get(i).h); lo = Math.min(lo, day.get(i).l); }
            if (c[n - 1] > hi) out.put("year", 1);
            else if (c[n - 1] < lo) out.put("year", -1);
        }
        return out;
    }

    // ------------------------------------------------------------------ bars

    static List<Bar> merge(List<Bar> bars, LongFunction<Object> key) {
        List<Bar> out = new ArrayList<>();
        Object last = null;
        for (Bar b : bars) {
            Object k = key.apply(b.t);
            if (k.equals(last)) out.set(out.size() - 1, out.get(out.size() - 1).with(b));
            else { out.add(b); last = k; }
        }
        return out;
    }

    static LocalDate date(long t, ZoneOffset tz) { return Instant.ofEpochSecond(t).atOffset(tz).toLocalDate(); }

    static List<Bar> hongKong(List<Bar> half, ZoneOffset tz) {
        List<Bar> out = new ArrayList<>();
        for (Bar b : half) {
            int m = Instant.ofEpochSecond(b.t).atOffset(tz).toLocalTime().toSecondOfDay() / 60;
            if (m >= 720 && m < 780) continue;
            if (m >= 960 && !out.isEmpty()) out.set(out.size() - 1, out.get(out.size() - 1).with(b));
            else out.add(b);
        }
        return out;
    }

    static Map<String, List<Bar>> framesFrom(List<Bar> daily, List<Bar> half, ZoneOffset tz, int lunch) {
        Map<LocalDate, Long> first = new HashMap<>();
        for (Bar b : half) first.putIfAbsent(date(b.t, tz), b.t);
        LocalDate today = date(half.get(half.size() - 1).t, tz);
        List<Bar> day = new ArrayList<>(), now = new ArrayList<>();
        for (Bar b : daily) if (date(b.t, tz).isBefore(today)) day.add(b);
        for (Bar b : half) if (date(b.t, tz).equals(today)) now.add(b);
        day.addAll(merge(now, t -> 0));
        Map<String, List<Bar>> out = new HashMap<>();
        out.put("month", merge(day, t -> { LocalDate d = date(t, tz); return d.getYear() * 100 + d.getMonthValue(); }));
        out.put("week", merge(day, t -> { LocalDate d = date(t, tz); return d.get(IsoFields.WEEK_BASED_YEAR) * 100 + d.get(IsoFields.WEEK_OF_WEEK_BASED_YEAR); }));
        out.put("day", day);
        out.put("60m", merge(half, t -> {
            LocalDate d = date(t, tz);
            long since = t - first.get(d);
            return d + " " + (since >= 12600 ? since - lunch : since) / 3600;
        }));
        out.put("30m", half);
        return out;
    }

    // --------------------------------------------------------------- symbols

    /** The message is a text key. */
    static final class Unknown extends Exception { Unknown(String key) { super(key); } }

    private static final Pattern CN = Pattern.compile("(SH|SZ|BJ)?\\.?(\\d{6})(?:\\.(SS|SH|SZ|BJ))?");
    private static final Pattern HK = Pattern.compile("(?:HK)?\\.?(\\d{1,5})(?:\\.HK)?");
    private static final Pattern US = Pattern.compile("(?:US\\.)?(\\^?[A-Z][A-Z0-9]{0,5}(?:[.-][A-Z]{1,2})?)");

    static String toSymbol(String text) throws Unknown {
        String t = Normalizer.normalize(text, Normalizer.Form.NFKC).replaceAll("\\s+", "").toUpperCase(Locale.ROOT);
        Matcher m = CN.matcher(t);
        if (m.matches()) {
            String where = m.group(1) != null ? m.group(1) : m.group(3) != null ? m.group(3).replace("SS", "SH") : "", code = m.group(2);
            char c = code.charAt(0);
            if (where.equals("BJ") || where.isEmpty() && (c == '4' || c == '8') || code.startsWith("92")) throw new Unknown("add_beijing");
            if (where.isEmpty()) where = c == '5' || c == '6' || c == '9' ? "SH" : "SZ";
            return code + (where.equals("SH") ? ".SS" : ".SZ");
        }
        m = HK.matcher(t);
        if (m.matches()) return String.format(Locale.ROOT, "%04d.HK", Integer.parseInt(m.group(1)));
        m = US.matcher(t);
        if (m.matches()) {
            String s = m.group(1);
            return s.endsWith(".TO") || s.endsWith(".V") || s.endsWith(".NE") ? s : s.replace('.', '-');
        }
        throw new Unknown("add_format");
    }

    static boolean isCn(String s) { return s.endsWith(".SS") || s.endsWith(".SZ"); }

    static String cnCode(String s) { return (s.endsWith(".SS") ? "sh" : "sz") + s.substring(0, 6); }
}
