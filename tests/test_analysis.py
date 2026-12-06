from datetime import date

from ironwallet.analysis.anomalies import find_anomalies
from ironwallet.analysis.recurring import detect_recurring

from .conftest import TODAY


def _tx(i, d, amount, cp, cat="Altro", cur="EUR"):
    return {"id": f"t{i}", "date": d, "amount": amount, "counterparty": cp, "description": "", "category": cat,
            "currency": cur}


def test_demo_planted_anomalies_are_found(wallet):
    found = wallet.anomalies()
    by_kind = {}
    for f in found:
        for k in f["kinds"]:
            by_kind.setdefault(k, []).append(f["counterparty"])
    assert "ESSELUNGA" in by_kind["duplicate"]
    assert "XQZ DIGITAL SERVICES" in by_kind["micro_charge"]
    assert "XQZ DIGITAL SERVICES" in by_kind["foreign"]
    assert "TECHNOVA ELECTRONICS" in by_kind["new_merchant"]
    assert "RISTORANTE STELLA MARINA" in by_kind["outlier"]
    assert by_kind["price_increase"] == ["NETFLIX.COM"]           # variable ENEL bill is not flagged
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
    assert rec["NETFLIX.COM"]["previous_price"] == 12.99
    assert rec["ENEL ENERGIA"]["previous_price"] is None
    assert rec["Rossi Immobiliare"]["annual_cost"] > 9000
    assert "ESSELUNGA" not in rec                                 # irregular grocery trips are not subscriptions


def test_inactive_subscription():
    txs = [_tx(i, f"2026-0{m}-05", -9.99, "OLDAPP") for i, m in enumerate(range(1, 5))]
    r = detect_recurring(txs, TODAY)[0]
    assert r["active"] is False
