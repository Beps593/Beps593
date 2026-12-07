"""Connector interface: every data source (bank, app, file) implements this."""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field


@dataclass
class SyncResult:
    accounts: list[dict] = field(default_factory=list)       # {id, name, institution, iban, currency, balance}
    transactions: list[dict] = field(default_factory=list)   # {id, account_id, date, amount, currency, description, counterparty, pending, raw}
    config_update: dict | None = None                        # persisted back into the connection config
    balances: dict[str, float] = field(default_factory=dict)  # currency -> latest balance found in a file
    iban: str | None = None                                   # account IBAN found in a file


class Connector:
    """Base class. `fetch` receives the stored connection config and returns fresh data."""

    name: str = "base"
    label: str = "Connettore"

    def fetch(self, config: dict) -> SyncResult:  # pragma: no cover - interface
        raise NotImplementedError


def stable_id(*parts: object) -> str:
    return hashlib.sha1("|".join(str(p) for p in parts).encode("utf-8")).hexdigest()[:20]
