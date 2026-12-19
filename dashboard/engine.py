"""In-memory, single-pair spot simulator. Submit orders and prints in replay order.

All cash, fees and P&L use the quote currency. Sizes use the base currency.
There is no exchange connection, order generator or wall clock.
"""

from dataclasses import dataclass, replace
from decimal import Context, Decimal, InvalidOperation, localcontext
from typing import Literal


Amount = Decimal | str | int
Side = Literal["buy", "sell"]
ZERO = Decimal(0)
# Bounds keep products exact and independent of the caller's Decimal context.
# A fee is a three-factor product of price, size and rate.
_MATH = Context(prec=96)
_COST_UNIT = Decimal("1e-36")


def _amount(value: Amount, *, allow_zero: bool = False) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (Decimal, str, int)):
        raise ValueError("use a decimal string, Decimal or integer")
    try:
        number = Decimal(value)
    except InvalidOperation as exc:
        raise ValueError("invalid decimal") from exc
    if not number.is_finite() or number < 0 or (not allow_zero and not number):
        raise ValueError("amount must be finite and positive unless zero is allowed")
    if number >= Decimal("1e18") or number != number.quantize(Decimal("1e-12")):
        raise ValueError("amount must be below 1e18 with at most 12 decimal places")
    return number.normalize() if number else ZERO


def _validate(identity: str, side: Side) -> None:
    if not isinstance(identity, str) or not identity.strip():
        raise ValueError("expected a nonempty string ID")
    if side not in ("buy", "sell"):
        raise ValueError("side must be 'buy' or 'sell'")


@dataclass(frozen=True, slots=True)
class Order:
    id: str
    side: Side
    price: Decimal
    remaining: Decimal


@dataclass(frozen=True, slots=True)
class Fill:
    id: int
    order_id: str
    trade_id: str
    side: Side
    price: Decimal
    size: Decimal
    fee: Decimal
    pnl: Decimal


class SpotEngine:
    """A single-writer paper ledger starting flat. IDs are unique per replay."""

    def __init__(self, initial: Amount, *, fee_rate: Amount):
        with localcontext(_MATH):
            self._initial = self._cash = _amount(initial)
            self._rate = _amount(fee_rate, allow_zero=True)
            if self._rate >= 1:
                raise ValueError("fee_rate is a fraction in [0, 1)")
        self._position = self._cost = self._fees = self._realized = ZERO
        self._orders: dict[str, Order] = {}
        self._used_ids: set[str] = set()
        self._prints: dict[str, tuple[Side, Decimal, Decimal]] = {}
        self._fill_count = 0

    @property
    def orders(self) -> tuple[Order, ...]:
        """Immutable open orders, oldest first."""
        return tuple(self._orders.values())

    def _reserved(self) -> tuple[Decimal, Decimal]:
        cash = position = ZERO
        for order in self._orders.values():
            if order.side == "buy":
                cash += order.remaining * order.price * (1 + self._rate)
            else:
                position += order.remaining
        return cash, position

    def place(self, order_id: str, side: Side, price: Amount, size: Amount) -> Order:
        """Accept one caller-specified limit intent, reserving funds until fill/cancel."""
        _validate(order_id, side)
        if order_id in self._used_ids:
            raise ValueError("order ID already used")
        with localcontext(_MATH):
            limit, qty = _amount(price), _amount(size)
            cash, position = self._reserved()
            if side == "buy" and limit * qty * (1 + self._rate) > self._cash - cash:
                raise ValueError("insufficient free cash including fees")
            if side == "sell" and qty > self._position - position:
                raise ValueError("insufficient free position")
            for other in self._orders.values():
                if other.side != side and (
                    limit >= other.price if side == "buy" else limit <= other.price
                ):
                    raise ValueError("order would cross your own limit")
            order = Order(order_id, side, limit, qty)
            self._orders[order_id] = order
            self._used_ids.add(order_id)
            return order

    def cancel(self, order_id: str) -> Order:
        """Release the unfilled remainder. An unknown or closed ID raises KeyError."""
        return self._orders.pop(order_id)

    def on_trade(
        self, trade_id: str, aggressor: Side, price: Amount, size: Amount
    ) -> list[Fill]:
        """Match one public trade against resting orders in price/time priority.

        An aggressive sell can fill bids strictly above the print, and vice versa.
        A touch alone cannot establish queue position. Fills book at the limit.
        Repeated prints are ignored, even if the original matched no orders.
        """
        _validate(trade_id, aggressor)
        with localcontext(_MATH):
            px, volume = _amount(price), _amount(size)
            event = (aggressor, px, volume)
            if trade_id in self._prints:
                if self._prints[trade_id] != event:
                    raise ValueError("trade ID reused with different data")
                return []
            self._prints[trade_id] = event
            bids = aggressor == "sell"
            resting = (o for o in self._orders.values() if o.side != aggressor)
            # Stable sort preserves insertion order at equal prices.
            eligible = sorted(resting, key=lambda o: o.price, reverse=bids)
            fills = []
            for order in eligible:
                crossed = px < order.price if bids else px > order.price
                if not volume or not crossed:
                    break
                amount = min(volume, order.remaining)
                fills.append(self._settle(order, trade_id, amount))
                volume -= amount
            return fills

    def _settle(self, order: Order, trade_id: str, amount: Decimal) -> Fill:
        gross = amount * order.price
        fee = gross * self._rate
        pnl = ZERO
        if order.side == "buy":
            self._cash -= gross + fee
            self._position += amount
            self._cost += gross + fee
        else:
            # Weighted average entry cost includes paid buy fees. A full exit
            # consumes the exact remainder, including any proportional rounding.
            allocated = self._cost
            if amount < self._position:
                allocated = (self._cost * amount / self._position).quantize(_COST_UNIT)
            pnl = gross - fee - allocated
            self._cash += gross - fee
            self._position -= amount
            self._cost -= allocated
            self._realized += pnl
        self._fees += fee
        remaining = order.remaining - amount
        if remaining:
            self._orders[order.id] = replace(order, remaining=remaining)
        else:
            del self._orders[order.id]
        self._fill_count += 1
        return Fill(self._fill_count, order.id, trade_id, order.side, order.price,
                    amount, fee, pnl)

    def snapshot(self, mark: Amount) -> dict[str, Decimal]:
        """Mark inventory at the supplied price. Deduct only fees already paid."""
        with localcontext(_MATH):
            value = self._position * _amount(mark)
            equity = self._cash + value
            cash, position = self._reserved()
            return {
                "initial": self._initial,
                "cash": self._cash,
                "reserved_cash": cash,
                "free_cash": self._cash - cash,
                "position": self._position,
                "reserved_position": position,
                "free_position": self._position - position,
                "cost": self._cost,
                "fees": self._fees,
                "realized": self._realized,
                "unrealized": value - self._cost,
                "equity": equity,
                "net": equity - self._initial,
            }
