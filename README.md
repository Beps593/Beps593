# IronWallet

Budget planner personale con interfaccia HUD in stile J.A.R.V.I.S.
Scarica entrate e uscite dalle tue banche e app, individua le **uscite dubbie** e pianifica **budget, obiettivi e investimenti**.

I dati restano sul tuo computer, in un database SQLite locale. Il server ascolta solo su `127.0.0.1`.

## Avvio rapido

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env          # facoltativo: credenziali open banking, nome con cui ti chiama J.A.R.V.I.S.
uvicorn ironwallet.api:app --host 127.0.0.1 --port 8000
```

Apri <http://127.0.0.1:8000> e premi **Avvia simulazione**, oppure scrivi "carica demo" a J.A.R.V.I.S.: sei mesi di movimenti realistici, con alcune anomalie inserite apposta, per provare tutto senza collegare una banca.

Test: `python3 -m pytest`

## Funzionalità

| Area | Cosa fa |
|---|---|
| **Fonti** | Open banking PSD2 (GoCardless Bank Account Data: Intesa, UniCredit, Fineco, Poste, BPER, N26, Revolut…), import CSV da qualsiasi banca o app (PayPal, Satispay, Revolut…), dati dimostrativi |
| **Scansione** | Categorizzazione automatica tarata sugli esercenti italiani; le categorie corrette a mano restano bloccate nelle sincronizzazioni successive |
| **Uscite dubbie** | Addebiti doppi · micro-addebiti di prova da esercenti sconosciuti (tipici delle carte clonate) · importi fuori norma per categoria (z-score robusto mediana/MAD) · importi elevati verso nuovi beneficiari · aumenti di prezzo degli abbonamenti · addebiti in valuta estera · commissioni bancarie. Per ogni segnalazione scegli "È legittima" oppure "Non la riconosco" |
| **Ricorrenti** | Rileva abbonamenti, bollette, affitto e PAC; calcola il costo annuo e la data del prossimo addebito; segnala gli abbonamenti non più attivi |
| **Budget** | Limiti per categoria con proiezione di fine mese (non conta due volte l'affitto già pagato) e proposta automatica 50/30/20 basata sulle tue medie |
| **Obiettivi** | Ripartisce il surplus medio mensile tra gli obiettivi in ordine di priorità e scadenza, calcola la rata necessaria (anche con rendimento composto) e la data stimata di arrivo, e suggerisce un fondo di emergenza pari a 3-6 mesi di spese |
| **Investimenti** | Simulatore PAC con 3 scenari (2% / 5% / 7,5%), capitalizzazione mensile e valore reale al netto dell'inflazione |
| **J.A.R.V.I.S.** | Assistente in italiano, anche a voce (Web Speech API): "riepilogo", "uscite dubbie", "quanto ho speso in ristoranti il mese scorso", "posso permettermi 500 euro?", "investi 200 al mese per 15 anni", "sincronizza". Funziona interamente offline |

## Collegare le banche (open banking)

1. Crea un account su **GoCardless Bank Account Data** (bankaccountdata.gocardless.com) e genera le chiavi in *User secrets*.
2. Inseriscile in `.env` (`GOCARDLESS_SECRET_ID`, `GOCARDLESS_SECRET_KEY`) e riavvia.
3. In **Connessioni** cerca la tua banca: vieni reindirizzato al sito della banca per dare il consenso in sola lettura. IronWallet non vede mai le tue credenziali.
4. Il consenso dura 90 giorni (limite PSD2), poi va rinnovato. Alcune banche consentono circa 4 download al giorno per conto.

> Nota: verifica che GoCardless accetti ancora nuove registrazioni per il prodotto Bank Account Data. In alternativa il connettore è facile da replicare per altri aggregatori PSD2 (Salt Edge, Tink, TrueLayer, Yapily): vedi sotto.

Per le fonti senza API (carte prepagate, Satispay, broker) usa l'**import CSV**. Il parser riconosce da solo separatore, righe di intestazione aggiuntive, colonne in italiano o inglese, colonna unica "Importo" oppure "Entrate"/"Uscite" separate, e il formato numerico `1.234,56`. Reimportare lo stesso file non crea duplicati.

## Architettura

```
ironwallet/
  api.py              FastAPI: REST + interfaccia statica
  service.py          orchestrazione: sync, import, overview
  db.py               SQLite (connessioni, conti, movimenti, revisioni, budget, obiettivi)
  categorizer.py      regole di categoria + normalizzazione esercenti
  planner.py          budget 50/30/20, proiezioni, piano obiettivi, PAC, "posso permettermelo?"
  assistant.py        J.A.R.V.I.S. (intent in italiano, offline)
  analysis/
    stats.py          cashflow, categorie, medie
    recurring.py      pagamenti ricorrenti
    anomalies.py      rilevamento uscite dubbie
  connectors/
    base.py           interfaccia Connector.fetch(config) -> SyncResult
    gocardless.py     open banking PSD2
    csv_import.py     estratti conto CSV
    demo.py           dati simulati
  static/             HUD (HTML/CSS/JS vanilla, nessuna build)
tests/                pytest
```

**Aggiungere una fonte:** crea una sottoclasse di `Connector` con `fetch(config) -> SyncResult` (conti + movimenti, importi negativi per le uscite) e registrala in `connectors/__init__.py`.

## Sicurezza

- Accesso alle banche solo in lettura: IronWallet non può disporre pagamenti.
- Database locale (`data/ironwallet.db`, escluso da git). Su un portatile conviene la cifratura del disco (FileVault/BitLocker/LUKS).
- Non esporre il server su Internet: non ha autenticazione, è pensato per uso personale in locale.
- Le simulazioni e i suggerimenti non costituiscono consulenza finanziaria.

## Prossimi passi possibili

- Assistente basato su un LLM (es. Claude) per domande libere, da attivare in modo esplicito perché invierebbe dati finanziari a un servizio esterno
- Notifiche (Telegram/email) per le segnalazioni con priorità alta
- Sincronizzazione pianificata e rinnovo guidato del consenso PSD2
- Patrimonio investito: saldi dei broker e andamento del portafoglio
- Login e cifratura del database se lo si vuole usare da più dispositivi
