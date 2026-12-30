package io.github.thepotentialdropout.tradingbot;

import android.Manifest;
import android.annotation.SuppressLint;
import android.app.*;
import android.content.*;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.net.Uri;
import android.os.*;
import android.provider.Settings;
import android.text.TextUtils;
import android.view.*;
import android.view.inputmethod.EditorInfo;
import android.widget.*;
import java.text.DateFormat;
import java.util.*;
import org.json.*;

public class MainActivity extends Activity {
    static final int BG = 0xFF14171C, CARD = 0xFF1C2128, FG = 0xFFE8EAED, DIM = 0xFF9AA1AB, UP = 0xFF2ECC71, DOWN = 0xFFFF5A5F, AMBER = 0xFFF5A623;
    private static final int NOTES = 1;  // raise this when the caveats change
    private final Handler ui = new Handler(Looper.getMainLooper());
    private Store s;
    private LinearLayout list;
    private TextView note;

    private final Runnable redraw = this::fill;
    private final Runnable minute = new Runnable() {
        @Override public void run() {
            refresh();
            ui.postDelayed(this, 60_000);
        }
    };

    private int dp(float n) { return Math.round(n * getResources().getDisplayMetrics().density); }

    private TextView text(String t, float size, int color, boolean bold) {
        TextView v = new TextView(this);
        v.setText(t);
        v.setTextSize(size);
        v.setTextColor(color);
        if (bold) v.setTypeface(Typeface.DEFAULT_BOLD);
        return v;
    }

    private Button button(String t, View.OnClickListener go) {
        Button b = new Button(this);
        b.setText(t);
        b.setAllCaps(false);
        b.setOnClickListener(go);
        return b;
    }

    private LinearLayout box(boolean vertical) {
        LinearLayout b = new LinearLayout(this);
        b.setOrientation(vertical ? LinearLayout.VERTICAL : LinearLayout.HORIZONTAL);
        return b;
    }

    @Override protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        s = new Store(this);
        getWindow().setStatusBarColor(BG);
        getWindow().setNavigationBarColor(BG);
        build();
        if (s.p.getInt("notes_read", 0) < NOTES) notes();
        else askNotifications();
    }

    /** The caveats. Shown before anything else on first start, and again whenever they change. */
    private void notes() {
        new AlertDialog.Builder(this).setTitle(s.t("notes_title")).setMessage(s.t("notes")).setCancelable(false)
                .setPositiveButton(s.t("notes_ok"), (d, w) -> {
                    s.p.edit().putInt("notes_read", NOTES).apply();
                    askNotifications();
                }).show();
    }

    private void askNotifications() {
        if (Build.VERSION.SDK_INT >= 33 && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != 0)
            requestPermissions(new String[]{Manifest.permission.POST_NOTIFICATIONS}, 1);
    }

    @Override public void onRequestPermissionsResult(int code, String[] names, int[] results) { build(); }

    @Override protected void onResume() {
        super.onResume();
        Checker.changed = () -> {
            ui.removeCallbacks(redraw);
            ui.postDelayed(redraw, 100);  // several stocks finishing together redraw once
        };
        build();
        WatchService.start(this);
        ui.post(minute);
    }

    @Override protected void onPause() {
        Checker.changed = null;
        ui.removeCallbacks(minute);
        super.onPause();
    }

    private void refresh() { Checker.refresh(getApplicationContext()); }

    /** Lay the whole screen out again: after a language change, or when a permission may have changed. */
    private void build() {
        LinearLayout page = box(true);
        page.setPadding(dp(14), dp(10), dp(14), dp(24));

        LinearLayout head = box(false);
        head.setGravity(Gravity.CENTER_VERTICAL);
        head.addView(text(s.t("title"), 20, FG, true), new LinearLayout.LayoutParams(0, -2, 1));
        head.addView(button(s.zh() ? "English" : "中文", v -> {
            s.p.edit().putBoolean("zh", !s.zh()).apply();
            Checker.channels(this);
            build();
        }));
        page.addView(head);

        LinearLayout row = box(false);
        EditText code = new EditText(this);
        code.setHint(s.t("add_hint"));
        code.setTextColor(FG);
        code.setHintTextColor(DIM);
        code.setTextSize(16);
        code.setSingleLine();
        code.setImeOptions(EditorInfo.IME_ACTION_DONE);
        code.setOnEditorActionListener((v, a, e) -> { add(code); return true; });
        row.addView(code, new LinearLayout.LayoutParams(0, -2, 1));
        row.addView(button(s.t("add"), v -> add(code)));
        page.addView(row);
        note = text("", 14, AMBER, false);
        note.setVisibility(View.GONE);
        page.addView(note);

        list = box(true);
        page.addView(list);
        page.addView(text(s.t("legend"), 13, DIM, false));
        page.addView(button(s.t("refresh"), v -> refresh()));
        page.addView(button(s.t("notes_title"), v -> notes()));

        TextView h = text(s.t("alerts"), 18, FG, true);
        h.setPadding(0, dp(18), 0, dp(4));
        page.addView(h);
        if (!getSystemService(NotificationManager.class).areNotificationsEnabled())
            page.addView(button(s.t("allow"), v -> startActivity(new Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS)
                    .putExtra(Settings.EXTRA_APP_PACKAGE, getPackageName()))));
        toggle(page, "watch", s.t("watch"), s.watching(), on -> {
            if (on) WatchService.start(this);
            else stopService(new Intent(this, WatchService.class));
        });
        if (!getSystemService(PowerManager.class).isIgnoringBatteryOptimizations(getPackageName())) page.addView(button(s.t("battery"), v -> battery()));
        page.addView(button(s.t("test"), v -> Checker.send(this, "test", s.t("ch_signal"), s.t("test_text"))));
        page.addView(text(s.t("main_alert"), 15, UP, false));
        TextView x = text(s.t("extra"), 14, DIM, false);
        x.setPadding(0, dp(12), 0, 0);
        page.addView(x);
        for (String name : Core.EXTRA) toggle(page, "extra_" + name, s.t("al_" + name), s.extra(name), on -> { if (on) Checker.extras(getApplicationContext()); });
        TextView legal = text(s.t("legal"), 12, DIM, false);
        legal.setPadding(0, dp(16), 0, 0);
        page.addView(legal);

        ScrollView scroll = new ScrollView(this);
        scroll.setBackgroundColor(BG);
        scroll.setFitsSystemWindows(true);
        scroll.addView(page);
        setContentView(scroll);
        page.setFocusableInTouchMode(true);  // so the keyboard does not open by itself
        page.requestFocus();
        fill();
    }

    @SuppressLint("BatteryLife")
    private void battery() {
        startActivity(new Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS, Uri.parse("package:" + getPackageName())));
    }

    private interface On { void set(boolean on); }

    private void toggle(LinearLayout page, String key, String label, boolean now, On then) {
        Switch w = new Switch(this);
        w.setText(label);
        w.setTextSize(15);
        w.setTextColor(FG);
        w.setPadding(0, dp(8), 0, dp(8));
        w.setChecked(now);
        w.setOnCheckedChangeListener((v, on) -> {
            s.p.edit().putBoolean(key, on).commit();
            then.set(on);
        });
        page.addView(w, new LinearLayout.LayoutParams(-1, -2));
    }

    private void say(String t) {
        note.setText(t);
        note.setVisibility(View.VISIBLE);
    }

    private void add(EditText code) {
        String typed = code.getText().toString().trim();
        if (typed.isEmpty()) { say(s.t("add_format")); return; }
        if (s.stocks().size() >= 20) { say(s.t("add_full")); return; }
        say(s.t("add_busy", typed));
        new Thread(() -> {
            JSONObject got = null;
            String problem = null;
            try {
                got = Data.find(typed);
            } catch (Core.Unknown e) {
                problem = s.t(e.getMessage(), typed);
            } catch (Exception e) {
                problem = s.t("add_failed", typed);
            }
            JSONObject stock = got;
            String wrong = problem;
            ui.post(() -> {
                if (wrong != null) { say(wrong); return; }
                List<JSONObject> all = s.stocks();
                for (JSONObject o : all) if (o.optString("symbol").equals(stock.optString("symbol"))) { say(s.t("add_have", stock.optString("symbol"))); return; }
                all.add(stock);
                s.stocks(all);
                code.setText("");
                say(s.t("add_done", s.name(stock)));
                fill();
                refresh();
            });
        }).start();
    }

    private void remove(JSONObject stock) {
        if (s.stocks().size() == 1) { say(s.t("last")); return; }
        new AlertDialog.Builder(this).setMessage(s.t("remove", s.name(stock))).setNegativeButton(s.t("no"), null)
                .setPositiveButton(s.t("yes"), (d, w) -> {
                    List<JSONObject> all = s.stocks();
                    all.removeIf(o -> o.optString("symbol").equals(stock.optString("symbol")));
                    s.stocks(all);
                    s.p.edit().remove("read_" + stock.optString("symbol")).apply();
                    fill();
                }).show();
    }

    private String clock(long ms) { return DateFormat.getTimeInstance(DateFormat.SHORT).format(new Date(ms)); }

    private void fill() {
        list.removeAllViews();
        for (JSONObject stock : s.stocks()) list.addView(card(stock, s.reading(stock.optString("symbol"))));
    }

    private View card(JSONObject stock, JSONObject r) {
        LinearLayout c = box(true);
        GradientDrawable g = new GradientDrawable();
        g.setColor(CARD);
        g.setCornerRadius(dp(10));
        int golden = r == null ? 0 : r.optInt("golden");
        if (golden == 10) g.setStroke(dp(2), AMBER);
        c.setBackground(g);
        c.setPadding(dp(12), dp(10), dp(12), dp(10));
        LinearLayout.LayoutParams m = new LinearLayout.LayoutParams(-1, -2);
        m.setMargins(0, dp(5), 0, dp(5));
        c.setLayoutParams(m);
        c.setOnLongClickListener(v -> { remove(stock); return true; });

        JSONArray cells = r == null ? null : r.optJSONArray("cells");
        LinearLayout top = box(false);
        TextView name = text(s.name(stock), 17, FG, true);
        name.setSingleLine();
        name.setEllipsize(TextUtils.TruncateAt.END);
        top.addView(name, new LinearLayout.LayoutParams(0, -2, 1));
        if (cells != null) {
            double p = r.optDouble("price"), was = r.optDouble("previous"), pct = (p / was - 1) * 100;
            top.addView(text(String.format(Locale.US, "%,.2f  ", p), 17, FG, true));
            top.addView(text(String.format(Locale.US, "%+.2f%%", pct), 15, pct >= 0 ? UP : DOWN, false));
        }
        c.addView(top);
        c.addView(text(stock.optString("symbol"), 12, DIM, false));
        if (cells == null) {
            c.addView(text(s.t(r == null ? "wait" : "never"), 14, r == null ? DIM : DOWN, false));
            return c;
        }

        StringBuilder missing = new StringBuilder();
        for (int line = 0; line < 3; line++) {
            LinearLayout h = box(false);
            TextView label = text(line == 0 ? "" : line == 1 ? "KDJ" : "MACD", 12, DIM, false);
            h.addView(label, new LinearLayout.LayoutParams(dp(42), -2));
            for (int i = 0; i < 5; i++) {
                JSONObject x = line == 0 ? null : cells.optJSONObject((line - 1) * 5 + i);
                TextView v;
                if (line == 0) v = text(s.t(Core.FRAMES[i]), 13, DIM, false);
                else if (x == null) v = text("--", 13, DIM, false);
                else {
                    boolean gold = x.optBoolean("g"), fresh = gold && x.optInt("age") <= 1;
                    v = text(s.t(gold ? "golden" : "dead", x.optInt("age"), x.optBoolean("up") ? "↑" : "↓"), s.zh() ? 13 : 11, fresh ? BG : gold ? UP : DOWN, true);
                    if (fresh) v.setBackgroundColor(UP);
                }
                if (line > 0 && (x == null || !x.optBoolean("g")))
                    missing.append(missing.length() == 0 ? "" : ", ").append(s.t(Core.FRAMES[i])).append(line == 1 ? " KDJ" : " MACD");
                v.setGravity(Gravity.CENTER);
                v.setSingleLine();
                v.setPadding(0, dp(3), 0, dp(3));
                LinearLayout.LayoutParams w = new LinearLayout.LayoutParams(0, -2, 1);
                w.setMargins(dp(1), dp(1), dp(1), dp(1));
                h.addView(v, w);
            }
            c.addView(h);
        }
        String sum = golden == 10 ? s.t("all") : s.t("count", golden) + (golden >= 7 ? s.t("missing", missing) : "");
        c.addView(text(sum, 14, golden == 10 ? AMBER : FG, true));
        long quoted = r.optLong("quoted") * 1000, late = (System.currentTimeMillis() - quoted) / 60_000;
        if (r.optBoolean("failed")) c.addView(text(s.t("old", clock(r.optLong("at"))), 12, DOWN, false));
        else c.addView(text(s.t(r.optBoolean("open") ? "open" : "closed", clock(quoted)) + (r.optBoolean("open") && late >= 3 ? s.t("late", late) : ""), 12, DIM, false));
        return c;
    }
}
