"""
Local state store — SQLite in Write-Ahead Logging mode.
Persists open positions, in-flight client order IDs, and realized PnL so the
bot recovers idempotently after a crash without duplicating orders.
"""
import sqlite3
import time
import uuid


class StateStore:
    def __init__(self, path: str):
        self.conn = sqlite3.connect(path)
        self.conn.execute("PRAGMA journal_mode=WAL;")
        self.conn.execute("PRAGMA synchronous=NORMAL;")
        self._init_schema()

    def _init_schema(self):
        self.conn.executescript("""
        CREATE TABLE IF NOT EXISTS positions (
            symbol TEXT PRIMARY KEY,
            qty REAL NOT NULL DEFAULT 0,
            avg_price REAL NOT NULL DEFAULT 0,
            updated_at REAL NOT NULL
        );
        CREATE TABLE IF NOT EXISTS orders (
            client_order_id TEXT PRIMARY KEY,
            symbol TEXT, side TEXT, qty REAL, price REAL,
            status TEXT NOT NULL DEFAULT 'NEW',
            created_at REAL NOT NULL
        );
        CREATE TABLE IF NOT EXISTS pnl (
            day TEXT PRIMARY KEY,
            realized REAL NOT NULL DEFAULT 0
        );
        """)
        self.conn.commit()

    # Orders ---------------------------------------------------------------
    def new_client_order_id(self, symbol, side, qty, price) -> str:
        coid = f"bot-{uuid.uuid4().hex[:20]}"
        self.conn.execute(
            "INSERT INTO orders VALUES (?,?,?,?,?,'NEW',?)",
            (coid, symbol, side, qty, price, time.time()))
        self.conn.commit()
        return coid

    def mark_order(self, coid: str, status: str):
        self.conn.execute("UPDATE orders SET status=? WHERE client_order_id=?",
                          (status, coid))
        self.conn.commit()

    def pending_orders(self):
        cur = self.conn.execute(
            "SELECT client_order_id, symbol FROM orders "
            "WHERE status IN ('NEW','PARTIALLY_FILLED')")
        return cur.fetchall()

    # Position / PnL ---------------------------------------------------------
    def position(self, symbol: str) -> tuple[float, float]:
        cur = self.conn.execute(
            "SELECT qty, avg_price FROM positions WHERE symbol=?", (symbol,))
        row = cur.fetchone()
        return (row[0], row[1]) if row else (0.0, 0.0)

    def set_position(self, symbol: str, qty: float, avg_price: float):
        self.conn.execute(
            "INSERT INTO positions VALUES (?,?,?,?) "
            "ON CONFLICT(symbol) DO UPDATE SET qty=?, avg_price=?, updated_at=?",
            (symbol, qty, avg_price, time.time(), qty, avg_price, time.time()))
        self.conn.commit()

    def add_realized_pnl(self, day: str, amount: float):
        self.conn.execute(
            "INSERT INTO pnl VALUES (?,?) "
            "ON CONFLICT(day) DO UPDATE SET realized = realized + ?",
            (day, amount, amount))
        self.conn.commit()

    def realized_pnl(self, day: str) -> float:
        cur = self.conn.execute("SELECT realized FROM pnl WHERE day=?", (day,))
        row = cur.fetchone()
        return row[0] if row else 0.0
