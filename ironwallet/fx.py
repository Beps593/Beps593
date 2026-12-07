"""Currency conversion to the base currency.

Rates come from the ECB via api.frankfurter.app (only currency codes are sent), cached in the
local database. Manual overrides: IRONWALLET_FX_<CUR>=<base units per 1 CUR>.
If nothing is reachable, approximate fallback rates are used and flagged as such.
"""
from __future__ import annotations

import os

import httpx

from . import config
from .db import Database, now_iso

# Approximate units per 1 EUR, used only when no fresh rate is available.
_FALLBACK_PER_EUR = {"EUR": 1.0, "CHF": 0.93, "USD": 1.10, "GBP": 0.85, "JPY": 165.0, "SEK": 11.2,
                     "NOK": 11.6, "DKK": 7.46, "PLN": 4.3, "CZK": 25.0, "HUF": 395.0, "CAD": 1.5, "AUD": 1.65}

API = "https://api.frankfurter.app/latest"


class FX:
    def __init__(self, db: Database, base: str | None = None):
        self.db = db
        self.base = (base or config.BASE_CURRENCY).upper()

    def _override(self, cur: str) -> float | None:
        v = os.environ.get(f"IRONWALLET_FX_{cur}")
        try:
            return float(v) if v else None
        except ValueError:
            return None

    def rate(self, cur: str | None) -> float:
        """Base-currency units for 1 unit of `cur`."""
        cur = (cur or self.base).upper()
        if cur == self.base:
            return 1.0
        manual = self._override(cur)
        if manual:
            return manual
        row = self.db.one("SELECT to_base FROM fx_rates WHERE currency=? AND base=?", (cur, self.base))
        if row:
            return row["to_base"]
        if cur in _FALLBACK_PER_EUR and self.base in _FALLBACK_PER_EUR:
            return _FALLBACK_PER_EUR[self.base] / _FALLBACK_PER_EUR[cur]
        return 1.0

    def convert(self, amount: float, cur: str | None) -> float:
        return round(amount * self.rate(cur), 2)

    def refresh(self, client: httpx.Client | None = None) -> dict:
        """Download latest ECB rates. Never raises: returns a status dict."""
        if client is None and os.environ.get("IRONWALLET_OFFLINE") == "1":
            return {"ok": False, "error": "modalità offline (IRONWALLET_OFFLINE=1)"}
        try:
            c = client or httpx.Client(timeout=10)
            r = c.get(API, params={"from": self.base})
            r.raise_for_status()
            rates = r.json()["rates"]
        except Exception as e:  # offline, blocked, API change...
            return {"ok": False, "error": str(e)}
        with self.db.tx() as conn:
            for cur, per_base in rates.items():
                if per_base:
                    conn.execute(
                        "INSERT INTO fx_rates(currency, base, to_base, updated_at) VALUES (?,?,?,?) "
                        "ON CONFLICT(currency, base) DO UPDATE SET to_base=excluded.to_base, updated_at=excluded.updated_at",
                        (cur.upper(), self.base, 1 / per_base, now_iso()))
        self.db.recompute_base(self)
        return {"ok": True, "count": len(rates)}

    def status(self) -> dict:
        rows = self.db.query("SELECT currency, to_base, updated_at FROM fx_rates WHERE base=?", (self.base,))
        return {"base": self.base, "source": "BCE" if rows else "valori approssimativi",
                "updated_at": max((r["updated_at"] for r in rows), default=None)}
