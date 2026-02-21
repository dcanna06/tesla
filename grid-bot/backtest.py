"""
Standalone backtester for the grid trading bot.

Fetches 90 days of historical 1-hour OHLCV data and simulates the grid strategy,
including fees, to produce a detailed performance report.

Usage:
    python backtest.py
"""

import asyncio
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

import yaml
import ccxt.async_support as ccxt_async
from rich.console import Console
from rich.table import Table

console = Console()

# ─── Configuration ───────────────────────────────────────────────────────────

def load_config(path: str = "config.yaml") -> dict:
    config_path = Path(path)
    if not config_path.exists():
        console.print(f"[red]Config file not found: {path}[/red]")
        sys.exit(1)
    with open(config_path) as f:
        return yaml.safe_load(f)


# ─── Data Fetching ───────────────────────────────────────────────────────────

async def fetch_ohlcv(symbol: str, exchange_name: str, days: int = 90) -> list:
    """
    Fetch `days` worth of 1-hour OHLCV candles from a public exchange endpoint.
    No API keys required for public market data.
    """
    exchange_class = getattr(ccxt_async, exchange_name, None)
    if exchange_class is None:
        console.print(f"[red]Exchange '{exchange_name}' not supported by ccxt[/red]")
        sys.exit(1)

    exchange = exchange_class({"enableRateLimit": True})

    console.print(f"[cyan]Fetching {days} days of 1h candles for {symbol} from {exchange_name}...[/cyan]")

    since = exchange.parse8601(
        datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
        .__sub__(__import__("datetime").timedelta(days=days))
        .isoformat()
    )

    all_candles = []
    limit = 500  # max candles per request for most exchanges

    while True:
        candles = await exchange.fetch_ohlcv(symbol, timeframe="1h", since=since, limit=limit)
        if not candles:
            break
        all_candles.extend(candles)
        # Move the cursor forward past the last candle
        since = candles[-1][0] + 1
        if len(candles) < limit:
            break

    await exchange.close()
    console.print(f"[green]Fetched {len(all_candles)} candles[/green]")
    return all_candles


# ─── Grid Backtester ─────────────────────────────────────────────────────────

class GridBacktester:
    """
    Simulates a grid trading strategy over historical OHLCV data.
    """

    def __init__(
        self,
        candles: list,
        lower_price: float,
        upper_price: float,
        num_grids: int,
        total_capital_usdt: float,
        fee_pct: float = 0.001,
    ):
        self.candles = candles  # [[timestamp, open, high, low, close, volume], ...]
        self.lower_price = lower_price
        self.upper_price = upper_price
        self.num_grids = num_grids
        self.total_capital_usdt = total_capital_usdt
        self.fee_pct = fee_pct

        # Grid levels
        step = (upper_price - lower_price) / num_grids
        self.levels = [round(lower_price + i * step, 8) for i in range(num_grids + 1)]
        self.capital_per_grid = total_capital_usdt / (num_grids / 2)

        # State
        self.trades: list[dict] = []
        self.daily_pnl: dict[str, float] = defaultdict(float)
        self.equity_curve: list[float] = []
        self.peak_equity = total_capital_usdt
        self.max_drawdown = 0.0

    def run(self):
        """Execute the backtest simulation."""
        if not self.candles:
            console.print("[red]No candle data to backtest[/red]")
            return

        # Determine initial price from first candle's open
        initial_price = self.candles[0][1]

        # Set up initial grid state: which levels have pending buy/sell orders
        # Levels below initial price have buy orders; above have sell orders
        buy_levels = set()   # levels with pending buy orders
        sell_levels = set()  # levels with pending sell orders

        for lvl in self.levels:
            if lvl < initial_price:
                buy_levels.add(lvl)
            elif lvl > initial_price:
                sell_levels.add(lvl)

        cumulative_pnl = 0.0

        for candle in self.candles:
            timestamp, open_p, high_p, low_p, close_p, volume = candle
            date_str = datetime.fromtimestamp(timestamp / 1000, tz=timezone.utc).strftime("%Y-%m-%d")

            # Check which buy levels were hit (price went down to them)
            filled_buys = set()
            for lvl in list(buy_levels):
                if low_p <= lvl:
                    filled_buys.add(lvl)

            # Check which sell levels were hit (price went up to them)
            filled_sells = set()
            for lvl in list(sell_levels):
                if high_p >= lvl:
                    filled_sells.add(lvl)

            # Process buy fills → place sell at next level up
            for lvl in sorted(filled_buys):
                idx = self.levels.index(lvl)
                amount = self.capital_per_grid / lvl
                fee = self.capital_per_grid * self.fee_pct

                self.trades.append({
                    "timestamp": timestamp,
                    "date": date_str,
                    "side": "buy",
                    "price": lvl,
                    "amount": amount,
                    "cost": self.capital_per_grid,
                    "fee": fee,
                })

                buy_levels.discard(lvl)
                # Place sell one level up
                if idx + 1 < len(self.levels):
                    sell_levels.add(self.levels[idx + 1])

            # Process sell fills → place buy at next level down
            for lvl in sorted(filled_sells, reverse=True):
                idx = self.levels.index(lvl)
                amount = self.capital_per_grid / lvl
                revenue = amount * lvl
                fee = revenue * self.fee_pct

                # PnL: sell revenue - buy cost (one grid step down) - both fees
                buy_price = self.levels[idx - 1] if idx > 0 else lvl
                buy_cost = self.capital_per_grid
                pnl = revenue - buy_cost - (fee + buy_cost * self.fee_pct)

                self.trades.append({
                    "timestamp": timestamp,
                    "date": date_str,
                    "side": "sell",
                    "price": lvl,
                    "amount": amount,
                    "cost": revenue,
                    "fee": fee,
                    "pnl": pnl,
                })

                cumulative_pnl += pnl
                self.daily_pnl[date_str] += pnl

                sell_levels.discard(lvl)
                # Place buy one level down
                if idx - 1 >= 0:
                    buy_levels.add(self.levels[idx - 1])

            # Track equity curve and drawdown
            equity = self.total_capital_usdt + cumulative_pnl
            self.equity_curve.append(equity)
            if equity > self.peak_equity:
                self.peak_equity = equity
            drawdown = (self.peak_equity - equity) / self.peak_equity
            if drawdown > self.max_drawdown:
                self.max_drawdown = drawdown

    def get_results(self) -> dict:
        """Compute and return the backtest summary statistics."""
        total_trades = len(self.trades)
        sell_trades = [t for t in self.trades if t["side"] == "sell"]
        buy_trades = [t for t in self.trades if t["side"] == "buy"]

        total_pnl = sum(t.get("pnl", 0) for t in sell_trades)
        total_pnl_pct = (total_pnl / self.total_capital_usdt) * 100 if self.total_capital_usdt else 0

        winning_trades = [t for t in sell_trades if t.get("pnl", 0) > 0]
        win_rate = (len(winning_trades) / len(sell_trades) * 100) if sell_trades else 0

        avg_profit = total_pnl / len(sell_trades) if sell_trades else 0

        # Daily P&L analysis
        daily_values = list(self.daily_pnl.values()) if self.daily_pnl else [0]
        best_day = max(daily_values)
        worst_day = min(daily_values)
        best_day_date = max(self.daily_pnl, key=self.daily_pnl.get) if self.daily_pnl else "N/A"
        worst_day_date = min(self.daily_pnl, key=self.daily_pnl.get) if self.daily_pnl else "N/A"

        # Duration in days
        if self.candles:
            start_ts = self.candles[0][0]
            end_ts = self.candles[-1][0]
            duration_days = (end_ts - start_ts) / (1000 * 86400)
        else:
            duration_days = 1

        monthly_return = (total_pnl / max(duration_days, 1)) * 30

        return {
            "total_trades": total_trades,
            "buy_trades": len(buy_trades),
            "sell_trades": len(sell_trades),
            "total_pnl": total_pnl,
            "total_pnl_pct": total_pnl_pct,
            "win_rate": win_rate,
            "avg_profit_per_trade": avg_profit,
            "max_drawdown_pct": self.max_drawdown * 100,
            "best_day": best_day,
            "best_day_date": best_day_date,
            "worst_day": worst_day,
            "worst_day_date": worst_day_date,
            "estimated_monthly_return": monthly_return,
            "duration_days": duration_days,
        }


# ─── ASCII P&L Chart ─────────────────────────────────────────────────────────

def print_ascii_chart(equity_curve: list[float], width: int = 70, height: int = 20):
    """Render a simple ASCII chart of the equity curve."""
    if not equity_curve:
        return

    # Downsample if too many points
    step = max(1, len(equity_curve) // width)
    sampled = [equity_curve[i] for i in range(0, len(equity_curve), step)][:width]

    min_val = min(sampled)
    max_val = max(sampled)
    val_range = max_val - min_val if max_val != min_val else 1

    console.print("\n[bold cyan]Equity Curve[/bold cyan]")
    console.print(f"  Max: ${max_val:,.2f}  Min: ${min_val:,.2f}\n")

    # Build the chart rows
    for row in range(height, -1, -1):
        threshold = min_val + (val_range * row / height)
        line = ""
        for val in sampled:
            if val >= threshold:
                line += "█"
            else:
                line += " "
        # Y-axis label on a few rows
        if row == height:
            label = f"${max_val:>10,.2f} │"
        elif row == height // 2:
            mid = (max_val + min_val) / 2
            label = f"${mid:>10,.2f} │"
        elif row == 0:
            label = f"${min_val:>10,.2f} │"
        else:
            label = "             │"
        console.print(f"  {label}{line}")

    # X-axis
    console.print("             └" + "─" * len(sampled))
    console.print("              " + "Start" + " " * (len(sampled) - 8) + "End")


# ─── Report ──────────────────────────────────────────────────────────────────

def print_report(results: dict, config: dict):
    """Print a rich-formatted backtest summary report."""
    console.rule("[bold cyan]Backtest Results[/bold cyan]")

    table = Table(title="Grid Bot Backtest Summary", show_header=False, padding=(0, 2))
    table.add_column("Metric", style="cyan", width=28)
    table.add_column("Value", style="white")

    grid_cfg = config["grid"]
    table.add_row("Symbol", grid_cfg["symbol"])
    table.add_row("Grid Range", f"${grid_cfg['lower_price']:,.0f} – ${grid_cfg['upper_price']:,.0f}")
    table.add_row("Grids", str(grid_cfg["num_grids"]))
    table.add_row("Capital", f"${grid_cfg['total_capital_usdt']:,.0f}")
    table.add_row("Duration", f"{results['duration_days']:.1f} days")
    table.add_row("─" * 28, "─" * 20)

    pnl_style = "green" if results["total_pnl"] >= 0 else "red"
    table.add_row("Total P&L ($)", f"[{pnl_style}]${results['total_pnl']:+,.2f}[/{pnl_style}]")
    table.add_row("Total P&L (%)", f"[{pnl_style}]{results['total_pnl_pct']:+,.2f}%[/{pnl_style}]")
    table.add_row("Total Trades", str(results["total_trades"]))
    table.add_row("  Buy Trades", str(results["buy_trades"]))
    table.add_row("  Sell Trades", str(results["sell_trades"]))
    table.add_row("Win Rate", f"{results['win_rate']:.1f}%")
    table.add_row("Avg Profit/Trade", f"${results['avg_profit_per_trade']:,.4f}")
    table.add_row("Max Drawdown", f"{results['max_drawdown_pct']:.2f}%")
    table.add_row(
        "Best Day",
        f"${results['best_day']:+,.2f} ({results['best_day_date']})",
    )
    table.add_row(
        "Worst Day",
        f"${results['worst_day']:+,.2f} ({results['worst_day_date']})",
    )

    monthly_style = "green" if results["estimated_monthly_return"] >= 0 else "red"
    table.add_row(
        "Est. Monthly Return",
        f"[{monthly_style}]${results['estimated_monthly_return']:+,.2f}[/{monthly_style}]",
    )

    console.print(table)


# ─── Main ────────────────────────────────────────────────────────────────────

async def main():
    config = load_config()
    grid_cfg = config["grid"]
    exchange_name = config["exchange"]["name"]

    # 1. Fetch historical data
    candles = await fetch_ohlcv(grid_cfg["symbol"], exchange_name, days=90)

    if not candles:
        console.print("[red]No data fetched. Exiting.[/red]")
        return

    # 2. Run backtest
    console.print("[cyan]Running backtest simulation...[/cyan]")
    bt = GridBacktester(
        candles=candles,
        lower_price=grid_cfg["lower_price"],
        upper_price=grid_cfg["upper_price"],
        num_grids=grid_cfg["num_grids"],
        total_capital_usdt=grid_cfg["total_capital_usdt"],
    )
    bt.run()

    # 3. Print results
    results = bt.get_results()
    print_report(results, config)

    # 4. Print equity chart
    print_ascii_chart(bt.equity_curve)

    console.print("\n[dim]Backtest complete. These results are simulated and do not account for "
                  "slippage, partial fills, or real-world exchange behaviour.[/dim]")


if __name__ == "__main__":
    asyncio.run(main())
