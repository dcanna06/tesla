"""
Async SQLite database layer for the grid trading bot.
Stores trades, open orders, and bot state using aiosqlite.
"""

import csv
import logging
from datetime import datetime, timezone

import aiosqlite

logger = logging.getLogger(__name__)

DB_FILE = "grid_bot.db"


class Database:
    """Async SQLite database for persisting trades, orders, and bot state."""

    def __init__(self, db_path: str = DB_FILE):
        self.db_path = db_path
        self.db: aiosqlite.Connection | None = None

    async def init(self):
        """Open connection and create tables if they don't exist."""
        self.db = await aiosqlite.connect(self.db_path)
        self.db.row_factory = aiosqlite.Row

        await self.db.execute("""
            CREATE TABLE IF NOT EXISTS trades (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT,
                order_id TEXT,
                symbol TEXT,
                side TEXT,
                price REAL,
                amount REAL,
                cost REAL,
                fee REAL,
                fee_currency TEXT,
                grid_level INTEGER,
                pnl REAL
            )
        """)

        await self.db.execute("""
            CREATE TABLE IF NOT EXISTS open_orders (
                order_id TEXT PRIMARY KEY,
                symbol TEXT,
                side TEXT,
                price REAL,
                amount REAL,
                grid_level INTEGER,
                created_at TEXT
            )
        """)

        await self.db.execute("""
            CREATE TABLE IF NOT EXISTS bot_state (
                key TEXT PRIMARY KEY,
                value TEXT
            )
        """)

        await self.db.commit()
        logger.info("Database initialised: %s", self.db_path)

    async def insert_trade(self, trade: dict):
        """Insert a completed trade record."""
        await self.db.execute(
            """
            INSERT INTO trades
                (timestamp, order_id, symbol, side, price, amount, cost, fee, fee_currency, grid_level, pnl)
            VALUES
                (:timestamp, :order_id, :symbol, :side, :price, :amount, :cost, :fee, :fee_currency, :grid_level, :pnl)
            """,
            {
                "timestamp": trade.get("timestamp", datetime.now(timezone.utc).isoformat()),
                "order_id": trade.get("order_id"),
                "symbol": trade.get("symbol"),
                "side": trade.get("side"),
                "price": trade.get("price"),
                "amount": trade.get("amount"),
                "cost": trade.get("cost"),
                "fee": trade.get("fee", 0.0),
                "fee_currency": trade.get("fee_currency", ""),
                "grid_level": trade.get("grid_level"),
                "pnl": trade.get("pnl"),
            },
        )
        await self.db.commit()

    async def insert_open_order(self, order: dict):
        """Track a newly placed open order."""
        await self.db.execute(
            """
            INSERT OR REPLACE INTO open_orders
                (order_id, symbol, side, price, amount, grid_level, created_at)
            VALUES
                (:order_id, :symbol, :side, :price, :amount, :grid_level, :created_at)
            """,
            {
                "order_id": order.get("order_id"),
                "symbol": order.get("symbol"),
                "side": order.get("side"),
                "price": order.get("price"),
                "amount": order.get("amount"),
                "grid_level": order.get("grid_level"),
                "created_at": order.get("created_at", datetime.now(timezone.utc).isoformat()),
            },
        )
        await self.db.commit()

    async def delete_open_order(self, order_id: str):
        """Remove a filled or cancelled order from the open orders table."""
        await self.db.execute("DELETE FROM open_orders WHERE order_id = ?", (order_id,))
        await self.db.commit()

    async def get_all_open_orders(self) -> list:
        """Return all currently tracked open orders."""
        cursor = await self.db.execute("SELECT * FROM open_orders")
        rows = await cursor.fetchall()
        return [dict(row) for row in rows]

    async def get_total_pnl(self) -> float:
        """Sum of all realised PnL from sell trades."""
        cursor = await self.db.execute("SELECT COALESCE(SUM(pnl), 0) FROM trades WHERE pnl IS NOT NULL")
        row = await cursor.fetchone()
        return float(row[0])

    async def get_trade_count(self) -> int:
        """Total number of recorded trades."""
        cursor = await self.db.execute("SELECT COUNT(*) FROM trades")
        row = await cursor.fetchone()
        return int(row[0])

    async def get_state(self, key: str) -> str | None:
        """Retrieve a bot state value by key."""
        cursor = await self.db.execute("SELECT value FROM bot_state WHERE key = ?", (key,))
        row = await cursor.fetchone()
        return row[0] if row else None

    async def set_state(self, key: str, value: str):
        """Store or update a bot state value."""
        await self.db.execute(
            "INSERT OR REPLACE INTO bot_state (key, value) VALUES (?, ?)",
            (key, value),
        )
        await self.db.commit()

    async def export_trades_csv(self, filepath: str):
        """Export the full trade history to a CSV file."""
        cursor = await self.db.execute("SELECT * FROM trades ORDER BY id")
        rows = await cursor.fetchall()
        columns = [desc[0] for desc in cursor.description]

        with open(filepath, "w", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(columns)
            for row in rows:
                writer.writerow(tuple(row))

        logger.info("Exported %d trades to %s", len(rows), filepath)

    async def close(self):
        """Close the database connection."""
        if self.db:
            await self.db.close()
            logger.info("Database connection closed")
