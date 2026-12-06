"""SQLite storage layer. All data stays local."""
from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable, Iterator

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS connections (
    id          TEXT PRIMARY KEY,
    connector   TEXT NOT NULL,
    label       TEXT NOT NULL,
    config      TEXT NOT NULL DEFAULT '{}',
    status      TEXT NOT NULL DEFAULT 'active',
    last_sync   TEXT,
    last_error  TEXT,
    created_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS accounts (
    id            TEXT PRIMARY KEY,
    connection_id TEXT NOT NULL,
    name          TEXT NOT NULL,
    institution   TEXT,
    iban          TEXT,
    currency      TEXT NOT NULL DEFAULT 'EUR',
    balance       REAL,
    updated_at    TEXT
);

CREATE TABLE IF NOT EXISTS transactions (
    id            TEXT PRIMARY KEY,
    account_id    TEXT NOT NULL,
    date          TEXT NOT NULL,
    amount        REAL NOT NULL,          -- original amount; negative = uscita, positive = entrata
    currency      TEXT NOT NULL DEFAULT 'EUR',
    amount_base   REAL,                   -- amount converted to the base currency
    description   TEXT NOT NULL DEFAULT '',
    counterparty  TEXT NOT NULL DEFAULT '',
    category      TEXT,
    category_locked INTEGER NOT NULL DEFAULT 0,
    pending       INTEGER NOT NULL DEFAULT 0,
    raw           TEXT
);
CREATE INDEX IF NOT EXISTS ix_tx_date ON transactions(date);
CREATE INDEX IF NOT EXISTS ix_tx_account ON transactions(account_id);

CREATE TABLE IF NOT EXISTS anomaly_reviews (
    tx_id       TEXT NOT NULL,
    kind        TEXT NOT NULL,
    status      TEXT NOT NULL,            -- 'ok' (legittima) | 'fraud' (contestata)
    reviewed_at TEXT NOT NULL,
    PRIMARY KEY (tx_id, kind)
);

CREATE TABLE IF NOT EXISTS fx_rates (
    currency   TEXT NOT NULL,
    base       TEXT NOT NULL,
    to_base    REAL NOT NULL,           -- base-currency units per 1 unit of `currency`
    updated_at TEXT NOT NULL,
    PRIMARY KEY (currency, base)
);

CREATE TABLE IF NOT EXISTS budgets (
    category      TEXT PRIMARY KEY,
    monthly_limit REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS goals (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    name            TEXT NOT NULL,
    kind            TEXT NOT NULL DEFAULT 'goal',   -- 'goal' | 'investment'
    target          REAL NOT NULL,
    saved           REAL NOT NULL DEFAULT 0,
    deadline        TEXT,
    priority        INTEGER NOT NULL DEFAULT 3,     -- 1 = massima
    expected_return REAL NOT NULL DEFAULT 0,        -- % annuo, per gli investimenti
    created_at      TEXT NOT NULL
);
"""


def now_iso() -> str:
    return datetime.now().replace(microsecond=0).isoformat()


class Database:
    def __init__(self, path: str | None = None):
        self.path = path or config.DB_PATH
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        # one connection shared by FastAPI's worker threads: every access goes through this lock
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(self.path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON")
        self._conn.executescript(SCHEMA)
        cols = {r[1] for r in self._conn.execute("PRAGMA table_info(transactions)")}
        if "amount_base" not in cols:  # databases created by v0.1
            self._conn.execute("ALTER TABLE transactions ADD COLUMN amount_base REAL")
            self._conn.commit()

    @contextmanager
    def tx(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            try:
                yield self._conn
                self._conn.commit()
            except Exception:
                self._conn.rollback()
                raise

    def query(self, sql: str, params: Iterable[Any] = ()) -> list[dict]:
        with self._lock:
            return [dict(r) for r in self._conn.execute(sql, tuple(params)).fetchall()]

    def one(self, sql: str, params: Iterable[Any] = ()) -> dict | None:
        with self._lock:
            row = self._conn.execute(sql, tuple(params)).fetchone()
        return dict(row) if row else None

    # ---- connections -------------------------------------------------
    def upsert_connection(self, cid: str, connector: str, label: str, cfg: dict, status: str = "active") -> None:
        with self.tx() as c:
            c.execute(
                """INSERT INTO connections(id, connector, label, config, status, created_at)
                   VALUES (?,?,?,?,?,?)
                   ON CONFLICT(id) DO UPDATE SET label=excluded.label, config=excluded.config,
                                                 status=excluded.status""",
                (cid, connector, label, json.dumps(cfg), status, now_iso()),
            )

    def connections(self) -> list[dict]:
        rows = self.query("SELECT * FROM connections ORDER BY created_at")
        for r in rows:
            r["config"] = json.loads(r["config"] or "{}")
        return rows

    def connection(self, cid: str) -> dict | None:
        r = self.one("SELECT * FROM connections WHERE id=?", (cid,))
        if r:
            r["config"] = json.loads(r["config"] or "{}")
        return r

    def mark_sync(self, cid: str, error: str | None = None) -> None:
        with self.tx() as c:
            if error:
                c.execute("UPDATE connections SET last_error=? WHERE id=?", (error, cid))
            else:
                c.execute("UPDATE connections SET last_sync=?, last_error=NULL WHERE id=?", (now_iso(), cid))

    def delete_connection(self, cid: str) -> None:
        with self.tx() as c:
            accs = [r["id"] for r in c.execute("SELECT id FROM accounts WHERE connection_id=?", (cid,))]
            for a in accs:
                c.execute("DELETE FROM transactions WHERE account_id=?", (a,))
            c.execute("DELETE FROM accounts WHERE connection_id=?", (cid,))
            c.execute("DELETE FROM connections WHERE id=?", (cid,))

    # ---- accounts & transactions --------------------------------------
    def upsert_account(self, acc: dict, connection_id: str) -> None:
        with self.tx() as c:
            c.execute(
                """INSERT INTO accounts(id, connection_id, name, institution, iban, currency, balance, updated_at)
                   VALUES (?,?,?,?,?,?,?,?)
                   ON CONFLICT(id) DO UPDATE SET name=excluded.name, institution=excluded.institution,
                       iban=excluded.iban, currency=excluded.currency,
                       balance=COALESCE(excluded.balance, accounts.balance), updated_at=excluded.updated_at""",
                (acc["id"], connection_id, acc["name"], acc.get("institution"), acc.get("iban"),
                 acc.get("currency", "EUR"), acc.get("balance"), now_iso()),
            )

    def upsert_transactions(self, txs: list[dict]) -> int:
        """Insert or refresh transactions. Keeps user-locked categories. Returns new rows count."""
        new = 0
        with self.tx() as c:
            for t in txs:
                exists = c.execute("SELECT 1 FROM transactions WHERE id=?", (t["id"],)).fetchone()
                if exists:
                    c.execute(
                        """UPDATE transactions SET date=?, amount=?, amount_base=?, currency=?, description=?,
                               counterparty=?, pending=?, raw=?,
                               category = CASE WHEN category_locked=1 THEN category ELSE ? END
                           WHERE id=?""",
                        (t["date"], t["amount"], t.get("amount_base", t["amount"]), t.get("currency", "EUR"),
                         t.get("description", ""), t.get("counterparty", ""), int(t.get("pending", False)),
                         json.dumps(t.get("raw")), t.get("category"), t["id"]),
                    )
                else:
                    new += 1
                    c.execute(
                        """INSERT INTO transactions(id, account_id, date, amount, amount_base, currency, description,
                               counterparty, category, pending, raw) VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                        (t["id"], t["account_id"], t["date"], t["amount"], t.get("amount_base", t["amount"]),
                         t.get("currency", "EUR"),
                         t.get("description", ""), t.get("counterparty", ""), t.get("category"),
                         int(t.get("pending", False)), json.dumps(t.get("raw"))),
                    )
        return new

    def accounts(self) -> list[dict]:
        return self.query("SELECT * FROM accounts ORDER BY name")

    def transactions(self, start: str | None = None, end: str | None = None, category: str | None = None,
                     search: str | None = None, limit: int | None = None) -> list[dict]:
        sql, params = "SELECT * FROM transactions WHERE 1=1", []
        if start:
            sql += " AND date >= ?"; params.append(start)
        if end:
            sql += " AND date < ?"; params.append(end)
        if category:
            sql += " AND category = ?"; params.append(category)
        if search:
            sql += " AND (description LIKE ? OR counterparty LIKE ?)"; params += [f"%{search}%"] * 2
        sql += " ORDER BY date DESC, id"
        if limit:
            sql += " LIMIT ?"; params.append(limit)
        rows = self.query(sql, params)
        base = config.BASE_CURRENCY
        for r in rows:
            r.pop("raw", None)
            # analysis always works in the base currency; the original stays available for display
            r["original_amount"], r["original_currency"] = r["amount"], r["currency"]
            r["amount"] = r["amount_base"] if r["amount_base"] is not None else r["amount"]
            r["currency"] = base
        return rows

    def recompute_base(self, fx) -> None:
        with self.tx() as c:
            for cur in [r[0] for r in c.execute("SELECT DISTINCT currency FROM transactions")]:
                c.execute("UPDATE transactions SET amount_base = ROUND(amount * ?, 2) WHERE currency=?",
                          (fx.rate(cur), cur))

    def set_category(self, tx_id: str, category: str) -> bool:
        with self.tx() as c:
            cur = c.execute("UPDATE transactions SET category=?, category_locked=1 WHERE id=?", (category, tx_id))
            return cur.rowcount > 0

    # ---- reviews, budgets, goals --------------------------------------
    def review_anomaly(self, tx_id: str, kind: str, status: str) -> None:
        with self.tx() as c:
            c.execute(
                """INSERT INTO anomaly_reviews(tx_id, kind, status, reviewed_at) VALUES (?,?,?,?)
                   ON CONFLICT(tx_id, kind) DO UPDATE SET status=excluded.status, reviewed_at=excluded.reviewed_at""",
                (tx_id, kind, status, now_iso()),
            )

    def reviews(self) -> dict[tuple[str, str], str]:
        return {(r["tx_id"], r["kind"]): r["status"] for r in self.query("SELECT * FROM anomaly_reviews")}

    def budgets(self) -> dict[str, float]:
        return {r["category"]: r["monthly_limit"] for r in self.query("SELECT * FROM budgets")}

    def set_budgets(self, budgets: dict[str, float]) -> None:
        with self.tx() as c:
            for cat, limit in budgets.items():
                if limit is None or limit <= 0:
                    c.execute("DELETE FROM budgets WHERE category=?", (cat,))
                else:
                    c.execute("INSERT INTO budgets(category, monthly_limit) VALUES (?,?) "
                              "ON CONFLICT(category) DO UPDATE SET monthly_limit=excluded.monthly_limit",
                              (cat, float(limit)))

    def goals(self) -> list[dict]:
        return self.query("SELECT * FROM goals ORDER BY priority, deadline IS NULL, deadline, id")

    def add_goal(self, g: dict) -> int:
        with self.tx() as c:
            cur = c.execute(
                """INSERT INTO goals(name, kind, target, saved, deadline, priority, expected_return, created_at)
                   VALUES (?,?,?,?,?,?,?,?)""",
                (g["name"], g.get("kind", "goal"), g["target"], g.get("saved", 0), g.get("deadline"),
                 g.get("priority", 3), g.get("expected_return", 0), now_iso()),
            )
            return cur.lastrowid

    def update_goal(self, gid: int, g: dict) -> bool:
        fields = [k for k in ("name", "kind", "target", "saved", "deadline", "priority", "expected_return") if k in g]
        if not fields:
            return False
        with self.tx() as c:
            cur = c.execute(f"UPDATE goals SET {', '.join(f'{k}=?' for k in fields)} WHERE id=?",
                            [g[k] for k in fields] + [gid])
            return cur.rowcount > 0

    def delete_goal(self, gid: int) -> bool:
        with self.tx() as c:
            return c.execute("DELETE FROM goals WHERE id=?", (gid,)).rowcount > 0
