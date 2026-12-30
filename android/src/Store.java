package io.github.thepotentialdropout.tradingbot;

import android.content.*;
import java.util.*;
import org.json.*;

/** Settings and the last readings, kept on the phone only. */
final class Store {
    final SharedPreferences p;

    Store(Context c) { p = c.getApplicationContext().getSharedPreferences("bot", Context.MODE_PRIVATE); }

    boolean zh() { return p.getBoolean("zh", Locale.getDefault().getLanguage().equals("zh")); }

    String t(String key, Object... args) { return T.t(zh(), key, args); }

    List<JSONObject> stocks() {
        List<JSONObject> out = new ArrayList<>();
        try {
            JSONArray a = new JSONArray(p.getString("stocks", "[{\"symbol\":\"600519.SS\",\"en\":\"Kweichow Moutai\",\"zh\":\"贵州茅台\"},"
                    + "{\"symbol\":\"AAPL\",\"en\":\"Apple\",\"zh\":\"苹果\"},{\"symbol\":\"MSFT\",\"en\":\"Microsoft\",\"zh\":\"微软\"},"
                    + "{\"symbol\":\"^GSPC\",\"en\":\"S&P 500\",\"zh\":\"标普500\"}]"));
            for (int i = 0; i < a.length(); i++) out.add(a.getJSONObject(i));
        } catch (JSONException e) {
            throw new IllegalStateException(e);
        }
        return out;
    }

    void stocks(List<JSONObject> list) { p.edit().putString("stocks", new JSONArray(list).toString()).apply(); }

    String name(JSONObject stock) { return stock.optString(zh() ? "zh" : "en"); }

    boolean extra(String name) { return p.getBoolean("extra_" + name, false); }

    boolean watching() { return p.getBoolean("watch", true); }

    /** The last reading of a stock, or null. See Checker for the fields. */
    JSONObject reading(String symbol) {
        try {
            String s = p.getString("read_" + symbol, null);
            return s == null ? null : new JSONObject(s);
        } catch (JSONException e) {
            return null;
        }
    }
}
