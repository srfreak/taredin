"""
Position Sizing — the 30-year veteran's actual edge, encoded.

Three layers, per the Knowledge Base + Live Improvements docs:
1. ATR-based sizing: constant dollar risk regardless of volatility.
   qty = risk_dollars / (atr_multiplier * ATR)
2. Fractional (Half) Kelly: caps risk fraction using realized win rate and
   payoff ratio — never full Kelly in fat-tailed crypto markets.
3. Tiered drawdown brakes: 5% DD -> -25% risk, 10-15% -> -50%,
   >15% -> full halt 24-72h. Consecutive losers -> rebuild at 0.25% risk.
"""
import logging
import time
from collections import deque

log = logging.getLogger("sizing")


class ATR:
    """Wilder's Average True Range over closed candles."""
    def __init__(self, period: int = 14):
        self.period = period
        self.value: float | None = None
        self._prev_close: float | None = None

    def update(self, high: float, low: float, close: float):
        tr = high - low
        if self._prev_close is not None:
            tr = max(tr, abs(high - self._prev_close),
                     abs(low - self._prev_close))
        self.value = tr if self.value is None else (
            (self.value * (self.period - 1) + tr) / self.period)
        self._prev_close = close
        return self.value


class FractionalKelly:
    """Half-Kelly from rolling trade outcomes; conservative until 20 trades."""
    def __init__(self, fraction: float = 0.5, window: int = 50,
                 floor: float = 0.0025, cap: float = 0.01):
        self.fraction, self.floor, self.cap = fraction, floor, cap
        self.outcomes: deque[float] = deque(maxlen=window)

    def record(self, pnl: float):
        self.outcomes.append(pnl)

    def risk_fraction(self) -> float:
        if len(self.outcomes) < 20:
            return self.floor                     # earn trust with data first
        wins = [x for x in self.outcomes if x > 0]
        losses = [-x for x in self.outcomes if x < 0]
        if not wins or not losses:
            return self.floor
        p = len(wins) / len(self.outcomes)
        b = (sum(wins) / len(wins)) / (sum(losses) / len(losses))
        kelly = p - (1 - p) / b
        return max(self.floor, min(self.cap, kelly * self.fraction))


class DrawdownBrakes:
    """Equity-curve protection tiers from the Live Improvements doc."""
    def __init__(self, halt_hours: int = 24):
        self.peak_equity = 0.0
        self.halt_hours = halt_hours
        self.halted_until = 0.0
        self.consecutive_losses = 0

    def record_trade(self, pnl: float):
        self.consecutive_losses = self.consecutive_losses + 1 if pnl < 0 else 0

    def risk_multiplier(self, equity: float) -> float:
        """Returns 0..1 multiplier on risk-per-trade; 0 = halted."""
        if time.time() < self.halted_until:
            return 0.0
        self.peak_equity = max(self.peak_equity, equity)
        if self.peak_equity <= 0:
            return 1.0
        dd = (self.peak_equity - equity) / self.peak_equity * 100

        if dd > 15:
            self.halted_until = time.time() + self.halt_hours * 3600
            log.error("DD %.1f%% > 15%% — HALTING %dh", dd, self.halt_hours)
            return 0.0
        if self.consecutive_losses >= 4:
            log.warning("%d consecutive losses — rebuild mode 0.25x",
                        self.consecutive_losses)
            return 0.25
        if dd >= 10:
            return 0.50
        if dd >= 5:
            return 0.75
        return 1.0


class PositionSizer:
    def __init__(self, atr_multiplier: float = 2.0):
        self.atr = ATR()
        self.kelly = FractionalKelly()
        self.brakes = DrawdownBrakes()
        self.atr_multiplier = atr_multiplier

    def on_trade_closed(self, pnl: float):
        self.kelly.record(pnl)
        self.brakes.record_trade(pnl)

    def size(self, equity: float, price: float) -> tuple[float, float]:
        """Returns (qty, stop_distance). qty=0 means stand down."""
        if self.atr.value is None or price <= 0 or equity <= 0:
            return 0.0, 0.0
        mult = self.brakes.risk_multiplier(equity)
        if mult == 0.0:
            return 0.0, 0.0
        risk_dollars = equity * self.kelly.risk_fraction() * mult
        stop_distance = self.atr_multiplier * self.atr.value
        qty = risk_dollars / stop_distance if stop_distance > 0 else 0.0
        return qty, stop_distance
