"""
Risk & Execution gatekeeper — the absolute authority. Every order intent must
pass through approve(). Failures and anomalies feed the circuit breaker, which
enforces a 300s "black-hole" halt blocking ALL outbound payloads.
"""
import logging
import time
from datetime import date

from config import settings
from core import metrics

log = logging.getLogger("risk")


class CircuitBreaker:
    def __init__(self):
        self.error_streak = 0
        self.halted_until = 0.0

    def record_error(self):
        self.error_streak += 1
        if self.error_streak >= settings.max_consecutive_errors:
            self.trip("consecutive error threshold")

    def record_success(self):
        self.error_streak = 0

    def trip(self, reason: str):
        self.halted_until = time.time() + settings.circuit_breaker_halt_secs
        self.error_streak = 0
        metrics.circuit_trips.inc()
        log.error("CIRCUIT BREAKER TRIPPED (%s) — halting %ss",
                  reason, settings.circuit_breaker_halt_secs)

    @property
    def open(self) -> bool:
        return time.time() < self.halted_until


class RiskLayer:
    def __init__(self, state, starting_equity: float):
        self.state = state
        self.breaker = CircuitBreaker()
        self.starting_equity = starting_equity

    def approve(self, symbol: str, side: str, qty: float) -> bool:
        if self.breaker.open:
            log.warning("Order rejected: circuit breaker open")
            return False

        # Positional limit
        pos_qty, _ = self.state.position(symbol)
        projected = pos_qty + qty if side == "BUY" else pos_qty - qty
        if abs(projected) > settings.max_position_qty:
            log.warning("Order rejected: position limit (%.6f)", projected)
            return False

        # Daily drawdown limit
        realized = self.state.realized_pnl(date.today().isoformat())
        if self.starting_equity > 0:
            dd_pct = -realized / self.starting_equity * 100
            if dd_pct >= settings.max_daily_drawdown_pct:
                self.breaker.trip(f"daily drawdown {dd_pct:.2f}%")
                return False

        return True
