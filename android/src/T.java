package io.github.thepotentialdropout.tradingbot;

import java.util.*;

/** Text in English and Simplified Chinese. */
final class T {
    private static final Map<String, String[]> M = new HashMap<>();

    static String t(boolean zh, String key, Object... args) {
        String[] s = M.get(key);
        String text = s == null ? key : s[zh ? 1 : 0];
        return args.length == 0 ? text : String.format(text, args);
    }

    private static void a(String key, String en, String zh) { M.put(key, new String[]{en, zh}); }

    static {
        a("title", "Golden-cross advisory", "五周期金叉提示");
        a("month", "Month", "月线"); a("week", "Week", "周线"); a("day", "Day", "日线"); a("60m", "60m", "60分"); a("30m", "30m", "30分");
        a("golden", "Gold %d%s", "金叉%d%s"); a("dead", "Death %d%s", "死叉%d%s");
        a("count", "%d/10 golden", "%d/10 金叉"); a("all", "ALL 10 GOLDEN", "十项全部金叉"); a("missing", "  waiting for %s", "  等待：%s");
        a("open", "price %s", "报价 %s"); a("closed", "closed, price %s", "已收盘，报价 %s"); a("late", " (%d min late)", "（延迟%d分钟）");
        a("wait", "loading…", "正在加载…"); a("old", "no connection, last reading %s", "无法连接，上次读数 %s"); a("never", "no data yet, check the internet connection", "暂无数据，请检查网络连接");
        a("add", "Add", "添加"); a("add_hint", "Stock code: AAPL, 600519, 00700", "股票代码：600519、00700、AAPL");
        a("add_busy", "looking up %s…", "正在查找 %s…"); a("add_done", "added %s", "已添加 %s"); a("add_have", "%s is already on the list", "%s 已在列表中");
        a("add_unknown", "no stock found for %s", "找不到 %s 对应的股票"); a("add_format", "Type a code such as AAPL, 600519 or 00700", "请输入代码，如 600519、00700 或 AAPL");
        a("add_beijing", "Beijing exchange stocks are not supported", "暂不支持北交所股票"); a("add_full", "The list is full (20 stocks)", "列表已满（20 只）");
        a("add_failed", "could not look up %s, check the internet connection", "无法查找 %s，请检查网络连接");
        a("remove", "Remove %s from the list?", "从列表中移除 %s？"); a("yes", "Remove", "移除"); a("no", "Cancel", "取消"); a("last", "Keep at least one stock", "请至少保留一只股票");
        a("refresh", "Refresh", "刷新"); a("alerts", "Alerts", "提醒设置");
        a("watch", "Check in the background and notify me", "后台检查并发送通知"); a("main_alert", "Always on: all ten golden (10/10)", "始终开启：十项全部金叉（10/10）");
        a("extra", "Other indicators (daily chart, off by default)", "其他指标（日线，默认关闭）");
        a("al_macd", "MACD golden / death cross", "MACD 金叉 / 死叉"); a("al_kdj", "KDJ golden / death cross", "KDJ 金叉 / 死叉");
        a("al_ma_short", "Moving averages 5/20 cross", "均线 5/20 日交叉"); a("al_ma_long", "Moving averages 50/200 cross", "均线 50/200 日交叉");
        a("al_rsi", "RSI(14) above 70 / below 30", "RSI(14) 高于70 / 低于30"); a("al_boll", "Bollinger band breakout (20, 2)", "突破布林带（20, 2）");
        a("al_volume", "Volume twice the 20-day average", "成交量达20日均量两倍"); a("al_year", "One-year high / low", "创一年新高 / 新低");
        a("macd+", "daily MACD golden cross", "日线 MACD 金叉"); a("macd-", "daily MACD death cross", "日线 MACD 死叉");
        a("kdj+", "daily KDJ golden cross", "日线 KDJ 金叉"); a("kdj-", "daily KDJ death cross", "日线 KDJ 死叉");
        a("ma_short+", "5-day average crossed above the 20-day", "5日均线上穿20日均线"); a("ma_short-", "5-day average crossed below the 20-day", "5日均线下穿20日均线");
        a("ma_long+", "50-day average crossed above the 200-day", "50日均线上穿200日均线"); a("ma_long-", "50-day average crossed below the 200-day", "50日均线下穿200日均线");
        a("rsi+", "daily RSI above 70 (overbought)", "日线 RSI 高于70（超买）"); a("rsi-", "daily RSI below 30 (oversold)", "日线 RSI 低于30（超卖）");
        a("boll+", "price above the upper Bollinger band", "价格突破布林带上轨"); a("boll-", "price below the lower Bollinger band", "价格跌破布林带下轨");
        a("volume+", "volume is over twice its 20-day average", "成交量超过20日均量两倍"); a("year+", "new one-year high", "创一年新高"); a("year-", "new one-year low", "创一年新低");
        a("complete", "KDJ and MACD golden on all five timeframes (10/10)", "月、周、日、60分、30分 KDJ 与 MACD 全部金叉（10/10）");
        a("test", "Send a test notification", "发送测试通知"); a("test_text", "Notifications are working", "通知功能正常");
        a("allow", "Notifications are blocked. Tap to allow", "通知已被关闭，点此开启"); a("battery", "Let it run in the background (recommended)", "允许后台运行（建议开启）");
        a("ch_signal", "Stock alerts", "股票提醒"); a("ch_running", "Running in the background", "后台运行"); a("running", "Watching %d stocks", "正在关注 %d 只股票"); a("checked", "last check %s", "上次检查 %s");
        a("legend", "Number = bars since the cross (0 = newest bar). ↑↓ = fast line direction. The newest bar is unfinished, so a signal can still change. Long-press a stock to remove it.",
                "数字＝交叉后经过的K线数（0＝最新K线）。↑↓＝快线方向。最新K线尚未收盘，信号可能改变。长按股票可移除。");
        a("legal", "Personal use. Information only, not financial advice. Prices come from public internet sources, not from moomoo. No orders are placed.",
                "仅供个人使用，仅供参考，不构成投资建议。行情来自公开网络，并非来自 moomoo。本应用不会下单。");
    }
}
