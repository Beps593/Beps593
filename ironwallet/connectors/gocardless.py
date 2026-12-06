"""Open banking (PSD2) via GoCardless Bank Account Data (ex Nordigen).

Covers most Italian banks (Intesa Sanpaolo, UniCredit, BPER, Fineco, Poste, N26, Revolut, ...).
Flow:
  1. list_institutions("IT")             -> the user picks a bank
  2. create_link(institution_id)         -> user opens the returned link and gives consent at the bank
  3. bank redirects to /api/connectors/gocardless/callback?ref=<connection id>
  4. finalize(requisition_id)            -> accounts linked, connection becomes active
  5. fetch(config)                        -> balances + transactions (read-only access)

Notes: consent lasts up to 90-180 days depending on the bank, then must be renewed.
Some banks allow only ~4 transaction downloads per account per day.
"""
from __future__ import annotations

from datetime import date, timedelta

import httpx

from .. import config as app_config
from .base import Connector, SyncResult, stable_id

API = "https://bankaccountdata.gocardless.com/api/v2"


class GoCardlessError(RuntimeError):
    pass


class GoCardlessConnector(Connector):
    name = "gocardless"
    label = "Banca (open banking PSD2)"

    def __init__(self, secret_id: str | None = None, secret_key: str | None = None,
                 client: httpx.Client | None = None):
        self.secret_id = secret_id if secret_id is not None else app_config.GOCARDLESS_SECRET_ID
        self.secret_key = secret_key if secret_key is not None else app_config.GOCARDLESS_SECRET_KEY
        self._client = client
        self._token: str | None = None

    # ---- low level -----------------------------------------------------
    @property
    def configured(self) -> bool:
        return bool(self.secret_id and self.secret_key)

    def _http(self) -> httpx.Client:
        if self._client is None:
            self._client = httpx.Client(base_url=API, timeout=30)
        return self._client

    def _auth(self) -> dict:
        if not self.configured:
            raise GoCardlessError("Credenziali GoCardless mancanti: imposta GOCARDLESS_SECRET_ID e GOCARDLESS_SECRET_KEY nel file .env")
        if not self._token:
            r = self._http().post("/token/new/", json={"secret_id": self.secret_id, "secret_key": self.secret_key})
            self._check(r)
            self._token = r.json()["access"]
        return {"Authorization": f"Bearer {self._token}", "accept": "application/json"}

    @staticmethod
    def _check(r: httpx.Response) -> None:
        if r.status_code >= 400:
            try:
                detail = r.json()
            except ValueError:
                detail = r.text
            raise GoCardlessError(f"GoCardless {r.status_code}: {detail}")

    def _get(self, path: str, **params) -> dict:
        r = self._http().get(path, headers=self._auth(), params=params or None)
        self._check(r)
        return r.json()

    def _post(self, path: str, payload: dict) -> dict:
        r = self._http().post(path, headers=self._auth(), json=payload)
        self._check(r)
        return r.json()

    # ---- linking flow --------------------------------------------------
    def list_institutions(self, country: str = "IT") -> list[dict]:
        data = self._get("/institutions/", country=country.lower())
        return [{"id": i["id"], "name": i["name"], "logo": i.get("logo"),
                 "max_days": int(i.get("transaction_total_days") or 90)} for i in data]

    def create_link(self, institution_id: str, reference: str, redirect_url: str,
                    max_historical_days: int = 365) -> dict:
        agreement = self._post("/agreements/enduser/", {
            "institution_id": institution_id,
            "max_historical_days": max_historical_days,
            "access_valid_for_days": 90,
            "access_scope": ["balances", "details", "transactions"],
        })
        req = self._post("/requisitions/", {
            "redirect": redirect_url,
            "institution_id": institution_id,
            "reference": reference,
            "agreement": agreement["id"],
            "user_language": "IT",
        })
        return {"requisition_id": req["id"], "link": req["link"]}

    def finalize(self, requisition_id: str) -> dict:
        req = self._get(f"/requisitions/{requisition_id}/")
        return {"status": req.get("status"), "accounts": req.get("accounts", []),
                "institution_id": req.get("institution_id")}

    # ---- sync ----------------------------------------------------------
    def fetch(self, config: dict) -> SyncResult:
        account_ids: list[str] = config.get("accounts") or []
        if not account_ids and config.get("requisition_id"):
            account_ids = self.finalize(config["requisition_id"])["accounts"]
        if not account_ids:
            raise GoCardlessError("Nessun conto collegato: completa il consenso presso la banca.")

        days = int(config.get("max_days", 365))
        since = config.get("last_tx_date")
        date_from = (date.fromisoformat(since) - timedelta(days=7)) if since else date.today() - timedelta(days=days)
        institution = config.get("institution_name") or config.get("institution_id")

        result = SyncResult(config_update={"accounts": account_ids})
        newest = since
        for acc_id in account_ids:
            details = self._get(f"/accounts/{acc_id}/details/").get("account", {})
            balance = None
            try:
                bals = self._get(f"/accounts/{acc_id}/balances/").get("balances", [])
                preferred = ("interimAvailable", "closingBooked", "expected", "interimBooked")
                bals.sort(key=lambda b: preferred.index(b.get("balanceType")) if b.get("balanceType") in preferred else 99)
                if bals:
                    balance = float(bals[0]["balanceAmount"]["amount"])
            except GoCardlessError:
                pass  # some banks rate-limit balances: keep last known value
            local_id = f"gc-{acc_id}"
            result.accounts.append({
                "id": local_id,
                "name": details.get("name") or details.get("product") or details.get("ownerName") or "Conto",
                "institution": institution, "iban": details.get("iban"),
                "currency": details.get("currency", "EUR"), "balance": balance,
            })
            data = self._get(f"/accounts/{acc_id}/transactions/", date_from=date_from.isoformat()).get("transactions", {})
            for status, items in (("booked", data.get("booked", [])), ("pending", data.get("pending", []))):
                for t in items:
                    tx = self.map_transaction(t, local_id, pending=(status == "pending"))
                    result.transactions.append(tx)
                    if not tx["pending"] and (newest is None or tx["date"] > newest):
                        newest = tx["date"]
        if newest:
            result.config_update["last_tx_date"] = newest
        return result

    @staticmethod
    def map_transaction(t: dict, account_id: str, pending: bool = False) -> dict:
        amount = float(t["transactionAmount"]["amount"])
        d = t.get("bookingDate") or t.get("valueDate") or t.get("bookingDateTime", "")[:10]
        remittance = t.get("remittanceInformationUnstructured") or " ".join(
            t.get("remittanceInformationUnstructuredArray") or []) or t.get("additionalInformation") or ""
        cp = (t.get("creditorName") if amount < 0 else t.get("debtorName")) or t.get("creditorName") or t.get("debtorName") or ""
        tid = t.get("transactionId") or t.get("internalTransactionId") or stable_id(account_id, d, amount, remittance, cp)
        return {
            "id": f"gc-{tid}" if not pending else stable_id("pending", account_id, d, amount, remittance),
            "account_id": account_id, "date": d, "amount": amount,
            "currency": t["transactionAmount"].get("currency", "EUR"),
            "description": remittance.strip(), "counterparty": cp.strip(), "pending": pending, "raw": t,
        }
