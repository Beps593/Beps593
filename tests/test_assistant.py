from ironwallet.assistant import Assistant


def test_intents(wallet):
    a = Assistant(wallet)
    assert a.reply("riepilogo")["action"] == "dashboard"
    r = a.reply("quanto ho speso in ristoranti il mese scorso?")
    assert "Ristoranti & Bar" in r["reply"] and r["data"]["start"] == "2026-11-01"
    assert a.reply("ci sono uscite dubbie?")["action"] == "anomalies"
    assert "NETFLIX" in a.reply("abbonamenti")["reply"]
    assert a.reply("posso permettermi 50 euro?")["data"]["verdict"] == "sì"
    r = a.reply("investi 200 al mese per 20 anni")
    assert r["data"] == {"monthly": 200.0, "years": 20}
    assert "Non ho compreso" in a.reply("xyz")["reply"]


def test_empty_database_guides_the_user():
    from ironwallet.db import Database
    from ironwallet.service import IronWallet
    a = Assistant(IronWallet(Database(":memory:")))
    assert "carica demo" in a.reply("riepilogo")["reply"]
