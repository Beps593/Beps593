"""PostFinance PDF statements.

The PDF is generated here with invented data, reproducing the layout of a real statement: column
positions, dates printed once per day, balances once per day, multi-line descriptions that cross a
page break, vertical text in the margin, "Totale" and "Stato del conto" rows.
"""
import io

import pytest

from ironwallet.categorizer import categorize
from ironwallet.connectors.postfinance_pdf import (PostFinancePDFError, Row, counterparty_of,
                                                   parse_postfinance_pdf, rows_to_result)
from ironwallet.db import Database
from ironwallet.service import IronWallet

HEADER = "Conto privato\nEstratto conto 01.11.2026 - 30.11.2026\nIBAN CH12 0900 0000 1234 5678 9 CHF\n"

# (date, [text lines], credit, debit, valuta, saldo)
TXS = [
    ("31.10.26", ["Stato del conto"], None, None, None, "1 000.00"),
    ("01.11.26", ["APPLE PAY ACQUISTO/SHOPPING", "ONLINE DEL 31.10.2026", "CARTA N° XXXX0000",
                  "SBB CFF FFS MOBILE TIC", "BERN"], None, "34.00", "31.10.26", None),
    (None, ["ACQUISTO/SHOPPING ONLINE", "DEL 31.10.2026", "USD 5.00 AL CORSO DI CAMBIO DI", "0.8400",
            "1.5% TASSA DI ELABORAZIONE", "CHF 0.06", "CARTA N° XXXX0000", "EXAMPLE SHOP", "MIAMI"],
     None, "4.26", "31.10.26", "961.74"),
    ("05.11.26", ["ADDEBITO", "CH0000000000000000001", "CASSA MALATI ESEMPIO SA", "VIA FITTIZIA 1", "6900 LUGANO"],
     None, "300.00", "05.11.26", "661.74"),
    ("25.11.26", ["ACCREDITO", "MITTENTE:", "DATORE DI LAVORO SA", "VIA INVENTATA 2", "COMUNICAZIONI:",
                  "SALARZAHLUNG", "RIFERIMENTI:", "ABC123"], "5 000.00", None, "25.11.26", None),
    (None, ["TWINT INVIO DI DENARO DEL", "25.11.2026", "AL NUMERO DI CELLULARE", "+41790000000", ", MAMMA",
            "COMUNICAZIONI:", "REGALO"], None, "100.00", "25.11.26", None),
    (None, ["ACQUISTO/SHOPPING ONLINE", "DEL 25.11.2026", "CARTA N° XXXX0000", "REVOLUT**0000*", "ZURICH"],
     None, "1 200.00", "25.11.26", None),
    (None, ["PAGAMENTO ALL'ESTERO (SEPA)", "EUR 50.00 AL CORSO DI CAMBIO", "DI 0.9300", "BANCA ESEMPIO",
            "VIA DE GASPERI 3", "IT00X0000000000000000000000", "MARIO BIANCHI", "RIFERIMENTO DEL MITTENTE:",
            "FATTURA 1"], None, "46.50", "26.11.26", None),
    (None, ["PAGAMENTO ALL'ESTERO (SEPA)", "EUR 50.00 AL CORSO DI CAMBIO", "DI 0.9300", "BANCA ESEMPIO",
            "IT00X0000000000000000000000", "MARIO BIANCHI", "RIFERIMENTO DEL MITTENTE:", "FATTURA 2"],
     None, "46.50", "26.11.26", "4 268.74"),
    ("29.11.26", ["TWINT RICEVIMENTO DI DENARO", "DEL 29.11.2026", "DAL NUMERO DI CELLULARE", "+41790000001",
                  "ROSSI, LUCA"], "20.00", None, "29.11.26", "4 288.74"),
    ("30.11.26", ["PREZZO PER", "PACCHETTO BANCARIO SMART", "10.2026"], None, "5.00", "30.11.26", "4 283.74"),
    (None, ["Totale"], "5 020.00", "1 736.26", None, None),
    ("30.11.26", ["Stato del conto"], None, None, None, "4 283.74"),
]


def make_statement_pdf(txs=TXS, lines_per_page=30) -> bytes:
    canvas_mod = pytest.importorskip("reportlab.pdfgen.canvas")
    buf = io.BytesIO()
    c = canvas_mod.Canvas(buf, pagesize=(595.276, 841.89))
    c.setAuthor("PostFinance AG")

    def page_header(first):
        c.setFont("Helvetica", 9)
        y = 800
        if first:
            c.drawString(60, y, "PostFinance SA")
            for ln in HEADER.splitlines():
                y -= 14
                c.drawString(127, y, ln)
        y -= 30
        for x1, label in ((81.7, "Data"), (146.6, "Testo"), (354.3, "Accredito"), (433.7, "Addebito"),
                          (487.5, "Valuta"), (564.1, "Saldo")):
            x0 = {"Data": 65.2, "Testo": 127.6}.get(label)
            c.drawString(x0, y, label) if x0 else c.drawRightString(x1, y, label)
        c.saveState(); c.translate(30, 300); c.rotate(90); c.drawString(0, 0, "00000 IT 000001.00"); c.restoreState()
        return y - 16

    y, used, page = page_header(True), 0, 1
    for date, lines, credit, debit, valuta, saldo in txs:
        for i, text in enumerate(lines):
            if used >= lines_per_page:          # page break, possibly inside a transaction
                c.drawRightString(564, 40, f"Pagina {page} / 9"); c.showPage(); page += 1
                y, used = page_header(False), 0
            if i == 0:
                if date: c.drawString(65.2, y, date)
                if credit: c.drawRightString(354.3, y, credit)
                if debit: c.drawRightString(433.7, y, debit)
                if valuta: c.drawRightString(487.5, y, valuta)
            if saldo and i == 0:
                c.drawRightString(564.1, y, saldo)
            c.drawString(127.6, y, text)
            y -= 12; used += 1
    c.drawString(127.6, y - 20, "Controlli per favore l'estratto conto. 12.00 34.00")   # boilerplate after the end
    c.save()
    return buf.getvalue()


def test_pdf_statement_end_to_end():
    r, warnings = parse_postfinance_pdf(make_statement_pdf(lines_per_page=14), "pf")
    assert warnings == []                                  # totals and balances all reconcile
    got = [(t["date"], t["amount"], t["counterparty"]) for t in r.transactions]
    assert got == [
        ("2026-11-01", -34.0, "SBB CFF FFS MOBILE TIC"),
        ("2026-11-01", -4.26, "EXAMPLE SHOP"),
        ("2026-11-05", -300.0, "CASSA MALATI ESEMPIO SA"),
        ("2026-11-25", 5000.0, "DATORE DI LAVORO SA"),
        ("2026-11-25", -100.0, "MAMMA"),
        ("2026-11-25", -1200.0, "REVOLUT**0000*"),
        ("2026-11-25", -46.5, "MARIO BIANCHI"),
        ("2026-11-25", -46.5, "MARIO BIANCHI"),
        ("2026-11-29", 20.0, "ROSSI, LUCA"),
        ("2026-11-30", -5.0, "POSTFINANCE"),
    ]
    assert r.iban == "CH1209000000123456789" and r.balances == {"CHF": 4283.74}
    assert all("00000 IT" not in t["description"] for t in r.transactions)   # margin text ignored


def test_inconsistent_statement_is_reported():
    broken = [list(x) for x in TXS]
    broken[1][3] = "35.00"                                 # one amount misread
    _, warnings = parse_postfinance_pdf(make_statement_pdf([tuple(x) for x in broken]), "pf")
    assert any("saldo finale" in w for w in warnings)


def test_rows_without_pdf():
    rows = [Row(date="31.10.26", text="Stato del conto", saldo=10.0),
            Row(date="02.11.26", text="TWINT ACQUISTO/SERVIZIO DEL", debit=4.0, valuta="01.11.26"),
            Row(text="01.11.2026"), Row(text="MIGROS LUGANO"), Row(text="LUGANO (CH)"),
            Row(text="TWINT ACQUISTO/SERVIZIO DEL", debit=6.0, saldo=0.0),
            Row(text="01.11.2026"), Row(text="COOP PRONTO"),
            Row(date="30.11.26", text="Stato del conto", saldo=0.0)]
    r, warnings = rows_to_result(rows, HEADER, "pf")
    assert [(t["date"], t["counterparty"], t["amount"]) for t in r.transactions] == [
        ("2026-11-02", "MIGROS LUGANO", -4.0), ("2026-11-02", "COOP PRONTO", -6.0)]
    assert warnings == []


def test_counterparty_rules():
    assert counterparty_of(["ADDEBITO", "CH9300000000000000000", "SANITAS", "GRUNDVERSICHERUNGEN AG"]) == "SANITAS"
    assert counterparty_of(["PF PAY ACQUISTO/SHOPPING", "ONLINE DEL 04.11.2026", "DIE SCHWEIZERISCHE POST AG",
                            "HTTPS://POST.CH", "ID PAGAMENTO", "XYZ"]) == "DIE SCHWEIZERISCHE POST AG"
    assert counterparty_of(["PREZZO PER", "PACCHETTO BANCARIO SMART"]) == "POSTFINANCE"


def test_service_imports_pdf_and_is_idempotent():
    w = IronWallet(Database(":memory:"), registry={})
    pdf = make_statement_pdf()
    res = w.import_file(pdf, "estratto.pdf", "Conto privato", "PostFinance")
    assert res["imported"] == 10 and res["warnings"] == []
    assert w.accounts()[0]["balance"] == 4283.74
    cats = {t["counterparty"]: t["category"] for t in w.all_transactions()}
    assert cats["REVOLUT**0000*"] == "Trasferimenti"       # not "Assicurazioni" because of ZURICH
    assert cats["MARIO BIANCHI"] == "Altro"                # not "Utenze" because of "DE GASPERI"
    assert cats["MAMMA"] == "Denaro a persone"
    assert cats["DATORE DI LAVORO SA"] == "Stipendio"
    assert cats["EXAMPLE SHOP"] == "Altro"                 # "TASSA DI ELABORAZIONE" is not a tax payment
    assert w.import_file(pdf, "estratto.pdf", "Conto privato", "PostFinance")["new"] == 0
    with pytest.raises(Exception):
        w.import_file(b"%PDF-1.4 not a statement", "x.pdf", "X")


def test_categorizer_regressions_from_real_statements():
    assert categorize("ACQUISTO/SHOPPING ONLINE DEL 25.11.2026 CARTA N° XXXX0000 ZURICH", "REVOLUT**0000*", -100) == "Trasferimenti"
    assert categorize("PAGAMENTO EUR 45.00 AL CORSO DI CAMBIO DI 0.92", "MARIO BIANCHI", -41) == "Altro"
    assert categorize("Pagamento carta NETFLIX.COM", "", -12.99) == "Abbonamenti"
    assert categorize("VIA DE GASPERI 3", "", -10) == "Altro"
    assert categorize("Bolletta gas", "", -60) == "Casa & Utenze"


def test_duplicate_needs_identical_text():
    from ironwallet.analysis.anomalies import detect_duplicates
    base = {"date": "2026-11-26", "amount": -46.5, "counterparty": "MARIO BIANCHI", "category": "Altro"}
    two_invoices = [{**base, "id": "a", "description": "SEPA FATTURA 1"}, {**base, "id": "b", "description": "SEPA FATTURA 2"}]
    assert detect_duplicates(two_invoices) == []
    same = [{**base, "id": "a", "description": "SEPA"}, {**base, "id": "b", "description": "SEPA"}]
    assert len(detect_duplicates(same)) == 1
