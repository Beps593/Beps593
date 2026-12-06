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

Test: `pip install -r requirements-dev.txt && python3 -m pytest`

## Funzionalità

| Area | Cosa fa |
|---|---|
| **Fonti** | Import di estratti conto **CSV** e **camt.053** (ISO 20022, anche dentro uno ZIP) con supporto specifico a **PostFinance** e **Revolut**; open banking PSD2 per le banche UE/UK (GoCardless Bank Account Data); dati dimostrativi |
| **Valute** | Valuta di riferimento configurabile (predefinita CHF). Ogni movimento conserva l'importo originale e viene convertito con i tassi BCE; un conto per valuta (tasche Revolut) |
| **Scansione** | Categorizzazione automatica tarata sugli esercenti italiani; le categorie corrette a mano restano bloccate nelle sincronizzazioni successive |
| **Uscite dubbie** | Addebiti doppi · micro-addebiti di prova da esercenti sconosciuti (tipici delle carte clonate) · importi fuori norma per categoria (z-score robusto mediana/MAD) · importi elevati verso nuovi beneficiari · aumenti di prezzo degli abbonamenti · addebiti in valuta estera · commissioni bancarie. Per ogni segnalazione scegli "È legittima" oppure "Non la riconosco" |
| **Ricorrenti** | Rileva abbonamenti, bollette, affitto e PAC; calcola il costo annuo e la data del prossimo addebito; segnala gli abbonamenti non più attivi |
| **Budget** | Limiti per categoria con proiezione di fine mese (non conta due volte l'affitto già pagato) e proposta automatica 50/30/20 basata sulle tue medie |
| **Obiettivi** | Ripartisce il surplus medio mensile tra gli obiettivi in ordine di priorità e scadenza, calcola la rata necessaria (anche con rendimento composto) e la data stimata di arrivo, e suggerisce un fondo di emergenza pari a 3-6 mesi di spese |
| **Investimenti** | Simulatore PAC con 3 scenari (2% / 5% / 7,5%), capitalizzazione mensile e valore reale al netto dell'inflazione |
| **J.A.R.V.I.S.** | Assistente in italiano, anche a voce (Web Speech API): "riepilogo", "uscite dubbie", "quanto ho speso in ristoranti il mese scorso", "posso permettermi 500 franchi?", "investi 200 al mese per 15 anni", "sincronizza". Funziona interamente offline |

## PostFinance e Revolut

**PostFinance** è una banca svizzera, quindi fuori dalla PSD2 europea: non è collegabile tramite aggregatori come GoCardless. Le sue API di open banking (bLink) sono riservate ad aziende con contratto. La strada pratica è importare i documenti in **Connessioni → Importa estratto conto**:
- **estratto conto mensile in PDF**: viene letto colonna per colonna, compresi i movimenti senza data (stesso giorno del precedente), le descrizioni su più righe che continuano alla pagina successiva, gli importi originali in valuta estera e la tassa di elaborazione dell'1,5%. Il risultato viene **verificato con i totali e i saldi stampati sull'estratto**: se qualcosa non torna, l'import lo segnala. Controparte individuata per pagamenti con carta, TWINT, PF Pay, addebiti diretti, bonifici SEPA e accrediti;
- **camt.053** (XML): formato standard e strutturato, con importi, segno, controparte e saldo finale;
- **CSV** dei movimenti: riconosco le colonne "Accredito/Addebito in CHF", il "Testo d'avviso", l'IBAN nell'intestazione e i formati `6'200.00` e `="..."`.

**Revolut**: dall'app, *Estratto conto → Excel/CSV*. La colonna Fee viene sottratta, le transazioni rifiutate o stornate vengono scartate, quelle in attesa sono marcate come tali, e ogni valuta diventa un conto separato con il proprio saldo. I cambi tra le tue tasche e le ricariche contano come trasferimenti, non come spese.

Reimportare un file (o un periodo che si sovrappone) non crea doppioni. Il trasferimento PostFinance → Revolut è riconosciuto come movimento tra conti tuoi.

> I formati sono ricostruiti dalla documentazione nota: se un tuo export non viene letto bene, apri una segnalazione allegando le prime righe anonimizzate.

## Collegare le banche UE (open banking)

1. Crea un account su **GoCardless Bank Account Data** (bankaccountdata.gocardless.com) e genera le chiavi in *User secrets*.
2. Inseriscile in `.env` (`GOCARDLESS_SECRET_ID`, `GOCARDLESS_SECRET_KEY`) e riavvia.
3. In **Connessioni** cerca la tua banca: vieni reindirizzato al sito della banca per dare il consenso in sola lettura. IronWallet non vede mai le tue credenziali.
4. Il consenso dura 90 giorni (limite PSD2), poi va rinnovato. Alcune banche consentono circa 4 download al giorno per conto.

> Nota: verifica che GoCardless accetti ancora nuove registrazioni per il prodotto Bank Account Data. In alternativa il connettore è facile da replicare per altri aggregatori PSD2 (Salt Edge, Tink, TrueLayer, Yapily): vedi sotto.

Per tutte le altre fonti usa l'import: il parser CSV riconosce da solo separatore, codifica, righe di intestazione aggiuntive, colonne in italiano, tedesco, francese o inglese, colonna unica "Importo" oppure colonne separate per accrediti e addebiti, e i formati numerici `1.234,56` e `1'234.56`.

## Valute

`IRONWALLET_BASE_CURRENCY` (predefinita `CHF`) è la valuta in cui vengono calcolati totali, budget, obiettivi e uscite dubbie. I movimenti in altre valute mantengono l'importo originale (visibile nell'interfaccia) e vengono convertiti con i tassi BCE, scaricati a ogni "Scansiona" da api.frankfurter.app: viene inviato solo il codice della valuta, nessun dato personale. Offline si usano gli ultimi tassi salvati oppure valori approssimativi; puoi fissarli a mano con `IRONWALLET_FX_EUR=0.94`. La conversione usa il tasso più recente, non quello del giorno del movimento: per l'analisi del budget la differenza è trascurabile.

## Architettura

```
ironwallet/
  api.py              FastAPI: REST + interfaccia statica
  service.py          orchestrazione: sync, import, overview
  db.py               SQLite (connessioni, conti, movimenti, revisioni, budget, obiettivi)
  categorizer.py      regole di categoria + normalizzazione esercenti
  fx.py               tassi di cambio e conversione nella valuta base
  planner.py          budget 50/30/20, proiezioni, piano obiettivi, PAC, "posso permettermelo?"
  assistant.py        J.A.R.V.I.S. (intent in italiano, offline)
  analysis/
    stats.py          cashflow, categorie, medie
    recurring.py      pagamenti ricorrenti
    anomalies.py      rilevamento uscite dubbie
  connectors/
    base.py           interfaccia Connector.fetch(config) -> SyncResult
    gocardless.py     open banking PSD2
    csv_import.py     estratti conto CSV (PostFinance, Revolut, generico)
    camt_import.py    estratti conto ISO 20022 camt.053/052/054
    postfinance_pdf.py  estratti conto PDF PostFinance (con verifica dei saldi)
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
- Sincronizzazione pianificata e rinnovo guidato del consenso PSD2
- Patrimonio investito: saldi dei broker e andamento del portafoglio
- Login e cifratura del database se lo si vuole usare da più dispositivi
