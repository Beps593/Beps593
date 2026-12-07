"""Import of CSV statements from any bank or app.

Auto-detects delimiter, encoding, header row (banks often add a preamble), Italian / German /
French / English column names, a single amount column or separate credit/debit columns,
Italian (1.234,56) and Swiss (1'234.56) number formats.

Specific handling:
  * PostFinance (e-finance export): "Accredito in CHF"/"Addebito in CHF" columns, IBAN and
    currency in the preamble, ="..." quoted cells, footer disclaimer.
  * Revolut: "Fee" column subtracted from the amount, declined/reverted rows skipped, pending
    rows marked, per-currency balances taken from the "Balance" column, exchanges between your
    own pockets marked as transfers.
"""
from __future__ import annotations

import csv
import io
import re
from datetime import date, datetime

from .base import SyncResult, stable_id

DATE_COLS = ["data contabile", "data operazione", "data", "booking date", "date", "completed date",
             "started date", "buchungsdatum", "datum", "date de comptabilisation", "data registrazione",
             "data valuta", "value date"]
AMOUNT_COLS = ["importo", "importo (eur)", "importo eur", "amount", "betrag", "montant", "lordo", "gross",
               "ammontare", "valore"]
IN_COLS = ["accredito", "entrate", "accrediti", "avere", "credit", "gutschrift", "crédit", "credito", "money in"]
OUT_COLS = ["addebito", "uscite", "addebiti", "dare", "debit", "lastschrift", "débit", "debito", "money out"]
DESC_COLS = ["testo d'avviso", "testo di avviso", "avisierungstext", "texte de notification", "descrizione",
             "descrizione operazione", "causale", "dettagli", "description", "details", "buchungstext",
             "memo", "note", "libellé", "concetto"]
CP_COLS = ["beneficiario", "controparte", "esercente", "payee", "merchant", "ordinante", "empfänger"]
CUR_COLS = ["currency", "divisa", "währung", "devise", "valuta"]
FEE_COLS = ["fee", "commissione", "gebühr", "frais"]
STATE_COLS = ["state", "stato", "status"]
TYPE_COLS = ["type", "tipo", "tipo di movimento"]
BALANCE_COLS = ["balance", "saldo", "solde", "kontostand"]

SKIP_STATES = {"declined", "reverted", "failed", "rifiutata", "annullata", "stornata"}
PENDING_STATES = {"pending", "in attesa"}

_DATE_FORMATS = ["%d.%m.%Y", "%d/%m/%Y", "%Y-%m-%d", "%d-%m-%Y", "%d/%m/%y", "%d.%m.%y", "%Y/%m/%d",
                 "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%d/%m/%Y %H:%M", "%d/%m/%Y %H:%M:%S", "%d.%m.%Y %H:%M"]
IBAN_RE = re.compile(r"\b([A-Z]{2}\d{2}(?:\s?[A-Z0-9]{4}){3,7}(?:\s?[A-Z0-9]{1,3})?)\b")


class CSVImportError(ValueError):
    pass


def _clean(cell: str) -> str:
    """PostFinance wraps some values as ="..."; strip that and surrounding quotes/spaces."""
    s = (cell or "").strip()
    if s.startswith('="') and s.endswith('"'):
        s = s[2:-1]
    return s.strip().strip('"').strip()


def parse_amount(value: str) -> float | None:
    s = _clean(value)
    for token in ("€", "EUR", "CHF", "USD", "Fr.", " ", " ", "'", "’"):
        s = s.replace(token, "")
    if not s or s in ("-", "+"):
        return None
    negative = s.startswith("(") and s.endswith(")")
    s = s.strip("()")
    if "," in s and "." in s:
        if s.rfind(",") > s.rfind("."):
            s = s.replace(".", "").replace(",", ".")     # 1.234,56
        else:
            s = s.replace(",", "")                      # 1,234.56
    elif "," in s:
        s = s.replace(",", ".")
    try:
        v = float(s)
    except ValueError:
        return None
    return -abs(v) if negative else v


def parse_date(value: str) -> date | None:
    s = _clean(value)
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    m = re.match(r"(\d{4}-\d{2}-\d{2})", s)
    if m:
        return date.fromisoformat(m.group(1))
    m = re.match(r"(\d{2}\.\d{2}\.\d{4})", s)
    return datetime.strptime(m.group(1), "%d.%m.%Y").date() if m else None


def _norm_header(h: str) -> str:
    h = _clean(h).lower()
    return re.sub(r"\s+in\s+[a-z]{3}$|\s*\([a-z]{3}\)$", "", h)   # "accredito in chf" -> "accredito"


def _find(header: list[str], candidates: list[str], exclude: set[int] = frozenset()) -> int | None:
    norm = [_norm_header(h) for h in header]
    for c in candidates:
        for i, h in enumerate(norm):
            if h == c and i not in exclude:
                return i
    for c in candidates:
        for i, h in enumerate(norm):
            if len(c) > 3 and c in h and i not in exclude:
                return i
    return None


def _decode(content: bytes | str) -> str:
    if isinstance(content, str):
        return content
    for enc in ("utf-8-sig", "cp1252"):
        try:
            return content.decode(enc)
        except UnicodeDecodeError:
            continue
    return content.decode("latin-1")


def parse_csv(content: bytes | str, account_id: str, default_currency: str = "CHF") -> SyncResult:
    text = _decode(content)
    lines = text.splitlines()
    if not lines:
        raise CSVImportError("File vuoto")
    sample = "\n".join(lines[:60])
    try:
        delimiter = csv.Sniffer().sniff(sample, delimiters=";,\t|").delimiter
    except csv.Error:
        delimiter = ";" if sample.count(";") > sample.count(",") else ","
    rows = list(csv.reader(io.StringIO(text), delimiter=delimiter))

    header_idx = None
    for i, row in enumerate(rows[:60]):
        if _find(row, DATE_COLS) is not None and (
                _find(row, AMOUNT_COLS) is not None or _find(row, OUT_COLS) is not None):
            header_idx = i
            break
    if header_idx is None:
        raise CSVImportError("Intestazione non riconosciuta: servono almeno una colonna data e una colonna importo "
                             "(es. 'Data', 'Importo' oppure 'Accredito'/'Addebito').")

    preamble = " ".join(" ".join(_clean(c) for c in r) for r in rows[:header_idx])
    iban_m = IBAN_RE.search(preamble.upper())
    file_currency = default_currency
    m = re.search(r"\b(?:valuta|währung|devise|currency)\b\s*:?\s*([A-Z]{3})\b", preamble, re.I)
    header = rows[header_idx]
    m2 = re.search(r"\b(?:in|\()\s*([A-Z]{3})\)?\s*$", " ".join(header).strip()) or re.search(
        r"(?:accredito|addebito|gutschrift|lastschrift|crédit|débit|saldo)\s+in\s+([A-Z]{3})", " ".join(header), re.I)
    if m:
        file_currency = m.group(1).upper()
    elif m2:
        file_currency = m2.group(1).upper()

    c_date = _find(header, DATE_COLS)
    c_amt = _find(header, AMOUNT_COLS)
    c_in, c_out = _find(header, IN_COLS), _find(header, OUT_COLS)
    c_desc = _find(header, DESC_COLS)
    c_cp = _find(header, CP_COLS)
    c_date2 = _find(header, DATE_COLS, exclude={c_date})   # e.g. Revolut "Started Date" when not completed yet
    used = {i for i in (c_date, c_date2, c_amt, c_in, c_out, c_desc, c_cp) if i is not None}
    c_cur = _find(header, CUR_COLS, exclude=used)
    c_fee, c_state = _find(header, FEE_COLS, used), _find(header, STATE_COLS, used)
    c_type, c_bal = _find(header, TYPE_COLS, used), _find(header, BALANCE_COLS, used)

    def cell(row: list[str], idx: int | None) -> str:
        return _clean(row[idx]) if idx is not None and idx < len(row) else ""

    txs, seen, skipped = [], {}, 0
    balances: dict[str, tuple[str, float]] = {}
    for row in rows[header_idx + 1:]:
        if not any(x.strip() for x in row):
            continue
        d = parse_date(cell(row, c_date)) or parse_date(cell(row, c_date2))
        if c_amt is not None:
            amount = parse_amount(cell(row, c_amt))
        else:
            inc, out = parse_amount(cell(row, c_in)), parse_amount(cell(row, c_out))
            amount = (inc or 0) - abs(out or 0) if (inc or out) else None
        state = cell(row, c_state).lower()
        if d is None or amount is None or amount == 0 or state in SKIP_STATES:
            skipped += 1
            continue
        fee = parse_amount(cell(row, c_fee)) or 0.0
        amount = round(amount - abs(fee), 2)
        desc, cp = cell(row, c_desc), cell(row, c_cp)
        cur = cell(row, c_cur).upper()
        cur = cur if re.fullmatch(r"[A-Z]{3}", cur) else file_currency
        kind = cell(row, c_type).upper()
        bal = parse_amount(cell(row, c_bal))
        if bal is not None and (cur not in balances or d.isoformat() >= balances[cur][0]):
            balances[cur] = (d.isoformat(), bal)
        key = (d, amount, desc, cp, cur)
        seen[key] = seen.get(key, 0) + 1   # identical rows on the same day are legit -> keep both
        txs.append({
            "id": stable_id("csv", account_id, d, amount, desc, cp, cur, seen[key]),
            "account_id": account_id, "date": d.isoformat(), "amount": amount, "currency": cur,
            "description": desc, "counterparty": cp, "pending": state in PENDING_STATES,
            "raw": {"type": kind} if kind else None,
            # Revolut: currency exchanges between your own pockets are not spending
            "category_hint": "Trasferimenti" if kind in ("EXCHANGE", "TOPUP", "TRANSFER") and
                             re.search(r"exchang|top-?up|to (chf|eur|usd|gbp)|vault|pocket|savings", desc, re.I) else None,
        })
    if not txs:
        raise CSVImportError(f"Nessun movimento valido trovato ({skipped} righe scartate).")
    return SyncResult(transactions=txs, balances={c: b for c, (_, b) in balances.items()},
                      iban=iban_m.group(1).replace(" ", "") if iban_m else None)
