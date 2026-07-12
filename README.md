# Binance Algo Bot — Testnet-First Skeleton

Implementation of the architecture from *"The Architecture of Production-Ready
Algorithmic Trading Systems on Binance"*. Python orchestration layer with a
clean seam to later port the hot path to Rust.

## Architecture (decoupled layers)
```
WS Market Data ──> OBI Strategy ──> Risk Layer (authority) ──> REST Execution
       │                                  │                        │
       └── in-memory L2 book      circuit breaker (300s)    weight tracking,
                                  drawdown + position caps  backoff + jitter
                                          │
                                   SQLite WAL state (idempotent recovery)
                                          │
                                   Prometheus /metrics (RED method)
```

## Setup
```bash
pip install aiohttp cryptography prometheus_client

# Generate an Ed25519 keypair; register the PUBLIC key in the Binance API UI
openssl genpkey -algorithm ed25519 -out ed25519_private.pem
openssl pkey -in ed25519_private.pem -pubout -out ed25519_public.pem

export BOT_ENV=testnet
export BINANCE_API_KEY=<testnet key>          # from testnet.binance.vision (GitHub login)
export BINANCE_ED25519_KEY=ed25519_private.pem
python main.py
```
No API key? It runs in **observe mode** — streams the book, computes
signals, and reports metrics without sending orders.

## Phased deployment (per the doc)
1. **Testnet** — validate plumbing: order formatting, error paths, reconnects.
   Note: Testnet resets monthly; its prices are NOT real market conditions.
2. **Demo Trading** — validate strategy PnL against real market data.
3. **Mainnet** — `BOT_ENV=mainnet`, production Ed25519 key bound to your
   server's static whitelisted IP, minimal size first to measure slippage.

## What's intentionally NOT here yet (next milestones)
- FIX order entry + Drop Copy risk mirror (Rust/C++ port of the hot path)
- SBE codecs generated from `spot_prod_latest.xml`
- QuestDB tick ingestion for L2 history + ASOF JOIN slippage analysis
- FreqAI / LSTM / DRL signal models; on-chain whale-flow telemetry
- User data stream (listenKey) for real-time fill tracking — currently fills
  are reconciled via REST; wire this in before sizing up

⚠️ Trading involves substantial risk of loss. This is engineering scaffolding,
not financial advice — validate extensively on Testnet/Demo before any capital.

## v2 — The Veteran's Risk Framework ($500 account)

New modules encoding the Knowledge Base + Live Improvements docs:

| Module | Rule encoded |
|---|---|
| `core/sizing.py` | ATR-based sizing (constant $ risk), Half-Kelly capped at 1%/trade with 0.25% cold-start, drawdown brakes (5%→-25%, 10%→-50%, >15%→24h halt, 4 losers→0.25x rebuild) |
| `exchange/filters.py` | stepSize/tickSize/minNotional pulled from /exchangeInfo; Decimal rounding — no more silently dead orders |
| `core/tca.py` | Live TCA: pauses trading if slippage/spread ratio > 1.5; stale-data guard halts entries if feed silent >10s |

### $500 account reality check
- Risk per trade starts at 0.25% = **$1.25**. Binance min notional is ~$5,
  so many signals will be skipped until the Kelly model warms up. That is
  correct behavior, not a bug — small accounts survive by trading less.
- ATR currently proxies from book mids; switch to the 1m kline stream
  before demo trading for accurate volatility measurement.
