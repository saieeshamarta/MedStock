"""Simulated medical distributor agent (quotes, purchase orders, payment).

  python supplier.py "MedLine Direct"
  python supplier.py "ValueMed Supply"
  python supplier.py "QuickCare Dist"      # set to slow in config.py: never answers quotes

Profiles (price, lead time, out-of-stock items) live in config.py.
After accepting a purchase order the supplier asks for payment with the
Agent Payment Protocol: RequestPayment -> CommitPayment -> CompletePayment.
"""
import sys
from datetime import date, timedelta

from uagents import Agent, Context, Protocol
from uagents_core.contrib.protocols.payment import (
    CancelPayment,
    CommitPayment,
    CompletePayment,
    Funds,
    RejectPayment,
    RequestPayment,
    payment_protocol_spec,
)

from config import PAYMENT_CURRENCY, PAYMENT_METHOD, SUPPLIERS, seed_for
from data_gen import ITEMS
from models import POConfirm, PORequest, QuoteRequest, QuoteResponse, QuotedLine

if len(sys.argv) < 2 or sys.argv[1] not in SUPPLIERS:
    sys.exit(f"usage: python supplier.py <name>   names: {', '.join(SUPPLIERS)}")
NAME = sys.argv[1]
CFG = SUPPLIERS[NAME]
LIST_PRICE = {i[0]: i[5] for i in ITEMS}

agent = Agent(name=NAME.lower().replace(" ", "-"), seed=seed_for(NAME), port=CFG["port"], mailbox=True)
payments = Protocol(spec=payment_protocol_spec, role="seller")
orders: dict[str, dict] = {}  # po_id -> {"confirm": POConfirm, "total": float, "paid": bool, "buyer": str}


@agent.on_event("startup")
async def hello(ctx: Context):
    ctx.logger.info(f"{NAME} address: {agent.address}  (slow={CFG['slow']})")


@agent.on_message(model=QuoteRequest, replies=QuoteResponse)
async def quote(ctx: Context, sender: str, req: QuoteRequest):
    if CFG["slow"]:
        ctx.logger.info("slow mode: ignoring quote request")
        return
    lines = [
        QuotedLine(
            item_id=l.item_id,
            qty=l.qty,
            unit_price=round(LIST_PRICE.get(l.item_id, 5.0) * CFG["price"], 2),
            available=l.item_id not in CFG["out_of_stock"],
        )
        for l in req.lines
    ]
    total = round(sum(x.qty * x.unit_price for x in lines if x.available), 2)
    await ctx.send(sender, QuoteResponse(request_id=req.request_id, supplier=NAME,
                                         lines=lines, total=total, lead_days=CFG["lead"]))


@agent.on_message(model=PORequest, replies=POConfirm)
async def purchase(ctx: Context, sender: str, po: PORequest):
    new = po.po_id not in orders
    if new:  # idempotent: the same PO id never creates a second order
        eta = (date.today() + timedelta(days=CFG["lead"])).strftime("%a %b %d")
        orders[po.po_id] = {
            "confirm": POConfirm(po_id=po.po_id, supplier=NAME, status="accepted", eta=eta),
            "total": po.total, "paid": False, "buyer": sender,
        }
        ctx.logger.info(f"Accepted {po.po_id} for ${po.total:,.2f}")
    await ctx.send(sender, orders[po.po_id]["confirm"])

    if new:  # invoice the buyer through the Payment Protocol
        await ctx.send(sender, RequestPayment(
            accepted_funds=[Funds(amount=f"{po.total:.2f}", currency=PAYMENT_CURRENCY, payment_method=PAYMENT_METHOD)],
            recipient=str(agent.address),
            deadline_seconds=300,
            reference=po.po_id,
            description=f"{NAME} invoice for purchase order {po.po_id}",
        ))


@payments.on_message(CommitPayment)
async def on_commit(ctx: Context, sender: str, msg: CommitPayment):
    order = orders.get(msg.reference or "")
    if not order or sender != order["buyer"]:
        await ctx.send(sender, CancelPayment(transaction_id=msg.transaction_id, reason="unknown purchase order"))
        return
    if abs(float(msg.funds.amount) - order["total"]) > 0.01:
        await ctx.send(sender, CancelPayment(transaction_id=msg.transaction_id, reason="amount does not match invoice"))
        return
    # A real deployment verifies the transaction on-chain / with the payment provider here.
    order["paid"] = True
    ctx.logger.info(f"Payment for {msg.reference} received: {msg.funds.amount} {msg.funds.currency} ({msg.transaction_id})")
    await ctx.send(sender, CompletePayment(transaction_id=msg.transaction_id))


@payments.on_message(RejectPayment)
async def on_reject(ctx: Context, sender: str, msg: RejectPayment):
    ctx.logger.warning(f"Buyer rejected payment: {msg.reason}")


agent.include(payments, publish_manifest=True)

if __name__ == "__main__":
    agent.run()
