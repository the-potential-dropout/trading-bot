"""UI text in English and Simplified Chinese."""

TEXT = {
    "en": {
        "title": "moomoo overlay", "looking": "looking for moomoo…", "attached": "● attached to moomoo",
        "not_found": "moomoo not found", "alerts": "ALERTS", "none_yet": "none yet",
        "Bullish": "Bullish", "Bearish": "Bearish", "Mixed": "Mixed", "n/a": "n/a",
        "above": "above", "below": "below", "live": "LIVE", "closed": "closed", "delayed": "DELAYED {m}m",
        "data_error": "data error: {e}",
        "profile": "Profile", "strategy": "Strategy", "market_US": "US", "market_CN": "China", "market_HK": "Hong Kong",
        "strat_sheng": "1. Sheng's trading strat", "strat_dad": "2. Dad's trading strat (blank)",
        "strat_breakout": "3. Breakout (55/20 day)", "strat_dip": "4. Dip buyer", "strat_vwap": "5. VWAP trend (intraday)",
        "strat_index": "6. Index trend, up to 2x (S&P)",
        "deployed": "{market} strategy: {name}",
        "paper": "PAPER P&L {pnl} USD  {n} trades  {o} open  ({state})", "running": "running", "ended": "ended",
        "paper_none": "PAPER P&L: no run yet", "paper_start": "Paper test 60m", "paper_started": "paper test started",
        "paper_busy": "a paper test is already running",
        "test_alert": "Test alert", "set_target": "Set target", "dry_click": "Dry-run click",
        "test_text": "TEST alert: AAPL crossed above 999",
        "pick": "Click the spot in moomoo to target  (Esc to cancel)", "no_window": "moomoo window not available",
        "outside": "target was outside moomoo; kept the old one", "target_set": "click target set to {x}, {y} of the window",
        "dry_text": "DRY RUN: would click moomoo at ({x}, {y}); no input sent",
        "price_above": "{s} crossed above {v}", "price_below": "{s} crossed below {v}", "move_5m": "{s} moved {v} in 5 min",
        "rsi_high": "{s} RSI overbought ({v})", "rsi_low": "{s} RSI oversold ({v})", "vwap_up": "{s} crossed above VWAP",
        "vwap_down": "{s} crossed below VWAP", "spike": "{s} 1-min spike ({v} sigma)", "day_move": "{s} is {v} on the day",
        "footer": "Personal use. Not financial advice.",
    },
    "zh": {
        "title": "moomoo 悬浮窗", "looking": "正在查找 moomoo…", "attached": "● 已连接 moomoo",
        "not_found": "未找到 moomoo", "alerts": "提醒", "none_yet": "暂无",
        "Bullish": "看涨", "Bearish": "看跌", "Mixed": "震荡", "n/a": "无",
        "above": "上方", "below": "下方", "live": "实时", "closed": "已收盘", "delayed": "延迟{m}分钟",
        "data_error": "数据错误：{e}",
        "profile": "用户", "strategy": "策略", "market_US": "美股", "market_CN": "A股", "market_HK": "港股",
        "strat_sheng": "1. Sheng 的交易策略", "strat_dad": "2. 爸爸的交易策略（空白）",
        "strat_breakout": "3. 突破策略（55/20日）", "strat_dip": "4. 逢低买入", "strat_vwap": "5. 均价线趋势（日内）",
        "strat_index": "6. 指数趋势，最高2倍（标普）",
        "deployed": "{market}策略：{name}",
        "paper": "模拟盈亏 {pnl} 美元  {n} 笔交易  {o} 个持仓（{state}）", "running": "运行中", "ended": "已结束",
        "paper_none": "模拟盈亏：尚未运行", "paper_start": "模拟交易60分钟", "paper_started": "模拟交易已开始",
        "paper_busy": "模拟交易正在运行",
        "test_alert": "测试提醒", "set_target": "设置位置", "dry_click": "模拟点击",
        "test_text": "测试提醒：AAPL 升破 999",
        "pick": "请点击 moomoo 中的目标位置（按 Esc 取消）", "no_window": "moomoo 窗口不可用",
        "outside": "目标在 moomoo 窗口之外，保留原位置", "target_set": "点击位置已设为窗口的 {x}, {y}",
        "dry_text": "模拟点击：将点击 moomoo 的 ({x}, {y})，未发送任何操作",
        "price_above": "{s} 升破 {v}", "price_below": "{s} 跌破 {v}", "move_5m": "{s} 5分钟内变动 {v}",
        "rsi_high": "{s} RSI 超买（{v}）", "rsi_low": "{s} RSI 超卖（{v}）", "vwap_up": "{s} 升破成交均价线",
        "vwap_down": "{s} 跌破成交均价线", "spike": "{s} 1分钟异动（{v} 倍标准差）", "day_move": "{s} 今日 {v}",
        "footer": "仅供个人使用，不构成投资建议。",
    },
}


def tr(lang, key, **kw):
    text = TEXT.get(lang, TEXT["en"]).get(key) or TEXT["en"].get(key, key)
    return text.format(**kw) if kw else text
