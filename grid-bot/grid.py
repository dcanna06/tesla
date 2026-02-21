"""
Grid calculation engine.
Computes price levels, order sizes, and expected profitability for a grid strategy.
"""

import logging

logger = logging.getLogger(__name__)


class Grid:
    """
    Calculates grid levels, order amounts, and expected profitability.

    A grid strategy places buy orders below the current price and sell orders
    above it at evenly spaced intervals. When a buy fills, a sell is placed one
    level up. When a sell fills, a buy is placed one level down. This captures
    profit from sideways price oscillation.
    """

    def __init__(
        self,
        lower_price: float,
        upper_price: float,
        num_grids: int,
        total_capital_usdt: float,
        current_price: float,
    ):
        self.lower_price = lower_price
        self.upper_price = upper_price
        self.num_grids = num_grids
        self.total_capital_usdt = total_capital_usdt
        self.current_price = current_price

        if lower_price >= upper_price:
            raise ValueError("lower_price must be less than upper_price")
        if num_grids < 2:
            raise ValueError("num_grids must be at least 2")
        if total_capital_usdt <= 0:
            raise ValueError("total_capital_usdt must be positive")

    def calculate_levels(self) -> list[float]:
        """
        Return evenly spaced price levels between lower and upper (inclusive).
        With num_grids intervals there are num_grids + 1 levels.

        Example: lower=80000, upper=100000, num_grids=20
                 → 21 levels spaced $1,000 apart.
        """
        step = (self.upper_price - self.lower_price) / self.num_grids
        return [round(self.lower_price + i * step, 8) for i in range(self.num_grids + 1)]

    def capital_per_grid(self) -> float:
        """
        USDT allocated to each grid level.
        Only half the grids are buy orders at any time, so we divide
        the total capital by half the number of grids.
        """
        return self.total_capital_usdt / (self.num_grids / 2)

    def amount_at_price(self, price: float) -> float:
        """
        Amount of the base asset to buy or sell at a given price level.
        = capital_per_grid / price
        """
        if price <= 0:
            raise ValueError("Price must be positive")
        return self.capital_per_grid() / price

    def get_buy_levels(self, current_price: float | None = None) -> list[float]:
        """All grid levels strictly below the current price (buy zone)."""
        price = current_price if current_price is not None else self.current_price
        return [lvl for lvl in self.calculate_levels() if lvl < price]

    def get_sell_levels(self, current_price: float | None = None) -> list[float]:
        """All grid levels strictly above the current price (sell zone)."""
        price = current_price if current_price is not None else self.current_price
        return [lvl for lvl in self.calculate_levels() if lvl > price]

    def grid_spread_pct(self) -> float:
        """Percentage distance between adjacent grid levels."""
        step = (self.upper_price - self.lower_price) / self.num_grids
        midpoint = (self.upper_price + self.lower_price) / 2
        return step / midpoint

    def estimated_profit_per_trade(self, fee_pct: float = 0.001) -> float:
        """
        Estimated profit from one complete grid round-trip (buy → sell).
        Profit = (capital_per_grid * grid_spread_pct) - (capital_per_grid * fee_pct * 2)
        The factor of 2 accounts for fees on both the buy and sell legs.
        """
        cpg = self.capital_per_grid()
        return (cpg * self.grid_spread_pct()) - (cpg * fee_pct * 2)

    def summary(self) -> dict:
        """Return a dict with all key grid parameters for display and logging."""
        levels = self.calculate_levels()
        buy_levels = self.get_buy_levels()
        sell_levels = self.get_sell_levels()
        step = (self.upper_price - self.lower_price) / self.num_grids

        return {
            "symbol": "configured externally",
            "lower_price": self.lower_price,
            "upper_price": self.upper_price,
            "num_grids": self.num_grids,
            "total_levels": len(levels),
            "grid_step": round(step, 2),
            "grid_spread_pct": round(self.grid_spread_pct() * 100, 4),
            "total_capital_usdt": self.total_capital_usdt,
            "capital_per_grid": round(self.capital_per_grid(), 4),
            "current_price": self.current_price,
            "buy_levels_count": len(buy_levels),
            "sell_levels_count": len(sell_levels),
            "estimated_profit_per_trade": round(self.estimated_profit_per_trade(), 4),
        }
