"""
Live Transaction Cost Analysis + stale-data guard.

TCA: compare every fill to the signal price. If the rolling Slippage
Sensitivity Ratio (realized slippage / avg spread) exceeds threshold,
auto-pause for diagnostic review — execution quality has degraded.

StaleDataGuard: if no book update for >10s, the prices in memory no longer
exist in the market. Enter safe state: no new entries until feed recovers.
"""
import logging
import time
from collections import deque

log = logging.getLogger("tca")


class TCAMonitor:
    def __init__(self, ssr_threshold: float = 1.5, window: int = 20):
        self.ssr_threshold = ssr_threshold
        self.slippages: deque[float] = deque(maxlen=window)
        self.spreads: deque[float] = deque(maxlen=window)
        self.paused = False

    def record_spread(self, bid: float, ask: float):
        if ask > bid > 0:
            self.spreads.append(ask - bid)

    def record_fill(self, signal_price: float, fill_price: float, side: str):
        slip = (fill_price - signal_price) if side == "BUY" \
            else (signal_price - fill_price)
        self.slippages.append(max(slip, 0.0))
        self._evaluate()

    def _evaluate(self):
        if len(self.slippages) < 5 or not self.spreads:
            return
        avg_slip = sum(self.slippages) / len(self.slippages)
        avg_spread = sum(self.spreads) / len(self.spreads)
        ssr = avg_slip / avg_spread if avg_spread > 0 else 0.0
        if ssr > self.ssr_threshold and not self.paused:
            self.paused = True
            log.error("TCA PAUSE: SSR %.2f > %.2f — execution degraded; "
                      "reduce size or review routing", ssr, self.ssr_threshold)

    def resume(self):
        self.paused = False
        self.slippages.clear()


class StaleDataGuard:
    def __init__(self, max_age_secs: float = 10.0):
        self.max_age = max_age_secs
        self.last_tick = 0.0

    def mark_tick(self):
        self.last_tick = time.time()

    @property
    def stale(self) -> bool:
        if self.last_tick == 0.0:
            return True
        age = time.time() - self.last_tick
        if age > self.max_age:
            log.warning("Stale data: %.1fs since last tick — safe state", age)
            return True
        return False
