import httpx
from fastapi.testclient import TestClient

from ironwallet.api import create_app
from ironwallet.connectors.gocardless import GoCardlessConnector


def test_endpoints(wallet):
    c = TestClient(create_app(wallet=wallet))
    o = c.get("/api/overview").json()
    assert o["transaction_count"] > 100 and o["alerts"]["high"] >= 3
    assert c.get("/").status_code == 200
    tx = c.get("/api/transactions", params={"month": "2026-11", "category": "Abbonamenti"}).json()
    assert tx and all(t["date"].startswith("2026-11") for t in tx)
    assert c.patch(f"/api/transactions/{tx[0]['id']}", json={"category": "Svago"}).status_code == 200
    assert c.patch(f"/api/transactions/{tx[0]['id']}", json={"category": "Inventata"}).status_code == 400
    wallet.sync()                                     # a re-sync must keep the user's category
    assert wallet.db.one("SELECT category FROM transactions WHERE id=?", (tx[0]["id"],))["category"] == "Svago"

    a = c.get("/api/anomalies").json()[0]
    assert c.post(f"/api/anomalies/{a['tx_id']}/{a['kinds'][0]}", json={"status": "ok"}).status_code == 200
    assert a["tx_id"] not in {f["tx_id"] for f in c.get("/api/anomalies").json()}

    assert c.put("/api/budgets", json={"Shopping": 100}).json()["limits"] == {"Shopping": 100}
    gid = c.post("/api/goals", json={"name": "Auto", "target": 5000, "deadline": "2028-01-01"}).json()["id"]
    assert c.get("/api/goals").json()["goals"][0]["id"] == gid
    assert c.delete(f"/api/goals/{gid}").status_code == 200
    assert set(c.get("/api/invest/projection", params={"monthly": 100, "years": 5}).json()) == {"prudente", "bilanciato", "dinamico"}
    assert c.post("/api/assistant", json={"message": "aiuto"}).json()["action"] == "help"


def test_csv_upload(wallet):
    c = TestClient(create_app(wallet=wallet))
    csv = "Data;Descrizione;Importo\n01/12/2026;Pagamento POS LIDL;-23,40\n"
    r = c.post("/api/import/csv", files={"file": ("e.csv", csv.encode())}, data={"account_name": "Conto Test"})
    assert r.status_code == 200 and r.json()["new"] == 1
    bad = c.post("/api/import/csv", files={"file": ("e.csv", b"a;b\n1;2\n")}, data={"account_name": "X"})
    assert bad.status_code == 400


def test_gocardless_flow_with_mocked_api():
    def handler(req: httpx.Request) -> httpx.Response:
        p = req.url.path
        if p.endswith("/token/new/"):
            return httpx.Response(200, json={"access": "tok", "refresh": "r"})
        assert req.headers["Authorization"] == "Bearer tok"
        if p.endswith("/requisitions/req1/"):
            return httpx.Response(200, json={"status": "LN", "accounts": ["a1"], "institution_id": "BANK_IT"})
        if p.endswith("/accounts/a1/details/"):
            return httpx.Response(200, json={"account": {"iban": "IT00X", "currency": "EUR", "name": "Conto"}})
        if p.endswith("/accounts/a1/balances/"):
            return httpx.Response(200, json={"balances": [
                {"balanceType": "closingBooked", "balanceAmount": {"amount": "100.00", "currency": "EUR"}},
                {"balanceType": "interimAvailable", "balanceAmount": {"amount": "123.45", "currency": "EUR"}}]})
        if p.endswith("/accounts/a1/transactions/"):
            return httpx.Response(200, json={"transactions": {"booked": [
                {"transactionId": "x1", "bookingDate": "2026-12-01",
                 "transactionAmount": {"amount": "-12.50", "currency": "EUR"}, "creditorName": "BAR ROMA",
                 "remittanceInformationUnstructured": "Pagamento carta"}], "pending": []}})
        return httpx.Response(404, json={"detail": p})

    client = httpx.Client(base_url="https://bankaccountdata.gocardless.com/api/v2", transport=httpx.MockTransport(handler))
    gc = GoCardlessConnector("id", "key", client=client)
    r = gc.fetch({"requisition_id": "req1"})
    assert r.accounts[0]["balance"] == 123.45 and r.accounts[0]["iban"] == "IT00X"
    t = r.transactions[0]
    assert (t["id"], t["amount"], t["counterparty"], t["date"]) == ("gc-x1", -12.5, "BAR ROMA", "2026-12-01")
    assert r.config_update == {"accounts": ["a1"], "last_tx_date": "2026-12-01"}


def test_gocardless_requires_credentials():
    import pytest
    from ironwallet.connectors.gocardless import GoCardlessError
    with pytest.raises(GoCardlessError):
        GoCardlessConnector("", "").list_institutions()


def test_concurrent_requests_share_the_database_safely(wallet):
    from concurrent.futures import ThreadPoolExecutor
    c = TestClient(create_app(wallet=wallet))
    paths = ["/api/overview", "/api/anomalies", "/api/recurring", "/api/transactions", "/api/goals"] * 6
    with ThreadPoolExecutor(8) as pool:
        codes = list(pool.map(lambda p: c.get(p).status_code, paths))
    assert set(codes) == {200}
