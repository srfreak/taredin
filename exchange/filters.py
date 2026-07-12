"""
Exchange precision filters — kills the #1 silent live-trading bug.
Generic round(x, 2) turns 0.00066 ETH into 0.00 and the order dies.
We pull LOT_SIZE, PRICE_FILTER, and NOTIONAL from /exchangeInfo at startup
and validate every order against them before submission.
"""
import logging
from decimal import Decimal, ROUND_DOWN

log = logging.getLogger("filters")


class SymbolFilters:
    def __init__(self, step_size: str, tick_size: str, min_notional: str,
                 min_qty: str):
        self.step = Decimal(step_size)
        self.tick = Decimal(tick_size)
        self.min_notional = Decimal(min_notional)
        self.min_qty = Decimal(min_qty)

    @classmethod
    def from_exchange_info(cls, symbol_info: dict) -> "SymbolFilters":
        f = {x["filterType"]: x for x in symbol_info["filters"]}
        notional = f.get("NOTIONAL", f.get("MIN_NOTIONAL", {}))
        return cls(
            step_size=f["LOT_SIZE"]["stepSize"],
            tick_size=f["PRICE_FILTER"]["tickSize"],
            min_notional=notional.get("minNotional", "5"),
            min_qty=f["LOT_SIZE"]["minQty"],
        )

    def round_qty(self, qty: float) -> Decimal:
        return (Decimal(str(qty)) / self.step).to_integral_value(
            rounding=ROUND_DOWN) * self.step

    def round_price(self, price: float) -> Decimal:
        return (Decimal(str(price)) / self.tick).to_integral_value(
            rounding=ROUND_DOWN) * self.tick

    def validate(self, qty: float, price: float) -> tuple[bool, str, Decimal, Decimal]:
        """Returns (ok, reason, rounded_qty, rounded_price)."""
        rq, rp = self.round_qty(qty), self.round_price(price)
        if rq < self.min_qty:
            return False, f"qty {rq} < minQty {self.min_qty}", rq, rp
        if rq * rp < self.min_notional:
            return False, (f"notional {rq * rp:.2f} < min "
                           f"{self.min_notional}"), rq, rp
        return True, "", rq, rp
