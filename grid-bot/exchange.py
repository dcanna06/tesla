"""
Exchange interface wrapping ccxt async_support.
Handles connection, order management, and error handling with retries.
"""

import asyncio
import logging

import ccxt.async_support as ccxt_async

logger = logging.getLogger(__name__)

# Retry configuration for transient network errors
MAX_RETRIES = 3
RETRY_BASE_DELAY = 1  # seconds, doubles each retry


class Exchange:
    """
    Async exchange wrapper using ccxt.

    Provides methods for price fetching, balance queries, limit order
    placement/cancellation, and filled order retrieval.  Network errors
    are retried with exponential backoff; exchange and insufficient-funds
    errors are logged and return None.
    """

    def __init__(self, config: dict):
        self.config = config
        self.exchange_name = config["exchange"]["name"]
        self.api_key = config["exchange"]["api_key"]
        self.api_secret = config["exchange"]["api_secret"]
        self.testnet = config["exchange"]["testnet"]
        self.exchange: ccxt_async.Exchange | None = None

    async def connect(self):
        """
        Initialise the ccxt exchange object with API keys.
        If testnet is enabled, switch to sandbox mode.
        Validates the connection by fetching the account balance.
        """
        exchange_class = getattr(ccxt_async, self.exchange_name, None)
        if exchange_class is None:
            raise ValueError(f"Exchange '{self.exchange_name}' is not supported by ccxt")

        self.exchange = exchange_class(
            {
                "apiKey": self.api_key,
                "secret": self.api_secret,
                "enableRateLimit": True,
                "options": {"defaultType": "spot"},
            }
        )

        if self.testnet:
            self.exchange.set_sandbox_mode(True)
            logger.info("Sandbox/testnet mode enabled for %s", self.exchange_name)

        # Validate connection by fetching balance
        try:
            balance = await self._retry(self.exchange.fetch_balance)
            logger.info(
                "Connected to %s (testnet=%s). Balance fetched successfully.",
                self.exchange_name,
                self.testnet,
            )
            return balance
        except Exception as e:
            logger.error("Failed to connect to %s: %s", self.exchange_name, e)
            raise

    async def _retry(self, coro_func, *args, **kwargs):
        """
        Execute an async ccxt call with retry logic.
        - NetworkError: retry up to MAX_RETRIES with exponential backoff
        - ExchangeError: log and return None
        - InsufficientFunds: log warning and return None
        """
        last_exception = None
        for attempt in range(MAX_RETRIES + 1):
            try:
                return await coro_func(*args, **kwargs)
            except ccxt_async.NetworkError as e:
                last_exception = e
                if attempt < MAX_RETRIES:
                    delay = RETRY_BASE_DELAY * (2 ** attempt)
                    logger.warning(
                        "NetworkError (attempt %d/%d): %s — retrying in %ds",
                        attempt + 1,
                        MAX_RETRIES,
                        e,
                        delay,
                    )
                    await asyncio.sleep(delay)
                else:
                    logger.error("NetworkError persisted after %d retries: %s", MAX_RETRIES, e)
                    raise
            except ccxt_async.InsufficientFunds as e:
                logger.warning("Insufficient funds: %s", e)
                return None
            except ccxt_async.ExchangeError as e:
                logger.error("Exchange error: %s", e)
                return None
        raise last_exception  # should not reach here

    async def get_price(self, symbol: str) -> float:
        """Fetch the current mid price (average of best bid and ask)."""
        ticker = await self._retry(self.exchange.fetch_ticker, symbol)
        if ticker is None:
            raise RuntimeError(f"Failed to fetch ticker for {symbol}")
        bid = ticker.get("bid", 0) or 0
        ask = ticker.get("ask", 0) or 0
        if bid and ask:
            return (bid + ask) / 2
        # Fall back to last price if bid/ask unavailable
        return ticker.get("last", 0)

    async def get_balance(self) -> dict:
        """
        Return balances for the relevant currencies.
        Returns a dict like {'USDT': 500.0, 'BTC': 0.001}.
        """
        balance = await self._retry(self.exchange.fetch_balance)
        if balance is None:
            return {}
        free = balance.get("free", {})
        return {currency: float(amount) for currency, amount in free.items() if float(amount) > 0}

    async def place_limit_order(
        self, symbol: str, side: str, amount: float, price: float
    ) -> dict | None:
        """
        Place a limit order. Returns the full order dict from ccxt, or None on failure.
        """
        try:
            order = await self._retry(
                self.exchange.create_limit_order, symbol, side, amount, price
            )
            if order:
                logger.info(
                    "Placed %s limit order: %.8f @ $%.2f (id=%s)",
                    side.upper(),
                    amount,
                    price,
                    order.get("id"),
                )
            return order
        except Exception as e:
            logger.error("Failed to place %s order at $%.2f: %s", side, price, e)
            return None

    async def cancel_order(self, order_id: str, symbol: str):
        """Cancel a single order by ID."""
        try:
            result = await self._retry(self.exchange.cancel_order, order_id, symbol)
            logger.info("Cancelled order %s", order_id)
            return result
        except Exception as e:
            logger.error("Failed to cancel order %s: %s", order_id, e)
            return None

    async def cancel_all_orders(self, symbol: str):
        """Cancel all open orders for a symbol."""
        try:
            open_orders = await self._retry(self.exchange.fetch_open_orders, symbol)
            if not open_orders:
                logger.info("No open orders to cancel for %s", symbol)
                return
            for order in open_orders:
                await self.cancel_order(order["id"], symbol)
            logger.info("Cancelled %d open orders for %s", len(open_orders), symbol)
        except Exception as e:
            logger.error("Failed to cancel all orders for %s: %s", symbol, e)

    async def get_open_orders(self, symbol: str) -> list:
        """Fetch all open orders for a symbol."""
        result = await self._retry(self.exchange.fetch_open_orders, symbol)
        return result or []

    async def get_order(self, order_id: str, symbol: str) -> dict | None:
        """Fetch a single order by ID."""
        return await self._retry(self.exchange.fetch_order, order_id, symbol)

    async def fetch_filled_orders(self, symbol: str, since_timestamp: int | None = None) -> list:
        """
        Return orders filled since the given timestamp (milliseconds).
        Uses fetch_closed_orders and filters for 'closed' status.
        """
        orders = await self._retry(
            self.exchange.fetch_closed_orders, symbol, since=since_timestamp
        )
        if not orders:
            return []
        # Only return filled orders (status 'closed' in ccxt means fully filled)
        return [o for o in orders if o.get("status") == "closed"]

    async def get_min_order_size(self, symbol: str) -> float:
        """Fetch the minimum order size for a symbol from market info."""
        await self._retry(self.exchange.load_markets)
        market = self.exchange.market(symbol)
        limits = market.get("limits", {}).get("amount", {})
        min_amount = limits.get("min", 0)
        return float(min_amount) if min_amount else 0.0

    async def close(self):
        """Close the ccxt async session."""
        if self.exchange:
            await self.exchange.close()
            logger.info("Exchange connection closed")
