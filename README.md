# EzOptions - Robinhood Options Trading Dashboard

Robinhood port of [EzOptions-Schwab](https://github.com/EazyDuz1t/EzOptions-Schwab) by EazyDuz1t. GPL-3.0.

A real-time **gamma exposure (GEX)** and options Greeks dashboard for **Robinhood** accounts. It pulls live option chains from the Robinhood MCP and charts dealer positioning by strike: GEX, DEX, vanna, charm, speed, vomma and color exposure. It also includes an exposure heatmap, a price-by-time exposure surface, historical level bubbles on a live price chart, and a sortable options chain. It works for stocks and ETFs and SPX / 0DTE.

<div align="center">
  <a href="LICENSE">
    <img src="https://img.shields.io/badge/license-GPL--3.0-blue" alt="License: GPL-3.0"/>
  </a>
</div>

## What is gamma exposure (GEX)?

Market makers hedge the options they sell by trading the underlying. Gamma exposure estimates how much hedging a move in price would force on them, strike by strike:

- **Positive GEX:** dealers tend to buy dips and sell rips, which dampens moves. Price often pins near large strikes.
- **Negative GEX:** dealers hedge in the direction of the move, which amplifies it.

The same idea applies to the other Greeks. Vanna shows how hedging changes with volatility, and charm shows how it changes with time, which matters most into expiry for 0DTE. EzOptions computes all of these from the live chain and your chosen weighting (open interest or volume).

## Features

### 📊 Real-Time Data
- Live options chain data from the Robinhood MCP
- Live price and candle updates polled every 5 seconds
- Charts update live over a server push stream (no page refreshes)

### 📈 Options Analytics
- **Gamma Exposure (GEX)** and **Absolute GEX**: where dealer hedging dampens or amplifies moves
- **Delta Exposure (DEX)**: directional exposure by strike
- **Vanna Exposure (VEX)**: volatility-price sensitivity
- **Charm, Speed, Vomma and Color**: higher-order Greek exposures
- **Exposure Heatmap**: exposure by strike across every selected expiry
- **Exposure Surface**: smoothed price-by-time heatmap of any exposure, re-priced through the session close, with peak, trough and zero-flip lines
- **Historical Bubble Levels**: exposure levels recorded through the session and drawn on the price chart
- **Call vs Put Centroid Map**: where call and put volume is centered over the session
- **Expected Move**: from the at-the-money straddle

### 🎯 Interactive Charts
- Candlestick or Heikin-Ashi price chart (1 min to 1 hour) with indicators: SMA, EMA, WMA, VWAP, Bollinger Bands, RSI, MACD, ATR, SMC and more
- Drawing tools: horizontal lines, trend lines, boxes and labels
- Exposure levels and expected move drawn on the price chart
- Customizable strike range, multiple expirations and calls / puts / net views
- Pop-out and fullscreen charts, multiple themes

### ⚙️ Flexible Configuration
- Stocks, ETFs and indexes (SPY, QQQ, SPX, NDX, AAPL, ...)
- Exposure weighting: Open Interest (default), Volume, Max OI vs Volume, or OI + Volume
- Optional delta-adjusted and notional ($) exposures
- Customizable call, put and max-level colors

## Installation

Requires Python 3.10+ and a Robinhood account. The first authorization may prompt Robinhood's Agentic account onboarding. The app only uses read-only market-data tools of the Robinhood Trading MCP (`get_option_chains`, `get_option_instruments`, `get_option_quotes`, `get_equity_quotes`, `get_equity_fundamentals`, `get_equity_historicals`, `get_indexes`, `get_index_quotes`, `get_index_historicals`) and never places orders.

### Quick start

- **Windows:** double-click `setup_and_run.bat`
- **macOS / Linux / WSL:** `./setup_and_run.sh`

The script creates a virtualenv, installs dependencies and starts the app. On first run your browser opens the Robinhood login: approve access (it may require a mobile confirmation). The tab then shows "Robinhood connected" and the dashboard is at http://localhost:5001.

### Manual login management

```bash
python rh_mcp.py login    # browser login, prints the SPX index id on success
python rh_mcp.py status   # token + live API check
python rh_mcp.py logout   # delete stored tokens
```

Tokens are stored at `~/.ezoptions-robinhood/oauth.json` (never commit it). Optional settings are listed in `.env.example`.

### Differences from the Schwab version

- No futures tickers (/ES, /NQ, ...): the Robinhood MCP has no futures quotes or bars. Use SPX, NDX or RUT.
- Live price updates by polling every 5 seconds (`EZOPTIONS_POLL_SEC`); the MCP has no streaming.
- Robinhood exposes no last-trade price for options, so buy/sell side inference is neutral.
- Holidays and half-days are not detected: the session is assumed to be weekdays 9:30-16:00 ET.
- Price history is limited to 1, 5, 10, 30 minute bars; 15 minute and 1 hour are aggregated.

## Usage

1. **Start the application**
   ```bash
   python ezoptions_robinhood.py
   ```

2. **Access the dashboard**
   - Open your browser to `http://localhost:5001`

3. **Using the dashboard**
   - Enter a ticker symbol (e.g., SPY, SPX, AAPL)
   - Select expiration dates, or use the quick buttons (Today / This Wk / +1 Wk / +2 Wks / +1 Mo / All)
   - Adjust the strike range with the slider
   - Turn charts on and off under **Charts**, and settings under **Filters**
   - Pause or resume live updates with the **Auto-Update** button

## Chart Types

### Price Chart
- Real-time candlestick or Heikin-Ashi charts with volume
- Top exposure levels (GEX, DEX, vanna, charm and more) and expected move as price lines
- Historical level bubbles for the session, plus technical indicators and drawing tools

![Price chart with vanna levels and historical level bubbles](https://i.imgur.com/8qGUMjr.png)

### Exposure Charts
- **Gamma Exposure**: where market maker hedging dampens or amplifies moves
- **Delta Exposure**: directional exposure by strike
- **Vanna Exposure**: volatility-price cross-sensitivity
- **Charm, Speed, Vomma and Color**: higher-order Greek exposures

![Delta, vanna, charm and color exposure by strike](https://i.imgur.com/1mjIyGH.png)

### Exposure Heatmap
- Exposure by strike and expiration, with the largest cell of each expiry highlighted

### Exposure Surface
- Today's positions re-priced across a grid of prices and times through the session close, so you can see where exposure builds or flips as price moves and time passes
- Peak, trough and zero-flip lines, with live candles on top
- Past columns come from what was recorded at the time, not repainted with hindsight

![Charm exposure surface with zero-flip, peak and trough lines and live candles](https://i.imgur.com/ck3OKDq.png)

### Historical Bubble Levels
- Exposure levels recorded about once a minute through the session
- Bubble size and color show exposure intensity over time
- Available for every exposure type

### Volume Analysis
- Options volume and open interest by strike
- Call/put volume ratio
- Call vs put centroid map

### Options Chain
- One sortable table per expiry
- Bid/ask/last, volume, open interest and implied volatility
- Spot-price divider and expected-move edges

![Options chain with volume bars, spot divider and expected-move edges](https://i.imgur.com/NBXG3p3.png)

## Configuration Options

### Strike Range
- Adjustable from 0.5% to 20% of the current price
- Filters options within the specified range

### Chart Toggles
- Show or hide calls, puts, or net exposure
- Coloring modes: Solid, Linear Intensity or Ranked Intensity
- Exposure weighting: Open Interest, Volume, Max OI vs Volume, or OI + Volume. It applies to every exposure formula (GEX/DEX/VEX/etc.).

### Color Customization
- Customizable call, put and max-level colors
- Intensity-based color scaling
- Multiple page themes

### Auto-Update
- Charts refresh every second while auto-update is on
- Pause/resume at any time

## Database

The application uses SQLite to store historical bubble levels data:
- Automatic database initialization
- Stores minute-by-minute exposure data
- Automatic cleanup of old data
- Only regular-session data is recorded (weekdays 9:30-16:00 ET)
- While the server is running, a background collector keeps recording the ticker/expiries on screen about once a minute, even when paused or with the browser closed. Tickers you switch away from are not recorded
- A page left open overnight reloads its expiry list on the new day. Selections made with the quick buttons (Today / This Wk / +1 Wk / +2 Wks / +1 Mo / All) are rules and re-apply each day and on ticker changes — Today always shows the nearest (0DTE) expiry, This Wk the rest of the current week. Hand-picked dates stay as picked; once they expire the selection is left empty until you pick again (hand-picking only today's expiry counts as 0DTE)
- If updates keep failing (e.g. a Robinhood outage), auto-update backs off and retries on its own instead of pausing

### Optional environment variables
- `EZOPTIONS_BACKGROUND_COLLECT=0`: turn off the background history collector
- `EZOPTIONS_DEBUG=1`: run Flask in debug mode (debugger + auto-reloader)

## Troubleshooting

- **Browser tab can't connect to localhost during login (common on WSL)**: copy the full `http://localhost:8765/callback?code=...` URL from the address bar and paste it into the terminal running the app.
- **Port 8765 busy during login**: set `RH_OAUTH_PORT` to a free port.
- **"Robinhood MCP not connected"**: run `python rh_mcp.py login`, then restart the app.
- **Login loop**: run `python rh_mcp.py logout`, then rerun.
- **Changes to the code don't show up**: stop the running server completely and start it again; a browser refresh isn't enough.

## License

Licensed under the [GNU General Public License v3.0](LICENSE). Please also comply with Robinhood's terms of service and any applicable regulations regarding financial data usage.

## Disclaimer

This software is for informational purposes only. It does not constitute financial advice. Trading options involves significant risk and may not be suitable for all investors. Always consult with a qualified financial advisor before making investment decisions.

## Support

For issues and questions:
- See the Troubleshooting section above
- Open an issue on GitHub

## Contact
Discord - eazy101
