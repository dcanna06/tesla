# Crypto Grid Trading Bot

A fully async Python grid trading bot for cryptocurrency exchanges. Places buy and sell limit orders at evenly spaced price levels and profits from sideways price oscillation.

## Features

- **Grid trading strategy** — automatically places and manages limit orders across a configurable price range
- **Async throughout** — uses `asyncio`, `ccxt.async_support`, and `aiosqlite` for non-blocking operation
- **Telegram notifications** — real-time trade alerts, daily summaries, and remote commands (`/status`, `/stop`, `/export`)
- **Persistent state** — all trades and open orders stored in SQLite; survives restarts
- **Stop-loss protection** — automatic exit if price falls below a configurable threshold
- **Backtester** — test the strategy against 90 days of historical data before risking real capital
- **Rich terminal UI** — live status tables and formatted output

## Quick Start

### 1. Clone and install

```bash
git clone <repo-url>
cd grid-bot
pip install -r requirements.txt
```

### 2. Configure

Edit `config.yaml` with your settings:

```yaml
exchange:
  name: binance
  api_key: YOUR_API_KEY_HERE
  api_secret: YOUR_API_SECRET_HERE
  testnet: true          # start with testnet!

grid:
  symbol: BTC/USDT
  lower_price: 80000.0
  upper_price: 100000.0
  num_grids: 20
  total_capital_usdt: 500.0
```

### 3. Get Binance API keys

1. Log in to [Binance](https://www.binance.com) (or [Binance Testnet](https://testnet.binance.vision/) for testing)
2. Go to **API Management** and create a new API key
3. Enable **Spot Trading** permissions
4. For testnet: use https://testnet.binance.vision/ to generate testnet keys
5. Paste the key and secret into `config.yaml`

### 4. Set up Telegram notifications (optional)

1. Open Telegram and message [@BotFather](https://t.me/BotFather)
2. Send `/newbot` and follow the prompts to create a bot
3. Copy the **bot token** into `config.yaml` under `alerts.telegram_token`
4. Message [@userinfobot](https://t.me/userinfobot) to get your **chat ID**
5. Paste your chat ID into `config.yaml` under `alerts.telegram_chat_id`
6. Send any message to your new bot first (so it can message you back)

### 5. Run the backtester first

Always backtest before trading with real money:

```bash
python backtest.py
```

This fetches 90 days of historical 1-hour candles and simulates the grid strategy. Review the P&L, win rate, and drawdown before proceeding.

### 6. Run on Binance testnet

```bash
python bot.py
```

With `testnet: true` in the config, the bot trades on the Binance sandbox with fake funds. Monitor it for at least 24 hours to verify behaviour.

### 7. Go live

Once satisfied with testnet results:

1. Set `testnet: false` in `config.yaml`
2. Replace API keys with your **live** Binance keys
3. Start the bot:

```bash
python bot.py
```

**Warning:** Live trading involves real money. Start with small capital and monitor closely.

## Deploying to a VPS

### systemd service (auto-restart on failure)

1. Copy the project to your VPS:

```bash
scp -r grid-bot/ user@your-vps:/home/user/grid-bot/
```

2. Create a virtual environment on the VPS:

```bash
cd /home/user/grid-bot
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

3. Create a systemd service file:

```bash
sudo nano /etc/systemd/system/grid-bot.service
```

```ini
[Unit]
Description=Crypto Grid Trading Bot
After=network.target

[Service]
Type=simple
User=user
WorkingDirectory=/home/user/grid-bot
ExecStart=/home/user/grid-bot/venv/bin/python bot.py
Restart=on-failure
RestartSec=30
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=multi-user.target
```

4. Enable and start:

```bash
sudo systemctl daemon-reload
sudo systemctl enable grid-bot
sudo systemctl start grid-bot
```

5. Check status and logs:

```bash
sudo systemctl status grid-bot
sudo journalctl -u grid-bot -f
```

## Telegram Commands

Once the bot is running and connected to Telegram:

| Command   | Description                                      |
|-----------|--------------------------------------------------|
| `/status` | Current price, open orders, P&L, balances        |
| `/stop`   | Gracefully stop the bot                          |
| `/export` | Export trade history as CSV and send via Telegram |

## Configuration Reference

| Section   | Key                  | Description                                              |
|-----------|----------------------|----------------------------------------------------------|
| exchange  | name                 | Exchange ID (any ccxt-supported exchange)                |
| exchange  | api_key              | API key                                                  |
| exchange  | api_secret           | API secret                                               |
| exchange  | testnet              | Use sandbox mode (true/false)                            |
| grid      | symbol               | Trading pair (e.g. BTC/USDT)                             |
| grid      | lower_price          | Bottom of grid range                                     |
| grid      | upper_price          | Top of grid range                                        |
| grid      | num_grids            | Number of grid intervals                                 |
| grid      | total_capital_usdt   | Total capital to allocate                                |
| risk      | stop_loss_price      | Hard exit price — sells everything and stops              |
| risk      | max_open_orders      | Safety limit on total open orders                        |
| risk      | rebalance_on_restart | Cancel and rebuild all orders on startup                 |
| alerts    | telegram_token       | Telegram bot token                                       |
| alerts    | telegram_chat_id     | Your Telegram chat ID                                    |
| alerts    | notify_on_fill       | Send alert on every fill                                 |
| alerts    | notify_daily_summary | Send daily performance summary                           |
| alerts    | daily_summary_time   | Time for daily summary (HH:MM, local time)               |
| logging   | log_to_file          | Write logs to file                                       |
| logging   | log_file             | Log file path                                            |
| logging   | log_level            | Logging level (DEBUG/INFO/WARNING/ERROR/CRITICAL)        |

## How Grid Trading Works

1. The bot divides a price range into evenly spaced levels
2. Buy limit orders are placed at levels **below** the current price
3. Sell limit orders are placed at levels **above** the current price
4. When a buy order fills, a sell order is placed one grid level higher
5. When a sell order fills, a buy order is placed one grid level lower
6. Each buy-sell cycle captures the price difference between grid levels as profit
7. The strategy works best in **ranging/sideways markets** where price oscillates within the grid range

## Australian CGT Warning

If you are an Australian tax resident, be aware of the following:

- **Every trade is a CGT event.** Each buy-sell cycle triggers a capital gains tax obligation under Australian tax law.
- **High-frequency grid trading generates a large number of taxable events.** A grid bot can execute hundreds or thousands of trades per month. Each sell must be reported individually.
- **The ATO treats cryptocurrency as property**, not currency. The CGT discount (50% for assets held >12 months) will **not** apply to grid bot trades since positions are held for minutes to hours.
- **You must keep detailed records** of every trade including date, amount, price, fees, and calculated gain/loss. The bot's SQLite database and CSV export feature help with this.
- **Consider consulting a tax professional** who specialises in cryptocurrency taxation before running a grid bot, especially at scale.
- **The bot's reported P&L does not account for tax.** Your actual after-tax return will be lower.

## Disclaimer

This software is provided for educational and research purposes. Trading cryptocurrency involves substantial risk of loss. Past performance (including backtests) does not guarantee future results. The authors are not responsible for any financial losses incurred through the use of this software. Always start with testnet, use small amounts, and never trade more than you can afford to lose.

## Requirements

- Python 3.11+
- Internet connection for exchange API access
- Binance account (or any ccxt-supported exchange)
- Telegram bot (optional, for notifications)
