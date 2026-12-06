"""Facts banks only state in the free text of a transaction."""
from __future__ import annotations

import re

from .. import config

# "USD 5.00 AL CORSO DI CAMBIO DI 0.8363" (IT) · "EUR 45.00 ZUM KURS VON" (DE) · "EUR 45.00 AU COURS DE" (FR)
_FOREIGN = re.compile(r"\b([A-Z]{3})\s+([\d' ]*\d\.\d{2})\s+(?:AL CORSO|ZUM KURS|AU COURS)", re.I)
# "1.5% TASSA DI ELABORAZIONE CHF 0.06" · "BEARBEITUNGSGEBÜHR" · "FRAIS DE TRAITEMENT"
_FX_FEE = re.compile(r"(?:tassa di elaborazione|bearbeitungsgebühr|frais de traitement)\s+[A-Z]{3}\s+([\d' ]*\d\.\d{2})", re.I)


def foreign_of(t: dict) -> tuple[str, float] | None:
    """(currency, amount) when the transaction was originally in a currency other than the base one."""
    base = config.BASE_CURRENCY
    cur = t.get("original_currency") or t.get("currency") or base
    if cur != base:
        return cur, abs(t.get("original_amount", t["amount"]))
    m = _FOREIGN.search(t.get("description", ""))
    if m and m.group(1).upper() != base:
        return m.group(1).upper(), float(m.group(2).replace("'", "").replace(" ", ""))
    return None


def fx_fee_of(t: dict) -> float:
    m = _FX_FEE.search(t.get("description", ""))
    return float(m.group(1).replace("'", "").replace(" ", "")) if m else 0.0
