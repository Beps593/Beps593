import pytest

from ironwallet.connectors.csv_import import CSVImportError, parse_amount, parse_csv, parse_date


def test_parse_amount_formats():
    assert parse_amount("1.234,56") == 1234.56
    assert parse_amount("-12,30 €") == -12.30
    assert parse_amount("1,234.56") == 1234.56
    assert parse_amount("(45.00)") == -45.0
    assert parse_amount("") is None


def test_parse_date_formats():
    assert str(parse_date("03/11/2026")) == "2026-11-03"
    assert str(parse_date("2026-11-03")) == "2026-11-03"
    assert parse_date("non una data") is None


def test_italian_bank_export_with_preamble_and_split_columns():
    content = (
        "Estratto conto;;;;\n"
        "Intestatario: Mario Rossi;;;;\n"
        ";;;;\n"
        "Data contabile;Data valuta;Descrizione operazione;Entrate;Uscite\n"
        "02/11/2026;02/11/2026;Pagamento POS CONAD;;35,20\n"
        "27/11/2026;27/11/2026;Stipendio novembre;2.100,00;\n"
        "28/11/2026;28/11/2026;Pagamento POS CONAD;;35,20\n"
        "28/11/2026;28/11/2026;Pagamento POS CONAD;;35,20\n"
    ).encode("utf-8")
    r = parse_csv(content, "acc")
    amounts = [t["amount"] for t in r.transactions]
    assert amounts == [-35.2, 2100.0, -35.2, -35.2]
    assert len({t["id"] for t in r.transactions}) == 4      # identical rows are kept, with distinct ids
    # re-import is idempotent: same ids
    assert [t["id"] for t in parse_csv(content, "acc").transactions] == [t["id"] for t in r.transactions]


def test_english_single_amount_column():
    r = parse_csv("Date,Description,Amount,Currency\n2026-11-02,Coffee,-3.50,USD\n", "acc")
    assert r.transactions[0]["amount"] == -3.5 and r.transactions[0]["currency"] == "USD"


def test_unrecognised_header():
    with pytest.raises(CSVImportError):
        parse_csv("foo;bar\n1;2\n", "acc")
