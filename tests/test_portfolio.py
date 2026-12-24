"""Example-based tests: the reference example, then one section per decision."""

from decimal import Decimal
from fractions import Fraction
from typing import Any

import pytest

from portfolio import Order, Portfolio, Side, Stock

D = Decimal


def by_ticker(orders: tuple[Order, ...]) -> dict[str, tuple[Side, Decimal]]:
    return {order.ticker: (order.side, order.quantity) for order in orders}


# --- Reference example ---------------------------------------------------------


def test_reference_example() -> None:
    meta, aapl = Stock("META", D("100")), Stock("AAPL", D("50"))
    portfolio = Portfolio(
        holdings={meta: D("10"), aapl: D("10")},
        allocation={meta: D("40"), aapl: D("60")},
    )

    plan = portfolio.rebalance()

    assert plan.orders == (
        Order(Side.SELL, "META", D("4"), D("100"), D("400")),
        Order(Side.BUY, "AAPL", D("8"), D("50"), D("400")),
    )
    assert plan.total_sold == D("400")
    assert plan.total_bought == D("400")
    assert plan.leftover == D("0")


# --- Decision 1: Decimal only --------------------------------------------------


@pytest.mark.parametrize("bad", [100.0, 100, True, "100"])
def test_non_decimal_values_are_rejected(bad: Any) -> None:
    stock = Stock("META", D("100"))

    with pytest.raises(TypeError, match="must be a Decimal"):
        Stock("META", bad)
    with pytest.raises(TypeError, match="must be a Decimal"):
        stock.update_price(bad)
    with pytest.raises(TypeError, match="must be a Decimal"):
        Portfolio({stock: bad}, {stock: D("100")})
    with pytest.raises(TypeError, match="must be a Decimal"):
        Portfolio({}, {stock: bad})


@pytest.mark.parametrize("bad", ["NaN", "sNaN", "Infinity", "-Infinity"])
def test_non_finite_values_are_rejected(bad: str) -> None:
    stock = Stock("META", D("100"))

    with pytest.raises(ValueError, match="must be finite"):
        Stock("META", D(bad))
    with pytest.raises(ValueError, match="must be finite"):
        Portfolio({stock: D(bad)}, {stock: D("100")})
    with pytest.raises(ValueError, match="must be finite"):
        Portfolio({}, {stock: D(bad)})


# --- Decision 2: fractional shares, up to 6 decimals ---------------------------


def test_orders_use_fractional_shares() -> None:
    a, b = Stock("A", D("100")), Stock("B", D("40"))
    plan = Portfolio({a: D("1")}, {a: D("50"), b: D("50")}).rebalance()

    assert by_ticker(plan.orders) == {
        "A": (Side.SELL, D("0.5")),
        "B": (Side.BUY, D("1.25")),
    }
    assert plan.leftover == 0


def test_holdings_accept_six_decimals_but_not_seven() -> None:
    stock = Stock("A", D("1"))
    Portfolio({stock: D("0.000001")}, {stock: D("100")})
    # Trailing zeros add no precision, so this is still a 6-decimal quantity.
    Portfolio({stock: D("1.0000000")}, {stock: D("100")})

    with pytest.raises(ValueError, match="at most 6 decimals"):
        Portfolio({stock: D("0.0000001")}, {stock: D("100")})


def test_negative_holdings_are_rejected() -> None:
    stock = Stock("A", D("1"))
    with pytest.raises(ValueError, match="cannot be negative"):
        Portfolio({stock: D("-1")}, {stock: D("100")})


# --- Decision 3: the allocation must be exactly 100% ---------------------------


@pytest.mark.parametrize(
    "percentages",
    [
        ("40", "59.99"),
        ("40", "60.01"),
        # 32 significant digits: Decimal's default 28-digit context would round
        # this sum to exactly 100 and wrongly accept it.
        ("40", "60.000000000000000000000000000001"),
    ],
)
def test_allocation_must_sum_to_exactly_100(percentages: tuple[str, str]) -> None:
    a, b = Stock("A", D("1")), Stock("B", D("1"))
    first, second = percentages
    with pytest.raises(ValueError, match="must sum to exactly 100"):
        Portfolio({a: D("1")}, {a: D(first), b: D(second)})


def test_negative_percentage_is_rejected_even_if_the_sum_is_100() -> None:
    a, b = Stock("A", D("1")), Stock("B", D("1"))
    with pytest.raises(ValueError, match="cannot be negative"):
        Portfolio({}, {a: D("-10"), b: D("110")})


def test_empty_allocation_is_an_error_not_a_request_to_sell_everything() -> None:
    a = Stock("A", D("1"))
    with pytest.raises(ValueError, match="must sum to exactly 100"):
        Portfolio({a: D("1")}, {})


# --- Decision 4: stocks present on only one side -------------------------------


def test_untargeted_stock_is_fully_sold_and_missing_one_is_bought() -> None:
    old, new = Stock("OLD", D("30")), Stock("NEW", D("20"))
    plan = Portfolio({old: D("2")}, {new: D("100")}).rebalance()

    assert by_ticker(plan.orders) == {
        "OLD": (Side.SELL, D("2")),
        "NEW": (Side.BUY, D("3")),
    }


def test_zero_percent_target_sells_the_whole_position() -> None:
    old, new = Stock("OLD", D("30")), Stock("NEW", D("20"))
    plan = Portfolio({old: D("2")}, {old: D("0"), new: D("100")}).rebalance()

    assert by_ticker(plan.orders)["OLD"] == (Side.SELL, D("2"))


# --- Decision 5: empty portfolio and invalid prices ----------------------------


@pytest.mark.parametrize("with_zero_position", [False, True])
def test_empty_portfolio_returns_no_orders(with_zero_position: bool) -> None:
    a = Stock("A", D("10"))
    holdings = {a: D("0")} if with_zero_position else {}
    plan = Portfolio(holdings, {a: D("100")}).rebalance()

    assert plan.orders == ()
    assert plan.total_sold == plan.total_bought == plan.leftover == 0


def test_empty_portfolio_still_validates_its_allocation() -> None:
    a = Stock("A", D("10"))
    with pytest.raises(ValueError, match="must sum to exactly 100"):
        Portfolio({}, {a: D("99")})


@pytest.mark.parametrize("bad", ["0", "-1"])
def test_non_positive_price_is_rejected(bad: str) -> None:
    with pytest.raises(ValueError, match="must be positive"):
        Stock("A", D(bad))

    stock = Stock("A", D("10"))
    with pytest.raises(ValueError, match="must be positive"):
        stock.update_price(D(bad))
    assert stock.current_price() == D("10")


def test_price_from_an_overridden_source_is_validated_too() -> None:
    class BrokenFeed(Stock):
        def current_price(self) -> Decimal:
            return D("0")

    stock = BrokenFeed("A", D("10"))
    with pytest.raises(ValueError, match="must be positive"):
        Portfolio({stock: D("1")}, {stock: D("100")}).rebalance()


# --- Decision 6: money is conserved --------------------------------------------


def test_inexact_division_rounds_safely_and_reports_leftover() -> None:
    a, b, c = Stock("A", D("10")), Stock("B", D("3")), Stock("C", D("7"))
    plan = Portfolio(
        {a: D("10")}, {a: D("33.33"), b: D("33.33"), c: D("33.34")}
    ).rebalance()

    # Total is 100. A's target is exact: 3.333 shares.
    # B: 33.33 / 3 = 11.11 exactly. C: 33.34 / 7 = 4.762857142..., rounded down.
    assert by_ticker(plan.orders) == {
        "A": (Side.SELL, D("6.667")),
        "B": (Side.BUY, D("11.11")),
        "C": (Side.BUY, D("4.762857")),
    }
    assert plan.total_sold == D("66.67")
    assert plan.total_bought == D("66.669999")
    assert plan.leftover == D("0.000001")
    assert plan.total_sold == plan.total_bought + plan.leftover


def test_sales_round_up() -> None:
    a, b = Stock("A", D("3")), Stock("B", D("1"))
    plan = Portfolio(
        {a: D("1")}, {a: D("33.33333333"), b: D("66.66666667")}
    ).rebalance()

    # The exact excess is 0.6666666667 shares, so the sale must round up.
    assert by_ticker(plan.orders)["A"] == (Side.SELL, D("0.666667"))


def test_money_adds_up_beyond_default_decimal_precision() -> None:
    a = Stock("A", D("123456789012345.123456789"))
    b = Stock("B", D("0.000000000007"))
    plan = Portfolio(
        {a: D("987654321098.765432")}, {a: D("50"), b: D("50")}
    ).rebalance()

    assert len(plan.total_sold.as_tuple().digits) > 28
    # Compare as fractions: Decimal operators would round to 28 digits here.
    assert Fraction(plan.total_sold) == (
        Fraction(plan.total_bought) + Fraction(plan.leftover)
    )
    assert plan.leftover >= 0


# --- Decision 7: rebalance() is a pure calculation -----------------------------


def test_rebalance_does_not_modify_the_portfolio() -> None:
    a, b = Stock("A", D("10")), Stock("B", D("5"))
    holdings, allocation = {a: D("3")}, {b: D("100")}
    portfolio = Portfolio(holdings, allocation)

    first = portfolio.rebalance()

    assert portfolio.holdings == {a: D("3")}
    assert portfolio.allocation == {b: D("100")}
    assert portfolio.rebalance() == first


def test_portfolio_is_isolated_from_later_changes_to_the_input_dicts() -> None:
    a = Stock("A", D("10"))
    allocation = {a: D("100")}
    portfolio = Portfolio({a: D("1")}, allocation)

    allocation[a] = D("5")

    assert portfolio.rebalance().orders == ()


# --- Agreed edge cases ---------------------------------------------------------


def test_two_stock_objects_with_the_same_ticker_are_rejected() -> None:
    held, targeted = Stock("A", D("10")), Stock("A", D("11"))
    with pytest.raises(ValueError, match="more than one Stock object"):
        Portfolio({held: D("1")}, {targeted: D("100")})


def test_blank_ticker_is_rejected() -> None:
    with pytest.raises(ValueError, match="ticker"):
        Stock("  ", D("1"))


def test_rebalance_uses_the_last_price() -> None:
    a, b = Stock("A", D("10")), Stock("B", D("10"))
    portfolio = Portfolio({a: D("1"), b: D("1")}, {a: D("50"), b: D("50")})
    assert portfolio.rebalance().orders == ()

    a.update_price(D("30"))

    assert by_ticker(portfolio.rebalance().orders) == {
        "A": (Side.SELL, D("0.333334")),
        "B": (Side.BUY, D("1")),
    }
