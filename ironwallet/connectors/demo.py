"""Synthetic but realistic data so the whole system can be explored without linking a bank.

Scenario: a private account in CHF (PostFinance-style) plus a multi-currency card (Revolut-style).

Planted on purpose, so the detectors have something to find:
  * a double charge at the same merchant
  * a subscription whose price went up (Netflix)
  * a large one-off purchase from a never-seen merchant
  * micro "test" charges in USD from an unknown merchant (card testing pattern)
  * an expensive dinner far above the usual restaurant spending
"""
from __future__ import annotations

import random
from datetime import date, timedelta

from .base import Connector, SyncResult, stable_id

CHECKING = "demo-conto-privato"
CARD = "demo-carta-multivaluta"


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

        def add(d: date, amount: float, desc: str, cp: str, account: str = CHECKING, currency: str = "CHF"):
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

            add(day(25), 6200.00, "Accredito stipendio", "STARK INDUSTRIES SA")
            add(day(1), -1650.00, "Ordine permanente pigione", "Immobiliare Lago SA")
            add(day(5), -412.30, "Addebito diretto premio cassa malati", "CSS ASSICURAZIONE")
            add(day(10), -rng.uniform(70, 120), "Ordine e-banking fattura elettricità", "AIL SA")
            add(day(12), -59.90, "Addebito diretto abbonamento", "SWISSCOM (SVIZZERA) SA")
            add(day(14), -27.80, "Fattura canone radio-TV", "SERAFE AG")
            add(day(3), -(15.90 if i >= len(months) - 2 else 13.90), "Pagamento carta NETFLIX.COM", "NETFLIX.COM", CARD)
            add(day(8), -13.95, "Pagamento carta Spotify", "SPOTIFY", CARD)
            add(day(4), -89.00, "Addebito quota mensile", "FITNESSPARK", CARD)
            add(day(20), -78.50, "Addebito premio RC auto", "SMILE.DIRECT ASSICURAZIONI")
            add(day(2), -588.00, "Versamento pilastro 3a", "VIAC 3A")
            add(day(2), -300.00, "Ordine permanente ETF", "SWISSQUOTE - PAC")
            add(day(28), -5.00, "Prezzo per la tenuta del conto", "POSTFINANCE")

            for _ in range(rng.randint(7, 9)):
                shop = rng.choice(["MIGROS", "COOP", "DENNER", "LIDL SCHWEIZ"])
                add(day(rng.randint(1, 28)), -rng.uniform(25, 140), f"TWINT *{shop} LUGANO", shop, CARD)
            for _ in range(rng.randint(2, 3)):
                add(day(rng.randint(1, 28)), -rng.uniform(70, 95), "Acquisto/servizio SOCAR STAZIONE", "SOCAR", CARD)
            for _ in range(rng.randint(5, 8)):
                place = rng.choice(["GROTTO DEL MULINO", "BAR CENTRALE", "SUSHI ZEN", "SMOOD", "PIZZERIA DA MARIO"])
                add(day(rng.randint(1, 28)), -rng.uniform(9, 65), f"Pagamento carta {place}", place, CARD)
            for _ in range(rng.randint(1, 3)):
                add(day(rng.randint(1, 28)), -rng.uniform(25, 140), "Pagamento carta GALAXUS.CH", "GALAXUS", CARD)
            add(day(rng.randint(1, 28)), -rng.uniform(20, 60), "SBB Mobile biglietto", "SBB CFF FFS", CARD)
            if rng.random() < 0.5:
                add(day(rng.randint(1, 28)), -rng.uniform(15, 50), "Pagamento carta AMAVITA FARMACIA", "AMAVITA", CARD)
            if rng.random() < 0.4:
                add(day(rng.randint(1, 28)), -100.00, "Prelevamento Postomat", "POSTOMAT", CARD)
            if i % 2 == 0:   # a weekend in Italy, paid in EUR
                d0 = day(rng.randint(10, 20))
                add(d0, -rng.uniform(40, 90), "Pagamento carta ESSELUNGA COMO", "ESSELUNGA", CARD, "EUR")
                add(d0, -rng.uniform(30, 70), "Pagamento carta TRATTORIA IL LAGO", "TRATTORIA IL LAGO", CARD, "EUR")

        # ---- planted anomalies (recent) -------------------------------------
        last, prev = months[-1], months[-2]
        d = last + timedelta(days=max(0, min(5, today.day - 1)))
        add(d, -86.40, "TWINT *MIGROS LUGANO", "MIGROS", CARD)
        add(d, -86.40, "TWINT *MIGROS LUGANO", "MIGROS", CARD)                     # double charge
        add(prev + timedelta(days=17), -1890.00, "Pagamento carta TECHNOVA ELECTRONICS", "TECHNOVA ELECTRONICS", CARD)
        t = max(last, today - timedelta(days=2))
        add(t, -0.99, "Pagamento carta XQZ*DIGITAL SERVICES LT", "XQZ DIGITAL SERVICES", CARD, "USD")
        add(t, -1.49, "Pagamento carta XQZ*DIGITAL SERVICES LT", "XQZ DIGITAL SERVICES", CARD, "USD")
        add(prev + timedelta(days=9), -480.00, "Pagamento carta RISTORANTE STELLA ALPINA", "RISTORANTE STELLA ALPINA", CARD)

        accounts = [
            {"id": CHECKING, "name": "Conto privato", "institution": "Banca Demo", "iban": "CH9300762011623852957",
             "currency": "CHF", "balance": 18450.35},
            {"id": CARD, "name": "Carta multivaluta", "institution": "Banca Demo", "iban": None,
             "currency": "CHF", "balance": 1240.60},
        ]
        return SyncResult(accounts=accounts, transactions=txs)
