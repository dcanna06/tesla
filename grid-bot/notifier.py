"""
Telegram notification system for the grid trading bot.
Uses python-telegram-bot v20 (async) to send alerts and handle commands.
"""

import logging
from datetime import datetime, timezone

from telegram import Bot, Update
from telegram.ext import Application, CommandHandler, ContextTypes

logger = logging.getLogger(__name__)


class Notifier:
    """
    Sends Telegram notifications for trade fills, stop losses, and daily summaries.
    Also handles incoming commands: /status, /stop, /export.
    """

    def __init__(self, telegram_token: str, telegram_chat_id: str, bot_ref=None):
        """
        Args:
            telegram_token: Bot token from @BotFather.
            telegram_chat_id: Chat ID to send messages to.
            bot_ref: Optional reference to the GridBot instance (for command handling).
        """
        self.token = telegram_token
        self.chat_id = str(telegram_chat_id)
        self.bot = Bot(token=self.token)
        self.bot_ref = bot_ref  # Reference to GridBot for /status, /stop, /export
        self.app: Application | None = None

    async def send(self, message: str):
        """
        Send a plain text message to the configured chat.
        Silently catches all errors — never crash the bot over a notification.
        """
        try:
            await self.bot.send_message(chat_id=self.chat_id, text=message)
        except Exception as e:
            logger.warning("Failed to send Telegram message: %s", e)

    async def notify_trade(self, order: dict, pnl: float | None = None):
        """
        Format and send a trade fill notification.

        Buy:  "✅ BUY filled — 0.000312 BTC @ $80,000 | Cost: $24.96"
        Sell: "💰 SELL filled — 0.000312 BTC @ $81,000 | Revenue: $25.27 | Grid profit: $0.31"
        """
        side = order.get("side", "").upper()
        amount = order.get("amount", 0)
        price = order.get("price", 0)
        cost = order.get("cost", amount * price)
        symbol_base = order.get("symbol", "BTC/USDT").split("/")[0]

        if side == "BUY":
            msg = f"✅ BUY filled — {amount:.6f} {symbol_base} @ ${price:,.0f} | Cost: ${cost:,.2f}"
        else:
            msg = f"💰 SELL filled — {amount:.6f} {symbol_base} @ ${price:,.0f} | Revenue: ${cost:,.2f}"
            if pnl is not None:
                msg += f" | Grid profit: ${pnl:,.2f}"

        await self.send(msg)

    async def notify_stop_loss(self, price: float):
        """Send a stop loss alert."""
        msg = (
            f"🚨 STOP LOSS triggered @ ${price:,.0f} — "
            f"all orders cancelled, holdings sold. Bot stopped."
        )
        await self.send(msg)

    async def notify_daily_summary(self, stats: dict):
        """
        Send a formatted daily performance summary.

        Expected stats keys: date, trades_today, today_pnl, total_pnl,
        open_orders, usdt_balance, btc_balance, uptime.
        """
        msg = (
            f"📊 Daily Summary — {stats.get('date', 'N/A')}\n"
            f"   Trades today: {stats.get('trades_today', 0)}\n"
            f"   Today's P&L: ${stats.get('today_pnl', 0):+,.2f}\n"
            f"   Total P&L: ${stats.get('total_pnl', 0):+,.2f}\n"
            f"   Open orders: {stats.get('open_orders', 0)}\n"
            f"   USDT balance: ${stats.get('usdt_balance', 0):,.2f}\n"
            f"   BTC balance: {stats.get('btc_balance', 0):.6f}\n"
            f"   Bot uptime: {stats.get('uptime', 'N/A')}"
        )
        await self.send(msg)

    async def handle_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """
        Handle incoming Telegram commands:
        /status — current price, open orders, P&L, balances
        /stop   — gracefully stop the bot
        /export — export trades CSV and send via Telegram
        """
        if update.effective_chat and str(update.effective_chat.id) != self.chat_id:
            return  # Ignore messages from other chats

        command = update.message.text.strip().lower() if update.message else ""

        if command == "/status":
            await self._handle_status(update)
        elif command == "/stop":
            await self._handle_stop(update)
        elif command == "/export":
            await self._handle_export(update)

    async def _handle_status(self, update: Update):
        """Respond with current bot status."""
        if not self.bot_ref:
            await update.message.reply_text("Bot reference not available.")
            return

        try:
            price = await self.bot_ref.exchange.get_price(self.bot_ref.symbol)
            balance = await self.bot_ref.exchange.get_balance()
            total_pnl = await self.bot_ref.db.get_total_pnl()
            trade_count = await self.bot_ref.db.get_trade_count()
            open_orders = await self.bot_ref.db.get_all_open_orders()
            uptime = self.bot_ref.get_uptime_str()

            msg = (
                f"📈 Bot Status\n"
                f"   Price: ${price:,.2f}\n"
                f"   Open orders: {len(open_orders)}\n"
                f"   Total trades: {trade_count}\n"
                f"   Total P&L: ${total_pnl:+,.2f}\n"
                f"   USDT: ${balance.get('USDT', 0):,.2f}\n"
                f"   BTC: {balance.get('BTC', 0):.6f}\n"
                f"   Uptime: {uptime}"
            )
            await update.message.reply_text(msg)
        except Exception as e:
            logger.error("Error handling /status: %s", e)
            await update.message.reply_text(f"Error fetching status: {e}")

    async def _handle_stop(self, update: Update):
        """Gracefully stop the bot."""
        await update.message.reply_text("⏹ Stopping bot gracefully...")
        if self.bot_ref:
            self.bot_ref.running = False

    async def _handle_export(self, update: Update):
        """Export trades to CSV and send the file."""
        if not self.bot_ref:
            await update.message.reply_text("Bot reference not available.")
            return

        try:
            filepath = "trades_export.csv"
            await self.bot_ref.db.export_trades_csv(filepath)
            with open(filepath, "rb") as f:
                await update.message.reply_document(document=f, filename="trades_export.csv")
        except Exception as e:
            logger.error("Error handling /export: %s", e)
            await update.message.reply_text(f"Error exporting trades: {e}")

    def setup_command_handlers(self, app: Application):
        """Register command handlers with a telegram Application."""
        self.app = app
        app.add_handler(CommandHandler("status", self.handle_command))
        app.add_handler(CommandHandler("stop", self.handle_command))
        app.add_handler(CommandHandler("export", self.handle_command))
