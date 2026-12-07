from datetime import date

from ironwallet.analysis.anomalies import find_anomalies
from ironwallet.analysis.recurring import detect_recurring

from .conftest import TODAY


def _tx(i, d, amount, cp, cat="Altro", cur="CHF"):
    return {"id": f"t{i}", "date": d, "amount": amount, "counterparty": cp, "description": "", "category": cat,
            "currency": cur}


def test_demo_planted_anomalies_are_found(wallet):
    found = wallet.anomalies()
    by_kind = {}
    for f in found:
        for k in f["kinds"]:
            by_kind.setdefault(k, []).append(f["counterparty"])
    assert by_kind["duplicate"] == ["MIGROS"]
    assert "XQZ DIGITAL SERVICES" in by_kind["micro_charge"]
    assert "XQZ DIGITAL SERVICES" in by_kind["foreign"]
    assert "TECHNOVA ELECTRONICS" in by_kind["new_merchant"]
    assert by_kind["outlier"] == ["RISTORANTE STELLA ALPINA"]     # fixed subscriptions are not outliers
    assert by_kind["price_increase"] == ["NETFLIX.COM"]           # variable electricity bill is not flagged
    assert by_kind["fee"] == ["POSTFINANCE"]                      # one finding per fee, not one per month
    assert "ESSELUNGA" not in by_kind.get("foreign", [])          # EUR is habitual, not flagged every time
    assert found[0]["severity"] == 3
    assert len({f["tx_id"] for f in found}) == len(found)         # one card per transaction


def test_review_hides_every_signal_of_a_transaction(wallet):
    target = next(f for f in wallet.anomalies() if len(f["kinds"]) > 1)
    wallet.db.review_anomaly(target["tx_id"], target["kinds"][0], "ok")
    assert target["tx_id"] not in {f["tx_id"] for f in wallet.anomalies()}
    assert target["tx_id"] in {f["tx_id"] for f in wallet.anomalies(include_reviewed=True)}


def test_no_false_positive_on_regular_spending():
    txs = [_tx(i, f"2026-{m:02d}-{d:02d}", -30.0 - (i % 5), "CONAD", "Spesa alimentare")
           for i, (m, d) in enumerate((m, d) for m in range(6, 12) for d in (3, 10, 17, 24))]
    assert find_anomalies(txs, today=date(2026, 12, 1)) == []


def test_recurring_detection(wallet):
    rec = {r["label"]: r for r in wallet.recurring()}
    assert rec["NETFLIX.COM"]["period"] == "mensile"
    assert rec["NETFLIX.COM"]["previous_price"] == 13.90
    assert rec["AIL SA"]["previous_price"] is None
    assert rec["Immobiliare Lago SA"]["annual_cost"] > 19000
    assert "MIGROS" not in rec                                 # irregular grocery trips are not subscriptions


def test_inactive_subscription():
    txs = [_tx(i, f"2026-0{m}-05", -9.99, "OLDAPP") for i, m in enumerate(range(1, 5))]
    r = detect_recurring(txs, TODAY)[0]
    assert r["active"] is False


def test_foreign_currency_becomes_habitual():
    txs = [_tx(i, f"2026-{m:02d}-10", -50.0, f"SHOP{i}", cur="EUR") for i, m in enumerate(range(6, 11))]
    for t in txs:
        t["original_currency"] = "EUR"
    flagged = [f for f in find_anomalies(txs, today=date(2026, 12, 1)) if "foreign" in f["kinds"]]
    assert [f["date"] for f in flagged] == ["2026-07-10", "2026-06-10"]
