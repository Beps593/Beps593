"""J.A.R.V.I.S.-style assistant: understands short Italian commands, runs entirely offline."""
from __future__ import annotations

import re
import unicodedata
from datetime import date

from . import config, planner
from .analysis import stats
from .categorizer import category_names
from .service import IronWallet

MONTHS = ["gennaio", "febbraio", "marzo", "aprile", "maggio", "giugno", "luglio", "agosto", "settembre",
          "ottobre", "novembre", "dicembre"]

CATEGORY_ALIASES = {
    "spesa": "Spesa alimentare", "supermercato": "Spesa alimentare", "alimentari": "Spesa alimentare",
    "ristorant": "Ristoranti & Bar", "bar": "Ristoranti & Bar", "mangiare fuori": "Ristoranti & Bar",
    "cibo": "Ristoranti & Bar", "delivery": "Ristoranti & Bar",
    "benzina": "Carburante", "carburante": "Carburante", "trasport": "Trasporti", "treno": "Trasporti",
    "bollett": "Casa & Utenze", "utenze": "Casa & Utenze", "casa": "Casa & Utenze",
    "affitto": "Affitto & Mutuo", "mutuo": "Affitto & Mutuo", "abbonament": "Abbonamenti",
    "shopping": "Shopping", "vestiti": "Shopping", "amazon": "Shopping", "salute": "Salute",
    "farmaci": "Salute", "viagg": "Viaggi", "vacanz": "Viaggi", "svago": "Svago", "divertimento": "Svago",
    "assicuraz": "Assicurazioni", "commission": "Tasse & Commissioni", "tasse": "Tasse & Commissioni",
    "investiment": "Investimenti", "prelievi": "Prelievi", "contanti": "Prelievi",
}


def eur(v: float) -> str:
    """Amount in the base currency (name kept short: used everywhere below)."""
    return config.fmt_money(v)


CURRENCY_WORD = {"CHF": "franchi", "EUR": "euro"}.get(config.BASE_CURRENCY, config.BASE_CURRENCY)


def _norm(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.lower())
    return "".join(c for c in text if not unicodedata.combining(c))


def _number(text: str) -> float | None:
    text = re.sub(r"(?<=\d)['’](?=\d{3})", "", text)          # Swiss thousands: 1'500
    m = re.search(r"(\d+(?:[.,]\d{3})*(?:[.,]\d{1,2})?)\s*(k|mila)?", text)
    if not m:
        return None
    raw = m.group(1)
    if re.fullmatch(r"\d{1,3}(\.\d{3})+", raw):
        raw = raw.replace(".", "")
    v = float(raw.replace(".", "").replace(",", ".") if "," in raw else raw)
    return v * 1000 if m.group(2) else v


class Assistant:
    def __init__(self, app: IronWallet):
        self.app = app
        self.title = config.USER_TITLE

    def _period(self, text: str) -> tuple[str, str, str]:
        today = self.app.today
        if "mese scorso" in text or "scorso mese" in text:
            m = stats.prev_months(today, 1, include_current=False)[0]
            return (*stats.month_range(m), "il mese scorso")
        for i, name in enumerate(MONTHS, 1):
            if name in text:
                year = today.year if i <= today.month else today.year - 1
                m = f"{year}-{i:02d}"
                return (*stats.month_range(m), f"a {name}")
        if "anno" in text:
            return f"{today.year}-01-01", f"{today.year + 1}-01-01", "quest'anno"
        if "settimana" in text:
            start = date.fromordinal(today.toordinal() - today.weekday())
            return start.isoformat(), date.fromordinal(today.toordinal() + 1).isoformat(), "questa settimana"
        m = today.strftime("%Y-%m")
        return (*stats.month_range(m), "questo mese")

    def _category(self, text: str) -> str | None:
        for name in category_names():
            if _norm(name) in text:
                return name
        for alias, cat in CATEGORY_ALIASES.items():
            if alias in text:
                return cat
        return None

    # ------------------------------------------------------------------
    def reply(self, message: str) -> dict:
        text = _norm(message.strip())
        if not text:
            return self._say("Sono in ascolto.")
        if self.app.db.one("SELECT COUNT(*) AS n FROM transactions")["n"] == 0 and not re.search(
                r"aiuto|help|demo|sincroniz|scansion|aggiorna", text):
            return self._say(f"{self.title}, non ho ancora dati da analizzare. Collega una banca, importa un CSV "
                             "oppure scrivi \"carica demo\" per una simulazione.")
        handlers = [
            (r"aiuto|help|cosa (sai|puoi) fare|comandi", self.help),
            (r"carica demo|dati demo|simulazione", self.demo),
            (r"sincroniz|scansion|aggiorna", self.sync),
            (r"posso permettermi|me lo posso permettere|posso comprare|posso spendere", self.afford),
            (r"invest|pac\b|interesse composto|rendiment", self.invest),
            (r"dubbi|sospett|anomal|strane|frod|truff|minacc", self.anomalies),
            (r"abbonament|ricorrent|addebiti fissi", self.recurring),
            (r"obiettiv|risparmi.*per|traguard", self.goals),
            (r"budget|limite|sforat", self.budgets),
            (r"speso|spes[ae]\b|uscite|quanto ho pagato|costo", self.spending),
            (r"entrat|guadagnat|incass", self.income),
            (r"saldo|quanto ho|patrimonio|liquidita", self.balance),
            (r"stato|riepilogo|situazione|report|briefing|come sto|come va", self.briefing),
        ]
        for pattern, handler in handlers:
            if re.search(pattern, text):
                return handler(text)
        return self._say(f"Non ho compreso la richiesta, {self.title}. Prova con \"riepilogo\", "
                         "\"uscite dubbie\", \"quanto ho speso in ristoranti\" o \"aiuto\".")

    def _say(self, text: str, action: str | None = None, data=None) -> dict:
        return {"reply": text, "action": action, "data": data}

    # ---- intents --------------------------------------------------------
    def help(self, _: str) -> dict:
        return self._say(
            "Ecco cosa posso fare:\n"
            "• \"riepilogo\": la situazione finanziaria del mese\n"
            "• \"quanto ho speso in ristoranti il mese scorso\"\n"
            "• \"uscite dubbie\": addebiti doppi, frodi, spese anomale\n"
            "• \"abbonamenti\": i pagamenti ricorrenti e il loro costo annuo\n"
            "• \"budget\": come stai rispetto ai limiti\n"
            "• \"obiettivi\": il piano di risparmio\n"
            f"• \"posso permettermi 800 {CURRENCY_WORD}?\"\n"
            "• \"investi 200 al mese per 15 anni\": simulazione PAC\n"
            "• \"sincronizza\": scarica i nuovi movimenti", action="help")

    def demo(self, _: str) -> dict:
        self.app.load_demo()
        return self._say(f"Simulazione caricata, {self.title}. Ho già individuato alcune anomalie: "
                         "chieda pure \"uscite dubbie\".", action="refresh")

    def sync(self, _: str) -> dict:
        report = self.app.sync()
        if not report:
            return self._say("Nessuna fonte collegata da sincronizzare.")
        new = sum(r.get("new_transactions", 0) for r in report if r["ok"])
        errors = [r for r in report if not r["ok"]]
        msg = f"Scansione completata: {new} nuovi movimenti."
        if errors:
            msg += " Problemi con: " + ", ".join(f"{e['connection']} ({e['error']})" for e in errors)
        return self._say(msg, action="refresh", data=report)

    def briefing(self, _: str) -> dict:
        o = self.app.overview()
        m = o["month"]
        day, days = stats.month_progress(self.app.today)
        lines = [f"Buongiorno, {self.title}. Saldo complessivo: {eur(o['balance'])}."]
        lines.append(f"Questo mese: entrate {eur(m['income'])}, uscite {eur(m['expenses'])}, "
                     f"investiti {eur(m['invested'])} (giorno {day} di {days}).")
        if o["averages"]["months"]:
            proj = planner.forecast_month(self.app.all_transactions(), self.app.today)["projected"]
            delta = proj - o["averages"]["expenses"]
            trend = "sopra" if delta > 0 else "sotto"
            lines.append(f"Proiezione di fine mese: {eur(proj)} di uscite, {eur(abs(delta))} {trend} la media.")
        if o["alerts"]["total"]:
            lines.append(f"Rilevate {o['alerts']['total']} uscite da verificare, di cui {o['alerts']['high']} sospette.")
        over = [b for b in o["budgets"] if b["status"] != "ok"]
        if over:
            lines.append("Budget sotto pressione: " + ", ".join(
                f"{b['category']} ({'superato' if b['status'] == 'superato' else 'proiezione'} "
                f"{eur(b['spent'] if b['status'] == 'superato' else b['projected'])} su {eur(b['limit'])})"
                for b in over[:3]) + ".")
        if o["recurring"]["count"]:
            lines.append(f"Pagamenti ricorrenti attivi: {o['recurring']['count']}, circa "
                         f"{eur(o['recurring']['monthly_cost'])} al mese.")
        return self._say("\n".join(lines), action="dashboard")

    def balance(self, _: str) -> dict:
        accs = self.app.db.accounts()
        lines = [f"Saldo complessivo: {eur(self.app.total_balance())}."]
        lines += [f"• {a['name']} ({a['institution'] or '-'}): {eur(a['balance'] or 0)}" for a in accs]
        return self._say("\n".join(lines))

    def spending(self, text: str) -> dict:
        start, end, label = self._period(text)
        cat = self._category(text)
        txs = [t for t in self.app.db.transactions(start, end) if t["amount"] < 0 and stats.is_real(t)]
        if cat:
            sel = [t for t in txs if t["category"] == cat]
            total = -sum(t["amount"] for t in sel)
            top = sorted(sel, key=lambda t: t["amount"])[:3]
            msg = f"{label.capitalize()} hai speso {eur(total)} in {cat} ({len(sel)} movimenti)."
            if top:
                msg += " I più consistenti: " + "; ".join(
                    f"{t['counterparty'] or t['description']} {eur(-t['amount'])}" for t in top) + "."
            return self._say(msg, action="transactions", data={"category": cat, "start": start, "end": end})
        cats = stats.by_category(txs)
        total = sum(c["total"] for c in cats if c["category"] != "Investimenti")
        msg = f"{label.capitalize()} hai speso {eur(total)} (investimenti esclusi)."
        if cats:
            msg += " Le voci principali: " + ", ".join(f"{c['category']} {eur(c['total'])}" for c in cats[:4]) + "."
        return self._say(msg, action="transactions", data={"start": start, "end": end})

    def income(self, text: str) -> dict:
        start, end, label = self._period(text)
        txs = [t for t in self.app.db.transactions(start, end) if t["amount"] > 0 and stats.is_real(t)]
        return self._say(f"{label.capitalize()} sono entrati {eur(sum(t['amount'] for t in txs))} "
                         f"({len(txs)} movimenti).")

    def anomalies(self, _: str) -> dict:
        found = self.app.anomalies()
        if not found:
            return self._say(f"Nessuna uscita dubbia negli ultimi 4 mesi, {self.title}. Perimetro sicuro.")
        high = [f for f in found if f["severity"] == 3]
        lines = [f"Ho individuato {len(found)} movimenti da verificare"
                 + (f", {len(high)} con priorità alta:" if high else ":")]
        for f in found[:5]:
            lines.append(f"• [{f['severity_label']}] {f['date']} {f['counterparty']} {eur(-f['amount'])}: {f['title']}")
        if len(found) > 5:
            lines.append(f"…e altri {len(found) - 5} nel pannello Minacce.")
        return self._say("\n".join(lines), action="anomalies", data=found[:5])

    def recurring(self, _: str) -> dict:
        rec = [r for r in self.app.recurring() if r["active"]]
        if not rec:
            return self._say("Non rilevo pagamenti ricorrenti attivi.")
        total = sum(r["annual_cost"] for r in rec)
        subs = [r for r in rec if r["category"] == "Abbonamenti"]
        lines = [f"{len(rec)} pagamenti ricorrenti attivi, per un totale di {eur(total)} l'anno."]
        if subs:
            lines.append(f"Abbonamenti: {eur(sum(r['annual_cost'] for r in subs))}/anno. "
                         "Valuti se li usa tutti:")
            lines += [f"• {r['label']}: {eur(r['last_amount'])} {r['period']}" +
                      (f" (↑ {r['price_change_pct']:.0f}%)" if r["price_change_pct"] >= 5 else "") for r in subs]
        return self._say("\n".join(lines), action="recurring")

    def budgets(self, _: str) -> dict:
        status = planner.budget_status(self.app.all_transactions(), self.app.db.budgets(), self.app.today)
        if not status:
            return self._say("Non ha ancora impostato budget. Nella sezione Budget posso proporle una ripartizione "
                             "50/30/20 calcolata sulle sue abitudini.", action="budget")
        lines = ["Stato dei budget di questo mese:"]
        icon = {"ok": "✓", "a rischio": "⚠", "superato": "✕"}
        lines += [f"{icon[b['status']]} {b['category']}: {eur(b['spent'])} di {eur(b['limit'])} "
                  f"(proiezione {eur(b['projected'])})" for b in status]
        return self._say("\n".join(lines), action="budget")

    def goals(self, _: str) -> dict:
        plan = self.app.goals_plan()
        if not plan["goals"]:
            return self._say(f"Nessun obiettivo impostato. Surplus medio mensile disponibile: "
                             f"{eur(plan['monthly_surplus'])}. Lo aggiunga dalla sezione Obiettivi.", action="goals")
        lines = [f"Surplus medio: {eur(plan['monthly_surplus'])}/mese, allocabili {eur(plan['available'])}."]
        for g in plan["goals"]:
            state = "in linea" if g["feasible"] else "NON in linea"
            req = f", servono {eur(g['required_monthly'])}/mese" if g["required_monthly"] is not None else ""
            lines.append(f"• {g['name']}: {g['progress_pct']:.0f}% — assegnati {eur(g['allocated_monthly'])}/mese"
                         f"{req} → {state}" + (f", previsto per {g['eta'][:7]}" if g["eta"] else ""))
        return self._say("\n".join(lines), action="goals")

    def afford(self, text: str) -> dict:
        amount = _number(text)
        if not amount:
            return self._say(f"Mi indichi l'importo, per esempio \"posso permettermi 500 {CURRENCY_WORD}?\"")
        a = planner.affordability(amount, self.app.all_transactions(), self.app.db.goals(),
                                  self.app.total_balance(), self.app.today)
        if a["verdict"] == "sì":
            msg = (f"Sì, {self.title}. {eur(amount)} rientrano nel surplus mensile non ancora assegnato "
                   f"({eur(a['unallocated_monthly'])}) senza toccare gli obiettivi.")
        elif a["verdict"] == "con riserva":
            msg = (f"Tecnicamente sì: la liquidità libera oltre il fondo di emergenza è {eur(a['free_cash'])}. "
                   f"Però rallenterebbe i suoi obiettivi di circa {a['goal_delay_months']} mesi.")
        else:
            msg = (f"Lo sconsiglio. Intaccherebbe il fondo di emergenza ({eur(a['emergency_reserve'])}); "
                   f"la liquidità libera è {eur(a['free_cash'])}.")
        return self._say(msg, data=a)

    def invest(self, text: str) -> dict:
        nums = [float(n.replace(",", ".")) for n in re.findall(r"\d+(?:[.,]\d+)?", text)]
        monthly = nums[0] if nums else max(50.0, round(self.app.goals_plan()["unallocated"] / 50) * 50)
        years = int(nums[1]) if len(nums) > 1 else 10
        sc = planner.scenarios(monthly, years)
        lines = [f"Simulazione PAC: {eur(monthly)} al mese per {years} anni (versati {eur(monthly * 12 * years)}):"]
        for name, p in sc.items():
            lines.append(f"• {name} ({p['annual_return']}%/anno): {eur(p['final_value'])}, "
                         f"in potere d'acquisto di oggi {eur(p['final_real'])}")
        lines.append("Simulazione a rendimento costante, non è consulenza finanziaria.")
        return self._say("\n".join(lines), action="invest", data={"monthly": monthly, "years": years})
