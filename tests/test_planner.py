import pytest

from ironwallet import planner

from .conftest import TODAY


def test_projection_matches_annuity_formula():
    p = planner.project_investment(100, 10, 6.0)
    r = 0.06 / 12
    expected = 100 * ((1 + r) ** 120 - 1) / r
    assert p["final_value"] == pytest.approx(expected, rel=1e-6)
    assert p["contributed"] == 12000
    assert p["final_real"] < p["final_value"]


def test_zero_return_is_just_contributions():
    assert planner.project_investment(50, 2, 0, initial=100)["final_value"] == 1300


def test_goal_allocation_respects_priority(wallet):
    wallet.db.add_goal({"name": "Fondo emergenza", "target": 6000, "saved": 1000, "deadline": "2027-12-01", "priority": 1})
    wallet.db.add_goal({"name": "Viaggio", "target": 3000, "saved": 0, "deadline": "2027-06-01", "priority": 2})
    plan = wallet.goals_plan()
    first, second = plan["goals"]
    assert first["name"] == "Fondo emergenza"
    assert first["allocated_monthly"] == pytest.approx(min(plan["available"], first["required_monthly"]), abs=0.01)
    assert first["allocated_monthly"] + second["allocated_monthly"] <= plan["available"] + 0.01


def test_budget_projection_does_not_double_count_lump_sums():
    # rent already paid on the 2nd: projection must not extrapolate it linearly
    assert planner.project_category(780, 780, day=6, days=31) == 780
    # steady spending: remaining = min(pace for the days left, what is left of the usual total)
    assert planner.project_category(60, 300, day=6, days=31) == pytest.approx(300)
    assert planner.project_category(200, 300, day=6, days=31) == pytest.approx(300)
    assert planner.project_category(20, 300, day=6, days=31) == pytest.approx(20 + 300 * 25 / 31)
    # no history: linear extrapolation
    assert planner.project_category(62, None, day=6, days=31) == pytest.approx(62 / 6 * 31)


def test_suggest_budgets_targets_twenty_percent(wallet):
    s = planner.suggest_budgets(wallet.all_transactions(), TODAY)
    assert s["rule"]["savings"] == pytest.approx(0.2 * s["income"], abs=0.01)
    assert all(v > 0 for v in s["budgets"].values())


def test_affordability(wallet):
    small = planner.affordability(50, wallet.all_transactions(), [], wallet.total_balance(), TODAY)
    huge = planner.affordability(50000, wallet.all_transactions(), [], wallet.total_balance(), TODAY)
    assert small["verdict"] == "sì" and huge["verdict"] == "no"
