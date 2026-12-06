"""Import of CSV/Excel-exported statements from any bank or app (PayPal, Satispay, Revolut, ...).

Auto-detects delimiter, header row (banks often add a preamble), Italian or English column
names, single "Importo" column or separate "Entrate"/"Uscite" columns, Italian number format.
"""
from __future__ import annotations

import csv
import io
import re
from datetime import date, datetime

from .base import SyncResult, stable_id

DATE_COLS = ["data contabile", "data operazione", "data", "booking date", "date", "started date",
             "completed date", "data valuta", "value date"]
AMOUNT_COLS = ["importo", "importo (eur)", "importo eur", "amount", "lordo", "gross", "ammontare", "valore"]
IN_COLS = ["entrate", "accrediti", "avere", "credit", "in", "money in"]
OUT_COLS = ["uscite", "addebiti", "dare", "debit", "out", "money out"]
DESC_COLS = ["descrizione", "descrizione operazione", "causale", "dettagli", "description", "details",
             "memo", "note", "concetto"]
CP_COLS = ["beneficiario", "controparte", "esercente", "nome", "name", "payee", "merchant", "ordinante"]
CUR_COLS = ["valuta", "divisa", "currency"]

_DATE_FORMATS = ["%d/%m/%Y", "%Y-%m-%d", "%d-%m-%Y", "%d.%m.%Y", "%d/%m/%y", "%Y/%m/%d", "%Y-%m-%d %H:%M:%S",
                 "%d/%m/%Y %H:%M", "%d/%m/%Y %H:%M:%S"]


class CSVImportError(ValueError):
    pass


def parse_amount(value: str) -> float | None:
    s = (value or "").strip().replace("€", "").replace("EUR", "").replace(" ", "").replace(" ", "")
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
    s = (value or "").strip()
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    m = re.match(r"(\d{4}-\d{2}-\d{2})", s)
    return date.fromisoformat(m.group(1)) if m else None


def _find(header: list[str], candidates: list[str]) -> int | None:
    norm = [h.strip().lower() for h in header]
    for c in candidates:
        if c in norm:
            return norm.index(c)
    for c in candidates:
        for i, h in enumerate(norm):
            if len(c) > 3 and c in h:
                return i
    return None


def parse_csv(content: bytes | str, account_id: str, default_currency: str = "EUR") -> SyncResult:
    text = content.decode("utf-8-sig", errors="replace") if isinstance(content, bytes) else content
    lines = text.splitlines()
    if not lines:
        raise CSVImportError("File vuoto")
    sample = "\n".join(lines[:50])
    try:
        delimiter = csv.Sniffer().sniff(sample, delimiters=";,\t|").delimiter
    except csv.Error:
        delimiter = ";" if sample.count(";") > sample.count(",") else ","
    rows = list(csv.reader(io.StringIO(text), delimiter=delimiter))

    header_idx = None
    for i, row in enumerate(rows[:40]):
        if _find(row, DATE_COLS) is not None and (
                _find(row, AMOUNT_COLS) is not None or _find(row, OUT_COLS) is not None):
            header_idx = i
            break
    if header_idx is None:
        raise CSVImportError("Intestazione non riconosciuta: servono almeno una colonna data e una colonna importo "
                             "(es. 'Data', 'Importo' oppure 'Entrate'/'Uscite').")
    header = rows[header_idx]
    c_date = _find(header, DATE_COLS)
    c_amt = _find(header, AMOUNT_COLS)
    c_in, c_out = _find(header, IN_COLS), _find(header, OUT_COLS)
    c_desc, c_cp, c_cur = _find(header, DESC_COLS), _find(header, CP_COLS), _find(header, CUR_COLS)

    def cell(row: list[str], idx: int | None) -> str:
        return row[idx].strip() if idx is not None and idx < len(row) else ""

    txs, seen, skipped = [], {}, 0
    for row in rows[header_idx + 1:]:
        if not any(x.strip() for x in row):
            continue
        d = parse_date(cell(row, c_date))
        if c_amt is not None:
            amount = parse_amount(cell(row, c_amt))
        else:
            inc, out = parse_amount(cell(row, c_in)), parse_amount(cell(row, c_out))
            amount = (inc or 0) - abs(out or 0) if (inc or out) else None
        if d is None or amount is None or amount == 0:
            skipped += 1
            continue
        desc, cp = cell(row, c_desc), cell(row, c_cp)
        cur = cell(row, c_cur).upper()
        cur = cur if re.fullmatch(r"[A-Z]{3}", cur) else default_currency
        key = (d, amount, desc, cp)
        seen[key] = seen.get(key, 0) + 1   # identical rows on the same day are legit duplicates -> keep both
        txs.append({
            "id": stable_id("csv", account_id, d, amount, desc, cp, seen[key]),
            "account_id": account_id, "date": d.isoformat(), "amount": amount, "currency": cur,
            "description": desc, "counterparty": cp, "pending": False, "raw": None,
        })
    if not txs:
        raise CSVImportError(f"Nessun movimento valido trovato ({skipped} righe scartate).")
    return SyncResult(transactions=txs)
