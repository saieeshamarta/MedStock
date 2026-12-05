"""MedStock ASI:One coordinator with correlated real uAgents messaging."""
import asyncio
import logging
import sqlite3
import time
from collections import OrderedDict
from datetime import datetime, timezone
from uuid import UUID, uuid4

from uagents import Agent, Protocol
from uagents_core.contrib.protocols.chat import (
    ChatAcknowledgement, ChatMessage, EndSessionContent, MetadataContent,
    StartSessionContent, TextContent, chat_protocol_spec,
)
from uagents_core.contrib.protocols.payment import (
    CancelPayment, CommitPayment, CompletePayment, RejectPayment, RequestPayment,
    payment_protocol_spec,
)
from agent_common import add_health, money
from config import (BUREAU_PORT, DB_PATH, LIVE_DATA, PAYMENT_CURRENCY, STATE_PATH,
                    SUPPLIERS, TIMEOUT, VERSION, address_for, agent_options, coordinator_seed)
from forecast import Risk, analyze
from models import (ForecastRequest, ForecastResponse, HealthRequest, HealthResponse,
                    POConfirm, PORequest, QuoteLine, QuoteRequest, QuoteResponse,
                    ShortageQuery, ShortageRequest, ShortageResponse)
from shortage import check_items, generic_names
from state_store import StateStore
from workflow import MedStock


def now():
    return datetime.now(timezone.utc)


async def send_chat(ctx, to, text, card=None, *, finished=False):
    content = [TextContent(type='text', text=text)]
    if card:
        content.append(MetadataContent(type='metadata', metadata=card))
    if finished and not card:
        content.append(EndSessionContent(type='end-session'))
    return await ctx.send(to, ChatMessage(timestamp=now(), msg_id=uuid4(), content=content))


class CoordinatorRuntime:
    """One coordinator runtime; private conversation state never shared across sessions."""
    def __init__(self, agent, store):
        self.agent, self.store = agent, store
        self.scope = f'coordinator:{agent.address}'
        self.pending = {}
        self.bots = {}
        self.locks = {}
        self.last_used = {}
        self.seen = OrderedDict()
        self.events = []
        self.health = {}
        self.approved = {o['po_id']: o for o in store.values(self.scope)}
        self.payment_waiters = {}
        self.addresses = {
            'Forecast': address_for('forecast'), 'Shortage Watch': address_for('shortage'),
            **{name: address_for(name) for name in SUPPLIERS},
        }

    def record(self, name, detail):
        self.events.append((name, detail))
        if len(self.events) > 500:
            del self.events[:-500]

    async def receive_reply(self, ctx, sender, msg):
        reference = getattr(msg, 'po_id', None) or getattr(msg, 'request_id', '')
        key = (sender, type(msg), reference)
        waiter = self.pending.get(key)
        if waiter is not None and not waiter.done():
            waiter.set_result(msg)
            self.record(type(msg).__name__, reference)
        else:
            ctx.logger.info('Late or unmatched %s ignored', type(msg).__name__)

    async def ask(self, ctx, address, message, response_type, *, timeout=TIMEOUT):
        reference = getattr(message, 'po_id', None) or message.request_id
        key = (address, response_type, reference)
        if key in self.pending:
            raise RuntimeError('Duplicate pending request reference')
        waiter = asyncio.get_running_loop().create_future()
        self.pending[key] = waiter
        name = next((n for n, a in self.addresses.items() if a == address), 'Agent')
        try:
            async with asyncio.timeout(timeout):
                status = await ctx.send(address, message)
                ctx.logger.info('SEND %s to %s: %s', type(message).__name__, name, getattr(status, 'detail', str(status)))
                if str(getattr(status, 'status', '')).lower().endswith('failed'):
                    self.health[name] = 'unavailable'
                    return None
                result = await waiter
                self.health[name] = 'responding'
                ctx.logger.info('RECEIVED %s from %s', response_type.__name__, name)
                return result
        except asyncio.TimeoutError:
            self.health[name] = 'unavailable'
            ctx.logger.warning('%s did not answer %s within %.0fs', name, type(message).__name__, timeout)
        except Exception:
            self.health[name] = 'unavailable'
            ctx.logger.exception('%s request failed', name)
        finally:
            if not waiter.done():
                waiter.cancel()
            self.pending.pop(key, None)
        return None

    def calls(self, ctx, user, session):
        async def run_analysis():
            notes = []
            fr = await self.ask(ctx, self.addresses['Forecast'],
                                ForecastRequest(request_id=uuid4().hex, use_live_flu=LIVE_DATA), ForecastResponse)
            if fr and not fr.error:
                risks, flu_note = [Risk(**r.dict()) for r in fr.risks], fr.flu_note
                notes.append('Forecast: specialist agent responded.')
            else:
                risks, info = await asyncio.to_thread(analyze, use_live_flu=LIVE_DATA)
                flu_note = info['flu_note']
                notes.append('Forecast unavailable; the coordinator calculated the forecast locally.')
            with sqlite3.connect(f'file:{DB_PATH.as_posix()}?mode=ro', uri=True) as db:
                item_ids = [row[0] for row in db.execute('SELECT id FROM items')]
            names = generic_names(item_ids)
            sr = await self.ask(ctx, self.addresses['Shortage Watch'], ShortageRequest(
                request_id=uuid4().hex, items=[ShortageQuery(item_id=k, generic_name=v) for k, v in names.items()]), ShortageResponse)
            if sr:
                shortages = {x.item_id: {'status': x.status, 'detail': x.detail} for x in sr.results}
                notes.append('Shortage Watch: specialist agent responded.')
            else:
                shortages = await asyncio.to_thread(check_items, item_ids)
                notes.append('Shortage Watch unavailable; the coordinator attempted the external check locally.')
            return risks, flu_note, shortages, notes

        async def get_quotes(request_id, lines):
            request = QuoteRequest(request_id=request_id, lines=[QuoteLine(**l) for l in lines])
            names = list(SUPPLIERS)
            answers = await asyncio.gather(*(self.ask(ctx, self.addresses[n], request, QuoteResponse) for n in names))
            quotes, failed = [], []
            expected = {l['item_id']: l['qty'] for l in lines}
            for name, answer in zip(names, answers):
                valid = answer and answer.supplier == name and answer.request_id == request_id
                if valid:
                    valid = len(answer.lines) == len(expected) and len({l.item_id for l in answer.lines}) == len(expected)
                    valid = valid and all(l.item_id in expected and l.qty == expected[l.item_id]
                                          and l.unit_price >= 0 for l in answer.lines)
                    try:
                        valid = valid and money(answer.total) == money(sum(money(l.unit_price) * l.qty for l in answer.lines if l.available))
                    except (ValueError, ArithmeticError):
                        valid = False
                if valid:
                    quotes.append(answer.dict())
                else:
                    failed.append(name)
            return quotes, failed

        async def place_po(supplier, po, ignored_user):
            address = self.addresses.get(supplier)
            if supplier not in SUPPLIERS or not address:
                return None
            order = self.approved.get(po['po_id'])
            fingerprint = {'supplier': supplier, 'lines': po['lines'], 'total': po['total']}
            if order and (order['fingerprint'] != fingerprint or order['user'] != user or order['session'] != str(session)):
                return None
            if not order:
                order = {'po_id': po['po_id'], 'fingerprint': fingerprint, 'total': po['total'],
                         'supplier': supplier, 'supplier_addr': address, 'user': user,
                         'session': str(session), 'txn': None, 'paid': False}
                self.approved[po['po_id']] = order
                self.store.put(self.scope, po['po_id'], order)
            payment_waiter = asyncio.get_running_loop().create_future()
            self.payment_waiters[po['po_id']] = payment_waiter
            try:
                request = PORequest(po_id=po['po_id'], request_id=po['request_id'], total=po['total'],
                                    lines=[QuoteLine(item_id=l['item_id'], name=l['name'], qty=l['qty']) for l in po['lines']])
                confirm = await self.ask(ctx, address, request, POConfirm)
                if not confirm or confirm.status != 'accepted':
                    return confirm.dict() if confirm else None
                # The supplier must complete the actual payment message exchange.
                if not order['paid']:
                    try:
                        await asyncio.wait_for(asyncio.shield(payment_waiter), timeout=6)
                    except asyncio.TimeoutError:
                        pass
                result = confirm.dict()
                result['payment_status'] = 'simulated payment confirmed' if order['paid'] else 'simulation payment pending'
                result['transaction_id'] = order['txn']
                return result
            finally:
                self.payment_waiters.pop(po['po_id'], None)
                if not payment_waiter.done():
                    payment_waiter.cancel()

        async def get_status():
            names = list(self.addresses)
            answers = await asyncio.gather(*(self.ask(ctx, self.addresses[name],
                HealthRequest(request_id=uuid4().hex), HealthResponse, timeout=4) for name in names))
            rows = [{'name': 'MedStock', 'role': 'Main assistant', 'status': 'responding',
                     'detail': 'Coordinator received your message', 'address': self.agent.address}]
            for name, answer in zip(names, answers):
                rows.append({'name': name, 'role': answer.role if answer else 'Specialist agent',
                             'status': 'responding' if answer else 'unavailable',
                             'detail': f'Health reply received · v{answer.version}' if answer else 'No health reply received',
                             'address': self.addresses[name]})
            return rows
        return run_analysis, get_quotes, place_po, get_status

    async def on_chat(self, ctx, sender, msg):
        await ctx.send(sender, ChatAcknowledgement(timestamp=now(), acknowledged_msg_id=msg.msg_id))
        key = f'{sender}:{ctx.session}'
        message_key = (key, str(msg.msg_id))
        if message_key in self.seen:
            cached = self.seen[message_key]
            if cached:
                for old_text, old_card in cached:
                    await send_chat(ctx, sender, old_text, old_card)
            return
        self.seen[message_key] = None
        while len(self.seen) > 2000:
            self.seen.popitem(last=False)
        text = ' '.join(c.text for c in msg.content if isinstance(c, TextContent)).strip()
        if not text:
            if any(isinstance(c, StartSessionContent) for c in msg.content):
                text = 'help'
            else:
                return
        if len(text) > 16000:
            await send_chat(ctx, sender, 'Please send a shorter request so I can help with your inventory.')
            return
        # Concurrent SDK handlers let response/payment handlers run while chat awaits them.
        async with self.locks.setdefault(key, asyncio.Lock()):
            self.last_used[key] = time.monotonic()
            run_analysis, get_quotes, place_po, get_status = self.calls(ctx, sender, ctx.session)
            bot = self.bots.get(key)
            if bot is None:
                bot = MedStock(get_quotes=get_quotes, place_po=place_po, run_analysis=run_analysis, get_status=get_status)
                self.bots[key] = bot
            else:
                bot.run_analysis, bot.get_quotes, bot.place_po, bot.get_status = run_analysis, get_quotes, place_po, get_status
            try:
                replies = await bot.handle(key, text)
                self.seen[message_key] = [(reply.text, reply.card) for reply in replies]
                for reply in replies:
                    await send_chat(ctx, sender, reply.text, reply.card)
                ctx.logger.info('CHAT handled · MedStock v%s', VERSION)
            except Exception:
                ctx.logger.exception('Chat request failed')
                await send_chat(ctx, sender, 'I could not complete that request. Your pending selection is still available. You can ask for help or try again; no new order was approved by this error.')
        for old_key, last_seen in list(self.last_used.items()):
            if old_key != key and time.monotonic() - last_seen > 7200 and not self.locks[old_key].locked():
                self.last_used.pop(old_key, None)
                self.locks.pop(old_key, None)
                self.bots.pop(old_key, None)


def create_coordinator(*, mailbox=True, loop=None, store=None):
    agent = Agent(name='medstock', seed=coordinator_seed(), port=BUREAU_PORT,
                  **agent_options(mailbox, loop=loop, handle_messages_concurrently=True))
    runtime = CoordinatorRuntime(agent, store or StateStore(STATE_PATH))
    chat = Protocol(spec=chat_protocol_spec)
    payments = Protocol(spec=payment_protocol_spec, role='buyer')
    chat.on_message(ChatMessage)(runtime.on_chat)

    @chat.on_message(ChatAcknowledgement)
    async def acknowledged(ctx, sender, msg):
        pass

    for response in (ForecastResponse, ShortageResponse, QuoteResponse, POConfirm, HealthResponse):
        agent.on_message(model=response)(runtime.receive_reply)
    add_health(agent, 'MedStock', 'Main assistant')

    @payments.on_message(RequestPayment)
    async def payment_request(ctx, sender, msg):
        order = runtime.approved.get(msg.reference or '')
        funds = msg.accepted_funds[0] if msg.accepted_funds else None
        problem = None
        try:
            if not order:
                problem = 'No user-approved purchase order with that reference'
            elif sender != order['supplier_addr'] or msg.recipient != sender:
                problem = 'Invoice sender or recipient differs from approved supplier'
            elif not funds or funds.payment_method != 'demo' or funds.currency != PAYMENT_CURRENCY:
                problem = 'Only simulated USD payments are supported'
            elif money(funds.amount) <= 0 or money(funds.amount) != money(order['total']):
                problem = 'Invoice amount differs from approved total'
        except (ValueError, ArithmeticError):
            problem = 'Invalid invoice amount'
        if problem:
            ctx.logger.warning('PAYMENT REJECTED: %s', problem)
            await ctx.send(sender, RejectPayment(reason=problem))
            return
        if not order['txn']:
            order['txn'] = f'demo-{uuid4().hex}'
            runtime.store.put(runtime.scope, order['po_id'], order)
        await ctx.send(sender, CommitPayment(funds=funds, recipient=sender, transaction_id=order['txn'],
                                             reference=msg.reference, description='MedStock simulated payment'))

    @payments.on_message(CompletePayment)
    async def payment_complete(ctx, sender, msg):
        for order in runtime.approved.values():
            if msg.transaction_id and order['txn'] == msg.transaction_id and sender == order['supplier_addr']:
                order['paid'] = True
                runtime.store.put(runtime.scope, order['po_id'], order)
                waiter = runtime.payment_waiters.get(order['po_id'])
                if waiter and not waiter.done():
                    waiter.set_result(True)
                runtime.record('CompletePayment', order['po_id'])
                ctx.logger.info('PAYMENT CONFIRMED %s (simulation)', order['po_id'])
                return
        ctx.logger.warning('Unmatched payment confirmation ignored')

    @payments.on_message(CancelPayment)
    async def payment_cancelled(ctx, sender, msg):
        for order in runtime.approved.values():
            if msg.transaction_id and order['txn'] == msg.transaction_id and sender == order['supplier_addr']:
                ctx.logger.warning('Simulated payment cancelled for %s: %s', order['po_id'], msg.reason)
                return

    agent.include(chat, publish_manifest=mailbox)
    agent.include(payments, publish_manifest=mailbox)
    return agent, runtime


if __name__ == '__main__':
    from run_network import main
    main()
