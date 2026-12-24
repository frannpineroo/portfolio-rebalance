"""Portfolio rebalancing.

The idea in three steps:

1. Value everything held at the last price; that total is the only money available.
2. For each stock, compute the share quantity its target percentage is worth,
   rounded DOWN to the smallest tradable fraction.
3. The order is the difference between that target and what is held.

Rounding the target down is the one decision everything else rests on. It makes
purchases round down and, because sales are "held minus target", makes sales round
up. So sales always cover purchases, and a sale can never exceed the position since
the target is never below zero. Whatever rounding frees up is reported as leftover.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from decimal import Context, Decimal, DivisionByZero, Inexact, InvalidOperation
from enum import Enum
from fractions import Fraction
from math import floor

QUANTITY_DECIMALS = 6
_UNITS_PER_SHARE = 10**QUANTITY_DECIMALS
_ONE_HUNDRED = Decimal(100)
_ZERO = Decimal(0)

# Decimal silently rounds every operation to 28 digits by default, which would break
# "sales = purchases + leftover" for large values. This context has ample room, and
# trapping Inexact turns any rounding that still happened into an error.
_EXACT = Context(prec=1000, traps=[Inexact, InvalidOperation, DivisionByZero])


class Stock:
    """A tradable stock and its last available price.

    Tickers are compared as given: "META" and "meta" are different stocks.
    """

    def __init__(self, ticker: str, last_price: Decimal) -> None:
        if not ticker.strip():
            raise ValueError("ticker cannot be blank")
        self._ticker = ticker
        self._last_price = _validated_price(last_price, ticker)

    @property
    def ticker(self) -> str:
        return self._ticker

    def current_price(self) -> Decimal:
        """Return the last available price."""
        return self._last_price

    def update_price(self, price: Decimal) -> None:
        """Record a new last available price."""
        self._last_price = _validated_price(price, self._ticker)

    def __repr__(self) -> str:
        return f"Stock({self._ticker!r}, {self._last_price})"


class Side(Enum):
    BUY = "BUY"
    SELL = "SELL"


@dataclass(frozen=True)
class Order:
    side: Side
    ticker: str
    quantity: Decimal
    price: Decimal
    amount: Decimal
    """Exact quantity * price, deliberately not rounded to cents."""


@dataclass(frozen=True)
class RebalancePlan:
    """The proposed orders. total_sold == total_bought + leftover, exactly."""

    orders: tuple[Order, ...]
    """Sales first, because they fund the purchases."""
    total_sold: Decimal
    total_bought: Decimal
    leftover: Decimal
    """Money freed by sales that rounding left unspent."""


class Portfolio:
    """Stocks held, plus the percentage of the total value each one should have."""

    def __init__(
        self,
        holdings: Mapping[Stock, Decimal],
        allocation: Mapping[Stock, Decimal],
    ) -> None:
        """Create a portfolio.

        Args:
            holdings: Shares held of each stock, with at most 6 decimals.
            allocation: Target percentage of each stock; Decimal("40") means 40%.

        Raises:
            TypeError: If a number is not a Decimal.
            ValueError: If a quantity or percentage is invalid, the allocation does
                not sum to exactly 100, or a ticker has more than one Stock object.
        """
        # Copied so that later changes to the caller's dicts cannot bypass validation.
        self._holdings = dict(holdings)
        self._allocation = dict(allocation)
        self._validate_holdings()
        self._validate_allocation()
        self._stocks = self._collect_stocks()

    @property
    def holdings(self) -> dict[Stock, Decimal]:
        """A copy of the shares held."""
        return dict(self._holdings)

    @property
    def allocation(self) -> dict[Stock, Decimal]:
        """A copy of the target percentages."""
        return dict(self._allocation)

    def rebalance(self) -> RebalancePlan:
        """Compute the orders that move the portfolio to its target allocation.

        This only calculates: neither the holdings nor the allocation change.

        Raises:
            ValueError: If a stock reports an invalid price.
        """
        # Each price is read once, so a price update midway cannot make the total and
        # the orders disagree. It is re-validated because a subclass of Stock may
        # get it from a live source.
        prices = {
            stock: _validated_price(stock.current_price(), stock.ticker)
            for stock in self._stocks
        }
        total_value = _exact_sum(
            _EXACT.multiply(quantity, prices[stock])
            for stock, quantity in self._holdings.items()
        )

        sales: list[Order] = []
        purchases: list[Order] = []
        for stock in self._stocks:
            price = prices[stock]
            # Absent means zero on either side, which covers both "held but not
            # targeted" (sell all) and "targeted but not held" (buy from zero).
            held = self._holdings.get(stock, _ZERO)
            percentage = self._allocation.get(stock, _ZERO)
            change = _EXACT.subtract(
                _target_quantity(total_value, percentage, price), held
            )
            if change < 0:
                sales.append(_order(Side.SELL, stock, _EXACT.minus(change), price))
            elif change > 0:
                purchases.append(_order(Side.BUY, stock, change, price))

        total_sold = _exact_sum(order.amount for order in sales)
        total_bought = _exact_sum(order.amount for order in purchases)
        return RebalancePlan(
            orders=(*sales, *purchases),
            total_sold=total_sold,
            total_bought=total_bought,
            leftover=_EXACT.subtract(total_sold, total_bought),
        )

    def _validate_holdings(self) -> None:
        for stock, quantity in self._holdings.items():
            name = f"quantity of {stock.ticker}"
            _require_finite_decimal(quantity, name)
            if quantity < 0:
                raise ValueError(f"{name} cannot be negative, got {quantity}")
            # With finer holdings, rounding a sale up to 6 decimals could exceed the
            # position. Checked by value, so 1.0000000 is fine.
            if (Fraction(quantity) * _UNITS_PER_SHARE).denominator != 1:
                raise ValueError(
                    f"{name} can have at most {QUANTITY_DECIMALS} decimals, "
                    f"got {quantity}"
                )

    def _validate_allocation(self) -> None:
        for stock, percentage in self._allocation.items():
            name = f"percentage of {stock.ticker}"
            _require_finite_decimal(percentage, name)
            # Checked one by one: -10% and 110% would still sum to 100%.
            if percentage < 0:
                raise ValueError(f"{name} cannot be negative, got {percentage}")
        total = _exact_sum(self._allocation.values())
        if total != _ONE_HUNDRED:
            raise ValueError(f"allocation must sum to exactly 100, got {total}")

    def _collect_stocks(self) -> list[Stock]:
        """List every stock involved once, held ones first."""
        by_ticker: dict[str, Stock] = {}
        for stock in (*self._holdings, *self._allocation):
            # Two objects for one ticker could carry different prices, and there
            # would be no way to know which one is right.
            if by_ticker.setdefault(stock.ticker, stock) is not stock:
                raise ValueError(f"{stock.ticker} has more than one Stock object")
        return list(by_ticker.values())


def _target_quantity(total: Decimal, percentage: Decimal, price: Decimal) -> Decimal:
    """Shares worth `percentage` of `total`, rounded down to 6 decimals."""
    # Fraction, because a division such as 100 / 3 has no exact Decimal: rounding it
    # before the floor could push the result up and overspend.
    shares = Fraction(total) * Fraction(percentage) / 100 / Fraction(price)
    return _EXACT.scaleb(Decimal(floor(shares * _UNITS_PER_SHARE)), -QUANTITY_DECIMALS)


def _order(side: Side, stock: Stock, quantity: Decimal, price: Decimal) -> Order:
    amount = _EXACT.multiply(quantity, price)
    return Order(side, stock.ticker, quantity, price, amount)


def _exact_sum(values: Iterable[Decimal]) -> Decimal:
    total = _ZERO
    for value in values:
        total = _EXACT.add(total, value)
    return total


def _validated_price(price: Decimal, ticker: str) -> Decimal:
    _require_finite_decimal(price, f"price of {ticker}")
    if price <= 0:
        raise ValueError(f"price of {ticker} must be positive, got {price}")
    return price


def _require_finite_decimal(value: Decimal, name: str) -> None:
    # Type hints are not enforced at runtime, and a float would bring in binary
    # rounding errors unnoticed.
    if not isinstance(value, Decimal):
        raise TypeError(f"{name} must be a Decimal, got {type(value).__name__}")
    if not value.is_finite():
        raise ValueError(f"{name} must be finite, got {value}")
