"""Application service: glues storage, connectors and analysis together."""
from __future__ import annotations

import io
import uuid
import zipfile
from datetime import date

from .analysis import anomalies as anomaly_mod
from .analysis import recurring as recurring_mod
from .analysis import stats
from .categorizer import categorize
from .connectors import REGISTRY
from .connectors.base import SyncResult
from .connectors.camt_import import parse_camt
from .connectors.csv_import import parse_csv
from .connectors.postfinance_pdf import PostFinancePDFError, parse_postfinance_pdf
from .db import Database
from .fx import FX
from . import config, planner


class ImportError_(ValueError):
    pass


class IronWallet:
    def __init__(self, db: Database, today: date | None = None, registry: dict | None = None):
        self.db = db
        self._today = today
        self.registry = registry if registry is not None else REGISTRY
        self.fx = FX(db)
        self.db.recompute_base(self.fx)   # also fills amounts of databases created before multi-currency

    @property
    def today(self) -> date:
        return self._today or date.today()

    # ---- ingestion -------------------------------------------------------
    def _store(self, connection_id: str, result: SyncResult, institution: str | None = None) -> int:
        for acc in result.accounts:
            if institution and not acc.get("institution"):
                acc["institution"] = institution
            self.db.upsert_account(acc, connection_id)
        for t in result.transactions:
            t["amount_base"] = self.fx.convert(t["amount"], t.get("currency"))
            t["category"] = t.pop("category_hint", None) or categorize(
                t.get("description", ""), t.get("counterparty", ""), t["amount"])
        return self.db.upsert_transactions(result.transactions)

    def sync(self, connection_id: str | None = None) -> list[dict]:
        if connection_id is None:
            self.fx.refresh()    # best effort: keeps cached/approximate rates when offline
        report = []
        for conn in self.db.connections():
            if connection_id and conn["id"] != connection_id:
                continue
            connector = self.registry.get(conn["connector"])
            if connector is None or conn["status"] != "active":
                continue
            try:
                result = connector.fetch(conn["config"])
                new = self._store(conn["id"], result, conn["config"].get("institution_name"))
                if result.config_update:
                    self.db.upsert_connection(conn["id"], conn["connector"], conn["label"],
                                              {**conn["config"], **result.config_update}, conn["status"])
                self.db.mark_sync(conn["id"])
                report.append({"connection": conn["label"], "ok": True, "new_transactions": new})
            except Exception as e:  # keep syncing the other sources
                self.db.mark_sync(conn["id"], error=str(e))
                report.append({"connection": conn["label"], "ok": False, "error": str(e)})
        return report

    def load_demo(self) -> list[dict]:
        self.db.upsert_connection("demo", "demo", "Banca Demo (dati dimostrativi)", {})
        return self.sync("demo")

    def import_file(self, content: bytes, filename: str, account_name: str, institution: str = "Import",
                    balance: float | None = None) -> dict:
        """Import a bank/app export: PostFinance PDF statement, CSV, camt.053 XML, or a ZIP of them.

        Each currency gets its own account (Revolut exports mix CHF/EUR/... pockets).
        """
        slug = "".join(ch if ch.isalnum() else "-" for ch in account_name.lower()).strip("-") or "conto"
        cid = f"csv-{slug}"
        base_id = f"csv-{slug}"
        files: list[tuple[str, bytes]] = []
        if content[:2] == b"PK":
            with zipfile.ZipFile(io.BytesIO(content)) as z:
                files = [(n, z.read(n)) for n in z.namelist()
                         if n.lower().endswith((".xml", ".csv", ".txt", ".pdf")) and not n.startswith("__MACOSX")]
            if not files:
                raise ImportError_("Lo ZIP non contiene file CSV o XML.")
        else:
            files = [(filename, content)]

        merged = SyncResult()
        warnings: list[str] = []
        for name, data in files:
            head = data[:400].lstrip()
            if data[:5] == b"%PDF-":
                try:
                    r, w = parse_postfinance_pdf(data, base_id)
                except PostFinancePDFError as e:
                    raise ImportError_(f"{name}: {e} (per ora i PDF supportati sono gli estratti conto PostFinance)")
                warnings += [f"{name}: {x}" for x in w]
            elif head.startswith(b"<") or name.lower().endswith(".xml"):
                r = parse_camt(data, base_id)
            else:
                r = parse_csv(data, base_id, default_currency=config.BASE_CURRENCY)
            merged.transactions += r.transactions
            merged.balances.update(r.balances)
            merged.iban = merged.iban or r.iban

        currencies = sorted({t.get("currency") or config.BASE_CURRENCY for t in merged.transactions})
        multi = len(currencies) > 1
        for cur in currencies:
            acc_id = f"{base_id}-{cur.lower()}" if multi else base_id
            bal = merged.balances.get(cur)
            if balance is not None and not multi:
                bal = balance
            merged.accounts.append({"id": acc_id, "name": f"{account_name} ({cur})" if multi else account_name,
                                    "institution": institution, "iban": merged.iban, "currency": cur, "balance": bal})
            for t in merged.transactions:
                if (t.get("currency") or config.BASE_CURRENCY) == cur:
                    t["account_id"] = acc_id
        self.db.upsert_connection(cid, "csv", f"{institution} – {account_name}", {}, status="manual")
        new = self._store(cid, merged)
        self.db.mark_sync(cid)
        return {"accounts": [a["id"] for a in merged.accounts], "imported": len(merged.transactions), "new": new,
                "currencies": currencies, "warnings": warnings}

    # kept for backwards compatibility
    def import_csv(self, content: bytes, account_name: str, institution: str = "Import CSV",
                   balance: float | None = None) -> dict:
        return self.import_file(content, "import.csv", account_name, institution, balance)

    def start_bank_link(self, institution_id: str, institution_name: str, redirect_base: str) -> dict:
        gc = self.registry["gocardless"]
        cid = f"gc-{uuid.uuid4().hex[:10]}"
        link = gc.create_link(institution_id, reference=cid,
                              redirect_url=f"{redirect_base}/api/connectors/gocardless/callback?ref={cid}")
        self.db.upsert_connection(cid, "gocardless", institution_name,
                                  {"requisition_id": link["requisition_id"], "institution_id": institution_id,
                                   "institution_name": institution_name}, status="pending")
        return {"connection_id": cid, "link": link["link"]}

    def finish_bank_link(self, connection_id: str) -> list[dict]:
        conn = self.db.connection(connection_id)
        if not conn:
            raise KeyError(connection_id)
        info = self.registry["gocardless"].finalize(conn["config"]["requisition_id"])
        status = "active" if info["accounts"] else "pending"
        self.db.upsert_connection(connection_id, "gocardless", conn["label"],
                                  {**conn["config"], "accounts": info["accounts"]}, status=status)
        return self.sync(connection_id) if status == "active" else []

    # ---- reads -------------------------------------------------------------
    def all_transactions(self) -> list[dict]:
        return self.db.transactions()

    def accounts(self) -> list[dict]:
        accs = self.db.accounts()
        for a in accs:
            a["balance_base"] = self.fx.convert(a["balance"] or 0, a["currency"])
        return accs

    def total_balance(self) -> float:
        return round(sum(a["balance_base"] for a in self.accounts()), 2)

    def anomalies(self, days: int | None = 120, include_reviewed: bool = False) -> list[dict]:
        since = None
        if days:
            since = date.fromordinal(self.today.toordinal() - days).isoformat()
        return anomaly_mod.find_anomalies(self.all_transactions(), self.db.reviews(), self.today, since,
                                          include_reviewed)

    def recurring(self) -> list[dict]:
        return recurring_mod.detect_recurring(self.all_transactions(), self.today)

    def overview(self) -> dict:
        txs = self.all_transactions()
        months = stats.prev_months(self.today, 6)
        flow = stats.cashflow(txs, months)
        current = flow[-1]
        found = self.anomalies()
        rec = [r for r in self.recurring() if r["active"]]
        # statements arrive after the month ends: if the current month is still empty, show the last one
        cat_month = current["month"]
        if not stats.by_category(txs, cat_month):
            cat_month = next((f["month"] for f in reversed(flow) if f["expenses"]), cat_month)
        return {
            "today": self.today.isoformat(),
            "balance": self.total_balance(),
            "accounts": self.accounts(),
            "base_currency": config.BASE_CURRENCY,
            "fx": self.fx.status(),
            "connections": [{k: v for k, v in c.items() if k != "config"} for c in self.db.connections()],
            "month": current,
            "averages": {k: v for k, v in stats.monthly_averages(txs, self.today).items() if k != "by_category"},
            "cashflow": flow,
            "categories": stats.by_category(txs, cat_month),
            "categories_month": cat_month,
            "alerts": {"total": len(found), "high": sum(1 for f in found if f["severity"] == 3)},
            "recurring": {"count": len(rec), "monthly_cost": round(sum(r["annual_cost"] for r in rec) / 12, 2)},
            "budgets": planner.budget_status(txs, self.db.budgets(), self.today),
            "forecast": planner.forecast_month(txs, self.today),
            "transaction_count": len(txs),
        }

    def goals_plan(self) -> dict:
        return planner.plan_goals(self.db.goals(), self.all_transactions(), self.today)
