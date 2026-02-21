"""
Main entry point for the grid trading bot.

Runs an async main loop that:
1. Places initial grid orders on startup
2. Polls for filled orders and places replacement orders
3. Monitors stop-loss conditions
4. Displays a live status table in the terminal
5. Sends Telegram notifications on fills and daily summaries
"""

import asyncio
import logging
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import yaml
from rich.console import Console
from rich.logging import RichHandler
from rich.table import Table

from database import Database
from exchange import Exchange
from grid import Grid
from notifier import Notifier

console = Console()


def load_config(path: str = "config.yaml") -> dict:
    """Load and return the YAML configuration file."""
    config_path = Path(path)
    if not config_path.exists():
        console.print(f"[red]Config file not found: {path}[/red]")
        sys.exit(1)
    with open(config_path) as f:
        return yaml.safe_load(f)


def setup_logging(config: dict):
    """Configure logging to console (via rich) and optionally to a file."""
    log_cfg = config.get("logging", {})
    level = getattr(logging, log_cfg.get("log_level", "INFO").upper(), logging.INFO)

    handlers: list[logging.Handler] = [
        RichHandler(console=console, rich_tracebacks=True, show_path=False)
    ]

    if log_cfg.get("log_to_file", False):
        file_handler = logging.FileHandler(log_cfg.get("log_file", "grid_bot.log"))
        file_handler.setFormatter(
            logging.Formatter("%(asctime)s | %(levelname)-8s | %(name)s | %(message)s")
        )
        handlers.append(file_handler)

    logging.basicConfig(level=level, handlers=handlers, format="%(message)s")


logger = logging.getLogger(__name__)


class GridBot:
    """
    Orchestrates the grid trading strategy.

    Lifecycle:
        1. startup()  — connect, build grid, place initial orders
        2. run()      — main polling loop
        3. shutdown() — cancel orders, close connections
    """

    def __init__(self, config_path: str = "config.yaml"):
        self.config = load_config(config_path)
        setup_logging(self.config)

        self.symbol: str = self.config["grid"]["symbol"]
        self.running = True
        self.start_time = time.time()
        self.last_checked_timestamp: int | None = None
        self.last_display_time: float = 0
        self.daily_summary_sent_today = False

        # Grid level lookup: maps price → grid_level index
        self.grid_level_map: dict[float, int] = {}

        # Components
        self.db = Database()
        self.exchange = Exchange(self.config)
        self.notifier = Notifier(
            telegram_token=self.config["alerts"]["telegram_token"],
            telegram_chat_id=self.config["alerts"]["telegram_chat_id"],
            bot_ref=self,
        )
        # Grid is initialised in startup() after fetching the current price
        self.grid: Grid | None = None

    def get_uptime_str(self) -> str:
        """Return a human-readable uptime string."""
        elapsed = int(time.time() - self.start_time)
        hours, remainder = divmod(elapsed, 3600)
        minutes, _ = divmod(remainder, 60)
        return f"{hours}h {minutes}m"

    async def startup(self):
        """
        Connect to exchange, initialise database, build grid, place orders.
        """
        console.rule("[bold cyan]Grid Trading Bot — Starting Up[/bold cyan]")

        # 1. Connect to exchange
        await self.exchange.connect()
        logger.info("Exchange connected")

        # 2. Init database
        await self.db.init()
        logger.info("Database initialised")

        # 3. Fetch current price
        current_price = await self.exchange.get_price(self.symbol)
        logger.info("Current %s price: $%.2f", self.symbol, current_price)

        # 4. Build the grid
        grid_cfg = self.config["grid"]
        self.grid = Grid(
            lower_price=grid_cfg["lower_price"],
            upper_price=grid_cfg["upper_price"],
            num_grids=grid_cfg["num_grids"],
            total_capital_usdt=grid_cfg["total_capital_usdt"],
            current_price=current_price,
        )

        # Build grid level lookup
        for idx, level in enumerate(self.grid.calculate_levels()):
            self.grid_level_map[level] = idx

        # Display grid summary
        summary = self.grid.summary()
        summary["symbol"] = self.symbol
        self._display_grid_summary(summary)

        # 5. Rebalance if configured
        if self.config["risk"].get("rebalance_on_restart", True):
            logger.info("Rebalancing: cancelling all existing orders on exchange")
            await self.exchange.cancel_all_orders(self.symbol)
            # Clear the DB open orders table to match
            for order in await self.db.get_all_open_orders():
                await self.db.delete_open_order(order["order_id"])

        # 6. Place initial grid orders
        buy_count, sell_count = await self._place_initial_grid(current_price)

        # 7. Set the polling timestamp to now
        self.last_checked_timestamp = int(time.time() * 1000)

        # 8. Send startup notification
        startup_msg = (
            f"🤖 Grid bot started. {buy_count} buy orders, {sell_count} sell orders placed.\n"
            f"Symbol: {self.symbol}\n"
            f"Range: ${grid_cfg['lower_price']:,.0f} – ${grid_cfg['upper_price']:,.0f}\n"
            f"Grids: {grid_cfg['num_grids']} | Capital: ${grid_cfg['total_capital_usdt']:,.0f}"
        )
        await self.notifier.send(startup_msg)
        logger.info("Startup complete — bot is running")

    async def _place_initial_grid(self, current_price: float) -> tuple[int, int]:
        """Place buy orders below and sell orders above the current price."""
        buy_levels = self.grid.get_buy_levels(current_price)
        sell_levels = self.grid.get_sell_levels(current_price)
        min_order_size = await self.exchange.get_min_order_size(self.symbol)

        buy_count = 0
        sell_count = 0

        for price_level in buy_levels:
            amount = self.grid.amount_at_price(price_level)
            if amount < min_order_size:
                logger.warning(
                    "Skipping buy at $%.2f — amount %.8f below minimum %.8f",
                    price_level, amount, min_order_size,
                )
                continue
            order = await self.exchange.place_limit_order(self.symbol, "buy", amount, price_level)
            if order:
                await self.db.insert_open_order(
                    {
                        "order_id": order["id"],
                        "symbol": self.symbol,
                        "side": "buy",
                        "price": price_level,
                        "amount": amount,
                        "grid_level": self.grid_level_map.get(price_level, -1),
                    }
                )
                buy_count += 1

        for price_level in sell_levels:
            amount = self.grid.amount_at_price(price_level)
            if amount < min_order_size:
                logger.warning(
                    "Skipping sell at $%.2f — amount %.8f below minimum %.8f",
                    price_level, amount, min_order_size,
                )
                continue
            order = await self.exchange.place_limit_order(self.symbol, "sell", amount, price_level)
            if order:
                await self.db.insert_open_order(
                    {
                        "order_id": order["id"],
                        "symbol": self.symbol,
                        "side": "sell",
                        "price": price_level,
                        "amount": amount,
                        "grid_level": self.grid_level_map.get(price_level, -1),
                    }
                )
                sell_count += 1

        logger.info("Placed %d buy orders and %d sell orders", buy_count, sell_count)
        return buy_count, sell_count

    async def check_filled_orders(self):
        """
        Poll for recently filled orders, record trades, place replacement orders.
        """
        filled = await self.exchange.fetch_filled_orders(
            self.symbol, since_timestamp=self.last_checked_timestamp
        )

        if not filled:
            return

        # Get our tracked open orders for cross-referencing
        db_open_orders = {o["order_id"]: o for o in await self.db.get_all_open_orders()}
        levels = self.grid.calculate_levels()

        for order in filled:
            order_id = order.get("id")
            if order_id not in db_open_orders:
                continue  # Not one of our grid orders

            db_order = db_open_orders[order_id]
            side = db_order["side"]
            price = float(order.get("price", db_order["price"]))
            amount = float(order.get("amount", db_order["amount"]))
            cost = price * amount
            fee_info = order.get("fee", {}) or {}
            fee = float(fee_info.get("cost", 0))
            fee_currency = fee_info.get("currency", "")
            grid_level = db_order["grid_level"]

            # a. Remove from open_orders
            await self.db.delete_open_order(order_id)

            # b. Calculate PnL for sells
            pnl = None
            if side == "sell":
                # Profit = sell revenue - buy cost - fees (approximate as one grid step)
                buy_cost = self.grid.capital_per_grid()
                sell_revenue = cost
                pnl = sell_revenue - buy_cost - (fee * 2)  # approximate both-side fees

            # c. Insert trade record
            await self.db.insert_trade(
                {
                    "timestamp": order.get("datetime", datetime.now(timezone.utc).isoformat()),
                    "order_id": order_id,
                    "symbol": self.symbol,
                    "side": side,
                    "price": price,
                    "amount": amount,
                    "cost": cost,
                    "fee": fee,
                    "fee_currency": fee_currency,
                    "grid_level": grid_level,
                    "pnl": pnl,
                }
            )

            # d. Send notification
            if self.config["alerts"].get("notify_on_fill", True):
                await self.notifier.notify_trade(
                    {"side": side, "amount": amount, "price": price, "cost": cost, "symbol": self.symbol},
                    pnl=pnl,
                )

            # e. Place replacement order on the opposite side
            await self._place_replacement_order(side, grid_level, levels)

        # f. Update polling timestamp
        self.last_checked_timestamp = int(time.time() * 1000)

    async def _place_replacement_order(self, filled_side: str, grid_level: int, levels: list[float]):
        """
        After a fill, place the opposite order at the adjacent grid level.
        Buy fill at level N → sell at level N+1.
        Sell fill at level N → buy at level N-1.
        """
        if filled_side == "buy" and grid_level + 1 < len(levels):
            new_price = levels[grid_level + 1]
            new_side = "sell"
            new_level = grid_level + 1
        elif filled_side == "sell" and grid_level - 1 >= 0:
            new_price = levels[grid_level - 1]
            new_side = "buy"
            new_level = grid_level - 1
        else:
            logger.warning("No adjacent level for replacement (side=%s, level=%d)", filled_side, grid_level)
            return

        amount = self.grid.amount_at_price(new_price)
        order = await self.exchange.place_limit_order(self.symbol, new_side, amount, new_price)
        if order:
            await self.db.insert_open_order(
                {
                    "order_id": order["id"],
                    "symbol": self.symbol,
                    "side": new_side,
                    "price": new_price,
                    "amount": amount,
                    "grid_level": new_level,
                }
            )
            logger.info(
                "Replacement %s order placed at $%.2f (grid level %d)",
                new_side.upper(), new_price, new_level,
            )

    async def check_stop_loss(self, current_price: float):
        """
        If price falls to or below the stop-loss level, exit all positions.
        """
        stop_price = self.config["risk"]["stop_loss_price"]
        if current_price <= stop_price:
            logger.critical("STOP LOSS triggered at $%.2f (threshold: $%.2f)", current_price, stop_price)

            # Cancel all open orders
            await self.exchange.cancel_all_orders(self.symbol)

            # Sell all held asset at market
            balance = await self.exchange.get_balance()
            base_currency = self.symbol.split("/")[0]
            held = balance.get(base_currency, 0)
            if held > 0:
                try:
                    await self.exchange.exchange.create_market_sell_order(self.symbol, held)
                    logger.info("Market sold %.8f %s", held, base_currency)
                except Exception as e:
                    logger.error("Failed to market sell on stop loss: %s", e)

            await self.notifier.notify_stop_loss(current_price)
            self.running = False

    async def display_status(self):
        """Print a rich-formatted status table every 60 seconds."""
        now = time.time()
        if now - self.last_display_time < 60:
            return
        self.last_display_time = now

        try:
            current_price = await self.exchange.get_price(self.symbol)
            balance = await self.exchange.get_balance()
            total_pnl = await self.db.get_total_pnl()
            trade_count = await self.db.get_trade_count()
            open_orders = await self.db.get_all_open_orders()

            buy_orders = sum(1 for o in open_orders if o["side"] == "buy")
            sell_orders = sum(1 for o in open_orders if o["side"] == "sell")
            base_currency = self.symbol.split("/")[0]

            table = Table(title=f"Grid Bot Status — {self.symbol}", show_header=False, padding=(0, 2))
            table.add_column("Metric", style="cyan")
            table.add_column("Value", style="white")

            table.add_row("Current Price", f"${current_price:,.2f}")
            table.add_row("Open Orders", f"{len(open_orders)} ({buy_orders} buy / {sell_orders} sell)")
            table.add_row("Total Trades", str(trade_count))
            table.add_row("Total P&L", f"${total_pnl:+,.2f}")
            table.add_row("USDT Balance", f"${balance.get('USDT', 0):,.2f}")
            table.add_row(f"{base_currency} Balance", f"{balance.get(base_currency, 0):.6f}")
            table.add_row("Uptime", self.get_uptime_str())

            console.print(table)
        except Exception as e:
            logger.error("Error displaying status: %s", e)

    async def check_daily_summary(self):
        """Send a daily summary at the configured time."""
        if not self.config["alerts"].get("notify_daily_summary", False):
            return

        now = datetime.now()
        target_time = self.config["alerts"].get("daily_summary_time", "08:00")
        target_hour, target_minute = map(int, target_time.split(":"))

        if now.hour == target_hour and now.minute == target_minute:
            if self.daily_summary_sent_today:
                return
            self.daily_summary_sent_today = True

            try:
                balance = await self.exchange.get_balance()
                base_currency = self.symbol.split("/")[0]

                stats = {
                    "date": now.strftime("%Y-%m-%d"),
                    "trades_today": await self.db.get_trade_count(),  # simplified; ideally filter by today
                    "today_pnl": await self.db.get_total_pnl(),       # simplified
                    "total_pnl": await self.db.get_total_pnl(),
                    "open_orders": len(await self.db.get_all_open_orders()),
                    "usdt_balance": balance.get("USDT", 0),
                    "btc_balance": balance.get(base_currency, 0),
                    "uptime": self.get_uptime_str(),
                }
                await self.notifier.notify_daily_summary(stats)
            except Exception as e:
                logger.error("Error sending daily summary: %s", e)
        else:
            # Reset the flag when the minute changes
            self.daily_summary_sent_today = False

    def _display_grid_summary(self, summary: dict):
        """Print grid configuration summary to the terminal using rich."""
        table = Table(title="Grid Configuration", show_header=False, padding=(0, 2))
        table.add_column("Parameter", style="cyan")
        table.add_column("Value", style="white")

        table.add_row("Symbol", str(summary["symbol"]))
        table.add_row("Price Range", f"${summary['lower_price']:,.0f} – ${summary['upper_price']:,.0f}")
        table.add_row("Grid Levels", f"{summary['total_levels']} ({summary['num_grids']} intervals)")
        table.add_row("Grid Step", f"${summary['grid_step']:,.2f}")
        table.add_row("Grid Spread", f"{summary['grid_spread_pct']:.4f}%")
        table.add_row("Total Capital", f"${summary['total_capital_usdt']:,.2f}")
        table.add_row("Capital/Grid", f"${summary['capital_per_grid']:,.4f}")
        table.add_row("Current Price", f"${summary['current_price']:,.2f}")
        table.add_row("Buy Levels", str(summary["buy_levels_count"]))
        table.add_row("Sell Levels", str(summary["sell_levels_count"]))
        table.add_row("Est. Profit/Trade", f"${summary['estimated_profit_per_trade']:,.4f}")

        console.print(table)

    async def shutdown(self):
        """Graceful shutdown: cancel orders, log final stats, notify, close connections."""
        console.rule("[bold red]Shutting Down[/bold red]")
        logger.info("Initiating graceful shutdown...")

        try:
            await self.exchange.cancel_all_orders(self.symbol)
            logger.info("All open orders cancelled")
        except Exception as e:
            logger.error("Error cancelling orders on shutdown: %s", e)

        try:
            total_pnl = await self.db.get_total_pnl()
            trade_count = await self.db.get_trade_count()
            logger.info("Final P&L: $%.2f over %d trades", total_pnl, trade_count)
            await self.notifier.send(
                f"⏹ Bot stopped. Final P&L: ${total_pnl:+,.2f} over {trade_count} trades. Uptime: {self.get_uptime_str()}"
            )
        except Exception as e:
            logger.error("Error sending shutdown notification: %s", e)

        await self.db.close()
        await self.exchange.close()
        logger.info("Shutdown complete")

    async def run(self):
        """
        Main bot lifecycle: startup → poll loop → shutdown.
        """
        try:
            await self.startup()

            while self.running:
                try:
                    current_price = await self.exchange.get_price(self.symbol)
                    await self.check_stop_loss(current_price)
                    if not self.running:
                        break
                    await self.check_filled_orders()
                    await self.check_daily_summary()
                    await self.display_status()
                except Exception as e:
                    logger.error("Error in main loop iteration: %s", e)

                await asyncio.sleep(30)

        except KeyboardInterrupt:
            logger.info("KeyboardInterrupt received")
        except Exception as e:
            logger.critical("Fatal error: %s", e, exc_info=True)
        finally:
            await self.shutdown()


if __name__ == "__main__":
    bot = GridBot()
    try:
        asyncio.run(bot.run())
    except KeyboardInterrupt:
        pass
