"""
REST layer — used ONLY for non-latency-sensitive ops (reconciliation, config,
exchange info). Implements:
  * X-MBX-USED-WEIGHT-1M tracking with a soft ceiling
  * exponential backoff with randomized jitter (thundering-herd avoidance)
  * explicit handling of HTTP 429 (rate limited) and 418 (auto-banned)
"""
import asyncio
import logging
import random
import time

import aiohttp

from config import settings
from core import metrics

log = logging.getLogger("rest")


class BinanceRest:
    def __init__(self, signer=None):
        self.base = settings.endpoints.rest_base
        self.signer = signer
        self.used_weight = 0
        self._session: aiohttp.ClientSession | None = None
        self._banned_until = 0.0

    async def _ensure_session(self):
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(
                headers={"X-MBX-APIKEY": settings.api_key})
        return self._session

    def _capacity_ok(self) -> bool:
        return self.used_weight < settings.weight_limit_per_min * settings.weight_soft_ceiling

    async def request(self, method: str, path: str, params: dict | None = None,
                      signed: bool = False, max_retries: int = 5):
        if time.time() < self._banned_until:
            raise RuntimeError("REST client in ban cooldown; request refused")

        params = params or {}
        if signed:
            if not self.signer:
                raise RuntimeError("Signed request requires an Ed25519 signer")
            params = self.signer.sign_params(params)

        session = await self._ensure_session()
        delay = 0.5
        for attempt in range(max_retries):
            if not self._capacity_ok():
                # Soft ceiling reached: wait out the minute window
                await asyncio.sleep(5 + random.uniform(0, 2))

            async with session.request(method, f"{self.base}{path}",
                                       params=params) as resp:
                w = resp.headers.get("X-MBX-USED-WEIGHT-1M")
                if w:
                    self.used_weight = int(w)
                    metrics.api_weight.set(self.used_weight)

                if resp.status == 418:
                    retry_after = int(resp.headers.get("Retry-After", "120"))
                    self._banned_until = time.time() + retry_after
                    metrics.api_bans.inc()
                    log.error("HTTP 418 auto-ban for %ss", retry_after)
                    raise RuntimeError("Auto-banned by exchange")

                if resp.status == 429:
                    retry_after = int(resp.headers.get("Retry-After", "5"))
                    jitter = random.uniform(0, delay)
                    log.warning("429 rate limited; sleeping %.1fs",
                                retry_after + jitter)
                    await asyncio.sleep(retry_after + jitter)
                    delay = min(delay * 2, 60)
                    continue

                if resp.status >= 500:
                    await asyncio.sleep(delay + random.uniform(0, delay))
                    delay = min(delay * 2, 60)
                    continue

                data = await resp.json()
                if resp.status >= 400:
                    raise RuntimeError(f"API error {resp.status}: {data}")
                return data

        raise RuntimeError(f"{method} {path} failed after {max_retries} retries")

    # Convenience wrappers -------------------------------------------------
    async def account(self):
        return await self.request("GET", "/v3/account", signed=True)

    async def new_order(self, **kwargs):
        """Place an order; caller must already have Risk Layer approval."""
        return await self.request("POST", "/v3/order", params=kwargs, signed=True)

    async def cancel_open_orders(self, symbol: str):
        return await self.request("DELETE", "/v3/openOrders",
                                  params={"symbol": symbol}, signed=True)

    async def close(self):
        if self._session and not self._session.closed:
            await self._session.close()
