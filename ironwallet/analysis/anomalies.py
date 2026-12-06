"""Detection of "dubious" expenses.

Each detector returns findings with a severity (1 = informativa, 2 = da verificare, 3 = sospetta)
and a human explanation. Findings the user marked as legitimate are filtered out.
"""
from __future__ import annotations

import statistics
from collections import defaultdict
from datetime import date

from .. import config
from ..categorizer import merchant_key
from .recurring import PERIODS, detect_recurring

_PERIOD_DAYS = {name: days for name, days, _ in PERIODS}

SEVERITY_LABEL = {1: "informativa", 2: "da verificare", 3: "sospetta"}


def _eur(v: float) -> str:
    return config.fmt_money(v)


def _finding(t: dict, kind: str, severity: int, title: str, detail: str, related: list[str] | None = None) -> dict:
    return {
        "tx_id": t["id"], "kind": kind, "severity": severity, "severity_label": SEVERITY_LABEL[severity],
        "title": title, "detail": detail, "date": t["date"], "amount": t["amount"],
        "currency": t.get("currency") or config.BASE_CURRENCY,
        "original_amount": t.get("original_amount", t["amount"]),
        "original_currency": t.get("original_currency") or t.get("currency") or config.BASE_CURRENCY,
        "counterparty": t.get("counterparty") or t.get("description"), "category": t.get("category"),
        "related": related or [],
    }


def _expenses(txs: list[dict]) -> list[dict]:
    return sorted((t for t in txs if t["amount"] < 0 and t.get("category") != "Trasferimenti"),
                  key=lambda t: (t["date"], t["id"]))


def detect_duplicates(txs: list[dict], window_days: int = 2) -> list[dict]:
    out, by_key = [], defaultdict(list)
    for t in _expenses(txs):
        by_key[(merchant_key(t.get("counterparty", ""), t.get("description", "")), round(t["amount"], 2))].append(t)
    for items in by_key.values():
        for a, b in zip(items, items[1:]):
            gap = (date.fromisoformat(b["date"]) - date.fromisoformat(a["date"])).days
            if gap <= window_days:
                out.append(_finding(
                    b, "duplicate", 3, "Possibile addebito doppio",
                    f"Stesso importo ({_eur(-b['amount'])}) dallo stesso esercente "
                    f"{'lo stesso giorno' if gap == 0 else f'a {gap} giorni di distanza'}. "
                    "Verifica con la banca o l'esercente.", [a["id"]]))
    return out


def _recurring_ids(txs: list[dict], today: date | None = None) -> set[str]:
    return {i for r in detect_recurring(txs, today) for i in r["tx_ids"]}


def detect_outliers(txs: list[dict], min_amount: float = 40.0, threshold: float = 3.5,
                    skip_ids: set[str] | None = None) -> list[dict]:
    """Robust z-score (median/MAD) per category: flags amounts far outside your habits.

    Known recurring payments (rent, insurance, subscriptions) are excluded: they are expected, and
    their price changes are handled by detect_price_increases.
    """
    skip_ids = skip_ids if skip_ids is not None else _recurring_ids(txs)
    out, by_cat = [], defaultdict(list)
    for t in _expenses(txs):
        if t["id"] not in skip_ids:
            by_cat[t.get("category") or "Altro"].append(t)
    for cat, items in by_cat.items():
        if len(items) < 5:
            continue
        values = [-t["amount"] for t in items]
        med = statistics.median(values)
        mad = statistics.median(abs(v - med) for v in values)
        for t, v in zip(items, values):
            if v < min_amount:
                continue
            z = 0.6745 * (v - med) / mad if mad else (v / med if med else 0)
            if (mad and z > threshold) or (not mad and v > 3 * med):
                times = v / med if med else 0
                out.append(_finding(
                    t, "outlier", 2 if times < 6 else 3, f"Spesa fuori norma in {cat}",
                    f"{_eur(v)} è circa {times:.1f}× la tua spesa tipica in questa categoria ({_eur(med)})."))
    return out


def detect_new_merchants(txs: list[dict], min_amount: float = 150.0) -> list[dict]:
    """First-time payees: large amounts deserve a look, micro amounts can be card testing."""
    out, seen = [], set()
    expenses = _expenses(txs)
    history_start = expenses[0]["date"] if expenses else None
    for t in expenses:
        key = merchant_key(t.get("counterparty", ""), t.get("description", ""))
        first_time = key not in seen
        seen.add(key)
        if not first_time or t["date"] == history_start:
            continue
        v = -t["amount"]
        if v >= min_amount:
            out.append(_finding(t, "new_merchant", 2, "Importo elevato da un nuovo esercente",
                                f"Prima transazione in assoluto verso questo beneficiario: {_eur(v)}. "
                                "Riconosci l'acquisto?"))
    # micro charges from unknown merchants (card testing): all occurrences of a merchant are tiny & recent
    by_key = defaultdict(list)
    for t in expenses:
        by_key[merchant_key(t.get("counterparty", ""), t.get("description", ""))].append(t)
    for items in by_key.values():
        if all(-t["amount"] < 2.0 for t in items) and len(items) <= 4:
            for t in items:
                out.append(_finding(t, "micro_charge", 3, "Micro-addebito da esercente sconosciuto",
                                    "Piccoli addebiti di prova sono il primo segnale tipico di una carta clonata. "
                                    "Se non lo riconosci, blocca la carta.", [x["id"] for x in items if x is not t]))
    return out


def detect_foreign(txs: list[dict], base_currency: str | None = None, usual_after: int = 2) -> list[dict]:
    """Charges in a currency you rarely use. Once a currency is habitual (e.g. EUR for someone living
    near the border) it stops being flagged."""
    base = base_currency or config.BASE_CURRENCY
    out, seen = [], defaultdict(int)
    for t in _expenses(txs):
        cur = t.get("original_currency") or t.get("currency") or base
        if cur == base:
            continue
        if seen[cur] < usual_after:
            out.append(_finding(t, "foreign", 1, "Addebito in valuta estera",
                                f"Movimento di {config.fmt_money(-t.get('original_amount', t['amount']), cur)} "
                                f"(≈ {_eur(-t['amount'])}): controlla commissioni di cambio e che sia tuo."))
        seen[cur] += 1
    return out


def detect_price_increases(txs: list[dict], today: date | None = None, min_pct: float = 5.0) -> list[dict]:
    """Fixed-price recurring payments (subscriptions) whose amount went up. Variable bills are ignored."""
    by_id = {t["id"]: t for t in txs}
    out = []
    for r in detect_recurring(txs, today):
        if r["active"] and r["previous_price"] and r["price_change_pct"] >= min_pct:
            old, last = r["previous_price"], r["last_amount"]
            out.append(_finding(by_id[r["price_change_tx"]], "price_increase", 2,
                                "Aumento di prezzo di un pagamento ricorrente",
                                f"{r['label']}: da {_eur(old)} a {_eur(last)} (+{r['price_change_pct']:.0f}%). "
                                f"Su base annua sono {_eur((last - old) * 365 / _PERIOD_DAYS.get(r['period'], 30))} in più. "
                                "È un aumento che hai accettato?"))
    return out


def detect_fees(txs: list[dict]) -> list[dict]:
    """Bank fees: one finding per payee (the latest charge), with the yearly cost."""
    by_key: dict[str, list[dict]] = defaultdict(list)
    for t in _expenses(txs):
        text = f"{t.get('description', '')} {t.get('counterparty', '')}".lower()
        if t.get("category") == "Tasse & Commissioni" and any(
                k in text for k in ("commission", "canone", "spese", "bollo", "tenuta", "prezzo per", "gebühr", "fee")):
            by_key[merchant_key(t.get("counterparty", ""), t.get("description", ""))].append(t)
    out = []
    for items in by_key.values():
        last = items[-1]
        first = date.fromisoformat(items[0]["date"])
        days = max(30, (date.fromisoformat(last["date"]) - first).days + 30)
        yearly = -sum(t["amount"] for t in items) * 365 / days
        if yearly >= 10:
            out.append(_finding(last, "fee", 1, "Commissione o costo bancario",
                                f"Circa {_eur(yearly)} l'anno ({len(items)} addebiti). Valuta se puoi eliminarla "
                                "(conto o pacchetto senza canone, prelievi gratuiti, ecc.)."))
    return out


def find_anomalies(txs: list[dict], reviews: dict[tuple[str, str], str] | None = None,
                   today: date | None = None, since: str | None = None, include_reviewed: bool = False) -> list[dict]:
    """Run every detector and merge signals per transaction (the strongest one leads)."""
    reviews = reviews or {}
    review_by_tx = {tx: status for (tx, _kind), status in reviews.items()}
    recurring = _recurring_ids(txs, today)
    findings = (detect_duplicates(txs) + detect_outliers(txs, skip_ids=recurring) + detect_new_merchants(txs) +
                detect_price_increases(txs, today) + detect_foreign(txs) + detect_fees(txs))
    merged: dict[str, dict] = {}
    for f in sorted(findings, key=lambda f: -f["severity"]):   # stable: detector order breaks ties
        lead = merged.get(f["tx_id"])
        if lead is None:
            merged[f["tx_id"]] = {**f, "kinds": [f["kind"]], "signals": []}
        elif f["kind"] not in lead["kinds"]:
            lead["kinds"].append(f["kind"])
            lead["signals"].append(f["title"])
            lead["related"] = sorted(set(lead["related"]) | set(f["related"]))
    out = []
    for f in merged.values():
        status = review_by_tx.get(f["tx_id"])
        f["review"] = status
        if status == "ok" and not include_reviewed:
            continue
        if since and f["date"] < since:
            continue
        if f["signals"]:
            f["detail"] += " Altri segnali: " + "; ".join(s.lower() for s in f["signals"]) + "."
        out.append(f)
    out.sort(key=lambda f: f["date"], reverse=True)   # newest first...
    out.sort(key=lambda f: -f["severity"])            # ...within each severity (stable sort)
    return out
