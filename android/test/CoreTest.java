package io.github.thepotentialdropout.tradingbot;

import java.nio.file.*;
import java.time.ZoneOffset;
import java.util.*;

/** Reads cases written by test_android.py and prints what Core makes of them. */
public class CoreTest {
    static List<Core.Bar> bars(String s) {
        List<Core.Bar> out = new ArrayList<>();
        for (String b : s.split(";")) {
            String[] f = b.split(",");
            out.add(new Core.Bar(Long.parseLong(f[0]), Double.parseDouble(f[1]), Double.parseDouble(f[2]), Double.parseDouble(f[3]), Double.parseDouble(f[4]), Double.parseDouble(f[5])));
        }
        return out;
    }

    public static void main(String[] a) throws Exception {
        List<Core.Bar> daily = null, half = null;
        StringBuilder out = new StringBuilder();
        for (String line : Files.readAllLines(Paths.get(a[0]))) {
            String[] p = line.split("\\|");
            if (p[0].equals("S")) {
                try { out.append(Core.toSymbol(p[1])); } catch (Core.Unknown e) { out.append(e.getMessage()); }
            } else if (p[0].equals("B")) { daily = bars(p[1]); half = bars(p[2]); continue; }
            else {
                int nd = Integer.parseInt(p[1]), nh = Integer.parseInt(p[2]);
                Map<String, List<Core.Bar>> f = Core.framesFrom(daily.subList(0, nd), half.subList(0, nh), ZoneOffset.ofTotalSeconds(Integer.parseInt(p[3])), Integer.parseInt(p[4]));
                for (Core.Cell c : Core.advise(f)) out.append(c).append(' ');
                out.append(Core.signals(f.get("day")));
                for (String n : Core.FRAMES) out.append(' ').append(f.get(n).size());
            }
            out.append('\n');
        }
        Files.write(Paths.get(a[1]), out.toString().getBytes("UTF-8"));
    }
}
