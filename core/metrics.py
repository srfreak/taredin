"""
Telemetry — RED-method service metrics exposed on /metrics for Prometheus.
Falls back to no-op stubs if prometheus_client isn't installed, so the bot
never fails to start because of observability.
"""
try:
    from prometheus_client import Counter, Gauge, Summary, start_http_server

    api_weight = Gauge("bot_api_weight_1m", "Used REST weight (1m window)")
    api_bans = Counter("bot_api_bans_total", "HTTP 418 auto-bans")
    ws_reconnects = Counter("bot_ws_reconnects_total", "WebSocket reconnects")
    book_updates = Counter("bot_book_updates_total", "Order book updates")
    orders_sent = Counter("bot_orders_total", "Orders sent", ["side"])
    circuit_trips = Counter("bot_circuit_trips_total", "Circuit breaker trips")
    exec_latency = Summary("bot_exec_latency_seconds", "Order round-trip latency")
    heartbeat = Gauge("bot_heartbeat_ts", "Last loop heartbeat (unix ts)")

    def serve(port: int):
        start_http_server(port)

except ImportError:  # pragma: no cover
    class _Noop:
        def inc(self, *a, **k): pass
        def set(self, *a, **k): pass
        def observe(self, *a, **k): pass
        def labels(self, *a, **k): return self
        def time(self):
            import contextlib
            return contextlib.nullcontext()

    api_weight = api_bans = ws_reconnects = book_updates = _Noop()
    orders_sent = circuit_trips = exec_latency = heartbeat = _Noop()

    def serve(port: int):
        pass
