"""
Orchestrator — wires the decoupled layers together:
  MarketDataFeed (WS) -> OBIStrategy -> RiskLayer -> BinanceRest (execution)
Run on TESTNET first:
  export BOT_ENV=testnet BINANCE_API_KEY=... BINANCE_ED25519_KEY=key.pem
  python main.py
"""
import asyncio
import logging
import time
from datetime import date

from config import settings
from core import metrics
from core.risk import RiskLayer
from core.state import StateStore
from exchange.auth import Ed25519Signer
from exchange.rest_client import BinanceRest
from exchange.ws_client import MarketDataFeed
from exchange.filters import SymbolFilters
from core.sizing import PositionSizer
from core.tca import TCAMonitor, StaleDataGuard
from strategy.obi import OBIStrategy

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(name)-6s %(levelname)-7s %(message)s")
log = logging.getLogger("main")


class TradingBot:
    def __init__(self):
        self.state = StateStore(settings.state_db_path)
        signer = None
        if settings.api_key:
            try:
                signer = Ed25519Signer(settings.ed25519_key_path)
            except FileNotFoundError:
                log.warning("Ed25519 key not found — running in OBSERVE mode")
        self.rest = BinanceRest(signer)
        self.live = signer is not None
        self.strategy = OBIStrategy()
        self.risk: RiskLayer | None = None
        self.feed = MarketDataFeed(settings.symbol, self.on_book)
        self.sizer = PositionSizer(atr_multiplier=settings.atr_stop_multiplier)
        self.tca = TCAMonitor(ssr_threshold=settings.tca_ssr_threshold)
        self.stale_guard = StaleDataGuard(settings.stale_data_max_secs)
        self.filters: SymbolFilters | None = None
        self.equity = settings.account_equity_target
        self._last_action = 0.0

    async def startup(self):
        equity = 0.0
        if self.live:
            # Crash recovery: cancel anything in flight, reconcile balances
            pending = self.state.pending_orders()
            if pending:
                log.warning("Recovered %d pending orders — cancelling all",
                            len(pending))
                await self.rest.cancel_open_orders(settings.symbol)
                for coid, _ in pending:
                    self.state.mark_order(coid, "CANCELED")
            acct = await self.rest.account()
            equity = sum(float(b["free"]) + float(b["locked"])
                         for b in acct["balances"] if b["asset"] == "USDT")
            log.info("Reconciled. USDT equity: %.2f", equity)
        self.risk = RiskLayer(self.state, starting_equity=equity)
        if equity > 0:
            self.equity = equity
        # Pull instrument precision filters — never guess rounding
        try:
            info = await self.rest.request(
                "GET", "/v3/exchangeInfo", params={"symbol": settings.symbol})
            self.filters = SymbolFilters.from_exchange_info(info["symbols"][0])
            log.info("Filters loaded: step=%s tick=%s minNotional=%s",
                     self.filters.step, self.filters.tick,
                     self.filters.min_notional)
        except Exception as e:  # noqa: BLE001
            log.warning("exchangeInfo unavailable (%s) — observe mode only", e)
            self.live = False

    async def on_book(self, book):
        metrics.heartbeat.set(time.time())
        self.stale_guard.mark_tick()
        if book.bids and book.asks:
            self.tca.record_spread(book.bids[0][0], book.asks[0][0])
            # Feed ATR from book mids as a candle proxy (replace with klines
            # stream for production-grade ATR)
            m = book.mid
            self.sizer.atr.update(m, m, m) if self.sizer.atr.value else \
                self.sizer.atr.update(book.asks[0][0], book.bids[0][0], m)
        sig = self.strategy.on_book(book)
        if not sig.side or not self.live or self.filters is None:
            return
        if self.tca.paused or self.stale_guard.stale:
            return                                      # safe state
        if time.time() - self._last_action < 5:        # simple action cooldown
            return

        # Veteran sizing: ATR risk + fractional Kelly + drawdown brakes
        qty, stop_dist = self.sizer.size(self.equity, sig.mid)
        if qty <= 0:
            return
        qty = min(qty, settings.max_position_qty)       # hard cap stays
        ok, reason, rqty, rprice = self.filters.validate(qty, sig.mid)
        if not ok:
            log.debug("Order skipped: %s", reason)
            return
        qty = float(rqty)
        if not self.risk.approve(settings.symbol, sig.side, qty):
            return
        coid = self.state.new_client_order_id(settings.symbol, sig.side,
                                              qty, sig.mid)
        try:
            with metrics.exec_latency.time():
                resp = await self.rest.new_order(
                    symbol=settings.symbol, side=sig.side, type="LIMIT",
                    timeInForce="GTC", quantity=str(rqty),
                    price=str(rprice), newClientOrderId=coid)
            self.state.mark_order(coid, resp.get("status", "NEW"))
            if resp.get("status") == "FILLED" and resp.get("fills"):
                fill_px = float(resp["fills"][0]["price"])
                self.tca.record_fill(sig.mid, fill_px, sig.side)
            metrics.orders_sent.labels(side=sig.side).inc()
            self.risk.breaker.record_success()
            self._last_action = time.time()
            log.info("Order %s %s qty=%.6f imb=%.3f -> %s",
                     sig.side, settings.symbol, qty, sig.imbalance,
                     resp.get("status"))
        except Exception as e:  # noqa: BLE001
            self.state.mark_order(coid, "FAILED")
            self.risk.breaker.record_error()
            log.error("Order failed: %s", e)

    async def run(self):
        metrics.serve(settings.metrics_port)
        log.info("ENV=%s SYMBOL=%s LIVE=%s metrics=:%d",
                 settings.env, settings.symbol, self.live,
                 settings.metrics_port)
        await self.startup()
        try:
            await self.feed.run()
        finally:
            if self.live:
                log.info("Shutdown: cancelling open orders")
                await self.rest.cancel_open_orders(settings.symbol)
            await self.rest.close()


if __name__ == "__main__":
    asyncio.run(TradingBot().run())
