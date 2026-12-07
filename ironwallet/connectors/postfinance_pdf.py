"""PostFinance PDF account statements ("Estratto conto" / "Kontoauszug" / "Relevé de compte").

Layout facts this parser relies on (observed on real statements):
  * a table "Data | Testo | Accredito | Addebito | Valuta | Saldo" repeated on every page;
    amounts are right-aligned under their column header, thousands separated by a space (3 726.65);
  * the booking date is printed only on the first transaction of each day, the running balance
    only on the last one; descriptions span several lines and may continue on the next page;
  * "Stato del conto" rows carry the opening and closing balance, "Totale" the column sums;
  * foreign-currency card payments state the original amount ("USD 5.00 AL CORSO DI CAMBIO DI
    0.8363") and a processing fee ("1.5% TASSA DI ELABORAZIONE CHF 0.06").

Stage 1 (`extract_rows`) turns the PDF into table rows using word positions (pdfplumber).
Stage 2 (`rows_to_result`) turns rows into transactions; it is pure and unit-tested.
The result is checked against the statement's own totals and balances.
"""
from __future__ import annotations

import io
import re
from dataclasses import dataclass, field

from .base import SyncResult, stable_id
from .csv_import import parse_amount, parse_date


class PostFinancePDFError(ValueError):
    pass


HEADERS = {
    "credit": ("Accredito", "Gutschrift", "Crédit"),
    "debit": ("Addebito", "Lastschrift", "Débit"),
    "valuta": ("Valuta", "Valeur"),
    "saldo": ("Saldo", "Solde"),
    "text": ("Testo", "Text", "Texte"),
}
BALANCE_ROW = re.compile(r"^(stato del conto|kontostand|état du compte|etat du compte)$", re.I)
TOTAL_ROW = re.compile(r"^(totale|total)$", re.I)
FOOTER = re.compile(r"^(pagina|seite|page) \d+ / \d+$|^\d{5} [A-Z]{2} \d{6}\.\d{2}$", re.I)
DATE_RE = re.compile(r"^\d{2}\.\d{2}\.\d{2}(\d{2})?$")
NUM_RE = re.compile(r"^-?[\d' ]*\d\.\d{2}$")


@dataclass
class Row:
    date: str | None = None          # dd.mm.yy as printed (None = same day as previous row)
    text: str = ""
    credit: float | None = None
    debit: float | None = None
    valuta: str | None = None
    saldo: float | None = None
    page: int = 0


@dataclass
class _Tx:
    date: str
    amount: float
    valuta: str | None
    lines: list[str] = field(default_factory=list)
    saldo: float | None = None


# ---------------------------------------------------------------- stage 1
def extract_rows(content: bytes) -> tuple[str, list[Row]]:
    try:
        import pdfplumber
    except ImportError as e:  # pragma: no cover
        raise PostFinancePDFError("Per leggere i PDF serve il pacchetto pdfplumber: pip install -r requirements.txt") from e

    rows: list[Row] = []
    with pdfplumber.open(io.BytesIO(content)) as pdf:
        first_text = pdf.pages[0].extract_text() or ""
        for pno, page in enumerate(pdf.pages):
            # the document code printed vertically in the margin is not part of the table
            words = [w for w in page.extract_words(keep_blank_chars=False) if w.get("upright", True)]
            lines: dict[int, list[dict]] = {}
            for w in words:
                key = next((k for k in lines if abs(k - w["top"]) <= 2.5), None)
                lines.setdefault(key if key is not None else round(w["top"]), []).append(w)
            ordered = [sorted(ws, key=lambda w: w["x0"]) for _, ws in sorted(lines.items())]

            cols = None
            for ws in ordered:
                texts = {w["text"]: w for w in ws}
                found = {k: next((texts[n] for n in names if n in texts), None) for k, names in HEADERS.items()}
                if found["credit"] and found["debit"] and found["saldo"]:
                    cols = found
                    header_top = ws[0]["top"]
                    break
            if cols is None:
                continue
            right = {k: cols[k]["x1"] for k in ("credit", "debit", "saldo") if cols[k]}
            if cols["valuta"]:
                right["valuta"] = cols["valuta"]["x1"]
            text_x0 = cols["text"]["x0"] if cols["text"] else 120
            amount_zone = cols["credit"]["x0"] - 20

            for ws in ordered:
                if ws[0]["top"] <= header_top + 1:
                    continue
                line_text = " ".join(w["text"] for w in ws)
                if FOOTER.match(line_text):
                    continue
                row = Row(page=pno)
                text_words, nums = [], []
                for w in ws:
                    if w["x1"] < text_x0 - 2 and DATE_RE.match(w["text"]):
                        row.date = w["text"]
                    elif w["x0"] >= amount_zone:
                        nums.append(w)
                    else:
                        text_words.append(w["text"])
                # merge "3" + "726.65" (space as thousands separator)
                merged: list[list] = []
                for w in nums:
                    if merged and w["x0"] - merged[-1][2] < 4.5 and not DATE_RE.match(w["text"]):
                        merged[-1][0] += w["text"]
                        merged[-1][2] = w["x1"]
                    else:
                        merged.append([w["text"], w["x0"], w["x1"]])
                for token, _x0, x1 in merged:
                    col = min(right, key=lambda k: abs(right[k] - x1))
                    if abs(right[col] - x1) > 8:
                        text_words.append(token)
                    elif col == "valuta" and DATE_RE.match(token):
                        row.valuta = token
                    elif NUM_RE.match(token):
                        setattr(row, col, parse_amount(token))
                    else:
                        text_words.append(token)
                row.text = " ".join(text_words).strip()
                if row.text or row.credit is not None or row.debit is not None or row.saldo is not None:
                    rows.append(row)
    return first_text, rows


# ---------------------------------------------------------------- stage 2
_NOISE = [re.compile(p, re.I) for p in (
    r"^(online )?del \d{2}\.\d{2}\.\d{4}$", r"^\d{2}\.\d{2}\.\d{4}$", r"^(vom|du) \d{2}\.\d{2}\.\d{4}$",
    r"^(carta|karte|carte) n[°o.]?\s*\S+$", r"^karten-?nr\.?", r"^[A-Z]{3} [\d' ]+\.\d{2}( al corso di cambio| zum kurs| au cours)",
    r"^(di|von|de) \d+\.\d+$", r"^al corso di cambio", r"^importo nella valuta del$", r"^conto [\d' ]+\.\d{2}$",
    r"tassa di elaborazione|bearbeitungsgebühr|frais de traitement", r"^chf [\d' ]+\.\d{2}$",
    r"^(al|dal) numero di cellulare$", r"^(an|von) (die )?(handynummer|mobilnummer)", r"^\+?\d[\d ]{6,}$",
    r"^(mittente|auftraggeber|donneur d'ordre):?$", r"^\d{1,5}$", r"^https?://", r"^importo delle spese",
    r"^(sha|our|ben)$", r"^\d+\.\d+$",
)]
_STOP = re.compile(r"^(comunicazioni|mitteilungen|communications|riferiment|referenz|référence|"
                   r"id pagamento|numero di ordinazione)", re.I)
_IBAN = re.compile(r"^[A-Z]{2}\d{2}[A-Z0-9]{10,30}$")
_BANK_FEE_TYPES = re.compile(r"^(prezzo per|tassa|interessi|spese|preis für|gebühr|zins|prix pour|frais|intérêts)", re.I)


def counterparty_of(lines: list[str]) -> str:
    """Who was paid / who paid, from the description lines of one transaction."""
    if not lines:
        return ""
    if _BANK_FEE_TYPES.match(lines[0]):
        return "POSTFINANCE"
    body = []
    for ln in lines[1:]:
        if _STOP.match(ln):
            break
        body.append(ln)
    iban_at = next((i for i, ln in enumerate(body) if _IBAN.match(ln.replace(" ", ""))), None)
    candidates = body[iban_at + 1:] if iban_at is not None else body
    for ln in candidates:
        if not any(p.search(ln) for p in _NOISE) and not _IBAN.match(ln.replace(" ", "")):
            return ln.lstrip(", ").strip()
    return lines[0]


def rows_to_result(rows: list[Row], header_text: str, account_id: str) -> tuple[SyncResult, list[str]]:
    """Group table rows into transactions. Returns the result and a list of consistency warnings."""
    result = SyncResult()
    m = re.search(r"IBAN\s+((?:[A-Z]{2}\d{2})(?:\s?[A-Z0-9]{1,4})+?)\s+([A-Z]{3})\b", header_text)
    currency = m.group(2) if m else "CHF"
    result.iban = m.group(1).replace(" ", "") if m else None

    txs: list[_Tx] = []
    opening = closing = None
    totals: tuple[float | None, float | None] | None = None
    current: _Tx | None = None
    last_date: str | None = None
    finished = False
    for r in rows:
        if finished:
            break
        if r.date:
            last_date = r.date
        if BALANCE_ROW.match(r.text):
            if opening is None and not txs:
                opening = r.saldo
            else:
                closing = r.saldo
                finished = True          # what follows is boilerplate
            current = None
            continue
        if TOTAL_ROW.match(r.text):
            totals = (r.credit, r.debit)
            current = None
            continue
        if r.credit is not None or r.debit is not None:
            amount = (r.credit or 0.0) - (r.debit or 0.0)
            current = _Tx(date=last_date or "", amount=round(amount, 2), valuta=r.valuta,
                          lines=[r.text] if r.text else [], saldo=r.saldo)
            txs.append(current)
        elif current is not None:
            if r.text:
                current.lines.append(r.text)
            if r.saldo is not None:
                current.saldo = r.saldo

    seen: dict = {}
    for t in txs:
        d = parse_date(t.date)
        if d is None:
            continue
        cp = counterparty_of(t.lines)
        desc = " ".join(t.lines)
        key = (d, t.amount, desc)
        seen[key] = seen.get(key, 0) + 1
        result.transactions.append({
            "id": stable_id("pfpdf", account_id, d, t.amount, desc, seen[key]),
            "account_id": account_id, "date": d.isoformat(), "amount": t.amount, "currency": currency,
            "description": desc, "counterparty": cp, "pending": False,
            "raw": {"valuta": t.valuta, "saldo": t.saldo},
        })

    warnings = []
    if closing is not None:
        result.balances[currency] = closing
    if opening is not None and closing is not None:
        net = round(sum(t.amount for t in txs), 2)
        if abs(opening + net - closing) > 0.005:
            warnings.append(f"Saldo iniziale {opening:.2f} + movimenti {net:.2f} ≠ saldo finale {closing:.2f}")
    if totals and totals != (None, None):
        cr = round(sum(t.amount for t in txs if t.amount > 0), 2)
        db = round(-sum(t.amount for t in txs if t.amount < 0), 2)
        if (totals[0] is not None and abs(totals[0] - cr) > 0.005) or (totals[1] is not None and abs(totals[1] - db) > 0.005):
            warnings.append(f"Totali letti {cr:.2f}/{db:.2f} diversi da quelli dell'estratto {totals[0]}/{totals[1]}")
    running = opening
    for t in txs:   # the running balance printed at the end of each day must match
        if running is not None:
            running = round(running + t.amount, 2)
            if t.saldo is not None and abs(running - t.saldo) > 0.005:
                warnings.append(f"Saldo progressivo non coerente il {t.date}: {running:.2f} invece di {t.saldo:.2f}")
                running = t.saldo
    if not result.transactions:
        raise PostFinancePDFError("Nessun movimento trovato: il PDF non sembra un estratto conto PostFinance.")
    return result, warnings


def is_postfinance_pdf(content: bytes) -> bool:
    return content[:5] == b"%PDF-" and b"PostFinance" in content[:200000]


def parse_postfinance_pdf(content: bytes, account_id: str) -> tuple[SyncResult, list[str]]:
    header, rows = extract_rows(content)
    if not rows:
        raise PostFinancePDFError("Tabella dei movimenti non trovata nel PDF.")
    return rows_to_result(rows, header, account_id)
