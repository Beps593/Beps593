"""Rule-based categorisation tuned for Italian bank statements."""
from __future__ import annotations

import re

# Category -> (bucket, keywords). Bucket is used by the 50/30/20 planner:
# "needs" (necessità), "wants" (desideri), "savings" (risparmio), "income", "neutral".
CATEGORIES: dict[str, tuple[str, list[str]]] = {
    "Stipendio": ("income", ["stipendio", "emolumenti", "salary", "retribuzione", "busta paga", "accredito competenze"]),
    "Entrate varie": ("income", ["rimborso", "bonifico a vostro favore", "cashback", "interessi creditori", "refund"]),
    "Prelievi": ("wants", ["prelievo", "atm withdrawal", "bancomat"]),
    "Affitto & Mutuo": ("needs", ["affitto", "canone locazione", "mutuo", "rata mutuo", "condominio"]),
    "Casa & Utenze": ("needs", ["enel", "a2a", "hera", "iren", "edison", "eni plenitude", "acea", "sorgenia",
                                "tim ", "vodafone", "windtre", "wind tre", "iliad", "fastweb", "ho. mobile",
                                "very mobile", "bolletta", "gas", "luce", "acqua", "tari", "ikea", "leroy merlin"]),
    "Spesa alimentare": ("needs", ["esselunga", "conad", "coop", "carrefour", "lidl", "eurospin", "aldi", "pam ",
                                   "despar", "famila", "iper", "md spa", "penny", "bennet", "tigros", "naturasi",
                                   "supermercato", "alimentari", "panificio", "macelleria", "simply"]),
    "Carburante": ("needs", ["eni ", "enilive", "q8", "ip ", "tamoil", "esso", "shell", "api ", "carburant",
                             "distributore", "benzina"]),
    "Trasporti": ("needs", ["trenitalia", "italo", "atm ", "atac", "gtt", "uber", "freenow", "free now",
                            "telepass", "autostrad", "parcheggio", "easypark", "mytaxi", "bolt", "car2go",
                            "enjoy", "share now", "bus", "metro"]),
    "Salute": ("needs", ["farmacia", "parafarmacia", "medico", "dentist", "ospedale", "asl", "ticket sanitario",
                         "clinica", "ottica", "analisi"]),
    "Assicurazioni": ("needs", ["assicuraz", "unipol", "generali", "allianz", "axa", "prima.it", "linear",
                                "genertel", "zurich", "polizza"]),
    "Istruzione": ("needs", ["universit", "scuola", "libreria", "corso", "udemy", "coursera", "tasse universitarie"]),
    "Abbonamenti": ("wants", ["netflix", "spotify", "disney", "amazon prime", "prime video", "dazn", "now tv",
                              "sky ", "apple.com/bill", "icloud", "google one", "youtube premium", "chatgpt",
                              "openai", "adobe", "microsoft 365", "playstation", "xbox", "palestra",
                              "virgin active", "mcfit", "audible", "abbonamento", "claude.ai", "anthropic"]),
    "Ristoranti & Bar": ("wants", ["ristorante", "pizzeria", "trattoria", "osteria", "bar ", "caffe", "caffè",
                                   "mcdonald", "burger king", "kfc", "just eat", "deliveroo", "glovo",
                                   "sushi", "pub ", "gelateria", "pasticceria", "starbucks", "autogrill"]),
    "Shopping": ("wants", ["amazon", "zalando", "zara", "h&m", "decathlon", "mediaworld", "unieuro", "euronics",
                           "apple store", "shein", "temu", "aliexpress", "ebay", "primark", "ovs", "douglas",
                           "sephora", "feltrinelli"]),
    "Svago": ("wants", ["cinema", "teatro", "concerto", "ticketone", "museo", "steam", "booking.com/exp",
                        "bowling", "discoteca", "stadio"]),
    "Viaggi": ("wants", ["booking", "airbnb", "ryanair", "easyjet", "ita airways", "wizz", "expedia", "hotel",
                         "volotea", "vueling", "trivago"]),
    "Tasse & Commissioni": ("needs", ["f24", "agenzia entrate", "commissione", "canone conto", "imposta di bollo",
                                      "bollo", "spese tenuta", "pagopa", "multa", "sanzione"]),
    "Investimenti": ("savings", ["directa", "fineco", "degiro", "scalable", "trade republic", "moneyfarm",
                                 "etf", "pac ", "fondo pensione", "satispay risparmi", "conto deposito",
                                 "buoni fruttiferi", "btp", "investimento"]),
    "Trasferimenti": ("neutral", ["giroconto", "trasferimento tra conti", "ricarica carta", "postepay ricarica",
                                  "ricarica paypal"]),
    "Altro": ("wants", []),
}

INCOME_FALLBACK = "Entrate varie"
EXPENSE_FALLBACK = "Altro"


def bucket_of(category: str | None) -> str:
    return CATEGORIES.get(category or "", ("wants", []))[0]


def category_names() -> list[str]:
    return list(CATEGORIES.keys())


def categorize(description: str, counterparty: str, amount: float) -> str:
    text = f" {counterparty} {description} ".lower()
    text = re.sub(r"\s+", " ", text)
    for cat, (bucket, keywords) in CATEGORIES.items():
        if amount > 0 and bucket not in ("income", "neutral", "savings"):
            continue
        if amount < 0 and bucket == "income":
            continue
        if any(k in text for k in keywords):
            return cat
    return INCOME_FALLBACK if amount > 0 else EXPENSE_FALLBACK


_PREFIXES = re.compile(
    r"^(pagamento|pag\.?|acquisto|operazione|addebito|sdd|pos|carta|card|n\.|nr\.?|del|presso|"
    r"bonifico|disposizione|a favore di|a|da|di|contactless|online|web|paypal \*|pp\*)\b[\s:.\-*]*",
    re.I,
)


_STOPWORDS = {"del", "dei", "della", "di", "da", "il", "la", "lo", "le", "presso", "in", "su", "per", "ore", "eur"}


def merchant_key(counterparty: str, description: str) -> str:
    """Normalised merchant identifier used to group transactions of the same payee."""
    base = counterparty.strip() or description.strip()
    s = base.lower()
    s = re.sub(r"\d{2}[/.-]\d{2}([/.-]\d{2,4})?", " ", s)   # dates
    s = re.sub(r"[*#/\\_.,:;()\[\]-]", " ", s)
    s = re.sub(r"\d+", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    for _ in range(6):
        new = _PREFIXES.sub("", s).strip()
        if new == s:
            break
        s = new
    words = [w for w in s.split() if len(w) > 1 and w not in _STOPWORDS]
    return " ".join(words[:3]) or base.lower()[:20]
