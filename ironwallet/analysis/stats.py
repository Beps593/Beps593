"""Cash-flow and spending aggregates."""
from __future__ import annotations

import calendar
from collections import defaultdict
from datetime import date

from ..categorizer import bucket_of

EXCLUDED = {"Trasferimenti"}  # internal moves are not real income/expense


def month_key(d: str | date) -> str:
    return (d if isinstance(d, str) else d.isoformat())[:7]


def month_range(month: str) -> tuple[str, str]:
    y, m = map(int, month.split("-"))
    end = date(y + (m == 12), 1 if m == 12 else m + 1, 1)
    return f"{month}-01", end.isoformat()


def prev_months(today: date, n: int, include_current: bool = True) -> list[str]:
    y, m = today.year, today.month
    out = []
    if not include_current:
        m -= 1
        if m == 0:
            y, m = y - 1, 12
    for _ in range(n):
        out.append(f"{y:04d}-{m:02d}")
        m -= 1
        if m == 0:
            y, m = y - 1, 12
    return list(reversed(out))


def is_real(t: dict) -> bool:
    return t.get("category") not in EXCLUDED


def is_saving(t: dict) -> bool:
    return bucket_of(t.get("category")) == "savings"


def cashflow(txs: list[dict], months: list[str]) -> list[dict]:
    """Income / spending / investments per month. Investments are not counted as spending."""
    agg = {m: {"month": m, "income": 0.0, "expenses": 0.0, "invested": 0.0} for m in months}
    for t in txs:
        m = month_key(t["date"])
        if m not in agg or not is_real(t):
            continue
        if t["amount"] > 0:
            agg[m]["income"] += t["amount"]
        elif is_saving(t):
            agg[m]["invested"] += -t["amount"]
        else:
            agg[m]["expenses"] += -t["amount"]
    out = []
    for m in months:
        a = agg[m]
        a["net"] = a["income"] - a["expenses"]
        a["savings_rate"] = round(100 * (a["net"] / a["income"]), 1) if a["income"] > 0 else None
        out.append({k: (round(v, 2) if isinstance(v, float) else v) for k, v in a.items()})
    return out


def by_category(txs: list[dict], month: str | None = None) -> list[dict]:
    totals: dict[str, float] = defaultdict(float)
    counts: dict[str, int] = defaultdict(int)
    for t in txs:
        if t["amount"] >= 0 or not is_real(t) or (month and month_key(t["date"]) != month):
            continue
        cat = t.get("category") or "Altro"
        totals[cat] += -t["amount"]
        counts[cat] += 1
    return sorted(({"category": c, "total": round(v, 2), "count": counts[c], "bucket": bucket_of(c)}
                   for c, v in totals.items()), key=lambda r: -r["total"])


def monthly_averages(txs: list[dict], today: date, n: int = 3) -> dict:
    """Averages over the last `n` complete months (current month excluded)."""
    months = prev_months(today, n, include_current=False)
    flows = [f for f in cashflow(txs, months) if f["income"] or f["expenses"]]
    k = len(flows) or 1
    cat_totals: dict[str, float] = defaultdict(float)
    for m in months:
        for row in by_category(txs, m):
            cat_totals[row["category"]] += row["total"]
    return {
        "months": len(flows),
        "income": round(sum(f["income"] for f in flows) / k, 2),
        "expenses": round(sum(f["expenses"] for f in flows) / k, 2),
        "invested": round(sum(f["invested"] for f in flows) / k, 2),
        "net": round(sum(f["net"] for f in flows) / k, 2),
        "by_category": {c: round(v / k, 2) for c, v in cat_totals.items()},
    }


def month_progress(today: date) -> tuple[int, int]:
    return today.day, calendar.monthrange(today.year, today.month)[1]
