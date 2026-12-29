# trading-bot

A small always-on-top panel that rides on the moomoo desktop app (Windows). It watches a list of
symbols, runs simple intraday analysis, raises alerts, and can paper-trade a demo rule on a
simulated ledger.

**Website and download:** https://the-potential-dropout.github.io/trading-bot/

> **This is a personal project, built for the author's own use.** Do not use it yourself unless
> you understand it and accept the risks. It is not financial advice. See [Disclaimers](#disclaimers).

## What it does

- Finds the moomoo window and docks a panel on it; the panel follows the window and hides when moomoo is minimised.
- Watches AAPL, MSFT, the S&P 500 and Kweichow Moutai (600519.SS) by default. Edit `config.json` to change the list.
- Per symbol: price, day change, sparkline, RSI(14), VWAP position, 5-minute momentum, and a Bullish / Mixed / Bearish read.
- Alerts (beep and flash): price levels you set, 5-minute moves, RSI overbought/oversold, VWAP crosses, 1-minute spikes, large day moves.
- **Dry-run click:** pick a spot in moomoo and the panel shows where it *would* click. It sends no mouse or keyboard input.
- **Paper trading:** `--paper` runs a demo rule against live quotes on a simulated ledger. No orders are sent anywhere.

## Run it

Needs Windows and Python 3.10+. No packages to install.

```
python overlay.py              # the overlay
python overlay.py --selftest   # print quotes and analysis, replay the alert rules
python overlay.py --paper 60   # paper-trade for 60 minutes, then print P&L
```

## Limits

- Quotes come from Yahoo Finance's public chart endpoint, not from moomoo. They can be delayed, wrong or unavailable.
- Paper fills happen at the last quoted price with no fees, spread, slippage or liquidity limits, so results flatter real trading.
- The trading rule is a demo, not a tested strategy.
- The VWAP-cross alert is noisy on quiet days.

## Disclaimers

- **Personal use.** Built for the author's own use and shared as-is. Use it only if you accept the risks.
- **Not financial advice.** Nothing here is investment, financial, legal or tax advice, or a recommendation to buy or sell anything. The author is not a licensed or registered financial adviser, broker or dealer.
- **Risk of loss.** Trading can lose money, including all of it. You alone are responsible for your decisions and for any use of this software.
- **Simulated results.** Paper-trading results are hypothetical and do not predict real results. Past performance does not indicate future results.
- **No warranty.** The software is provided "as is", without warranty of any kind, and may contain bugs. The author is not liable for any loss or damage.
- **Not affiliated.** This project is not affiliated with, endorsed by or supported by moomoo, Futu, Yahoo or any exchange. Their names and marks belong to their owners.
- **Your responsibility to comply.** Check your broker's terms and the laws where you live before automating anything around a trading app.
- **No data collected.** The author collects nothing. The program requests quotes from Yahoo Finance, which can see your IP address and the symbols you watch.

## License

Licensed under the [MIT License](LICENSE).
