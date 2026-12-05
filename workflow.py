"""MedStock conversation logic - no uagents imports, so it can be tested offline.

Stages: idle -> select (pick items) -> quotes (pick supplier) -> review (approve) -> done
Supplier calls are injected as async functions, so tests can fake them.
"""
import asyncio
import json
import os
import re
import uuid
from dataclasses import dataclass, field
from typing import Awaitable, Callable, Optional

import cards
from forecast import Risk, analyze
from shortage import check_items

BUDGET_CAP = float(os.getenv("BUDGET_CAP", "1500"))

# get_quotes(request_id, lines) -> list of quote dicts (failed suppliers simply missing)
GetQuotes = Callable[[str, list[dict]], Awaitable[tuple[list[dict], list[str]]]]
# place_po(supplier, po, user) -> confirm dict or None on failure
PlacePO = Callable[[str, dict, str], Awaitable[Optional[dict]]]
# run_analysis() -> (risks, flu_note, shortages {item_id: {status, detail}}, notes)
RunAnalysis = Callable[[], Awaitable[tuple[list[Risk], str, dict, list[str]]]]


def make_local_analysis(live: bool = True) -> RunAnalysis:
    """Forecast + shortage check in-process (used offline and as the fallback)."""
    async def run():
        risks, info = await asyncio.to_thread(analyze, use_live_flu=live)
        shortages = await asyncio.to_thread(check_items, [r.item_id for r in risks]) if live else {}
        return risks, info["flu_note"], shortages, []
    return run


@dataclass
class Reply:
    text: str
    card: Optional[dict] = None  # metadata dict from cards.py


@dataclass
class Session:
    stage: str = "idle"
    risks: list = field(default_factory=list)
    selected: list = field(default_factory=list)
    quotes: list = field(default_factory=list)
    request_id: str = ""
    po: Optional[dict] = None
    confirmation: Optional[str] = None
    user: str = ""


def parse_selection(text: str) -> dict:
    """Card clicks arrive as JSON (direct @mention) or prose (via ASI:One planner)."""
    try:
        data = json.loads(text)
        if isinstance(data, dict):
            data["_text"] = text.lower()
            return data
    except (json.JSONDecodeError, TypeError):
        pass
    return {"_text": (text or "").lower()}


def _truthy(v) -> bool:
    return v is True or str(v).lower() in ("true", "1", "yes", "on", "checked")


class MedStock:
    def __init__(self, get_quotes: GetQuotes, place_po: PlacePO, use_live_data: bool = True,
                 run_analysis: Optional[RunAnalysis] = None):
        self.get_quotes = get_quotes
        self.place_po = place_po
        self.run_analysis = run_analysis or make_local_analysis(use_live_data)
        self.sessions: dict[str, Session] = {}

    async def handle(self, user: str, text: str) -> list[Reply]:
        s = self.sessions.setdefault(user, Session(user=user))
        sel = parse_selection(text)
        t = sel["_text"]
        if any(w in t for w in ("start over", "restart", "reset")):
            self.sessions[user] = s = Session(user=user)
        try:
            if s.stage == "done" and s.confirmation and ("approve" in t or sel.get("action") == "approve"):
                return [Reply(s.confirmation)]  # repeated click after ordering
            if s.stage in ("idle", "done"):
                return await self._start(s)
            if s.stage == "select":
                return await self._on_items(s, sel)
            if s.stage == "quotes":
                return self._on_supplier(s, sel)
            if s.stage == "review":
                return await self._on_review(s, sel)
        except FileNotFoundError as e:
            return [Reply(f"Setup problem: {e}")]
        except Exception as e:  # never leave the user hanging
            return [Reply(f"Something went wrong ({type(e).__name__}). Type **start over** to try again.")]
        return await self._start(s)

    # ---- stage 1: analyze inventory -------------------------------------------------
    async def _start(self, s: Session) -> list[Reply]:
        risks, flu_note, shortages, notes = await self.run_analysis()
        for r in risks:
            sh = shortages.get(r.item_id)
            if sh and sh["status"] == "shortage":
                r.reasons.append(sh["detail"] + " - order early or line up a substitute")
                r.severity += 2
        risks.sort(key=lambda r: (-r.severity, r.days_cover))
        s.risks, s.stage = risks, "select"

        if not risks:
            s.stage = "idle"
            return [Reply("Good news: nothing is at risk in the next few weeks.")]

        lines = [f"**Inventory check done.** ({flu_note})", ""]
        lines += [f"_Note: {n}_" for n in notes]
        unavailable = any(v["status"] == "unavailable" for v in shortages.values())
        if unavailable:
            lines.append("_Note: the FDA shortage check was unavailable for some items._\n")
        for i, r in enumerate(risks, 1):
            tag = " [controlled]" if r.controlled else ""
            lines.append(f"{i}. **{r.name}**{tag}: " + "; ".join(r.reasons))
        orderable = [r for r in risks if r.reorder_qty > 0]
        if orderable:
            lines += ["", "Pick the items to reorder in the card, or type the numbers (e.g. `1, 2`) or `all`."]
            return [Reply("\n".join(lines), cards.item_select_form(risks))]
        s.stage = "idle"
        return [Reply("\n".join(lines + ["", "No reorders needed, only expiry actions above."]))]

    # ---- stage 2: items chosen -> get quotes ----------------------------------------
    def _chosen_items(self, s: Session, sel: dict) -> list:
        orderable = [r for r in s.risks if r.reorder_qty > 0]
        # JSON form submission: item_<ID>: true
        chosen = [r for r in orderable if _truthy(sel.get(f"item_{r.item_id}"))]
        if chosen:
            return chosen
        t = sel["_text"]
        if re.search(r"\ball\b|everything|yes", t) or sel.get("action") == "get_quotes":
            return orderable
        nums = {int(n) for n in re.findall(r"\b\d{1,2}\b", t)}
        return [
            r for i, r in enumerate(s.risks, 1)
            if r.reorder_qty > 0 and (i in nums or r.item_id.lower() in t or r.name.lower() in t)
        ]

    async def _on_items(self, s: Session, sel: dict) -> list[Reply]:
        retry = sel["_text"].strip() == "retry" and s.selected
        chosen = s.selected if retry else self._chosen_items(s, sel)
        if not chosen:
            return [Reply("I couldn't tell which items you want. Type the numbers (e.g. `1, 3`) or `all`.")]
        s.selected = chosen
        s.request_id = uuid.uuid4().hex[:8]
        lines = [{"item_id": r.item_id, "name": r.name, "qty": r.reorder_qty} for r in chosen]
        quotes, failed = await self.get_quotes(s.request_id, lines)
        if not quotes:
            return [Reply("No supplier answered just now. Type `retry` to ask them again.")]
        s.quotes, s.stage = quotes, "quotes"
        earliest = min(r.days_cover for r in chosen)
        msg = f"Got {len(quotes)} quote(s) for {len(chosen)} item(s)."
        if failed:
            msg += f" {', '.join(failed)} didn't respond in time, so I went ahead without them."
        best = min(quotes, key=lambda q: q["total"])
        msg += f"\n\nCheapest: **{best['supplier']}** at ${best['total']:,.2f}. Choose a supplier in the card, or type its name or `best`."
        return [Reply(msg, cards.quotes_carousel(quotes, earliest))]

    # ---- stage 3: supplier chosen -> review -----------------------------------------
    def _on_supplier(self, s: Session, sel: dict) -> list[Reply]:
        t = sel["_text"]
        if t.strip() == "retry":
            s.stage = "select"
            return [Reply("Okay, type `all` or the item numbers again to re-request quotes.")]
        name = sel.get("supplier")
        q = next((x for x in s.quotes if name and x["supplier"] == name), None)
        if not q:
            # match full name or its first word ("valuemed" -> "ValueMed Supply")
            q = next((x for x in s.quotes if x["supplier"].lower() in t
                      or x["supplier"].lower().split()[0] in t), None)
        if not q and ("best" in t or "cheapest" in t):
            q = min(s.quotes, key=lambda x: x["total"])
        if not q:
            names = ", ".join(x["supplier"] for x in s.quotes)
            return [Reply(f"Which supplier? Options: {names} (or type `best`).")]

        by_id = {r.item_id: r for r in s.selected}
        lines = [
            {"item_id": l["item_id"], "name": by_id[l["item_id"]].name, "qty": l["qty"], "unit_price": l["unit_price"]}
            for l in q["lines"] if l["available"]
        ]
        s.po = {
            "po_id": f"PO-{s.request_id.upper()}",
            "request_id": s.request_id,
            "supplier": q["supplier"],
            "lines": lines,
            "total": round(sum(l["qty"] * l["unit_price"] for l in lines), 2),
            "lead_days": q["lead_days"],
        }
        warnings = []
        if s.po["total"] > BUDGET_CAP:
            warnings.append(f"over your ${BUDGET_CAP:,.0f} budget cap - manager approval required")
        if any(by_id[l["item_id"]].controlled for l in lines):
            warnings.append("contains a controlled substance - pharmacist must sign off")
        skipped = [l["item_id"] for l in q["lines"] if not l["available"]]
        if skipped:
            warnings.append(f"not available from this supplier: {', '.join(skipped)}")
        if q["lead_days"] > min(r.days_cover for r in s.selected):
            warnings.append("delivery may arrive after the first item runs out")
        s.stage = "review"
        txt = f"Here's the purchase order. Nothing is sent until you approve it. Type `approve` or `cancel`."
        return [Reply(txt, cards.po_review(s.po, warnings))]

    # ---- stage 4: approve / cancel ---------------------------------------------------
    async def _on_review(self, s: Session, sel: dict) -> list[Reply]:
        t = sel["_text"]
        action = sel.get("action", "")
        if action == "reject" or "cancel" in t or "reject" in t:
            s.stage, s.po = "idle", None
            return [Reply("Cancelled. Nothing was ordered.")]
        if action != "approve" and "approve" not in t and "confirm" not in t:
            return [Reply("Type `approve` to send the order or `cancel` to stop.")]
        if s.confirmation:  # double click -> same order, never a duplicate
            return [Reply(s.confirmation)]
        conf = await self.place_po(s.po["supplier"], s.po, s.user)
        if not conf or conf.get("status") != "accepted":
            return [Reply(f"{s.po['supplier']} didn't confirm the order. Type `approve` to retry, or `cancel`.")]
        s.confirmation = (
            f"✅ **Order {conf['po_id']} placed** with {conf['supplier']} - ${s.po['total']:,.2f}, "
            f"expected {conf['eta']}. The supplier's payment request for this approved amount "
            f"is settled automatically, and I'll confirm it here."
        )
        s.stage = "done"
        return [Reply(s.confirmation)]
