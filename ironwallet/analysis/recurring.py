"""Detection of recurring payments (subscriptions, bills, rent, PAC...)."""
from __future__ import annotations

import statistics
from collections import defaultdict
from datetime import date, timedelta

from ..categorizer import merchant_key

PERIODS = [  # name, nominal days, tolerance
    ("settimanale", 7, 2),
    ("mensile", 30, 4),
    ("bimestrale", 61, 6),
    ("trimestrale", 91, 8),
    ("annuale", 365, 20),
]


def group_by_merchant(txs: list[dict]) -> dict[str, list[dict]]:
    groups: dict[str, list[dict]] = defaultdict(list)
    for t in txs:
        if t["amount"] < 0:
            groups[merchant_key(t.get("counterparty", ""), t.get("description", ""))].append(t)
    for g in groups.values():
        g.sort(key=lambda t: t["date"])
    return groups


def detect_recurring(txs: list[dict], today: date | None = None) -> list[dict]:
    today = today or date.today()
    out = []
    for key, items in group_by_merchant(txs).items():
        # collapse same-day duplicates so a double charge doesn't break the period
        by_day: dict[str, dict] = {}
        for t in items:
            by_day.setdefault(t["date"], t)
        series = list(by_day.values())
        if len(series) < 3:
            continue
        dates = [date.fromisoformat(t["date"]) for t in series]
        gaps = [(b - a).days for a, b in zip(dates, dates[1:])]
        med_gap = statistics.median(gaps)
        period = next((p for p in PERIODS if abs(med_gap - p[1]) <= p[2]), None)
        if not period:
            continue
        regular = sum(1 for g in gaps if abs(g - period[1]) <= period[2] * 2) / len(gaps)
        amounts = [-t["amount"] for t in series]
        mean = statistics.mean(amounts)
        cv = statistics.pstdev(amounts) / mean if mean else 1
        if regular < 0.7 or cv > 0.35:
            continue
        last = series[-1]
        next_date = dates[-1] + timedelta(days=period[1])
        overdue = (today - next_date).days > period[2] * 2
        per_year = 365 / period[1]
        typical = statistics.median(amounts[:-1])
        # price change only makes sense for fixed-price payments (subscriptions), not variable bills
        k = len(amounts) - 1
        while k > 0 and abs(amounts[k - 1] - amounts[-1]) < 0.01:   # skip the run already at the new price
            k -= 1
        before = amounts[:k]
        fixed_before = len(before) >= 2 and max(before) - min(before) <= 0.02 * max(before)
        previous_price = statistics.median(before) if fixed_before else None
        change = 100 * (amounts[-1] - previous_price) / previous_price if previous_price else 0.0
        out.append({
            "merchant": key,
            "label": last.get("counterparty") or last.get("description"),
            "category": last.get("category"),
            "period": period[0],
            "occurrences": len(series),
            "average": round(mean, 2),
            "last_amount": round(amounts[-1], 2),
            "typical_amount": round(typical, 2),
            "last_date": last["date"],
            "next_expected": next_date.isoformat(),
            "annual_cost": round(amounts[-1] * per_year, 2),
            "active": not overdue,
            "previous_price": round(previous_price, 2) if previous_price else None,
            "price_change_pct": round(change, 1),
            "price_change_tx": series[k]["id"] if previous_price else None,
            "tx_ids": [t["id"] for t in series],
        })
    return sorted(out, key=lambda r: -r["annual_cost"])
