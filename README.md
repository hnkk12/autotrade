<div align="center">

**English** | [Tiếng Việt](README.vi.md)

<img src="docs/banner.svg" alt="AutoTrade: 24/7 Systematic Gold Trading Bot" width="100%">

# AutoTrade: 24/7 Systematic Gold Trading Bot

**A fully automated XAU/USD trading system that turns TradingView strategies into live, risk-managed orders on MetaTrader 5.**

*Independently designed and developed by **[Ha Nam Khang](https://www.linkedin.com/in/hnkk12/)***

<br>

<img src="https://img.shields.io/badge/Python-3.12-3776AB?style=for-the-badge&logo=python&logoColor=white" alt="Python">
<img src="https://img.shields.io/badge/MetaTrader-5-0B6BCB?style=for-the-badge&logo=metatrader&logoColor=white" alt="MetaTrader 5">
<img src="https://img.shields.io/badge/FastAPI-WebSocket-009688?style=for-the-badge&logo=fastapi&logoColor=white" alt="FastAPI">
<img src="https://img.shields.io/badge/Telegram-Alerts-26A5E4?style=for-the-badge&logo=telegram&logoColor=white" alt="Telegram">

<img src="https://img.shields.io/badge/Market-XAU%2FUSD%20(Gold)-E0A92E?style=flat-square" alt="Market">
<img src="https://img.shields.io/badge/Timeframe-M15-7D8592?style=flat-square" alt="Timeframe">
<img src="https://img.shields.io/badge/Strategies-3-12AF9F?style=flat-square" alt="Strategies">
<img src="https://img.shields.io/badge/Tests-50%20passing-2EA043?style=flat-square&logo=pytest&logoColor=white" alt="Tests">
<img src="https://img.shields.io/badge/Uptime-24%2F7%20on%20Windows%20VPS-5B8CFF?style=flat-square&logo=windows&logoColor=white" alt="Deployment">
<img src="https://img.shields.io/badge/Status-Forward%20testing%20(demo)-EC3333?style=flat-square" alt="Status">

<br>

[Highlights](#-highlights) ·
[Strategies](#-strategies) ·
[Backtest](#-backtest-results) ·
[Risk Management](#%EF%B8%8F-risk-management) ·
[Architecture](#%EF%B8%8F-architecture) ·
[Dashboard](#%EF%B8%8F-live-dashboard) ·
[Quick Start](#-quick-start)

</div>

---

## ✨ Highlights

<table>
<tr>
<td width="50%" valign="top">

### 📈 Strategy
- **Two complementary models**: a session-based **Power-of-3** breakout/reversal model and an **ATR-channel trend follower**
- Pine Script indicators ported to Python and matched to TradingView sessions
- Decisions on **closed bars only**, so signals never repaint

</td>
<td width="50%" valign="top">

### 🛡️ Risk
- **Volatility-scaled stop-losses** (3×ATR) with a hard cap
- **Daily loss limit** that halts new entries for the day
- **One order per signal**, demo-account guard, SL/TP realigned to the actual fill

</td>
</tr>
<tr>
<td width="50%" valign="top">

### ⚡ Execution
- Runs **24/7 on a Windows VPS**, reconnects automatically after broker outages
- Each strategy has its own magic number, switch and P/L tracking
- **Telegram alerts** for every fill, close and connection event

</td>
<td width="50%" valign="top">

### 🖥️ Analytics
- Real-time web chart with entry, TP/SL boxes and signals
- **TradingView-style bar replay** at 0.1×–10× speed
- **Rolling backtest table** (1–12 months) updated on every closed bar

</td>
</tr>
</table>

---

## 🧠 Strategies

| | Strategy | Entry logic | Stop-loss | Take-profit | Exit |
|:-:|---|---|:-:|:-:|---|
| 🔵 | **PO3 (HTF Power of 3)** | Each 2-day session: 10-bar accumulation range → **breakout** = 1st signal; trailing stop (3×ATR) hit → **reversal** = 2nd signal | 3×ATR14 | 2×ATR14 | TP, SL or opposite signal |
| 🟢 | **ATR Channel** | Close breaks the `hl2 ± 2.5×ATR(100)` channel; trades **only in the direction of EMA800** | 3×ATR14, max $25 | None: winners run | SL or opposite signal |
| ⚪ | **Trendline Breakouts** *(optional)* | Close breaks an ATR-sloped trendline drawn from confirmed pivots | $10 | $10 | TP, SL or opposite signal |

> **Why two models?** PO3 has a **high win rate with a short TP**, while the ATR Channel has a **low win rate but large winners**. Each strategy keeps at most one position, and they trade independently of each other.

<details>
<summary><b>🔍 PO3 session logic in detail</b></summary>

1. **Accumulation**: a new session starts every 2 trading days at 22:00 UTC (the gold daily reopen). The high/low of the first 10 bars defines the range.
2. **Manipulation**: the first close outside the range opens a trade in the breakout direction and starts a 3×ATR trailing line.
3. **Distribution**: a close through the trailing line flips the position and starts a new line in the opposite direction.
4. A second stop hit ends the session. There are at most **two signals per session**.

</details>

<details>
<summary><b>🔍 ATR Channel filter in detail</b></summary>

- A channel flip against EMA800 **closes** the opposite trade but **does not open** a new one, so the bot stays flat in counter-trend moves.
- With no fixed TP, a handful of trending months generate most of the profit. This is expected for a trend-following model with a ~35% win rate.

</details>

---

## 📊 Backtest Results

Simulated trades on Exness XAUUSDm M15 data, snapshot from mid-October 2026. Figures are **price units, which equal USD at 0.01 lot**. Spread is included and SL is assumed first when SL and TP fall in the same bar.

<table>
<tr>
<th align="center">Period</th>
<th align="center" colspan="3">🔵 PO3</th>
<th align="center" colspan="3">🟢 ATR Channel</th>
</tr>
<tr>
<td></td>
<td align="center"><i>Trades</i></td><td align="center"><i>Win rate</i></td><td align="center"><i>Net P/L</i></td>
<td align="center"><i>Trades</i></td><td align="center"><i>Win rate</i></td><td align="center"><i>Net P/L</i></td>
</tr>
<tr><td>1 month</td><td align="center">22</td><td align="center">59.1%</td><td align="right">+21.5</td><td align="center">19</td><td align="center">36.8%</td><td align="right">+10.4</td></tr>
<tr><td>3 months</td><td align="center">66</td><td align="center">59.1%</td><td align="right">+29.1</td><td align="center">58</td><td align="center">34.5%</td><td align="right">+297.6</td></tr>
<tr><td>6 months</td><td align="center">131</td><td align="center">60.3%</td><td align="right">+52.9</td><td align="center">115</td><td align="center">35.7%</td><td align="right">+347.8</td></tr>
<tr><td><b>12 months</b></td><td align="center"><b>260</b></td><td align="center"><b>60.4%</b></td><td align="right"><b>+335.5</b></td><td align="center"><b>232</b></td><td align="center"><b>31.5%</b></td><td align="right"><b>+1,220.4</b></td></tr>
</table>

<div align="center">

| 💰 12-month portfolio | 📉 Max drawdown | 🎯 Total trades |
|:-:|:-:|:-:|
| **+$1,556 per 0.01 lot** | **≈ $342 per 0.01 lot** | **492** |

</div>

> **Key insight:** the ATR Channel makes **~78% of the profit with only a 31.5% win rate**. Positive expectancy comes from asymmetric risk/reward, not from being right more often.

> ⚠️ Backtest results are hypothetical and do not include slippage or swaps. The system is currently **forward-testing on a demo account**.

---

## 🛡️ Risk Management

| Control | How it works |
|---|---|
| 🎯 **Volatility-scaled stops** | SL = 3×ATR14 from the signal bar, capped at $25 (ATR Channel) |
| 🛑 **Daily loss limit** | ATR Channel stops opening trades after −$50 in a UTC day |
| 1️⃣ **One order per signal** | Database guard: restarts or reconnects can never duplicate an entry |
| 🔁 **One position per strategy** | Same-side signal keeps the position; opposite signal flips it, and never flips if the close fails |
| ⏱️ **Stale-signal filter** | Signals older than 120 s (reconnects, market breaks) are skipped |
| 📐 **Fill realignment** | SL/TP are moved so that distances are measured from the real fill price |
| 🔒 **Account guard** | Live accounts are refused unless `allow_real_account: true`; single-instance lock prevents double bots |

---

## 🏗️ Architecture

```mermaid
flowchart LR
    MT5[("🏦 MetaTrader 5<br/>Exness XAUUSDm")] -->|ticks & M15 bars| ENG

    subgraph BOT["🤖 AutoTrade bot (Python)"]
        ENG["⚙️ Engine<br/>closed-bar loop"] --> IND["📈 Indicators<br/>PO3 · ATR Channel · Trendlines"]
        IND -->|signal| RISK["🛡️ Risk filters<br/>toggle · age · daily loss · dedup"]
        RISK --> EXE["🎯 Executor<br/>order · SL/TP · reverse"]
        EXE --> DB[("🗄️ SQLite<br/>trade log")]
    end

    EXE -->|orders| MT5
    EXE -->|alerts| TG["✈️ Telegram"]
    ENG -->|WebSocket| WEB["🖥️ Web dashboard<br/>chart · replay · backtest"]

    style BOT fill:#131c2b,stroke:#e0a92e,color:#e6e9ef
    style MT5 fill:#0b6bcb,stroke:#0b6bcb,color:#fff
    style TG fill:#26a5e4,stroke:#26a5e4,color:#fff
    style WEB fill:#12af9f,stroke:#12af9f,color:#fff
```

---

## 🖥️ Live Dashboard

- 🕯️ **Real-time candlestick chart** (TradingView Lightweight Charts) with strategy lines, B/S markers and TP/SL boxes for live and simulated trades
- 🔘 **One-click strategy switches**: a switched-off strategy is hidden and stops trading
- ⏪ **Bar replay**: pick a bar, date or random point, then play at 0.1×–10×, step bar by bar (`Shift+→`), or jump back to real time
- 📊 **Backtest panel**: collapsible 1/2/3/4/5/6-month and 1-year tables per strategy; during replay it counts from zero at the chosen bar
- 📋 Account balance/equity, daily P/L, open positions and trade history with per-strategy tags

---

## 🚀 Quick Start

<details>
<summary><b>Setup on Windows (click to expand)</b></summary>

**1. MetaTrader 5**: install the Exness terminal, log in, enable **Algo Trading** and show `XAUUSDm` in Market Watch.

**2. Python 3.12**
```bash
py -3.12 -m venv .venv
.venv\Scripts\pip install -r requirements.txt
```

**3. Secrets**: `copy .env.example .env`, then fill in `MT5_LOGIN`, `MT5_PASSWORD`, `MT5_SERVER`, `WEB_TOKEN` and, optionally, the Telegram bot token and chat ID. Keep `DRY_RUN=true` to simulate without sending orders.

**4. Run**: double-click `run.bat` and open `http://127.0.0.1:8000/?token=<WEB_TOKEN>`.

**5. Strategy parameters** live in `config.yaml`.

</details>

<details>
<summary><b>Tests</b></summary>

```bash
.venv\Scripts\python -m pytest -q
```
The 50 unit tests cover the indicators (PO3 sessions, ATR channel, trendline pivots), SL/TP math and Telegram formatting.

</details>

<details>
<summary><b>Project structure</b></summary>

```
bot/
├── engine.py        # closed-bar loop, signal → order flow
├── po3.py           # Power-of-3 sessions + trade simulator
├── atr_channel.py   # ATR channel + EMA filter
├── trendlines.py    # pivot trendline breakouts
├── executor.py      # order send, SL/TP, reversal, fill realignment
├── mt5_client.py    # MetaTrader 5 connection with auto-reconnect
├── api.py           # FastAPI + WebSocket dashboard backend
└── notify.py        # Telegram alerts
static/              # web dashboard (chart, replay, backtest panel)
tests/               # pytest suite
```

</details>

---

## ⚠️ Disclaimer

This project is for research and educational purposes only. It is **not investment advice**. Trading leveraged products such as gold CFDs carries a high risk of loss. Past or simulated performance does not guarantee future results.

---

<div align="center">

### 👤 Author

**Ha Nam Khang**: independent developer and designer of this project

[![LinkedIn](https://img.shields.io/badge/LinkedIn-hnkk12-0A66C2?style=for-the-badge&logo=linkedin&logoColor=white)](https://www.linkedin.com/in/hnkk12/)
[![GitHub](https://img.shields.io/badge/GitHub-hnkk12-181717?style=for-the-badge&logo=github&logoColor=white)](https://github.com/hnkk12)
[![HKFin AI](https://img.shields.io/badge/HKFin%20AI-hkfinai.com-E0A92E?style=for-the-badge)](https://hkfinai.com)

<sub>© 2026 Ha Nam Khang. All rights reserved.</sub>

</div>
