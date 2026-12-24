# Portfolio rebalance

Given the stocks a portfolio holds and its target allocation, `Portfolio.rebalance()`
returns which stocks to sell and which to buy to reach that allocation.

```python
from decimal import Decimal
from portfolio import Portfolio, Stock

meta = Stock("META", Decimal("100"))
aapl = Stock("AAPL", Decimal("50"))
portfolio = Portfolio(
    holdings={meta: Decimal("10"), aapl: Decimal("10")},
    allocation={meta: Decimal("40"), aapl: Decimal("60")},
)

plan = portfolio.rebalance()
for order in plan.orders:
    print(order.side.value, order.quantity, order.ticker, order.amount)
print("leftover", plan.leftover)
```

The total is $1500, so it sells 4 META ($400) and buys 8 AAPL ($400), with no leftover.
Quantities are printed with 6 decimals (`4.000000`).

## How to run it

Requires Python 3.12 or later.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"

pytest
ruff check .
ruff format --check .
mypy
```

## How it works

1. Add up the value of everything held at the last price.
2. Compute each stock's target quantity: `total * percentage / price`, rounded down to
   6 decimals.
3. The order is the difference between the target and what is held.

Rounding the target down makes purchases round down and sales round up. Sales therefore
always cover purchases, and no sale can exceed the position.

## Decisions

- **`Decimal` only.** `float` cannot represent most decimal amounts exactly. `int`, `NaN`
  and infinity are rejected too.
- **Exact arithmetic.** `Decimal` rounds to 28 digits by default, so the code uses
  `Fraction` for the division and an exact context for the rest.
- **Fractional shares, up to 6 decimals.** Holdings with more decimals are rejected.
- **The allocation must sum to exactly 100%**, with no negative percentages. This is
  checked when the portfolio is created, even if it is empty.
- **Stocks on only one side.** Held but not in the target (or at 0%): sell everything.
  In the target but not held: buy from zero.
- **An empty portfolio returns no orders.** A zero or negative price is an error.
- **Money is conserved:** `total_sold == total_bought + leftover`, exactly. Amounts are
  not rounded to cents because that would break this equality.
- **One `Stock` object per ticker.** Two could carry different prices, so it is an error.
- **`rebalance()` only calculates.** It does not modify the portfolio.

## Assumptions

- No commissions, taxes or new money coming in.
- A single currency, and orders that execute at the price that was read.
- The portfolio does not store cash: the leftover is reported, but it is not part of the
  next rebalance.
- There is no minimum order size, so rounding can produce orders as small as 0.000001
  shares.
- `APPL` in the exercise is read as a typo for `AAPL`.

## Tools

- **pytest:** runs the tests with little boilerplate and readable failures.
- **Hypothesis:** generates random portfolios to check that money adds up, that no sale
  exceeds the position, and that every stock reaches its target.
- **Ruff:** checks style and formatting with a single fast tool.
- **mypy:** catches type mistakes, such as passing a `float`, before running the code.
- **No web framework:** the exercise asks for a calculation, not an HTTP service, and a
  plain Python class can be used from any framework later.

## How I used AI

- I prepared the decisions in the initial prompt with help from a separate AI chat.
- I gave those decisions to Claude Code. Before writing any code, it proposed the design
  and pointed out cases I had not defined: an empty portfolio with an invalid target,
  the precision of existing holdings, duplicate tickers, `Decimal` precision, rounding to
  cents, minimum order size and accepted types. I approved its proposals.
- Claude Code then wrote the code, the tests and this README.
