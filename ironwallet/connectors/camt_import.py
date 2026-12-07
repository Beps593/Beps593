"""ISO 20022 camt.053 / camt.052 / camt.054 statements (XML), the Swiss/European bank standard.

PostFinance, UBS, Raiffeisen, cantonal banks and many EU banks export them. More reliable than CSV:
amounts, currency, sign, booking date, counterparty and remittance text are structured fields.
Supports namespaced schema versions .001.02 to .001.10 and batched entries (several TxDtls).
"""
from __future__ import annotations

import xml.etree.ElementTree as ET

from .base import SyncResult, stable_id


class CamtImportError(ValueError):
    pass


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _child(node, *path):
    """Namespace-agnostic path lookup (first match)."""
    cur = node
    for name in path:
        if cur is None:
            return None
        cur = next((c for c in cur if _local(c.tag) == name), None)
    return cur


def _children(node, name):
    return [c for c in (node if node is not None else []) if _local(c.tag) == name]


def _text(node, *path) -> str:
    n = _child(node, *path)
    return (n.text or "").strip() if n is not None and n.text else ""


def _party_name(tx, role: str) -> str:
    rp = _child(tx, "RltdPties", role)
    if rp is None:
        return ""
    return _text(rp, "Nm") or _text(rp, "Pty", "Nm")


def _remittance(node) -> str:
    rmt = _child(node, "RmtInf")
    parts = [u.text.strip() for u in _children(rmt, "Ustrd") if u.text] if rmt is not None else []
    if not parts and rmt is not None:
        ref = _text(rmt, "Strd", "CdtrRefInf", "Ref")
        if ref:
            parts.append(f"Rif. {ref}")
    return " ".join(parts)


def parse_camt(content: bytes, account_id: str) -> SyncResult:
    try:
        root = ET.fromstring(content)
    except ET.ParseError as e:
        raise CamtImportError(f"XML non valido: {e}")
    doc = next(iter(root), None)
    if doc is None or not _local(doc.tag).startswith(("BkToCstmrStmt", "BkToCstmrAcctRpt", "BkToCstmrDbtCdtNtfctn")):
        raise CamtImportError("Il file XML non è un estratto conto camt.05x")

    result = SyncResult()
    seen: dict = {}
    latest_balance_date: dict[str, str] = {}
    for stmt in [c for c in doc if _local(c.tag) in ("Stmt", "Rpt", "Ntfctn")]:
        iban = _text(stmt, "Acct", "Id", "IBAN")
        result.iban = result.iban or iban or None
        for bal in _children(stmt, "Bal"):
            code = _text(bal, "Tp", "CdOrPrtry", "Cd")
            if code not in ("CLBD", "CLAV", "ITBD"):
                continue
            amt = _child(bal, "Amt")
            cur = amt.get("Ccy", "CHF")
            value = float(amt.text) * (-1 if _text(bal, "CdtDbtInd") == "DBIT" else 1)
            d = _text(bal, "Dt", "Dt") or _text(bal, "Dt", "DtTm")[:10]
            if code == "CLBD" or cur not in result.balances:
                if d >= latest_balance_date.get(cur, ""):
                    result.balances[cur], latest_balance_date[cur] = value, d
        for ntry in _children(stmt, "Ntry"):
            if _text(ntry, "Sts") in ("PDNG", "INFO") or _text(ntry, "Sts", "Cd") in ("PDNG", "INFO"):
                pending = True
            else:
                pending = False
            if _text(ntry, "RvslInd").lower() == "true":
                continue
            sign = -1 if _text(ntry, "CdtDbtInd") == "DBIT" else 1
            amt = _child(ntry, "Amt")
            cur = amt.get("Ccy", "CHF")
            d = _text(ntry, "BookgDt", "Dt") or _text(ntry, "BookgDt", "DtTm")[:10] or _text(ntry, "ValDt", "Dt")
            info = _text(ntry, "AddtlNtryInf")
            ref = _text(ntry, "AcctSvcrRef") or _text(ntry, "NtryRef")
            details = [tx for nd in _children(ntry, "NtryDtls") for tx in _children(nd, "TxDtls")]
            split = len(details) > 1 and all(_child(tx, "Amt") is not None or
                                             _child(tx, "AmtDtls", "TxAmt", "Amt") is not None for tx in details)
            items = details if split else [details[0] if details else None]
            for i, tx in enumerate(items):
                if split:
                    a = _child(tx, "Amt")
                    if a is None:   # ElementTree nodes are falsy when childless: never use `or` here
                        a = _child(tx, "AmtDtls", "TxAmt", "Amt")
                    value, tcur = float(a.text), a.get("Ccy", cur)
                    tsign = -1 if (_text(tx, "CdtDbtInd") or _text(ntry, "CdtDbtInd")) == "DBIT" else 1
                else:
                    value, tcur, tsign = float(amt.text), cur, sign
                amount = round(tsign * value, 2)
                cp = (_party_name(tx, "Cdtr") if amount < 0 else _party_name(tx, "Dbtr")) if tx is not None else ""
                desc = " ".join(x for x in ((_remittance(tx) if tx is not None else ""), info) if x).strip()
                tx_ref = (_text(tx, "Refs", "AcctSvcrRef") or _text(tx, "Refs", "EndToEndId")) if tx is not None else ""
                key = (d, amount, desc, cp)
                seen[key] = seen.get(key, 0) + 1
                tid = stable_id("camt", account_id, ref, tx_ref, i, d, amount, desc, cp, seen[key])
                result.transactions.append({
                    "id": tid, "account_id": account_id, "date": d, "amount": amount, "currency": tcur,
                    "description": desc, "counterparty": cp, "pending": pending, "raw": None,
                })
    if not result.transactions:
        raise CamtImportError("Nessun movimento trovato nel file camt.")
    return result
