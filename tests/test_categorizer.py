from ironwallet.categorizer import categorize, merchant_key


def test_italian_merchants():
    assert categorize("Pagamento POS ESSELUNGA 123", "", -40) == "Spesa alimentare"
    assert categorize("Addebito SDD", "ENEL ENERGIA", -70) == "Casa & Utenze"
    assert categorize("Pagamento carta NETFLIX.COM", "", -12.99) == "Abbonamenti"
    assert categorize("Bonifico a vostro favore STIPENDIO", "", 2000) == "Stipendio"
    assert categorize("Prelievo ATM bancomat", "", -50) == "Prelievi"     # not ATM (Milan transport)
    assert categorize("Abbonamento mensile ATM Milano", "", -39) == "Trasporti"  # transit pass


def test_sign_aware_fallbacks():
    assert categorize("qualcosa di strano", "", -5) == "Altro"
    assert categorize("qualcosa di strano", "", 5) == "Entrate varie"


def test_merchant_key_strips_noise():
    a = merchant_key("", "Pagamento POS ESSELUNGA 123 del 12/03/2026")
    b = merchant_key("", "PAG. POS esselunga 987")
    assert a == b == "esselunga"
