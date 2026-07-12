"""
Central configuration. Defaults to TESTNET per the phased deployment strategy:
validate plumbing on Testnet -> validate strategy on Demo -> migrate to Mainnet
by flipping ENV and swapping credentials only.
"""
import os
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Endpoints:
    rest_base: str
    ws_market: str
    ws_api: str


TESTNET = Endpoints(
    rest_base="https://testnet.binance.vision/api",
    ws_market="wss://stream.testnet.binance.vision/ws",
    ws_api="wss://ws-api.testnet.binance.vision/ws-api/v3",
)

MAINNET = Endpoints(
    rest_base="https://api.binance.com/api",
    ws_market="wss://stream.binance.com:9443/ws",
    ws_api="wss://ws-api.binance.com/ws-api/v3",
)


@dataclass
class Settings:
    env: str = os.getenv("BOT_ENV", "testnet")          # "testnet" | "mainnet"
    symbol: str = os.getenv("BOT_SYMBOL", "BTCUSDT")
    api_key: str = os.getenv("BINANCE_API_KEY", "")
    # Path to Ed25519 private key PEM (never the key itself in env/config)
    ed25519_key_path: str = os.getenv("BINANCE_ED25519_KEY", "ed25519_private.pem")

    # Risk parameters (Risk Layer is the absolute authority)
    # Tuned for a small ($500) account: risk is % of equity, sized via ATR.
    account_equity_target: float = float(os.getenv("ACCOUNT_EQUITY", "500"))
    max_position_qty: float = float(os.getenv("MAX_POSITION_QTY", "0.002"))
    max_daily_drawdown_pct: float = float(os.getenv("MAX_DD_PCT", "2.0"))
    atr_stop_multiplier: float = 2.0          # stop = 2.0 * ATR
    tca_ssr_threshold: float = 1.5            # slippage/spread pause trigger
    stale_data_max_secs: float = 10.0
    circuit_breaker_halt_secs: int = 300                 # "black-hole" halt
    max_consecutive_errors: int = 5

    # Strategy (Order Book Imbalance)
    obi_depth_levels: int = 10
    obi_entry_threshold: float = 0.35                    # |imbalance| to act
    obi_exit_threshold: float = 0.10

    # Rate limiting
    weight_limit_per_min: int = 6000
    weight_soft_ceiling: float = 0.80                    # back off at 80%

    metrics_port: int = int(os.getenv("METRICS_PORT", "9100"))
    state_db_path: str = os.getenv("STATE_DB", "bot_state.db")

    endpoints: Endpoints = field(init=False)

    def __post_init__(self):
        object.__setattr__(self, "endpoints",
                           MAINNET if self.env == "mainnet" else TESTNET)


settings = Settings()
