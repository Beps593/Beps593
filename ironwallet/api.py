"""HTTP API + static HUD. Run: uvicorn ironwallet.api:app --host 127.0.0.1"""
from __future__ import annotations

from datetime import date
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import __version__, config, planner
from .analysis import stats
from .assistant import Assistant
from .categorizer import category_names
import zipfile

from .connectors.camt_import import CamtImportError
from .connectors.csv_import import CSVImportError
from .connectors.gocardless import GoCardlessError
from .db import Database
from .service import ImportError_, IronWallet

STATIC = Path(__file__).parent / "static"


class GoalIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    kind: str = Field(default="goal", pattern="^(goal|investment)$")
    target: float = Field(gt=0)
    saved: float = Field(default=0, ge=0)
    deadline: date | None = None
    priority: int = Field(default=3, ge=1, le=5)
    expected_return: float = Field(default=0, ge=0, le=30)


class GoalPatch(BaseModel):
    name: str | None = None
    target: float | None = Field(default=None, gt=0)
    saved: float | None = Field(default=None, ge=0)
    deadline: date | None = None
    priority: int | None = Field(default=None, ge=1, le=5)
    expected_return: float | None = Field(default=None, ge=0, le=30)


class ReviewIn(BaseModel):
    status: str = Field(pattern="^(ok|fraud|clear)$")


class CategoryIn(BaseModel):
    category: str


class AssistantIn(BaseModel):
    message: str = Field(max_length=500)


class LinkIn(BaseModel):
    institution_id: str
    institution_name: str


def create_app(db: Database | None = None, wallet: IronWallet | None = None) -> FastAPI:
    wallet = wallet or IronWallet(db or Database())
    jarvis = Assistant(wallet)
    app = FastAPI(title="IronWallet", version=__version__)
    app.state.wallet = wallet

    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(STATIC / "index.html")

    # ---- overview & data ------------------------------------------------
    @app.get("/api/overview")
    def overview():
        return {**wallet.overview(), "user_title": config.USER_TITLE, "version": __version__,
                "gocardless_configured": wallet.registry["gocardless"].configured}

    @app.get("/api/categories")
    def categories():
        return category_names()

    @app.get("/api/transactions")
    def transactions(month: str | None = None, category: str | None = None, q: str | None = None,
                     start: str | None = None, end: str | None = None, limit: int = 500):
        if month:
            start, end = stats.month_range(month)
        return wallet.db.transactions(start, end, category, q, min(limit, 5000))

    @app.patch("/api/transactions/{tx_id}")
    def set_category(tx_id: str, body: CategoryIn):
        if body.category not in category_names():
            raise HTTPException(400, "Categoria sconosciuta")
        if not wallet.db.set_category(tx_id, body.category):
            raise HTTPException(404, "Movimento non trovato")
        return {"ok": True}

    @app.get("/api/anomalies")
    def anomalies(days: int = 120, include_reviewed: bool = False):
        return wallet.anomalies(days or None, include_reviewed)

    @app.post("/api/anomalies/{tx_id}/{kind}")
    def review(tx_id: str, kind: str, body: ReviewIn):
        if body.status == "clear":
            with wallet.db.tx() as c:
                c.execute("DELETE FROM anomaly_reviews WHERE tx_id=?", (tx_id,))  # a review covers every signal of the tx
        else:
            wallet.db.review_anomaly(tx_id, kind, body.status)
        return {"ok": True}

    @app.get("/api/recurring")
    def recurring():
        return wallet.recurring()

    @app.get("/api/cashflow")
    def cashflow(months: int = 12):
        return stats.cashflow(wallet.all_transactions(), stats.prev_months(wallet.today, min(months, 36)))

    # ---- budgets, goals, investments -------------------------------------
    @app.get("/api/budgets")
    def budgets():
        return {"limits": wallet.db.budgets(),
                "status": planner.budget_status(wallet.all_transactions(), wallet.db.budgets(), wallet.today)}

    @app.put("/api/budgets")
    def put_budgets(body: dict[str, float | None]):
        unknown = set(body) - set(category_names())
        if unknown:
            raise HTTPException(400, f"Categorie sconosciute: {', '.join(sorted(unknown))}")
        wallet.db.set_budgets(body)
        return budgets()

    @app.get("/api/budgets/suggest")
    def suggest():
        return planner.suggest_budgets(wallet.all_transactions(), wallet.today)

    @app.get("/api/goals")
    def goals():
        return wallet.goals_plan()

    @app.post("/api/goals")
    def add_goal(g: GoalIn):
        gid = wallet.db.add_goal({**g.model_dump(), "deadline": g.deadline.isoformat() if g.deadline else None})
        return {"id": gid}

    @app.patch("/api/goals/{gid}")
    def patch_goal(gid: int, g: GoalPatch):
        data = g.model_dump(exclude_unset=True)
        if "deadline" in data and data["deadline"]:
            data["deadline"] = data["deadline"].isoformat()
        if not wallet.db.update_goal(gid, data):
            raise HTTPException(404, "Obiettivo non trovato")
        return {"ok": True}

    @app.delete("/api/goals/{gid}")
    def delete_goal(gid: int):
        if not wallet.db.delete_goal(gid):
            raise HTTPException(404, "Obiettivo non trovato")
        return {"ok": True}

    @app.get("/api/invest/projection")
    def projection(monthly: float = 200, years: int = 10, initial: float = 0, rate: float | None = None):
        if not (0 <= monthly <= 1_000_000 and 1 <= years <= 60):
            raise HTTPException(400, "Parametri fuori intervallo")
        if rate is not None:
            return {"custom": planner.project_investment(monthly, years, rate, initial)}
        return planner.scenarios(monthly, years, initial)

    # ---- assistant -----------------------------------------------------
    @app.post("/api/assistant")
    def assistant(body: AssistantIn):
        return jarvis.reply(body.message)

    # ---- connections ---------------------------------------------------
    @app.post("/api/sync")
    def sync():
        return wallet.sync()

    @app.post("/api/demo")
    def demo():
        return wallet.load_demo()

    @app.delete("/api/connections/{cid}")
    def delete_connection(cid: str):
        wallet.db.delete_connection(cid)
        return {"ok": True}

    @app.post("/api/import")
    @app.post("/api/import/csv", include_in_schema=False)
    async def import_file(file: UploadFile = File(...), account_name: str = Form(...),
                          institution: str = Form("Import"), balance: float | None = Form(None)):
        content = await file.read()
        if len(content) > 20 * 1024 * 1024:
            raise HTTPException(413, "File troppo grande (max 20 MB)")
        try:
            return wallet.import_file(content, file.filename or "import", account_name, institution, balance)
        except (CSVImportError, CamtImportError, ImportError_, zipfile.BadZipFile) as e:
            raise HTTPException(400, str(e))

    @app.post("/api/fx/refresh")
    def fx_refresh():
        return {**wallet.fx.refresh(), **wallet.fx.status()}

    @app.get("/api/connectors/gocardless/institutions")
    def institutions(country: str = "IT"):
        try:
            return wallet.registry["gocardless"].list_institutions(country)
        except GoCardlessError as e:
            raise HTTPException(400, str(e))

    @app.post("/api/connectors/gocardless/link")
    def link(body: LinkIn):
        try:
            return wallet.start_bank_link(body.institution_id, body.institution_name, config.PUBLIC_URL)
        except GoCardlessError as e:
            raise HTTPException(400, str(e))

    @app.get("/api/connectors/gocardless/callback", include_in_schema=False)
    def callback(ref: str):
        try:
            wallet.finish_bank_link(ref)
        except (GoCardlessError, KeyError):
            return RedirectResponse("/?link=error")
        return RedirectResponse("/?link=ok")

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app


app = create_app()
