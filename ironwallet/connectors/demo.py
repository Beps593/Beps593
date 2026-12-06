"""Synthetic but realistic data so the whole system can be explored without linking a bank.

Planted on purpose, so the detectors have something to find:
  * a double charge at the same merchant
  * a subscription whose price went up (Netflix)
  * a large one-off purchase from a never-seen merchant
  * micro "test" charges from an unknown foreign merchant (card testing pattern)
  * a forgotten recurring gym subscription
"""
from __future__ import annotations

import random
from datetime import date, timedelta

from .base import Connector, SyncResult, stable_id

CHECKING = "demo-conto-corrente"
CARD = "demo-carta"


def _month_starts(today: date, months: int) -> list[date]:
    out, y, m = [], today.year, today.month
    for _ in range(months):
        out.append(date(y, m, 1))
        m -= 1
        if m == 0:
            y, m = y - 1, 12
    return sorted(out)


class DemoConnector(Connector):
    name = "demo"
    label = "Dati dimostrativi"

    def __init__(self, today: date | None = None):
        self._today = today

    def fetch(self, config: dict) -> SyncResult:
        today = self._today or date.today()
        rng = random.Random(42)
        txs: list[dict] = []
        seq = 0

        def add(d: date, amount: float, desc: str, cp: str, account: str = CHECKING, currency: str = "EUR"):
            nonlocal seq
            if d > today:
                return
            seq += 1
            txs.append({
                "id": stable_id("demo", seq, d, amount, desc),
                "account_id": account, "date": d.isoformat(), "amount": round(amount, 2),
                "currency": currency, "description": desc, "counterparty": cp, "pending": False, "raw": None,
            })

        months = _month_starts(today, 7)
        for i, ms in enumerate(months):
            def day(n: int) -> date:
                return ms + timedelta(days=min(n, 27) - 1)

            add(day(27), 2650.00, "Bonifico a vostro favore - STIPENDIO", "STARK INDUSTRIES ITALIA SRL")
            add(day(2), -780.00, "Bonifico affitto appartamento", "Rossi Immobiliare")
            add(day(10), -rng.uniform(55, 95), "Addebito SDD bolletta luce e gas", "ENEL ENERGIA")
            add(day(12), -27.99, "Addebito SDD fibra", "FASTWEB SPA")
            add(day(15), -9.99, "Addebito SDD ricaricabile", "ILIAD ITALIA")
            add(day(5), -(15.99 if i >= len(months) - 2 else 12.99), "Pagamento carta NETFLIX.COM", "NETFLIX.COM", CARD)
            add(day(8), -10.99, "Pagamento carta Spotify P1A2B3", "SPOTIFY", CARD)
            add(day(3), -39.90, "Addebito SDD quota mensile", "PALESTRA FIT&IRON", CARD)
            add(day(20), -rng.uniform(42, 48), "Addebito RCA auto rata", "PRIMA ASSICURAZIONI")
            add(day(1), -250.00, "Bonifico PAC ETF mensile", "DIRECTA SIM - PAC")
            add(day(28), -2.00, "Imposta di bollo e canone conto", "BANCA")

            for _ in range(rng.randint(6, 8)):
                shop = rng.choice(["ESSELUNGA", "CONAD", "LIDL", "COOP"])
                add(day(rng.randint(1, 28)), -rng.uniform(18, 95), f"Pagamento POS {shop} {rng.randint(100, 999)}", shop, CARD)
            for _ in range(rng.randint(2, 3)):
                add(day(rng.randint(1, 28)), -rng.uniform(45, 70), "Pagamento POS ENILIVE STAZIONE", "ENILIVE", CARD)
            for _ in range(rng.randint(4, 7)):
                place = rng.choice(["PIZZERIA DA MARIO", "BAR CENTRALE", "SUSHI ZEN", "DELIVEROO", "TRATTORIA IL GHIOTTONE"])
                add(day(rng.randint(1, 28)), -rng.uniform(6, 48), f"Pagamento carta {place}", place, CARD)
            for _ in range(rng.randint(1, 3)):
                add(day(rng.randint(1, 28)), -rng.uniform(15, 80), "Pagamento carta AMAZON EU SARL", "AMAZON", CARD)
            add(day(rng.randint(1, 28)), -rng.uniform(1.5, 2.5) * 10, "Ricarica TELEPASS", "TELEPASS", CARD)
            if rng.random() < 0.5:
                add(day(rng.randint(1, 28)), -rng.uniform(12, 45), "Pagamento POS FARMACIA COMUNALE", "FARMACIA COMUNALE", CARD)
            if rng.random() < 0.4:
                add(day(rng.randint(1, 28)), -50.00, "Prelievo ATM bancomat", "PRELIEVO ATM", CARD)

        # ---- planted anomalies (recent) -------------------------------------
        last = months[-1]
        prev = months[-2]
        d = max(last + timedelta(days=min(5, today.day - 1)), last)
        add(d, -64.80, "Pagamento POS ESSELUNGA 777", "ESSELUNGA", CARD)
        add(d, -64.80, "Pagamento POS ESSELUNGA 777", "ESSELUNGA", CARD)          # double charge
        add(prev + timedelta(days=17), -1249.00, "Pagamento carta TECHNOVA ELECTRONICS", "TECHNOVA ELECTRONICS", CARD)
        t = max(last, today - timedelta(days=2))
        add(t, -0.99, "Pagamento carta XQZ*DIGITAL SERVICES LT", "XQZ DIGITAL SERVICES", CARD, "USD")
        add(t, -1.49, "Pagamento carta XQZ*DIGITAL SERVICES LT", "XQZ DIGITAL SERVICES", CARD, "USD")
        add(prev + timedelta(days=9), -310.00, "Pagamento carta RISTORANTE STELLA MARINA", "RISTORANTE STELLA MARINA", CARD)

        balance_checking = 9870.35
        balance_card = -612.40
        accounts = [
            {"id": CHECKING, "name": "Conto Corrente", "institution": "Banca Demo", "iban": "IT60X0542811101000000123456",
             "currency": "EUR", "balance": balance_checking},
            {"id": CARD, "name": "Carta di Credito", "institution": "Banca Demo", "iban": None,
             "currency": "EUR", "balance": balance_card},
        ]
        return SyncResult(accounts=accounts, transactions=txs)
