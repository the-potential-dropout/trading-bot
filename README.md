# trading-bot

A small always-on-top panel that rides on the moomoo desktop app (Windows). It watches a list of
symbols, runs simple intraday analysis, raises alerts, and can paper-trade a demo rule on a
simulated ledger.

**Website and download:** https://the-potential-dropout.github.io/trading-bot/

> **This is a personal project, built for the author's own use.** Do not use it yourself unless
> you understand it and accept the risks. It is not financial advice. See [Disclaimers](#disclaimers).

## What it does

- Docks a panel on the moomoo window, follows it, and hides when moomoo is minimised.
- Watches AAPL, MSFT, the S&P 500 and Kweichow Moutai (600519.SS) by default. Type a code in the panel (AAPL, 600519, 00700) to add a stock, or click its ✕ to remove it.
- **Profiles:** each person keeps their own language and their own strategy per market (US, China).
- **English and 简体中文**, switchable from the panel.
- Alerts: price levels you set, 5-minute moves, RSI extremes, VWAP crosses, 1-minute spikes, large day moves.
- **Five-timeframe advisory:** KDJ and MACD crosses on the month, week, day, 60- and 30-minute charts, on one screen.
- **After-tax P&L:** a Quebec and federal income tax estimate, per profile.
- **Dry-run click:** shows where it *would* click in moomoo. It sends no mouse or keyboard input.
- **Paper trading:** runs the selected strategies on live quotes with a simulated ledger. No orders are sent anywhere.

## Run it

**Android:** [TradingBot.apk](https://github.com/the-potential-dropout/trading-bot/releases/latest/download/TradingBot.apk), Android 8 or newer. It is the golden-cross advisory with notifications, without paper trading.

**Windows, easiest:** download [TradingBot.exe](https://github.com/the-potential-dropout/trading-bot/releases/latest/download/TradingBot.exe) and double-click it. No Python needed.
It is not code-signed, so Windows may warn you first. `build.ps1` builds the same app from this source.

From source it needs Windows and Python 3.10+. No packages to install.

To install it as an app with its own icon, Start menu entry and desktop shortcut:

```
powershell -ExecutionPolicy Bypass -File install.ps1
```

To pin it, start it, right-click its taskbar icon and choose **Pin to taskbar**. Or run it directly:

```
python overlay.py              # the overlay
python overlay.py --selftest   # print quotes, their age, and analysis
python overlay.py --latency    # time every stage of the delay
python overlay.py --paper 60   # paper-trade for 60 minutes, then print P&L
python backtest.py             # daily strategies against buy and hold, after costs
python research.py             # the search for an edge, including what failed
python beat_index.py           # strategy 6 on untouched history
python losses.py               # ways to cut losses, compared
python test_kernels.py         # correctness and speed of the streaming kernels
python test_advisor.py --live  # advisory indicators, bars and a second data source
python test_lookup.py --live    # stock code lookup
python test_android.py          # Android maths against the Python version (needs a JDK)
python test_taxes.py           # tax estimate against the published table
```

## Strategies

| Menu entry | Rule |
|---|---|
| 1. Sheng's trading strat | Hold only above the 200-day average, size down when volatile, go to full size on sharp dips |
| 2. Dad's golden-cross advisory | Advice only, never trades. See below |
| 3. Breakout | Buy a 55-day high, sell a 20-day low |
| 4. Dip buyer | Buy 2-day dips in an uptrend, sell the rebound |
| 5. VWAP trend | Intraday; follows price against VWAP |
| 6. Index trend, up to 2x | Broad index only: hold above the 200-day average, size to 20% volatility, borrow up to 2x |

### Golden-cross advisory

For each stock, `advisor.py` shows KDJ(9,3,3) and MACD(12,26,9) on five charts. A chart is golden while the fast line is above
the slow line (K over D, DIF over DEA). It alerts when all ten are golden together. It does not require all ten to *cross*
on the same bar. The newest bar is unfinished, so a reading can flip before it closes. Prices are dividend-adjusted, and
readings can differ slightly from moomoo's if your chart uses other settings.

On 10 stocks since about 2019, new month + week + day signals were followed by +1.96% on average over 20 trading days, against
+1.59% from any day. That difference is small next to the 8.7% spread of outcomes, so treat it as information, not an edge.
The 60- and 30-minute parts could not be tested that far back.

Other daily-chart alerts can be switched on under **Alerts**. All start off: MACD cross, KDJ cross, 5/20 and 50/200 moving
average crosses, RSI(14) beyond 70/30, Bollinger (20, 2) breakout, twice the usual volume, and one-year highs and lows. None of
these were tested for profit.

If a data source fails, another takes over: Yahoo has two servers, and Tencent is backed up by Yahoo plus Sina. Hong Kong prices
are about 15 minutes late, and Hong Kong stocks are never paper-traded.

### Android app

`android/` is a small native app with no libraries. `android/build.ps1` builds it with the Android SDK tools and signs it with a key
kept outside this repository. `test_android.py` checks that its maths matches `advisor.py` on real price bars.

**Costs are part of the strategy** (`costs.py`): buys fill at the ask, sells at the bid, and every order pays commission,
platform fee and sell-side taxes, including per-order minimums. A buy is skipped when its round-trip cost is more than 10%
of the stock's normal move. Sells that cut risk are never blocked.

### Do they beat the market? Not on this evidence

Average over 16 stocks from 2017 onward, years not used for design, after costs:

| | Yearly return | Sharpe | Worst drop |
|---|---|---|---|
| Buy and hold | 10.3% | 0.51 | -56% |
| 1. Sheng's trading strat | 6.9% | 0.46 | -37% |
| 3. Breakout | 3.4% | 0.30 | -43% |
| 4. Dip buyer | 1.2% | 0.18 | -24% |

Strategy 1 had smaller drops but earned less. `research.py` then tried 30 variants of documented effects on 10 ETFs. The
best before 2017 (Sharpe 0.95) fell to 0.30 afterwards, against 0.72 for holding SPY. No repeatable edge was found.

`beat_index.py` fixed strategy 6 in advance and tested it on history not used before in this project:

| | Strategy 6 | Buy and hold | Worst drop |
|---|---|---|---|
| S&P 500, 1962-2004 | 12.1% | 10.8% | -39% vs -52% |
| S&P 500, 2005-now | 10.4% | 10.6% | -26% vs -57% |
| Average of 7 countries | 8.4% | 8.5% | -55% vs -64% |

That is smaller drops for about the same return, not a proven edge: it lagged in the UK and Australia, and its advantage is
not statistically significant (t = 1.4 on the S&P). Dividends and foreign interest rates are approximated.

### Cutting losses

`losses.py` compares methods on that rule. Fixed 5% and 10% stops changed nothing because the trend exit came first. A tight
trailing stop lowered returns. Halving positions after a 15% account loss reduced the average worst drop from 55% to 47% but
cost 0.9% a year. The paper engine also stops buying for the day after losing 2% of capital; that is a guard against bugs
and bad days, and was not backtested.

### Canadian tax

`taxes.py` estimates Quebec plus federal tax for 2026 on paper P&L. Set it per profile in `config.json`:

```
"tax": { "treatment": "business", "other_income_cad": 60000 }
```

`business` taxes the whole gain, `capital` half of it. Frequent automated trading points to business income, but it depends on
your facts. With `other_income_cad` null the top rate (53.31%) is used, so the estimate is a worst case. Costs are averaged
and converted to CAD trade by trade, and the superficial loss rule is applied under `capital`. Not modelled: other credits,
QPP and health contributions, dividends, withholding tax, registered accounts and foreign property reporting (T1135).

### Speed

`kernels.py` links small streaming indicators into one shared graph, so each quote updates a few numbers instead of
recalculating history. `test_kernels.py` checks that it makes the same decisions as the plain rules and times it. The network
is thousands of times slower than the maths, so this does not create an edge by itself.

## Limits

- US quotes come from Yahoo; Shanghai and Shenzhen quotes come from whichever of Sina and Tencent answers first. None come
  from moomoo. They can be delayed, wrong or unavailable.
- Paper trading assumes the full order fills at the best bid or ask. Real orders can fill worse or not at all.
- US fees follow moomoo Canada's schedule as checked on 2026-12-29. The China broker commission is an assumption. Override
  either under `"fees"` in `config.json`.

## Disclaimers

- **Personal use.** Built for the author's own use and shared as-is. Use it only if you accept the risks.
- **Not financial advice.** Nothing here is investment, financial, legal or tax advice, or a recommendation to buy or sell anything. The author is not a licensed or registered financial adviser, broker or dealer.
- **Risk of loss.** Trading can lose money, including all of it. You alone are responsible for your decisions and for any use of this software.
- **Simulated results.** Paper-trading results are hypothetical and do not predict real results. Past performance does not indicate future results.
- **No warranty.** The software is provided "as is", without warranty of any kind, and may contain bugs. The author is not liable for any loss or damage.
- **Not affiliated.** This project is not affiliated with, endorsed by or supported by moomoo, Futu, Yahoo, Sina, Tencent or any exchange. Their names and marks belong to their owners.
- **Your responsibility to comply.** Check your broker's terms and the laws where you live before automating anything around a trading app.
- **No data collected.** The author collects nothing. The program requests quotes from Yahoo, Sina and Tencent, which can see your IP address and the symbols you watch.

## License

Licensed under the [MIT License](LICENSE).
