"""PostFinance / Revolut / camt.053 imports and multi-currency handling.

The sample files reproduce the structure of the real exports as far as known; adjust them if a
real export from your e-banking differs.
"""
import io
import zipfile

import httpx
import pytest

from ironwallet.connectors.camt_import import CamtImportError, parse_camt
from ironwallet.connectors.csv_import import parse_amount, parse_csv
from ironwallet.db import Database
from ironwallet.fx import FX
from ironwallet.service import IronWallet

POSTFINANCE_CSV = (
    'Data dal:;="01.11.2026"\n'
    'Data al:;="30.11.2026"\n'
    'Tipo di movimento:;="Tutti i movimenti"\n'
    'Conto:;="CH93 0076 2011 6238 5295 7"\n'
    'Valuta:;="CHF"\n'
    '\n'
    "Data;Tipo di movimento;Testo d'avviso;Accredito in CHF;Addebito in CHF;Label;Categoria\n"
    '03.11.2026;Pagamento;"Acquisto/servizio del 02.11.2026 Numero carta XXXX1234 DENNER SA LUGANO";;-45.80;;Alimentari\n'
    "25.11.2026;Accredito;\"Accredito STARK INDUSTRIES SA\";6'200.00;;;Reddito\n"
    '28.11.2026;Pagamento;"Prezzo per la tenuta del conto";;-5.00;;\n'
    '\n'
    'Disclaimer:\n'
    '"Il documento è stato generato automaticamente."\n'
).encode("cp1252")

REVOLUT_CSV = (
    "Type,Product,Started Date,Completed Date,Description,Amount,Fee,Currency,State,Balance\n"
    "CARD_PAYMENT,Current,2026-11-02 12:01:10,2026-11-03 09:00:00,Migros,-23.40,0.00,CHF,COMPLETED,476.60\n"
    "EXCHANGE,Current,2026-11-04 10:00:00,2026-11-04 10:00:00,Exchanged to EUR,-100.00,0.50,CHF,COMPLETED,376.10\n"
    "EXCHANGE,Current,2026-11-04 10:00:00,2026-11-04 10:00:00,Exchanged to EUR,106.00,0.00,EUR,COMPLETED,106.00\n"
    "CARD_PAYMENT,Current,2026-11-05 20:00:00,2026-11-06 08:00:00,Trattoria Como,-42.00,0.00,EUR,COMPLETED,64.00\n"
    "CARD_PAYMENT,Current,2026-11-07 20:00:00,,Galaxus,-80.00,0.00,CHF,DECLINED,376.10\n"
    "CARD_PAYMENT,Current,2026-11-08 20:00:00,,Coop,-12.00,0.00,CHF,PENDING,\n"
)

CAMT_053 = b"""<?xml version="1.0" encoding="UTF-8"?>
<Document xmlns="urn:iso:std:iso:20022:tech:xsd:camt.053.001.04">
 <BkToCstmrStmt>
  <GrpHdr><MsgId>1</MsgId><CreDtTm>2026-12-01T06:00:00</CreDtTm></GrpHdr>
  <Stmt>
   <Id>S1</Id>
   <Acct><Id><IBAN>CH9300762011623852957</IBAN></Id><Ccy>CHF</Ccy></Acct>
   <Bal><Tp><CdOrPrtry><Cd>OPBD</Cd></CdOrPrtry></Tp><Amt Ccy="CHF">1000.00</Amt><CdtDbtInd>CRDT</CdtDbtInd><Dt><Dt>2026-11-01</Dt></Dt></Bal>
   <Bal><Tp><CdOrPrtry><Cd>CLBD</Cd></CdOrPrtry></Tp><Amt Ccy="CHF">6754.20</Amt><CdtDbtInd>CRDT</CdtDbtInd><Dt><Dt>2026-11-30</Dt></Dt></Bal>
   <Ntry>
    <Amt Ccy="CHF">412.30</Amt><CdtDbtInd>DBIT</CdtDbtInd><Sts>BOOK</Sts>
    <BookgDt><Dt>2026-11-05</Dt></BookgDt><ValDt><Dt>2026-11-05</Dt></ValDt><AcctSvcrRef>R1</AcctSvcrRef>
    <NtryDtls><TxDtls>
      <RltdPties><Cdtr><Nm>CSS Assicurazione</Nm></Cdtr></RltdPties>
      <RmtInf><Ustrd>Premio novembre</Ustrd></RmtInf>
    </TxDtls></NtryDtls>
    <AddtlNtryInf>ADDEBITO DIRETTO</AddtlNtryInf>
   </Ntry>
   <Ntry>
    <Amt Ccy="CHF">6200.00</Amt><CdtDbtInd>CRDT</CdtDbtInd><Sts>BOOK</Sts>
    <BookgDt><Dt>2026-11-25</Dt></BookgDt><AcctSvcrRef>R2</AcctSvcrRef>
    <NtryDtls><TxDtls><RltdPties><Dbtr><Pty><Nm>STARK INDUSTRIES SA</Nm></Pty></Dbtr></RltdPties>
      <RmtInf><Ustrd>Stipendio</Ustrd></RmtInf></TxDtls></NtryDtls>
   </Ntry>
   <Ntry>
    <Amt Ccy="CHF">33.50</Amt><CdtDbtInd>DBIT</CdtDbtInd><Sts>BOOK</Sts>
    <BookgDt><Dt>2026-11-26</Dt></BookgDt><AcctSvcrRef>R3</AcctSvcrRef>
    <NtryDtls>
     <TxDtls><AmtDtls><TxAmt><Amt Ccy="CHF">20.00</Amt></TxAmt></AmtDtls><CdtDbtInd>DBIT</CdtDbtInd>
       <RltdPties><Cdtr><Nm>SBB CFF FFS</Nm></Cdtr></RltdPties></TxDtls>
     <TxDtls><AmtDtls><TxAmt><Amt Ccy="CHF">13.50</Amt></TxAmt></AmtDtls><CdtDbtInd>DBIT</CdtDbtInd>
       <RltdPties><Cdtr><Nm>SERAFE AG</Nm></Cdtr></RltdPties></TxDtls>
    </NtryDtls>
   </Ntry>
  </Stmt>
 </BkToCstmrStmt>
</Document>"""


def test_swiss_amounts():
    assert parse_amount("6'200.00") == 6200.0
    assert parse_amount("1’234.50") == 1234.5
    assert parse_amount('="-45.80"') == -45.8


def test_postfinance_csv():
    r = parse_csv(POSTFINANCE_CSV, "pf")
    assert [t["amount"] for t in r.transactions] == [-45.8, 6200.0, -5.0]
    assert all(t["currency"] == "CHF" for t in r.transactions)
    assert r.transactions[0]["date"] == "2026-11-03"
    assert "DENNER" in r.transactions[0]["description"]
    assert r.iban == "CH9300762011623852957"


def test_revolut_csv():
    r = parse_csv(REVOLUT_CSV, "rev")
    descs = [(t["description"], t["amount"], t["currency"], t["pending"]) for t in r.transactions]
    assert ("Galaxus", -80.0, "CHF", False) not in descs                  # declined -> skipped
    assert ("Exchanged to EUR", -100.5, "CHF", False) in descs             # fee subtracted
    assert ("Coop", -12.0, "CHF", True) in descs                           # pending kept, flagged
    assert r.transactions[0]["date"] == "2026-11-03"                       # completed date preferred
    exch = [t for t in r.transactions if t["description"].startswith("Exchanged")]
    assert all(t["category_hint"] == "Trasferimenti" for t in exch)
    assert r.balances == {"CHF": 376.10, "EUR": 64.0}


def test_camt053():
    r = parse_camt(CAMT_053, "pf")
    amounts = sorted((t["counterparty"], t["amount"]) for t in r.transactions)
    assert amounts == [("CSS Assicurazione", -412.3), ("SBB CFF FFS", -20.0), ("SERAFE AG", -13.5),
                       ("STARK INDUSTRIES SA", 6200.0)]
    assert r.balances == {"CHF": 6754.20}
    assert r.iban == "CH9300762011623852957"
    with pytest.raises(CamtImportError):
        parse_camt(b"<foo/>", "x")


def _wallet():
    return IronWallet(Database(":memory:"), registry={})


def test_multi_currency_import_creates_one_account_per_currency():
    w = _wallet()
    res = w.import_file(REVOLUT_CSV.encode(), "revolut.csv", "Revolut", "Revolut")
    assert res["currencies"] == ["CHF", "EUR"]
    accs = {a["currency"]: a for a in w.accounts()}
    assert accs["EUR"]["name"] == "Revolut (EUR)" and accs["EUR"]["balance"] == 64.0
    eur_tx = next(t for t in w.all_transactions() if t["description"] == "Trattoria Como")
    assert eur_tx["original_currency"] == "EUR" and eur_tx["original_amount"] == -42.0
    assert eur_tx["currency"] == "CHF" and eur_tx["amount"] == pytest.approx(-42.0 * w.fx.rate("EUR"), abs=0.01)
    # importing the same file again adds nothing
    assert w.import_file(REVOLUT_CSV.encode(), "revolut.csv", "Revolut", "Revolut")["new"] == 0


def test_zip_with_camt_and_csv():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("estratto.xml", CAMT_053)
        z.writestr("movimenti.csv", POSTFINANCE_CSV)
    w = _wallet()
    res = w.import_file(buf.getvalue(), "export.zip", "PostFinance", "PostFinance")
    assert res["imported"] == 7 and w.accounts()[0]["iban"] == "CH9300762011623852957"


def test_fx_refresh_and_recompute():
    w = _wallet()
    w.import_file(REVOLUT_CSV.encode(), "r.csv", "Revolut")
    client = httpx.Client(transport=httpx.MockTransport(
        lambda req: httpx.Response(200, json={"base": "CHF", "rates": {"EUR": 1.25, "USD": 1.1}})))
    assert w.fx.refresh(client)["ok"]
    assert w.fx.rate("EUR") == pytest.approx(0.8)
    t = next(t for t in w.all_transactions() if t["description"] == "Trattoria Como")
    assert t["amount"] == pytest.approx(-33.6)
    offline = httpx.Client(transport=httpx.MockTransport(lambda req: httpx.Response(503)))
    assert FX(w.db).refresh(offline)["ok"] is False                       # never raises
