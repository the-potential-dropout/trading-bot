package io.github.thepotentialdropout.tradingbot;

import android.app.*;
import android.content.*;
import java.util.*;
import java.util.concurrent.*;
import java.util.concurrent.atomic.AtomicBoolean;
import org.json.*;

/** Fetches every stock, stores the readings and sends the notifications. Runs one at a time. */
final class Checker {
    static final String SIGNALS = "signals", RUNNING = "running";
    static final ExecutorService WORK = Executors.newSingleThreadExecutor();
    static volatile Runnable changed;          // the open screen listens here
    static volatile boolean anyOpen;

    static void channels(Context c) {
        Store s = new Store(c);
        NotificationManager m = c.getSystemService(NotificationManager.class);
        m.createNotificationChannel(new NotificationChannel(SIGNALS, s.t("ch_signal"), NotificationManager.IMPORTANCE_HIGH));
        m.createNotificationChannel(new NotificationChannel(RUNNING, s.t("ch_running"), NotificationManager.IMPORTANCE_LOW));
    }

    static PendingIntent opens(Context c) {
        return PendingIntent.getActivity(c, 0, new Intent(c, MainActivity.class), PendingIntent.FLAG_IMMUTABLE);
    }

    static void send(Context c, String tag, String title, String text) {
        channels(c);
        c.getSystemService(NotificationManager.class).notify(tag, 1, new Notification.Builder(c, SIGNALS)
                .setSmallIcon(R.drawable.ic_up).setColor(0xFF2ECC71).setContentTitle(title).setContentText(text)
                .setStyle(new Notification.BigTextStyle().bigText(text)).setContentIntent(opens(c)).setAutoCancel(true).build());
    }

    private static final AtomicBoolean queued = new AtomicBoolean();

    /** Check soon. Asking again while one is already waiting adds nothing. */
    static void refresh(Context c) {
        if (queued.compareAndSet(false, true)) WORK.execute(() -> {
            queued.set(false);
            run(c);
        });
    }

    /** An alert was just switched on: look at the readings already here instead of downloading them again. */
    static void extras(Context c) {
        WORK.execute(() -> {
            Store s = new Store(c);
            for (JSONObject stock : s.stocks()) {
                JSONObject r = s.reading(stock.optString("symbol"));
                try {
                    if (r != null && r.has("signals")) alert(c, s, stock, r, r);
                } catch (JSONException e) {
                    android.util.Log.w("TradingBot", e);
                }
            }
        });
    }

    static synchronized void run(Context c) {
        Store s = new Store(c);
        boolean open = false;
        for (JSONObject stock : s.stocks()) {
            String sym = stock.optString("symbol");
            JSONObject old = s.reading(sym), now;
            try {
                Data.Snapshot d = Data.load(sym);
                open |= d.open;
                now = describe(d);
                now.put("complete_at", old == null ? 0 : old.optLong("complete_at"));
                alert(c, s, stock, old, now);
            } catch (Exception e) {
                android.util.Log.w("TradingBot", sym, e);
                try {
                    now = old == null ? new JSONObject() : old;
                    now.put("failed", true);
                } catch (JSONException impossible) {
                    continue;
                }
            }
            s.p.edit().putString("read_" + sym, now.toString()).apply();
            Runnable r = changed;
            if (r != null) r.run();
        }
        anyOpen = open;
        s.p.edit().putLong("checked", System.currentTimeMillis()).apply();
    }

    static JSONObject describe(Data.Snapshot d) throws JSONException {
        Core.Cell[] cells = Core.advise(d.frames);
        JSONArray a = new JSONArray();
        for (Core.Cell x : cells) a.put(x == null ? JSONObject.NULL : new JSONObject().put("g", x.golden).put("age", x.age).put("up", x.rising));
        return new JSONObject().put("cells", a).put("golden", Core.golden(cells)).put("price", d.price).put("previous", d.previous)
                .put("quoted", d.quoted).put("open", d.open).put("at", System.currentTimeMillis())
                .put("signals", new JSONObject(Core.signals(d.frames.get("day")))).put("date", d.date);
    }

    static void alert(Context c, Store s, JSONObject stock, JSONObject old, JSONObject now) throws JSONException {
        String sym = stock.optString("symbol"), title = s.name(stock) + " " + sym;
        boolean was = old != null && old.optInt("golden") == 10;
        // Unfinished bars can flicker, so stay quiet for half an hour after an alert.
        if (now.getInt("golden") == 10 && !was && System.currentTimeMillis() - now.optLong("complete_at") > 1_800_000) {
            now.put("complete_at", System.currentTimeMillis());
            send(c, sym + " complete", title, s.t("complete") + s.t("remind"));
        }
        JSONObject sig = now.getJSONObject("signals");
        for (String name : Core.EXTRA) {
            int way = sig.optInt(name);
            String once = sym + " " + name, mark = way + "@" + now.getString("date");
            if (way != 0 && s.extra(name) && !mark.equals(s.p.getString("sent_" + once, ""))) {  // once per stock, event and day
                s.p.edit().putString("sent_" + once, mark).apply();
                send(c, once, title, s.t(name + (way > 0 ? "+" : "-")));
            }
        }
    }
}
