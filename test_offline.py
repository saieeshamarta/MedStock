"""Run the whole conversation without uagents or ASI:One, with fake suppliers.

  python test_offline.py
Useful for testing logic changes in seconds instead of redeploying.
"""
import asyncio
import json

from data_gen import ITEMS, main as make_db
from workflow import MedStock

PRICE = {i[0]: i[5] for i in ITEMS}


async def fake_quotes(request_id, lines):
    def q(name, mult, lead, oos=()):
        ql = [{"item_id": l["item_id"], "qty": l["qty"], "unit_price": round(PRICE[l["item_id"]] * mult, 2),
               "available": l["item_id"] not in oos} for l in lines]
        return {"request_id": request_id, "supplier": name, "lines": ql, "lead_days": lead,
                "total": round(sum(x["qty"] * x["unit_price"] for x in ql if x["available"]), 2)}
    return [q("MedLine Direct", 1.0, 2), q("ValueMed Supply", 0.85, 6, ("GLOVEM",))], ["QuickCare Dist"]


async def fake_po(supplier, po, user):
    return {"po_id": po["po_id"], "supplier": supplier, "status": "accepted", "eta": "Wed Dec 09"}


async def main():
    make_db()
    bot = MedStock(fake_quotes, fake_po, use_live_data=False)
    user = "agent1qtestuser"
    steps = [
        "what do I need to reorder this week?",
        json.dumps({"action": "get_quotes", "item_AMOX500": True, "item_SALINE1L": True, "item_GLOVEM": "true"}),
        "go with medline direct",  # prose path (planner-mediated)
        json.dumps({"action": "approve", "po_id": "x"}),
        json.dumps({"action": "approve", "po_id": "x"}),  # double click -> same order
    ]
    for msg in steps:
        print(f"\n>>> USER: {msg}")
        for r in await bot.handle(user, msg):
            print(r.text)
            if r.card:
                print(f"   [card: {r.card['card_kind']}] {r.card['card_payload'][:160]}…")


if __name__ == "__main__":
    asyncio.run(main())
