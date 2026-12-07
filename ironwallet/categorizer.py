"""Rule-based categorisation tuned for Italian bank statements."""
from __future__ import annotations

import re

# Category -> (bucket, keywords). Bucket is used by the 50/30/20 planner:
# "needs" (necessità), "wants" (desideri), "savings" (risparmio), "income", "neutral".
CATEGORIES: dict[str, tuple[str, list[str]]] = {
    "Stipendio": ("income", ["salarzahlung", "salär", "lohnzahlung", "lohn", "salaire", "gehalt", "stipendio", "emolumenti", "salary", "retribuzione", "busta paga", "accredito competenze"]),
    "Entrate varie": ("income", ["ricevimento di denaro", "geld empfangen", "réception d'argent", "payment from", "rimborso imposte", "ristorno", "rimborso", "bonifico a vostro favore", "cashback", "interessi creditori", "refund"]),
    "Prelievi": ("wants", ["postomat", "geldautomat", "cash withdrawal", "prelevamento", "prelievo", "atm withdrawal", "bancomat"]),
    "Affitto & Mutuo": ("needs", ["pigione", "miete", "loyer", "ipoteca", "hypothek", "spese accessorie", "affitto", "canone locazione", "mutuo", "rata mutuo", "condominio"]),
    "Casa & Utenze": ("needs", ["swisscom", "salt mobile", "salt.", "sunrise", "wingo", "yallo", "m-budget mobile", "serafe", "billag", "ail ", "aziende industriali", "ail lugano", "aet ", "amb ", "ewz", "bkw", "romande energie", "ses ", "sig ", "ikea", "jumbo", "hornbach", "bauhaus", "enel", "a2a", "hera", "iren", "edison", "eni plenitude", "acea", "sorgenia",
                                "tim ", "vodafone", "windtre", "wind tre", "iliad", "fastweb", "ho. mobile",
                                "very mobile", "bolletta", "gas", "luce", "acqua", "tari", "ikea", "leroy merlin"]),
    "Spesa alimentare": ("needs", ["migros", "denner", "volg", "aldi suisse", "manor food", "coop pronto", "migrolino", "spar ", "landi", "alnatura", "lidl schweiz", "esselunga", "conad", "coop", "carrefour", "lidl", "eurospin", "aldi", "pam ",
                                   "despar", "famila", "iper", "md spa", "penny", "bennet", "tigros", "naturasi",
                                   "supermercato", "alimentari", "panificio", "macelleria", "simply"]),
    "Carburante": ("needs", ["socar", "agrola", "avia", "migrol", "bp ", "ruedi rüssel", "coop pronto tankstelle", "eni ", "enilive", "q8", "ip ", "tamoil", "esso", "shell", "api ", "carburant",
                             "distributore", "benzina"]),
    "Trasporti": ("needs", ["sbb", "ffs", "cff", "autopostale", "postauto", "tpl ", "arcobaleno", "mobility", "vignetta", "vignette", "parking", "trenord", "flixbus", "trenitalia", "italo", "atm ", "atac", "gtt", "uber", "freenow", "free now",
                            "telepass", "autostrad", "parcheggio", "easypark", "mytaxi", "bolt", "car2go",
                            "enjoy", "share now", "bus", "metro"]),
    "Salute": ("needs", ["apotheke", "pharmacie", "amavita", "sunstore", "medbase", "dottor", "studio medico", "ente ospedaliero", "eoc ", "ospedale regionale", "farmacia", "parafarmacia", "medico", "dentist", "ospedale", "asl", "ticket sanitario",
                         "clinica", "ottica", "analisi"]),
    "Assicurazioni": ("needs", ["cassa malati", "helsana", "css ", "swica", "sanitas", "assura", "groupe mutuel", "visana", "concordia", "kpt", "atupri", "sympany", "mobiliar", "mobiliare", "baloise", "helvetia", "vaudoise", "smile.direct", "tcs ", "assicuraz", "unipol", "generali", "allianz", "axa", "prima.it", "linear",
                                "genertel", "zurich versicherung", "zurich assicura", "zurich insurance", "polizza"]),
    "Istruzione": ("needs", ["supsi", "usi ", "eth ", "epfl", "scuola club", "klubschule", "universit", "scuola", "libreria", "corso di formazione", "corsi di", "udemy", "coursera", "tasse universitarie"]),
    "Abbonamenti": ("wants", ["revolut premium", "revolut plus", "revolut metal", "plan fee", "blick+", "teleclub", "blue tv", "swisscom tv", "zattoo", "wilmaa", "fitnesspark", "activ fitness", "update fitness", "netflix", "spotify", "disney", "amazon prime", "prime video", "dazn", "now tv",
                              "sky ", "apple.com/bill", "icloud", "google one", "youtube premium", "chatgpt",
                              "openai", "adobe", "microsoft 365", "playstation", "xbox", "palestra",
                              "virgin active", "mcfit", "audible", "abbonamento", "claude.ai", "anthropic"]),
    "Ristoranti & Bar": ("wants", ["grotto", "ristorante", "uber eats", "smood", "eat.ch", "just eat ch", "coop restaurant", "migros restaurant", "manor restaurant", "ristorante", "pizzeria", "trattoria", "osteria", "bar ", "caffe", "caffè",
                                   "mcdonald", "burger king", "kfc", "just eat", "deliveroo", "glovo",
                                   "sushi", "pub ", "gelateria", "pasticceria", "starbucks", "autogrill"]),
    "Shopping": ("wants", ["etsy", "wish.com", "vinted", "galaxus", "digitec", "brack", "interdiscount", "fust", "microspot", "manor", "globus", "jelmoli", "ochsner", "dosenbach", "c&a", "tchibo", "do it + garden", "ricardo", "tutti.ch", "amazon", "zalando", "zara", "h&m", "decathlon", "mediaworld", "unieuro", "euronics",
                           "apple store", "shein", "temu", "aliexpress", "ebay", "primark", "ovs", "douglas",
                           "sephora", "feltrinelli"]),
    "Svago": ("wants", ["instant gaming", "nintendo", "epic games", "cinestar", "pathé", "pathe", "kitag", "starticket", "ticketcorner", "see tickets", "funivia", "skipass", "bergbahn", "cinema", "teatro", "concerto", "ticketone", "museo", "steam", "booking.com/exp",
                        "bowling", "discoteca", "stadio"]),
    "Viaggi": ("wants", ["swiss int", "swiss.com", "edelweiss", "hotelplan", "kuoni", "tui", "booking", "airbnb", "ryanair", "easyjet", "ita airways", "wizz", "expedia", "hotel",
                         "volotea", "vueling", "trivago"]),
    "Tasse & Commissioni": ("needs", ["imposte", "steuer", "impôts", "amministrazione cantonale", "divisione delle contribuzioni", "tassa sul", "tassa di circolazione", "spese di tenuta", "kontoführung", "postfinance fee", "prezzo per", "commissione di cambio", "f24", "agenzia entrate", "commissione", "canone conto", "imposta di bollo",
                                      "bollo", "spese tenuta", "pagopa", "multa", "sanzione"]),
    "Investimenti": ("savings", ["pilastro 3a", "3a ", "säule 3a", "pilier 3a", "viac", "frankly", "finpension", "swissquote", "yuh", "selma", "true wealth", "postfinance e-trading", "fondo", "directa", "fineco", "degiro", "scalable", "trade republic", "moneyfarm",
                                 "etf", "pac ", "fondo pensione", "satispay risparmi", "conto deposito",
                                 "buoni fruttiferi", "btp", "investimento"]),
    "Denaro a persone": ("wants", ["invio di denaro", "geld senden", "envoi d'argent", "twint an", "send money"]),
    "Trasferimenti": ("neutral", ["exchanged to", "to chf", "to eur", "top-up", "topup", "revolut", "trasferimento conto", "bonifico proprio", "vault", "pocket", "e-banking ordine al proprio conto", "giroconto", "trasferimento tra conti", "ricarica carta", "postepay ricarica",
                                  "ricarica paypal"]),
    "Altro": ("wants", []),
}

INCOME_FALLBACK = "Entrate varie"
EXPENSE_FALLBACK = "Altro"


def bucket_of(category: str | None) -> str:
    return CATEGORIES.get(category or "", ("wants", []))[0]


def category_names() -> list[str]:
    return list(CATEGORIES.keys())


# Bank boilerplate that contains misleading words ("AL CORSO DI CAMBIO" is not a training course,
# "TASSA DI ELABORAZIONE" on a card payment is not a tax payment).
_BOILERPLATE = re.compile(
    r"[A-Z]{3}\s+[\d' ]*\d\.\d{2}\s+(al corso di cambio|zum kurs|au cours)( di| von| de)?( \d+\.\d+)?|"
    r"al corso di cambio|importo nella valuta del conto( [\d.]+)?|[\d.]+% tassa di elaborazione( chf [\d.]+)?|"
    r"bearbeitungsgebühr|frais de traitement|carta n(?:°|o\b|r\b)\.?\s*\S+|karten-?nr\.?\s*\S+|"
    r"acquisto/(shopping|servizio)|kauf/dienstleistung|achat/service|riferimento del mittente:?.*$|"
    r"comunicazioni:|mitteilungen:|importo delle spese.*$",
    re.I)

_KEYWORD_RE: dict[str, re.Pattern] = {}


def _kw_pattern(category: str) -> re.Pattern:
    """Keywords match at the start of a word ("gas" must not match "vegas"). Short keywords (<= 4
    letters) and keywords written with a trailing space must also match the end of the word."""
    if category not in _KEYWORD_RE:
        parts = []
        for k in CATEGORIES[category][1]:
            body = re.escape(k.strip())
            whole_word = k.endswith(" ") or len(k.strip()) <= 4      # "gas" must not match "gasperi"
            parts.append(rf"(?<![a-z0-9]){body}" + (r"(?![a-z0-9])" if whole_word else ""))
        _KEYWORD_RE[category] = re.compile("|".join(parts) or r"(?!x)x")
    return _KEYWORD_RE[category]


def _match(text: str, amount: float) -> str | None:
    for cat, (bucket, keywords) in CATEGORIES.items():
        if not keywords:
            continue
        if amount > 0 and bucket not in ("income", "neutral", "savings"):
            continue
        if amount < 0 and bucket == "income":
            continue
        if _kw_pattern(cat).search(text):
            return cat
    return None


def categorize(description: str, counterparty: str, amount: float) -> str:
    """The payee decides first; the (cleaned) description only if the payee says nothing."""
    cp = re.sub(r"\s+", " ", counterparty.lower()).strip()
    desc = re.sub(r"\s+", " ", _BOILERPLATE.sub(" ", description).lower()).strip()
    return (cp and _match(cp, amount)) or _match(desc, amount) or (INCOME_FALLBACK if amount > 0 else EXPENSE_FALLBACK)


_PREFIXES = re.compile(
    r"^(pagamento|pag\.?|acquisto|operazione|addebito|sdd|pos|carta|card|n\.|nr\.?|del|presso|"
    r"bonifico|disposizione|a favore di|a|da|di|contactless|online|web|paypal \*|pp\*|twint|sumup|sq|acquisto/servizio|kauf/dienstleistung|achat)\b[\s:.\-*]*",
    re.I,
)


# Bank boilerplate (PostFinance, Revolut, Italian banks) that is not part of the merchant name
_NOISE = re.compile(
    r"(acquisto/servizio|kauf/dienstleistung|achat/service|numero (di )?carta\s*\S+|karten-?nr\.?\s*\S+|"
    r"carte n[°o.]?\s*\S+|ordine e-?banking|e-?banking|ordine permanente|ordine di pagamento|addebito diretto|"
    r"\blsv\b|\bdd\b|twint\s*\*?|xxxx\d+)", re.I)

_STOPWORDS = {"sa", "ag", "gmbh", "srl", "spa", "sagl", "ltd", "del", "dei", "della", "di", "da", "il", "la", "lo", "le", "presso", "in", "su", "per", "ore", "eur"}


def merchant_key(counterparty: str, description: str) -> str:
    """Normalised merchant identifier used to group transactions of the same payee."""
    base = counterparty.strip() or description.strip()
    s = _NOISE.sub(" ", base.lower())
    s = re.sub(r"\d{2}[/.-]\d{2}([/.-]\d{2,4})?", " ", s)   # dates
    s = re.sub(r"\b[a-z]*\d[a-z0-9]*\b", " ", s)             # codes such as p497cbc7e6 change every month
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
