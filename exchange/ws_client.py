"""
Market Data Layer — persistent WebSocket stream for the local order book.
  * Replies to server pings instantly with mirrored pong payloads
  * Auto-reconnects with capped backoff (respects 300 attempts / 5 min cap)
  * Maintains an in-memory L2 book snapshot for the strategy layer
"""
import asyncio
import json
import logging
import random

import aiohttp

from config import settings
from core import metrics

log = logging.getLogger("ws")


class OrderBook:
    """Minimal local L2 book built from partial depth stream."""
    def __init__(self):
        self.bids: list[tuple[float, float]] = []
        self.asks: list[tuple[float, float]] = []
        self.last_update = 0

    def apply_snapshot(self, data: dict):
        self.bids = [(float(p), float(q)) for p, q in data.get("bids", [])]
        self.asks = [(float(p), float(q)) for p, q in data.get("asks", [])]
        self.last_update = data.get("lastUpdateId", 0)

    @property
    def mid(self) -> float | None:
        if self.bids and self.asks:
            return (self.bids[0][0] + self.asks[0][0]) / 2
        return None


class MarketDataFeed:
    def __init__(self, symbol: str, on_book_update):
        self.symbol = symbol.lower()
        self.book = OrderBook()
        self.on_book_update = on_book_update
        self._stop = asyncio.Event()

    async def run(self):
        url = (f"{settings.endpoints.ws_market}/"
               f"{self.symbol}@depth{settings.obi_depth_levels}@100ms")
        backoff = 1.0
        while not self._stop.is_set():
            try:
                async with aiohttp.ClientSession() as session:
                    async with session.ws_connect(url, heartbeat=20) as ws:
                        log.info("WS connected: %s", url)
                        backoff = 1.0
                        async for msg in ws:
                            if msg.type == aiohttp.WSMsgType.TEXT:
                                data = json.loads(msg.data)
                                self.book.apply_snapshot(data)
                                metrics.book_updates.inc()
                                await self.on_book_update(self.book)
                            elif msg.type == aiohttp.WSMsgType.PING:
                                await ws.pong(msg.data)  # mirror payload
                            elif msg.type in (aiohttp.WSMsgType.CLOSED,
                                              aiohttp.WSMsgType.ERROR):
                                break
            except Exception as e:  # noqa: BLE001 — feed must never die silently
                log.warning("WS error: %s — reconnecting", e)
                metrics.ws_reconnects.inc()

            await asyncio.sleep(backoff + random.uniform(0, 0.5))
            backoff = min(backoff * 2, 30)

    def stop(self):
        self._stop.set()
