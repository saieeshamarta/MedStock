"""Three distinct simulated suppliers; genuine uAgents messages, no real payment."""
from datetime import date, timedelta
from uagents import Agent, Protocol
from uagents_core.contrib.protocols.payment import (
    CancelPayment, CommitPayment, CompletePayment, Funds, RejectPayment,
    RequestPayment, payment_protocol_spec,
)
from agent_common import add_health, money
from config import BUREAU_PORT, PAYMENT_CURRENCY, SUPPLIERS, STATE_PATH, agent_options, seed_for
from data_gen import ITEMS
from models import POConfirm, PORequest, QuoteRequest, QuoteResponse, QuotedLine
from state_store import StateStore

LIST_PRICE = {i[0]: i[5] for i in ITEMS}


def make_quote(name, req):
    cfg = SUPPLIERS[name]
    if not req.lines or len(req.lines) > 100:
        raise ValueError("A quote needs 1 to 100 items")
    if len({line.item_id for line in req.lines}) != len(req.lines):
        raise ValueError("Repeated item in basket")
    if any(line.qty <= 0 or line.qty > 1_000_000 for line in req.lines):
        raise ValueError("Invalid quantity")
    lines = [QuotedLine(item_id=l.item_id, qty=l.qty,
                       unit_price=float(money(money(LIST_PRICE.get(l.item_id, 0)) * money(cfg['price']))),
                       available=l.item_id in LIST_PRICE and l.item_id not in cfg['out_of_stock'])
             for l in req.lines]
    total = money(sum(money(l.unit_price) * l.qty for l in lines if l.available))
    return QuoteResponse(request_id=req.request_id, supplier=name, lines=lines,
                         total=float(total), lead_days=cfg['lead'])


def create_supplier(name, *, mailbox=True, loop=None, store=None):
    if name not in SUPPLIERS:
        raise ValueError("Unknown supplier")
    cfg = SUPPLIERS[name]
    agent = Agent(name=name.lower().replace(' ', '-'), seed=seed_for(name),
                  port=BUREAU_PORT, **agent_options(mailbox, loop=loop))
    store = store or StateStore(STATE_PATH)
    scope = f"supplier:{agent.address}"
    payments = Protocol(spec=payment_protocol_spec, role='seller')
    add_health(agent, name, 'Simulated supplier quotes and orders')

    @agent.on_message(model=QuoteRequest, replies=QuoteResponse)
    async def quote(ctx, sender, req):
        ctx.logger.info("REQUEST %s quote %s", name, req.request_id)
        try:
            result = make_quote(name, req)
        except ValueError as exc:
            ctx.logger.warning("Invalid quote: %s", exc)
            result = QuoteResponse(request_id=req.request_id, supplier=name, lines=[], total=0, lead_days=cfg['lead'])
        await ctx.send(sender, result)
        ctx.logger.info("RESPONSE %s quote %s total=%.2f", name, req.request_id, result.total)

    @agent.on_message(model=PORequest, replies={POConfirm, RequestPayment})
    async def purchase(ctx, sender, po):
        ctx.logger.info("REQUEST %s order %s", name, po.po_id)
        key = f"{sender}:{po.po_id}"
        existing = store.get(scope, key)
        fingerprint = {"request_id": po.request_id, "lines": [line.dict() for line in po.lines], "total": po.total}
        problem = ''
        try:
            expected = make_quote(name, QuoteRequest(request_id=po.request_id, lines=po.lines))
            if not all(line.available for line in expected.lines):
                problem = 'Requested item unavailable'
            elif money(expected.total) != money(po.total):
                problem = 'Order total differs from supplier price'
            elif existing and existing['fingerprint'] != fingerprint:
                problem = 'This order reference was already used for a different order'
        except (ValueError, ArithmeticError):
            problem = 'Invalid order'
        if problem:
            ctx.logger.warning("Order rejected: %s", problem)
            await ctx.send(sender, POConfirm(po_id=po.po_id, supplier=name, status='rejected', eta=''))
            return
        if not existing:
            existing = {'fingerprint': fingerprint, 'buyer': sender, 'total': float(money(po.total)),
                        'eta': (date.today() + timedelta(days=cfg['lead'])).isoformat(), 'paid': False, 'txn': None}
            store.put(scope, key, existing)
        await ctx.send(sender, POConfirm(po_id=po.po_id, supplier=name, status='accepted', eta=existing['eta']))
        # Repeated PO requests resend the SAME invoice; the buyer reuses the same transaction ID.
        await ctx.send(sender, RequestPayment(
            accepted_funds=[Funds(amount=f"{existing['total']:.2f}", currency=PAYMENT_CURRENCY, payment_method='demo')],
            recipient=agent.address, deadline_seconds=300, reference=po.po_id,
            description=f"Simulated {name} invoice"))
        ctx.logger.info("ACCEPTED %s %s (simulation)", name, po.po_id)

    @payments.on_message(CommitPayment)
    async def on_commit(ctx, sender, msg):
        key = f"{sender}:{msg.reference or ''}"
        order = store.get(scope, key)
        problem = ''
        try:
            if not order or order['buyer'] != sender:
                problem = 'Unknown purchase order'
            elif msg.funds.payment_method != 'demo' or msg.funds.currency != PAYMENT_CURRENCY:
                problem = 'Only demo USD payments are supported'
            elif msg.recipient != agent.address or not msg.transaction_id.startswith('demo-'):
                problem = 'Invalid simulated payment recipient or identifier'
            elif money(msg.funds.amount) != money(order['total']):
                problem = 'Amount does not match invoice'
            elif order['txn'] and order['txn'] != msg.transaction_id:
                problem = 'Order has already been settled with another transaction'
        except (ValueError, ArithmeticError):
            problem = 'Invalid payment amount'
        if problem:
            await ctx.send(sender, CancelPayment(transaction_id=msg.transaction_id, reason=problem))
            return
        order.update(paid=True, txn=msg.transaction_id)
        store.put(scope, key, order)
        ctx.logger.info("PAYMENT COMPLETE %s %s (simulation)", name, msg.reference)
        await ctx.send(sender, CompletePayment(transaction_id=msg.transaction_id))

    @payments.on_message(RejectPayment)
    async def on_reject(ctx, sender, msg):
        ctx.logger.warning('Payment rejected by buyer: %s', msg.reason)

    agent.include(payments, publish_manifest=mailbox)
    return agent


if __name__ == '__main__':
    from run_network import main
    main()
