"""MedStock coordinator - the agent clinics hire through ASI:One.

Speaks the Agent Chat Protocol, sends ASI:One Interactive Cards, and orchestrates:
  Forecast agent       -> demand forecast + live flu activity
  Shortage Watch agent -> live openFDA drug shortages
  Supplier agents      -> quotes, purchase orders, payment (Agent Payment Protocol)
If the Forecast or Shortage agent is down, it runs that step locally and says so.

  python coordinator.py
Conversation logic lives in workflow.py (testable offline with test_offline.py).
"""
import asyncio
import os
from datetime import datetime, timezone
from uuid import uuid4

from uagents import Agent, Context, Protocol
from uagents_core.contrib.protocols.chat import (
    ChatAcknowledgement,
    ChatMessage,
    MetadataContent,
    TextContent,
    chat_protocol_spec,
)
from uagents_core.contrib.protocols.payment import (
    CancelPayment,
    CommitPayment,
    CompletePayment,
    RejectPayment,
    RequestPayment,
    payment_protocol_spec,
)

from config import PAYMENT_METHOD, PORTS, SUPPLIERS, address_for, coordinator_seed
from forecast import Risk, analyze
from models import (
    ForecastRequest, ForecastResponse, POConfirm, PORequest, QuoteLine, QuoteRequest,
    QuoteResponse, ShortageQuery, ShortageRequest, ShortageResponse,
)
from shortage import check_items, generic_names
from workflow import MedStock

TIMEOUT = float(os.getenv("AGENT_TIMEOUT", "10"))
FORECAST_ADDR = os.getenv("FORECAST_ADDRESS") or address_for("forecast")
SHORTAGE_ADDR = os.getenv("SHORTAGE_ADDRESS") or address_for("shortage")
SUPPLIER_ADDRS = {name: address_for(name) for name in SUPPLIERS}  # name -> agent address

agent = Agent(
    name="medstock",
    seed=coordinator_seed(),
    port=int(os.getenv("COORDINATOR_PORT", PORTS["coordinator"])),
    mailbox=True,
    publish_agent_details=True,
)
chat = Protocol(spec=chat_protocol_spec)
payments = Protocol(spec=payment_protocol_spec, role="buyer")

# po_id -> {"total", "supplier", "supplier_addr", "user", "txn"} for orders the user approved
APPROVED: dict[str, dict] = {}


def now():
    return datetime.now(timezone.utc)


async def send_chat(ctx: Context, to: str, text: str, card: dict | None = None):
    content = [TextContent(type="text", text=text)]
    if card:
        content.append(MetadataContent(type="metadata", metadata=card))
    await ctx.send(to, ChatMessage(timestamp=now(), msg_id=uuid4(), content=content))


async def ask(ctx: Context, addr: str, msg, response_type):
    """Request/response to another agent. Returns None on timeout or error."""
    try:
        resp, _status = await asyncio.wait_for(
            ctx.send_and_receive(addr, msg, response_type=response_type), timeout=TIMEOUT
        )
        return resp if isinstance(resp, response_type) else None
    except Exception as e:
        ctx.logger.warning(f"{response_type.__name__} from {addr[:16]}… failed: {type(e).__name__}")
        return None


def make_agent_calls(ctx: Context):
    """Functions the workflow calls, bound to this message's context."""

    async def run_analysis():
        notes, rid = [], uuid4().hex[:8]
        fr = await ask(ctx, FORECAST_ADDR, ForecastRequest(request_id=rid), ForecastResponse)
        if fr and not fr.error:
            risks, flu_note = [Risk(**r.dict()) for r in fr.risks], fr.flu_note
        else:  # fallback: same forecast, run in-process
            risks, info = await asyncio.to_thread(analyze)
            flu_note = info["flu_note"]
            notes.append("Forecast agent didn't answer, so I ran the forecast myself.")

        names = generic_names([r.item_id for r in risks])
        sr = await ask(ctx, SHORTAGE_ADDR, ShortageRequest(
            request_id=rid, items=[ShortageQuery(item_id=k, generic_name=v) for k, v in names.items()]
        ), ShortageResponse)
        if sr:
            shortages = {x.item_id: {"status": x.status, "detail": x.detail} for x in sr.results}
        else:
            shortages = await asyncio.to_thread(check_items, list(names))
            notes.append("Shortage Watch agent didn't answer, so I checked openFDA directly.")
        return risks, flu_note, shortages, notes

    async def get_quotes(request_id: str, lines: list[dict]):
        req = QuoteRequest(request_id=request_id, lines=[QuoteLine(**l) for l in lines])
        names = list(SUPPLIER_ADDRS)
        results = await asyncio.gather(*(ask(ctx, SUPPLIER_ADDRS[n], req, QuoteResponse) for n in names))
        quotes = [r.dict() for r in results if r]
        failed = [n for n, r in zip(names, results) if not r]
        return quotes, failed

    async def place_po(supplier: str, po: dict, user: str):
        addr = SUPPLIER_ADDRS.get(supplier)
        if not addr:
            return None
        # register first: the supplier's payment request can arrive right after the confirmation
        APPROVED[po["po_id"]] = {"total": po["total"], "supplier": supplier, "supplier_addr": addr,
                                 "user": user, "txn": None}
        req = PORequest(po_id=po["po_id"], request_id=po["request_id"], total=po["total"],
                        lines=[QuoteLine(item_id=l["item_id"], name=l["name"], qty=l["qty"]) for l in po["lines"]])
        conf = await ask(ctx, addr, req, POConfirm)
        return conf.dict() if conf else None

    return run_analysis, get_quotes, place_po


bot = MedStock(get_quotes=None, place_po=None)


# ---- Chat Protocol (ASI:One) --------------------------------------------------------
@chat.on_message(ChatMessage)
async def on_chat(ctx: Context, sender: str, msg: ChatMessage):
    await ctx.send(sender, ChatAcknowledgement(timestamp=now(), acknowledged_msg_id=msg.msg_id))
    text = " ".join(c.text for c in msg.content if isinstance(c, TextContent)).strip()
    if not text:
        return  # e.g. StartSessionContent only

    bot.run_analysis, bot.get_quotes, bot.place_po = make_agent_calls(ctx)
    for r in await bot.handle(sender, text):
        await send_chat(ctx, sender, r.text, r.card)


@chat.on_message(ChatAcknowledgement)
async def on_ack(ctx: Context, sender: str, msg: ChatAcknowledgement):
    pass


# ---- Payment Protocol (MedStock pays suppliers for approved orders) -------------------
@payments.on_message(RequestPayment)
async def on_payment_request(ctx: Context, sender: str, msg: RequestPayment):
    order = APPROVED.get(msg.reference or "")
    funds = msg.accepted_funds[0] if msg.accepted_funds else None
    problem = None
    if not order:
        problem = "no approved purchase order with that reference"
    elif sender != order["supplier_addr"]:
        problem = "invoice came from a different supplier than the order"
    elif not funds or float(funds.amount) > order["total"] + 0.01:
        problem = "invoice is higher than the amount the user approved"
    if problem:  # guardrail: never pay more than, or someone other than, what the user approved
        await ctx.send(sender, RejectPayment(reason=problem))
        if order:
            await send_chat(ctx, order["user"], f"⚠️ I refused a payment request for {msg.reference}: {problem}.")
        return

    # PAYMENT_METHOD=demo -> simulated transaction id. With fet_direct/skyfire, pay here and use the real tx id.
    txn = f"{PAYMENT_METHOD}-{uuid4().hex[:12]}"
    order["txn"] = txn
    await ctx.send(sender, CommitPayment(funds=funds, recipient=msg.recipient, transaction_id=txn,
                                         reference=msg.reference, description=msg.description))


@payments.on_message(CompletePayment)
async def on_payment_complete(ctx: Context, sender: str, msg: CompletePayment):
    for po_id, o in APPROVED.items():
        if o["txn"] and o["txn"] == msg.transaction_id:
            label = " (simulated)" if PAYMENT_METHOD == "demo" else ""
            await send_chat(ctx, o["user"],
                            f"💳 Payment of ${o['total']:,.2f} to {o['supplier']} for {po_id} confirmed{label}. "
                            f"Transaction `{msg.transaction_id}`.")
            return


@payments.on_message(CancelPayment)
async def on_payment_cancel(ctx: Context, sender: str, msg: CancelPayment):
    for po_id, o in APPROVED.items():
        if o["txn"] == msg.transaction_id:
            await send_chat(ctx, o["user"], f"⚠️ {o['supplier']} cancelled payment for {po_id}: {msg.reason}")
            return


@agent.on_event("startup")
async def startup(ctx: Context):
    ctx.logger.info(f"MedStock address: {agent.address}")
    ctx.logger.info(f"Forecast: {FORECAST_ADDR}")
    ctx.logger.info(f"Shortage Watch: {SHORTAGE_ADDR}")
    for n, a in SUPPLIER_ADDRS.items():
        ctx.logger.info(f"Supplier {n}: {a}")


agent.include(chat, publish_manifest=True)
agent.include(payments, publish_manifest=True)

if __name__ == "__main__":
    agent.run()
