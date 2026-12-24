"""Property-based tests: invariants that must hold for any valid portfolio.

Amounts are recomputed here from the orders with Fraction, instead of trusting the
plan's own totals, so a bug in the implementation cannot hide itself.
"""

from decimal import Decimal
from fractions import Fraction
from itertools import pairwise

from hypothesis import given
from hypothesis import strategies as st

from portfolio import Portfolio, Side, Stock

QUANTUM = Fraction(1, 10**6)

prices = st.decimals(min_value="0.0001", max_value="1000000", places=4)
quantities = st.decimals(min_value="0", max_value="1000000", places=6)


@st.composite
def portfolios(draw: st.DrawFn) -> Portfolio:
    count = draw(st.integers(min_value=1, max_value=8))
    stocks = [Stock(f"S{i}", draw(prices)) for i in range(count)]

    # Cutting the 0-100% range at random points gives weights that always sum to
    # exactly 100, including some 0% ones.
    basis_points = st.integers(min_value=0, max_value=10_000)
    cuts = sorted(draw(st.lists(basis_points, min_size=count - 1, max_size=count - 1)))
    bounds = [0, *cuts, 10_000]
    weights = [Decimal(high - low) / 100 for low, high in pairwise(bounds)]

    # Leaving stocks out of either side covers "sell all" and "buy from zero".
    holdings = {s: draw(quantities) for s in stocks if draw(st.booleans())}
    allocation = {
        s: weight
        for s, weight in zip(stocks, weights, strict=True)
        if weight > 0 or draw(st.booleans())
    }
    return Portfolio(holdings, allocation)


@given(portfolios())
def test_sales_equal_purchases_plus_leftover(portfolio: Portfolio) -> None:
    plan = portfolio.rebalance()
    totals = {Side.SELL: Fraction(0), Side.BUY: Fraction(0)}
    for order in plan.orders:
        totals[order.side] += Fraction(order.quantity) * Fraction(order.price)

    assert totals[Side.SELL] == totals[Side.BUY] + Fraction(plan.leftover)
    assert totals[Side.SELL] == Fraction(plan.total_sold)
    assert totals[Side.BUY] == Fraction(plan.total_bought)
    assert plan.leftover >= 0


@given(portfolios())
def test_never_sells_more_than_held(portfolio: Portfolio) -> None:
    held = {stock.ticker: qty for stock, qty in portfolio.holdings.items()}

    for order in portfolio.rebalance().orders:
        assert order.quantity > 0
        if order.side is Side.SELL:
            assert order.quantity <= held[order.ticker]


@given(portfolios())
def test_every_position_ends_within_one_quantum_of_its_target(
    portfolio: Portfolio,
) -> None:
    # Conservation alone would also pass for a plan with no orders at all, so this
    # checks that the plan really reaches the target.
    stocks = {s.ticker: s for s in [*portfolio.holdings, *portfolio.allocation]}
    final = {s.ticker: Fraction(q) for s, q in portfolio.holdings.items()}
    total = sum(
        (
            Fraction(q) * Fraction(s.current_price())
            for s, q in portfolio.holdings.items()
        ),
        Fraction(0),
    )
    for order in portfolio.rebalance().orders:
        sign = 1 if order.side is Side.BUY else -1
        final[order.ticker] = final.get(order.ticker, Fraction(0)) + sign * Fraction(
            order.quantity
        )

    for ticker, stock in stocks.items():
        weight = Fraction(portfolio.allocation.get(stock, Decimal(0))) / 100
        target = total * weight / Fraction(stock.current_price())
        assert 0 <= target - final.get(ticker, Fraction(0)) < QUANTUM
