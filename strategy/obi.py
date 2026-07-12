"""
Strategy: Order Book Imbalance (OBI).
imbalance = (bid_vol - ask_vol) / (bid_vol + ask_vol) over top-N levels.
Positive imbalance (thick bids) -> short-term upward pressure -> BUY signal.
Quote-stuffing defense: signal must persist across `confirm_ticks`
consecutive book updates before it is emitted.
"""
from dataclasses import dataclass

from config import settings


@dataclass
class Signal:
    side: str | None      # "BUY" | "SELL" | None
    imbalance: float
    mid: float


class OBIStrategy:
    def __init__(self, confirm_ticks: int = 3):
        self.confirm_ticks = confirm_ticks
        self._streak_side: str | None = None
        self._streak = 0

    @staticmethod
    def imbalance(book) -> float:
        bid_vol = sum(q for _, q in book.bids[:settings.obi_depth_levels])
        ask_vol = sum(q for _, q in book.asks[:settings.obi_depth_levels])
        total = bid_vol + ask_vol
        return (bid_vol - ask_vol) / total if total else 0.0

    def on_book(self, book) -> Signal:
        imb = self.imbalance(book)
        mid = book.mid or 0.0

        raw_side = None
        if imb >= settings.obi_entry_threshold:
            raw_side = "BUY"
        elif imb <= -settings.obi_entry_threshold:
            raw_side = "SELL"

        # Persistence filter against quote stuffing / transient flicker
        if raw_side and raw_side == self._streak_side:
            self._streak += 1
        else:
            self._streak_side = raw_side
            self._streak = 1 if raw_side else 0

        confirmed = raw_side if self._streak >= self.confirm_ticks else None
        return Signal(side=confirmed, imbalance=imb, mid=mid)
