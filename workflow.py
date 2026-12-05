"""Conversation and approval logic for MedStock.

A useful question can be asked from any stage. Analysis, quotes, and an order
preview remain separate, so asking a question never approves a purchase.
The agent callbacks are injected: tests can exercise this module independently.
"""
import asyncio
import copy
import json
import logging
import math
import os
import re
import uuid
from dataclasses import dataclass, field
from typing import Awaitable, Callable, Optional

import cards
from forecast import Risk, analyze
from shortage import check_items

LOGGER = logging.getLogger("medstock.workflow")
BUDGET_CAP = float(os.getenv("BUDGET_CAP", "1500"))
GetQuotes = Callable[[str, list[dict]], Awaitable[tuple[list[dict], list[str]]]]
PlacePO = Callable[[str, dict, str], Awaitable[Optional[dict]]]
RunAnalysis = Callable[[], Awaitable[tuple[list[Risk], str, dict, list[str]]]]
SUPPLIERS = ("MedLine Direct", "ValueMed Supply", "QuickCare Dist")
ALIASES = {
    "SALINE1L": ("saline", "sodium chloride", "iv bag", "iv fluid"),
    "GLOVEM": ("glove", "gloves", "nitrile"),
    "AMOX500": ("amoxicillin", "amox"),
    "ALBUT": ("albuterol", "inhaler"),
    "FLUVAX": ("influenza vaccine", "flu vaccine", "vaccine"),
}


def normalize(text: str) -> str:
    text = re.sub(r"(?<!\w)@[\w.-]+", " ", text or "")
    text = text.lower().replace("’", "'")
    return re.sub(r"\s+", " ", text).strip().strip(".!? \t\r\n")


def parse_selection(text: str) -> dict:
    """Accept documented JSON selections or ordinary text; never evaluate code."""
    raw = re.sub(r"^\s*(?:@[\w.-]+\s*)+", "", text or "").strip()
    if raw.startswith("```json") and raw.endswith("```"):
        raw = raw[7:-3].strip()
    try:
        data = json.loads(raw)
        if isinstance(data, dict):
            if isinstance(data.get("selection"), dict):
                data = data["selection"]
            return {**data, "_text": "", "_structured": True}
    except (ValueError, TypeError):
        pass
    return {"_text": normalize(text), "_structured": False}


def _truthy(value) -> bool:
    return value is True or (isinstance(value, str) and value.lower() in ("true", "1", "yes", "on", "checked"))


async def _local_analysis(live: bool):
    risks, info = await asyncio.to_thread(analyze, use_live_flu=live)
    shortages = await asyncio.to_thread(check_items, [r.item_id for r in risks]) if live else {}
    return risks, info["flu_note"], shortages, ["Analysis performed locally; specialist messaging was not used."]


def make_local_analysis(live: bool = True) -> RunAnalysis:
    async def run():
        return await _local_analysis(live)
    return run


@dataclass
class Reply:
    text: str
    card: Optional[dict] = None


@dataclass
class Session:
    stage: str = "idle"
    risks: list = field(default_factory=list)
    selected: list = field(default_factory=list)
    quotes: list = field(default_factory=list)
    request_id: str = ""
    report_id: str = ""
    po: Optional[dict] = None
    confirmation: Optional[str] = None
    user: str = ""
    analyzed: bool = False
    flu_note: str = ""
    shortages: dict = field(default_factory=dict)
    notes: list = field(default_factory=list)
    failed: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    preferred: Optional[str] = None
    submitting: bool = False


def _supplier(text: str) -> Optional[str]:
    return next((name for name in SUPPLIERS if name.lower() in text
                 or re.search(r"\b" + name.lower().split()[0] + r"\b", text)), None)


def _mentions(risk, text: str) -> bool:
    candidates = (risk.item_id.lower(), risk.name.lower(), *ALIASES.get(risk.item_id, ()))
    if any(re.search(r"(?<!\w)" + re.escape(a) + r"(?!\w)", text) for a in candidates):
        return True
    first = risk.name.lower().split()[0]
    return len(first) > 3 and bool(re.search(r"\b" + re.escape(first) + r"\b", text))


def _negative_approval(text: str) -> bool:
    return bool(re.search(r"\b(?:don't|do not|never|not yet|not ready|hold off|wait)\b", text))


def _explicit_approval(text: str) -> bool:
    if _negative_approval(text):
        return False
    return bool(re.fullmatch(
        r"(?:please )?(?:approve|confirm)(?: (?:this|the|my))?"
        r"(?: simulated)?(?: purchase)?(?: order)?(?: using simulated payment)?(?: please)?", text))


class MedStock:
    def __init__(self, get_quotes: GetQuotes, place_po: PlacePO, use_live_data: bool = True,
                 run_analysis: Optional[RunAnalysis] = None, get_status=None):
        self.get_quotes = get_quotes
        self.place_po = place_po
        self.run_analysis = run_analysis or make_local_analysis(use_live_data)
        self.get_status = get_status
        self.sessions: dict[str, Session] = {}
        self._locks: dict[str, asyncio.Lock] = {}

    async def handle(self, user: str, text: str) -> list[Reply]:
        async with self._locks.setdefault(user, asyncio.Lock()):
            s = self.sessions.setdefault(user, Session(user=user))
            try:
                return await self._handle(s, parse_selection(text))
            except FileNotFoundError:
                LOGGER.exception("Inventory database missing")
                if s.stage == "uncertain":
                    return [self._uncertain_report(s)]
                return [Reply("I couldn't open the clinic inventory database. Your draft is saved; no order was submitted. Please check the MedStock console for the setup message.")]
            except Exception:
                LOGGER.exception("Conversation failed for stage %s", s.stage)
                if s.stage == "uncertain":
                    return [self._uncertain_report(s)]
                return [Reply("I couldn't finish that request. Your draft is still here and no new approval was recorded. Try **help**, or repeat your question. The MedStock console contains the error details.")]

    def _uncertain_report(self, s: Session) -> Reply:
        po_id = s.po["po_id"] if s.po else "the last approved order"
        return Reply(
            f"**Order result unconfirmed: {po_id}.**\n\n"
            "Your approval may already have reached the supplier. I won't create another order or claim this one was cancelled. "
            "Say **retry** to check the same order ID. You can still ask inventory questions, view the agent network, or use **help**."
        )

    def _home(self, s: Session) -> Reply:
        draft = "\n\nYour current draft is saved. Say **review order** to return to it." if s.po and s.stage != "done" else ""
        if s.stage == "uncertain":
            draft = "\n\nYour last approved order is awaiting confirmation. Say **retry** to check that same order before starting another."
        return Reply(
            "**Welcome to MedStock**\n\nI help you spot supply risks, compare three simulated suppliers, and review an order before approving it.\n\n"
            "Try a question such as:\n\n"
            "- **Which supplies will run out this week?**\n"
            "- **What is expiring soon?**\n"
            "- **Compare suppliers for saline and gloves.**\n"
            "- **Can QuickCare deliver saline urgently?**\n\n"
            "You can ask a new question at any time. **Home**, **back**, and **cancel** are always available. "
            "This demo uses synthetic inventory and simulated orders and payments." + draft,
            cards.home())

    async def _handle(self, s: Session, sel: dict) -> list[Reply]:
        t, action = sel["_text"], str(sel.get("action", "")).lower()
        if not t and not action:
            return [self._home(s)]
        if action == "help" or t in ("hi", "hello", "hey", "help", "hi there", "hello there") or any(x in t for x in (
            "what can you", "what were you created", "created to do", "what do you do", "who are you", "how can you help", "your purpose", "tell me about yourself", "how do i use")):
            return [self._home(s)]
        if action == "home" or t in ("home", "menu", "main menu") or "main menu" in t:
            return [self._home(s)]
        if action in ("cancel", "reject", "reset") or t in ("cancel", "stop", "reset", "start over", "restart", "i changed my mind", "actually i changed my mind") or (
            not _negative_approval(t) and re.search(r"\bcancel (?:my|the|this|current) (?:current )?(?:draft|order|selection)\b", t)):
            if sel.get("po_id") and (not s.po or sel["po_id"] != s.po["po_id"]):
                return [Reply("That button belongs to an older draft. Your current draft hasn't changed. Say **review order** to see it.")]
            if s.stage == "uncertain":
                return [Reply("The last approval has an unconfirmed result, so I can't say it was cancelled. Say **retry** to check the same order ID before starting another order.")]
            placed = s.confirmation
            self.sessions[s.user] = Session(user=s.user)
            if placed:
                return [Reply("The conversation is reset. Your previously confirmed simulated order is still recorded; resetting the chat does not reverse it."), self._home(self.sessions[s.user])]
            return [Reply("Your draft is cleared. No order was submitted."), self._home(self.sessions[s.user])]
        if t in ("back", "go back", "go back to the previous step") or action == "back":
            if s.stage == "uncertain":
                return [self._uncertain_report(s)]
            if s.stage in ("review", "uncertain") and s.quotes:
                if s.stage == "uncertain":
                    return [Reply("The last approval has an unconfirmed result. Please retry that same order before changing suppliers, so we don't create a second order.")]
                s.po, s.stage = None, "quotes"
                return [self._quote_report(s)]
            if s.quotes:
                s.stage = "select"
                s.po = None
                return [self._inventory_report(s)]
            return [self._home(s)]
        if ("payment" in t or "pay" in t or "real order" in t) and any(w in t for w in ("real", "simulation", "simulated", "how", "what", "is this")) and not _explicit_approval(t):
            return [Reply("**This is a simulation.** Suppliers, purchase orders, and payment confirmations are demo transactions. No money is transferred and no medical supplies are shipped. I only submit a simulated order after you review its total and explicitly approve it.")]
        if any(x in t for x in ("how do you calculate", "how you calculate", "explain your forecast", "how do you forecast")):
            return [Reply("I estimate daily use from the latest 14 days, adjust it for the previous 14-day trend, and apply the flu factor only when that data is available. Days remaining = stock on hand ÷ estimated daily use. Reorder suggestions add a delivery allowance and a stock buffer. These are estimates from the demo inventory, not guarantees.")]
        if action == "network" or ("agent" in t and any(w in t for w in ("network", "available", "which", "status", "work with", "contributed", "test"))):
            if self.get_status:
                status = await self.get_status()
                if isinstance(status, str):
                    return [Reply(status)]
                if isinstance(status, list):
                    rows = ["**MedStock agent network**", "", "| Agent | Role | Check result |", "|---|---|---|"]
                    for item in status:
                        if isinstance(item, dict):
                            label = "Responding" if item.get("status") == "responding" else "Unavailable"
                            detail = str(item.get("detail", "")).replace("|", "/")
                            rows.append(f"| {item.get('name', 'Agent')} | {item.get('role', '')} | {label}{': ' + detail if detail else ''} |")
                    rows += ["", "These results are from direct checks of the running agents. A responding specialist is separate from whether its external data source is available."]
                    return [Reply("\n".join(rows))]
            roles = "| Agent | Role |\n|---|---|\n| MedStock | Your assistant and order coordinator |\n| Forecast | Demand and stockout estimates |\n| Shortage Watch | External shortage checks |\n| MedLine Direct | Standard supplier |\n| ValueMed Supply | Budget supplier |\n| QuickCare Dist | Express supplier |"
            return [Reply("**Six configured agents**\n\n" + roles + "\n\nAvailability hasn't been checked in this conversation. Successful reports identify the agents that responded.")]
        if _negative_approval(t) and any(w in t for w in ("approve", "confirm", "order", "pay")):
            if s.stage == "uncertain":
                return [self._uncertain_report(s)]
            return [Reply("I haven't submitted anything. Your draft stays unapproved. You can ask a question, choose another supplier, or **cancel**.")]
        if action == "approve" or _explicit_approval(t):
            return await self._approve(s, sel)
        if action == "review" or t in ("review order", "show order", "show me the purchase order", "show me the order", "show purchase order", "show me the total cost", "show me a breakdown of the total cost") or "before i approve" in t:
            if s.po:
                return [self._po_report(s)]
            if s.quotes:
                return [Reply("Choose a supplier to create a draft. For example: **Choose MedLine Direct**. You'll see the items and total before anything is submitted."), self._quote_report(s)]
            return [Reply("There isn't an order draft yet. Ask **Compare suppliers for saline and gloves** and then choose an offer.")]
        if t in ("retry", "try again", "retry suppliers", "retry quotes") or action == "retry":
            if s.stage == "uncertain" and s.po:
                return await self._approve(s, {"_text": "approve", "_structured": False})
            if s.selected:
                return await self._fetch_quotes(s, s.selected, s.preferred)
            return [Reply("There's no saved supplier request to retry. Tell me which supplies you want to compare, such as **saline and gloves**.")]

        named_supplier = str(sel.get("supplier", "")) or _supplier(t)
        wants_choice = action == "choose_supplier" or bool(re.match(r"^(?:please )?(?:choose|select|go with|use)\b", t))
        bare_supplier = named_supplier and t in (named_supplier.lower(), named_supplier.lower().split()[0])
        quote_intent = action in ("get_quotes", "compare", "choose_supplier") or bool(named_supplier) or bool(re.search(r"\b(?:quote|quotes|supplier|suppliers|cheapest|fastest|cheaper|reorder|procurement)\b", t)) or t in ("all", "all items", "everything", "best")
        numbers = bool(re.fullmatch(r"(?:items?\s+)?\d{1,2}(?:\s*[, ]\s*\d{1,2})*", t))
        if numbers and s.analyzed:
            quote_intent = True
        mentioned_now = [r for r in s.risks if _mentions(r, t)]
        if mentioned_now and not any(w in t for w in ("how", "why", "enough", "left", "have", "expire")):
            quote_intent = True
        if quote_intent:
            if s.stage == "uncertain":
                return [self._uncertain_report(s)]
            if not s.analyzed:
                await self._analyze(s)
            if action == "get_quotes" and sel.get("report_id") and sel["report_id"] != s.report_id:
                return [Reply("That selection belongs to an older inventory report. Here is the latest report; please choose from it."), self._inventory_report(s)]
            if action == "choose_supplier" and sel.get("request_id") != s.request_id:
                return [Reply("That offer belongs to an older comparison. Please choose from the current offers."), self._quote_report(s) if s.quotes else self._inventory_report(s)]
            chosen = self._chosen_items(s, sel)
            if not sel.get("_structured") and re.search(r"\b\d+\s+(?:bags?|boxes?|units?|capsules?)\b", t):
                return [Reply("I currently compare the suggested reorder quantities calculated from your inventory; custom quantities aren't supported in this demo. Say **Compare suppliers for saline** (or another product) to see those quantities before approving anything.")]
            if action == "get_quotes" and any(k.startswith("item_") for k in sel) and not chosen:
                return [Reply("Select at least one supply to compare. You can also say **Compare all low-stock items**."), self._inventory_report(s)]
            if not chosen and (numbers or re.search(r"\b(?:\d+)\s+(?:bags?|boxes?|units?|capsules?)\b", t)):
                return [Reply("I use suggested reorder quantities from your inventory. Tell me the product name, or use the item checkboxes; a number inside a sentence isn't treated as an item selection.")]
            has_explicit_items = bool(chosen)
            if not chosen:
                chosen = s.selected or [r for r in s.risks if r.reorder_qty > 0]
            same_basket = {(r.item_id, r.reorder_qty) for r in chosen} == {(r.item_id, r.reorder_qty) for r in s.selected}
            if not s.quotes or (has_explicit_items and not same_basket):
                results = await self._fetch_quotes(s, chosen, named_supplier)
                if not s.quotes:
                    return results
                if not wants_choice:
                    return results
            if wants_choice or bare_supplier or t == "best":
                return self._choose_supplier(s, named_supplier, t)
            return [self._quote_report(s, named_supplier, t)]

        mode = None
        if action in ("inventory", "forecast", "expiry", "shortages"):
            mode = action
        elif "expir" in t or "waste" in t:
            mode = "expiry"
        elif "shortage" in t:
            mode = "shortages"
        elif any(w in t for w in ("forecast", "run out", "running out", "next week", "next 7 days", "next seven days", "increase in demand")):
            mode = "forecast"
        elif any(w in t for w in ("inventory", "running low", "critically low", "stock", "worry", "worried", "prioritize", "supplies today", "enough", "how much", "how many")):
            mode = "inventory"
        if mode:
            await self._analyze(s)
            matching = [r for r in s.risks if _mentions(r, t)]
            return [self._inventory_report(s, mode, matching or None)]
        if any(w in t for w in ("summarize", "summary", "simpler", "what were we doing")):
            if s.po:
                return [self._po_report(s)]
            if s.quotes:
                return [self._quote_report(s)]
            if s.analyzed:
                return [self._inventory_report(s)]
            return [self._home(s)]
        return [Reply("I can help with clinic inventory, expiry risks, shortage checks, and supplier comparisons. Try **Compare suppliers for saline and gloves**, or **Check my inventory**. If you're changing tasks, just ask your new question."), self._home(s)]

    async def _analyze(self, s: Session):
        risks, flu_note, shortages, notes = await self.run_analysis()
        s.risks = copy.deepcopy(risks)
        s.flu_note, s.shortages, s.notes = flu_note, shortages, notes
        for r in s.risks:
            shortage = shortages.get(r.item_id, {})
            if shortage.get("status") == "shortage":
                detail = shortage.get("detail", "Shortage listing found")
                if detail not in r.reasons:
                    r.reasons.append(detail)
                    r.severity += 2
        s.risks.sort(key=lambda r: (-r.severity, r.days_cover))
        s.analyzed = True
        s.report_id = uuid.uuid4().hex[:12]
        if s.stage == "idle":
            s.stage = "select"

    def _inventory_report(self, s: Session, mode="inventory", subset=None) -> Reply:
        risks = s.risks if subset is None else subset
        if mode == "expiry":
            risks = [r for r in risks if any("expir" in x.lower() for x in r.reasons)]
        elif mode == "forecast":
            risks = [r for r in risks if r.reorder_qty > 0]
        titles = {"inventory": "Your inventory priorities", "forecast": "Demand and stockout forecast", "expiry": "Expiring inventory", "shortages": "Drug shortage check"}
        parts = [f"**{titles[mode]}**", "", "Synthetic clinic inventory · quantities and orders are for this demo.", ""]
        if mode == "shortages":
            if not s.shortages:
                parts.append("No external shortage results are available for this check. I can't confirm national availability.")
            else:
                names = {r.item_id: r.name for r in s.risks}
                parts += ["| Supply | Check result |", "|---|---|"]
                for item_id, result in s.shortages.items():
                    status = result.get("status", "unavailable")
                    label = {"shortage": "Listed shortage", "ok": "No match in this query", "unavailable": "Check unavailable"}.get(status, status)
                    detail = str(result.get("detail", "")).replace("|", "/")
                    parts.append(f"| {names.get(item_id, item_id)} | {label}: {detail} |")
                parts.append("\nA database query is an availability signal; it does not guarantee local stock.")
        elif not risks:
            parts.append("No risks were flagged by this check." if mode != "expiry" else "No expiry waste was flagged in the current analysis window.")
        else:
            parts += ["| Supply | On hand | Days remaining | Suggested reorder |", "|---|---:|---:|---:|"]
            for r in risks:
                parts.append(f"| {r.name} | {r.on_hand} {r.unit}(s) | {r.days_cover:g} | {r.reorder_qty} {r.unit}(s) |")
            parts.append("")
            for r in risks:
                reasons = [x for x in r.reasons if "expir" in x.lower()] if mode == "expiry" else r.reasons
                parts.append(f"- **{r.name}:** " + "; ".join(reasons))
        if s.flu_note:
            parts += ["", "Forecast context: " + s.flu_note + "."]
        if s.notes:
            parts += ["", "**How this was checked**", *["- " + str(n) for n in s.notes]]
        if s.stage == "uncertain":
            parts += ["", self._uncertain_report(s).text]
            return Reply("\n".join(parts))
        if any(r.reorder_qty > 0 for r in s.risks):
            parts += ["", "**Next:** ask **Compare suppliers for saline and gloves**, choose supplies in the card, or ask a different inventory question."]
            return Reply("\n".join(parts), cards.item_select_form(s.risks, s.report_id))
        return Reply("\n".join(parts))

    def _chosen_items(self, s: Session, sel: dict) -> list:
        orderable = [r for r in s.risks if r.reorder_qty > 0]
        fields = [k for k in sel if k.startswith("item_")]
        if fields:
            return [r for r in orderable if _truthy(sel.get(f"item_{r.item_id}"))]
        t = sel["_text"]
        if re.fullmatch(r"(?:items?\s+)?\d{1,2}(?:\s*[, ]\s*\d{1,2})*", t):
            nums = {int(n) for n in re.findall(r"\d+", t)}
            return [r for i, r in enumerate(s.risks, 1) if i in nums and r.reorder_qty > 0]
        if re.search(r"\b(?:all|everything)\b", t) and not re.search(r"\ball (?:three |3 )?suppliers\b", t):
            return orderable
        return [r for r in orderable if _mentions(r, t)]

    async def _fetch_quotes(self, s: Session, chosen: list, preferred=None) -> list[Reply]:
        if s.stage == "uncertain":
            return [Reply("Your last approved order has an unconfirmed result. Say **retry** to check the same order before starting another one.")]
        if not chosen:
            return [Reply("The current inventory check has no suggested reorder items. I can still explain inventory and expiry risks, but there isn't a basket to quote.")]
        s.selected, s.preferred = list(chosen), preferred
        s.request_id = uuid.uuid4().hex[:12]
        s.quotes, s.po, s.confirmation, s.warnings = [], None, None, []
        s.stage = "select"
        lines = [{"item_id": r.item_id, "name": r.name, "qty": r.reorder_qty} for r in chosen]
        if self.get_quotes is None:
            return [Reply("Supplier messaging isn't configured. Your selected supplies are saved and no order was submitted.")]
        quotes, failed = await self.get_quotes(s.request_id, lines)
        s.failed = list(failed)
        for raw in quotes:
            q = self._validate_quote(s, raw)
            if q is not None:
                s.quotes.append(q)
            else:
                s.failed.append(str(raw.get("supplier", "Unknown supplier")))
        if not s.quotes:
            names = ", ".join(r.name for r in chosen)
            return [Reply(f"**I couldn't retrieve supplier offers.**\n\nYour basket is saved: {names}. No order was submitted.\n\nSay **retry** to request these offers again, or ask another question. The agent network check can show which supplier is unreachable.")]
        s.stage = "quotes"
        return [self._quote_report(s, preferred)]

    def _validate_quote(self, s: Session, raw: dict) -> Optional[dict]:
        try:
            if raw["request_id"] != s.request_id or raw["supplier"] not in SUPPLIERS:
                return None
            if not isinstance(raw["lead_days"], int) or raw["lead_days"] < 0:
                return None
            required = {r.item_id: r for r in s.selected}
            seen, lines, total = set(), [], 0.0
            for line in raw["lines"]:
                item_id, qty, price = line["item_id"], line["qty"], float(line["unit_price"])
                if item_id not in required or item_id in seen or type(qty) is not int or qty <= 0 or qty > required[item_id].reorder_qty:
                    return None
                if not math.isfinite(price) or price < 0 or type(line["available"]) is not bool:
                    return None
                seen.add(item_id)
                clean = {"item_id": item_id, "qty": qty, "unit_price": price, "available": line["available"]}
                lines.append(clean)
                if clean["available"]:
                    total += qty * price
            quoted_total = float(raw["total"])
            if not math.isfinite(quoted_total) or abs(quoted_total - round(total, 2)) > 0.011:
                return None
            missing = [r.name for r in s.selected if not any(l["item_id"] == r.item_id and l["available"] and l["qty"] == r.reorder_qty for l in lines)]
            return {**raw, "lines": lines, "total": round(total, 2), "complete": not missing, "missing_names": missing}
        except (KeyError, TypeError, ValueError):
            return None

    def _quote_report(self, s: Session, preferred=None, question="") -> Reply:
        if not s.quotes:
            return Reply("There are no supplier offers yet. Say **Compare suppliers for saline and gloves**.")
        lines = ["**Supplier comparison**", "", "Basket: " + ", ".join(f"{r.reorder_qty} {r.unit}(s) of {r.name}" for r in s.selected) + ".", "", "| Supplier | Quoted total | Delivery | Basket coverage |", "|---|---:|---:|---|"]
        for q in sorted(s.quotes, key=lambda q: (not q["complete"], q["total"])):
            coverage = "Complete" if q["complete"] else "Partial — missing " + ", ".join(q["missing_names"])
            lines.append(f"| {q['supplier']} | ${q['total']:,.2f} | {q['lead_days']} day(s) | {coverage} |")
        complete = [q for q in s.quotes if q["complete"]]
        earliest = min(r.days_cover for r in s.selected)
        if complete:
            cheapest = min(complete, key=lambda q: q["total"])
            fastest = min(complete, key=lambda q: (q["lead_days"], q["total"]))
            lines += ["", f"**Cheapest complete basket:** {cheapest['supplier']} at ${cheapest['total']:,.2f}.",
                      f"**Fastest complete delivery:** {fastest['supplier']} in {fastest['lead_days']} day(s)."]
            on_time = [q for q in complete if q["lead_days"] <= earliest]
            if on_time:
                best = min(on_time, key=lambda q: q["total"])
                lines.append(f"**For your stock timing:** {best['supplier']} is the lowest-priced complete offer arriving within the estimated {earliest:g} days of stock remaining.")
            else:
                lines.append(f"**Timing warning:** none of the complete offers arrives before the earliest estimated stockout ({earliest:g} days).")
        else:
            lines += ["", "**No supplier covers the full basket.** Partial totals cannot be compared as if they bought the same supplies."]
        if any(not q["complete"] for q in s.quotes):
            lines.append("Partial totals cover only available quantities; a lower partial total isn't a saving on the same basket.")
        if preferred:
            q = next((q for q in s.quotes if q["supplier"] == preferred), None)
            lines += ["", (f"**{preferred}:** ${q['total']:,.2f}, delivery in {q['lead_days']} day(s). " +
                           ("All requested items are available." if q["complete"] else "Cannot fill: " + ", ".join(q["missing_names"]) + ".")) if q else f"{preferred} didn't return a valid offer; its availability is unconfirmed."]
        if s.failed:
            lines += ["", "No valid offer from: " + ", ".join(dict.fromkeys(s.failed)) + "."]
        lines += ["", "**Next:** say **Choose MedLine Direct**, **Choose the cheapest**, or **Choose the fastest** to review a draft. You can keep asking questions. No order has been submitted; all offers are simulated."]
        return Reply("\n".join(lines), cards.quotes_carousel(s.quotes, earliest, s.request_id))

    def _choose_supplier(self, s: Session, name: Optional[str], text: str) -> list[Reply]:
        if s.stage == "uncertain":
            return [Reply("The last approval has an unconfirmed result. Say **retry** to check that same order first.")]
        q = next((q for q in s.quotes if q["supplier"] == name), None)
        complete = [q for q in s.quotes if q["complete"]]
        if not q and any(w in text for w in ("cheapest", "lowest", "best", "fastest")):
            if not complete:
                return [Reply("No offer contains the whole basket, so I can't choose a cheapest complete order. Pick a supplier by name to review its partial offer."), self._quote_report(s)]
            if "fastest" in text:
                q = min(complete, key=lambda x: (x["lead_days"], x["total"]))
            elif "best" in text:
                earliest = min(r.days_cover for r in s.selected)
                on_time = [q for q in complete if q["lead_days"] <= earliest]
                q = min(on_time or complete, key=lambda x: x["total"])
            else:
                q = min(complete, key=lambda x: x["total"])
        if not q:
            return [Reply("Which offer would you like to review? Say **Choose MedLine Direct**, **Choose ValueMed Supply**, or **Choose QuickCare Dist**."), self._quote_report(s)]
        by_id = {r.item_id: r for r in s.selected}
        lines = [{"item_id": line["item_id"], "name": by_id[line["item_id"]].name,
                  "qty": line["qty"], "unit_price": line["unit_price"]}
                 for line in q["lines"] if line["available"]]
        if not lines:
            return [Reply(f"{q['supplier']} cannot provide any selected items, so I haven't created an empty order. Choose another offer."), self._quote_report(s)]
        total = round(sum(l["qty"] * l["unit_price"] for l in lines), 2)
        s.po = {"po_id": "PO-" + uuid.uuid4().hex[:12].upper(), "request_id": s.request_id,
                "supplier": q["supplier"], "lines": lines, "total": total, "lead_days": q["lead_days"]}
        s.warnings = []
        if total > BUDGET_CAP:
            s.warnings.append(f"Above the configured ${BUDGET_CAP:,.0f} budget guide; review the amount carefully.")
        if any(by_id[line["item_id"]].controlled for line in lines):
            s.warnings.append("This demo basket includes a controlled product. Real procurement requires the appropriate authorized review.")
        if q["missing_names"]:
            s.warnings.append("Excluded unavailable or incomplete quantities: " + ", ".join(q["missing_names"]) + ".")
        if q["lead_days"] > min(by_id[l["item_id"]].days_cover for l in lines):
            s.warnings.append("Delivery may arrive after one of these supplies runs out.")
        s.stage, s.confirmation = "review", None
        return [self._po_report(s)]

    def _po_report(self, s: Session) -> Reply:
        po = s.po
        if not po:
            return Reply("There is no order draft yet. Choose a supplier to review an offer.")
        lines = ["**Review your simulated order**", "", f"**Supplier:** {po['supplier']}  ", f"**Order:** {po['po_id']}  ", f"**Estimated delivery:** {po['lead_days']} day(s)", "", "| Supply | Quantity | Unit price | Line total |", "|---|---:|---:|---:|"]
        for line in po["lines"]:
            lines.append(f"| {line['name']} | {line['qty']} | ${line['unit_price']:.2f} | ${line['qty'] * line['unit_price']:,.2f} |")
        lines += ["", f"**Total: ${po['total']:,.2f} — simulated payment only.**"]
        if s.warnings:
            lines += ["", *["- " + x for x in s.warnings]]
        if s.stage == "done":
            lines += ["", s.confirmation or "This simulated order was already confirmed."]
            return Reply("\n".join(lines))
        if s.stage == "uncertain":
            lines += ["", self._uncertain_report(s).text]
            return Reply("\n".join(lines))
        lines += ["", "Say **Approve the simulated order** to submit this draft, **back** to change supplier, or **cancel**. Asking another question does not approve it."]
        return Reply("\n".join(lines), cards.po_review(po, s.warnings))

    async def _approve(self, s: Session, sel: dict) -> list[Reply]:
        if not s.po:
            return [Reply("There is no order draft to approve. Compare supplies and choose a supplier first; I'll show the total before asking for approval.")]
        if sel.get("_structured") and (not sel.get("po_id") or sel["po_id"] != s.po["po_id"]):
            return [Reply("That approval doesn't match the current draft. Nothing was submitted. Please review and approve the current order."), self._po_report(s)]
        if s.confirmation:
            return [Reply(s.confirmation + "\n\nThis is the same confirmed order; no duplicate was submitted.")]
        if s.stage not in ("review", "uncertain"):
            return [Reply("Please choose a supplier and review its current total first. Nothing was submitted.")]
        if self.place_po is None:
            return [Reply("Order submission is not configured. This draft is still unsubmitted.")]
        s.submitting = True
        # Set this before invoking transport: even a timeout, cancellation, or
        # exception can occur after a supplier has received the approved PO.
        s.stage = "uncertain"
        try:
            conf = await self.place_po(s.po["supplier"], copy.deepcopy(s.po), s.user)
        except Exception:
            LOGGER.exception("Approved order %s has an unconfirmed result", s.po["po_id"])
            return [self._uncertain_report(s)]
        finally:
            s.submitting = False
        if not conf or not isinstance(conf, dict):
            return [self._uncertain_report(s)]
        matching = conf.get("po_id") == s.po["po_id"] and conf.get("supplier") == s.po["supplier"]
        if matching and conf.get("status") == "rejected":
            s.stage = "review"
            return [Reply("The supplier rejected this draft. Review another offer or cancel the draft; it wasn't accepted.")]
        if not matching or conf.get("status") != "accepted":
            return [self._uncertain_report(s)]
        payment_confirmed = conf.get("payment_status") == "simulated payment confirmed"
        payment_text = "**Simulated payment confirmed.**" if payment_confirmed else "**Payment simulation: awaiting confirmation.**"
        if payment_confirmed and conf.get("transaction_id"):
            payment_text += f" Reference: `{conf['transaction_id']}`."
        s.confirmation = (f"**Simulated order confirmed**\n\n{s.po['po_id']} · {s.po['supplier']} · **${s.po['total']:,.2f}**\n\n"
                          f"Estimated delivery: {conf.get('eta', 'not provided')}.\n\n"
                          + payment_text + "\n\nNo real money moves and no supplies are shipped.")
        s.stage = "done"
        return [Reply(s.confirmation)]
