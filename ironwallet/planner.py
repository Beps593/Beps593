"""Budgets, goals and investment planning.

Disclaimer: projections are simulations, not financial advice.
"""
from __future__ import annotations

import math
from datetime import date

from .analysis.stats import by_category, monthly_averages, month_progress
from .categorizer import CATEGORIES, bucket_of

INFLATION = 2.0  # % annual, used for "real" values
SCENARIOS = {"prudente": 2.0, "bilanciato": 5.0, "dinamico": 7.5}


def _months_between(start: date, end: date) -> int:
    return max(0, (end.year - start.year) * 12 + end.month - start.month)


# ---- budgets ----------------------------------------------------------
def suggest_budgets(txs: list[dict], today: date) -> dict:
    """50/30/20: needs keep their history, wants are trimmed so savings reach ~20% of income."""
    avg = monthly_averages(txs, today, 3)
    income = avg["income"]
    hist = avg["by_category"]
    needs = {c: v for c, v in hist.items() if bucket_of(c) == "needs"}
    wants = {c: v for c, v in hist.items() if bucket_of(c) == "wants"}
    target_savings = 0.20 * income
    wants_room = max(0.0, income - sum(needs.values()) - target_savings)
    wants_total = sum(wants.values())
    scale = min(1.0, wants_room / wants_total) if wants_total else 1.0
    suggestions = {}
    for c, v in needs.items():
        suggestions[c] = math.ceil(v * 1.05 / 5) * 5          # small cushion
    for c, v in wants.items():
        suggestions[c] = max(5, math.floor(v * scale / 5) * 5)
    return {
        "income": income,
        "rule": {"needs": round(0.5 * income, 2), "wants": round(0.3 * income, 2), "savings": round(target_savings, 2)},
        "current": {"needs": round(sum(needs.values()), 2), "wants": round(wants_total, 2),
                    "savings": round(income - sum(needs.values()) - wants_total, 2)},
        "wants_scale": round(scale, 2),
        "budgets": suggestions,
        "history": hist,
    }


def project_category(spent: float, hist_avg: float | None, day: int, days: int) -> float:
    """End-of-month estimate that handles both steady spending (groceries) and lump sums (rent).

    Remaining spend is the smaller of "history pace for the days left" and "what's left of the
    usual monthly total", so a rent already paid is not projected again.
    """
    remaining_frac = (days - day) / days
    if not hist_avg:
        return spent / day * days if day else spent
    return spent + min(hist_avg * remaining_frac, max(0.0, hist_avg - spent))


def forecast_month(txs: list[dict], today: date) -> dict:
    month = today.strftime("%Y-%m")
    spent = {r["category"]: r["total"] for r in by_category(txs, month) if bucket_of(r["category"]) != "savings"}
    hist = monthly_averages(txs, today, 3)["by_category"]
    day, days = month_progress(today)
    total = sum(project_category(spent.get(c, 0.0), hist.get(c), day, days)
                for c in set(spent) | {c for c in hist if bucket_of(c) != "savings"})
    return {"spent": round(sum(spent.values()), 2), "projected": round(total, 2)}


def budget_status(txs: list[dict], budgets: dict[str, float], today: date) -> list[dict]:
    month = today.strftime("%Y-%m")
    spent = {r["category"]: r["total"] for r in by_category(txs, month)}
    hist = monthly_averages(txs, today, 3)["by_category"]
    day, days = month_progress(today)
    out = []
    for cat in sorted(budgets):
        limit = budgets[cat]
        s = spent.get(cat, 0.0)
        projected = project_category(s, hist.get(cat), day, days)
        pct = 100 * s / limit if limit else 0
        if s > limit:
            status = "superato"
        elif projected > limit * 1.05:
            status = "a rischio"
        else:
            status = "ok"
        out.append({"category": cat, "limit": limit, "spent": round(s, 2), "remaining": round(limit - s, 2),
                    "pct": round(pct, 1), "projected": round(projected, 2), "status": status})
    return sorted(out, key=lambda r: -r["pct"])


# ---- goals -------------------------------------------------------------
def plan_goals(goals: list[dict], txs: list[dict], today: date, safety_margin: float = 0.10) -> dict:
    """Split the average monthly surplus among goals by priority, then by deadline."""
    avg = monthly_averages(txs, today, 3)
    surplus = avg["net"]                                    # income - spending (investments already excluded)
    available = max(0.0, surplus * (1 - safety_margin))
    remaining = available
    plans = []
    for g in goals:                                         # already sorted by priority/deadline
        missing = max(0.0, g["target"] - g["saved"])
        months_left = None
        required = None
        if g.get("deadline"):
            months_left = max(1, _months_between(today, date.fromisoformat(g["deadline"])))
            r = (g.get("expected_return") or 0) / 100 / 12
            if r > 0:   # contribution needed with compound growth on saved + contributions
                fv_saved = g["saved"] * (1 + r) ** months_left
                need = max(0.0, g["target"] - fv_saved)
                required = need * r / ((1 + r) ** months_left - 1)
            else:
                required = missing / months_left
        want = required if required is not None else missing / 12
        alloc = min(remaining, want) if missing > 0 else 0.0
        remaining -= alloc
        eta = None
        if missing <= 0:
            eta = today.isoformat()
        elif alloc > 0:
            m = math.ceil(missing / alloc)
            y, mo = divmod(today.month - 1 + m, 12)
            eta = date(today.year + y, mo + 1, 1).isoformat()
        feasible = missing <= 0 or (required is not None and alloc + 0.01 >= required) or (required is None and alloc > 0)
        plans.append({
            **g, "missing": round(missing, 2), "months_left": months_left,
            "required_monthly": round(required, 2) if required is not None else None,
            "allocated_monthly": round(alloc, 2), "eta": eta, "feasible": feasible,
            "progress_pct": round(100 * min(1.0, g["saved"] / g["target"]), 1) if g["target"] else 100.0,
        })
    emergency_target = round(avg["expenses"] * 6, 2)
    return {
        "monthly_surplus": round(surplus, 2), "available": round(available, 2),
        "unallocated": round(remaining, 2), "safety_margin_pct": safety_margin * 100,
        "emergency_fund": {"min": round(avg["expenses"] * 3, 2), "target": emergency_target},
        "goals": plans,
    }


# ---- investments --------------------------------------------------------
def project_investment(monthly: float, years: int, annual_return: float, initial: float = 0.0) -> dict:
    """Monthly-compounded PAC projection with nominal and inflation-adjusted values."""
    r = annual_return / 100 / 12
    infl = INFLATION / 100 / 12
    value, contributed = initial, initial
    series = [{"year": 0, "value": round(value, 2), "contributed": round(contributed, 2), "real": round(value, 2)}]
    for month in range(1, years * 12 + 1):
        value = value * (1 + r) + monthly
        contributed += monthly
        if month % 12 == 0:
            real = value / (1 + infl) ** month
            series.append({"year": month // 12, "value": round(value, 2),
                           "contributed": round(contributed, 2), "real": round(real, 2)})
    return {
        "monthly": monthly, "years": years, "annual_return": annual_return, "initial": initial,
        "final_value": series[-1]["value"], "contributed": series[-1]["contributed"],
        "gain": round(series[-1]["value"] - series[-1]["contributed"], 2),
        "final_real": series[-1]["real"], "series": series,
        "disclaimer": "Simulazione a rendimento costante: non è consulenza finanziaria e i rendimenti passati "
                      "non garantiscono quelli futuri.",
    }


def scenarios(monthly: float, years: int, initial: float = 0.0) -> dict:
    return {name: project_investment(monthly, years, rate, initial) for name, rate in SCENARIOS.items()}


# ---- affordability -------------------------------------------------------
def affordability(amount: float, txs: list[dict], goals: list[dict], balance: float, today: date) -> dict:
    avg = monthly_averages(txs, today, 3)
    plan = plan_goals(goals, txs, today)
    emergency = plan["emergency_fund"]["min"]
    free_cash = balance - emergency
    verdict = "sì" if amount <= plan["unallocated"] else ("con riserva" if amount <= free_cash else "no")
    months_delay = math.ceil(amount / plan["available"]) if plan["available"] > 0 else None
    return {
        "amount": amount, "verdict": verdict, "balance": round(balance, 2), "emergency_reserve": emergency,
        "free_cash": round(free_cash, 2), "unallocated_monthly": plan["unallocated"],
        "goal_delay_months": months_delay if verdict != "sì" else 0, "avg_monthly_net": avg["net"],
    }


CATEGORY_BUCKETS = {c: b for c, (b, _) in CATEGORIES.items()}
