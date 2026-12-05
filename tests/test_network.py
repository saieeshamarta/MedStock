"""Integration test using the installed uAgents SDK, never tests/stub.

Only external ledger/registry, mailbox and live data are excluded. The six
production Agent factories, Chat Protocol, serialized message dispatcher,
queues, forecast, shortage handler, supplier handlers, PO and Payment Protocol
all execute. A separate interpreter isolates configuration and all databases.
"""
import asyncio
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock, patch
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]


class NetworkTests(unittest.TestCase):
    def test_six_agents_and_simulated_procurement_over_real_sdk(self):
        result = subprocess.run(
            [sys.executable, str(Path(__file__).resolve()), '--scenario'],
            cwd=str(ROOT), capture_output=True, text=True,
            encoding='utf-8', errors='replace', timeout=60,
        )
        self.assertEqual(result.returncode, 0, result.stdout + '\n' + result.stderr)
        self.assertIn('REAL NETWORK TEST PASSED', result.stdout)

    def test_production_bureau_starts_http_and_shuts_down(self):
        result = subprocess.run(
            [sys.executable, str(Path(__file__).resolve()), '--lifecycle'],
            cwd=str(ROOT), capture_output=True, text=True,
            encoding='utf-8', errors='replace', timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stdout + '\n' + result.stderr)
        self.assertIn('BUREAU LIFECYCLE PASSED', result.stdout)


async def scenario(tmp):
    os.environ.update({
        'MEDSTOCK_TEST_MODE': '1',
        'MEDSTOCK_LIVE_DATA': 'false',
        'AGENT_SEED_SECRET': 'public-medstock-network-test-only',
        'MEDSTOCK_DB_PATH': str(tmp / 'inventory.db'),
        'MEDSTOCK_STATE_PATH': str(tmp / 'orders.db'),
        'PAYMENT_METHOD': 'demo',
        'AGENT_TIMEOUT': '3',
    })
    os.environ.pop('COORDINATOR_SEED', None)
    os.environ.pop('DEMO_FORCE_SHORTAGE', None)
    os.chdir(tmp)
    sys.path.insert(0, str(ROOT))
    import uagents
    from uagents import Agent, Bureau
    from uagents.dispatch import dispatcher
    from uagents_core.contrib.protocols.chat import ChatMessage, ChatAcknowledgement, TextContent, EndSessionContent
    from uagents_core.contrib.protocols.payment import Funds, RequestPayment, RejectPayment
    from config import DB_PATH, STATE_PATH, SUPPLIERS, address_for
    from data_gen import main as create_database
    from run_network import build_network
    from models import HealthRequest, HealthResponse, PORequest, POConfirm, QuoteLine
    from state_store import StateStore

    assert 'tests/stub' not in str(uagents.__file__).replace('\\', '/')
    assert DB_PATH == tmp / 'inventory.db'
    assert STATE_PATH == tmp / 'orders.db'
    create_database()
    store = StateStore(STATE_PATH)
    loop = asyncio.get_running_loop()
    # External ledger probing is irrelevant to local messaging and would require
    # Internet access. Everything on the agent messaging path remains real.
    with patch('uagents.agent.get_almanac_contract', return_value=None):
        bureau, runtime, agents = build_network(mailbox=False, loop=loop)
        coordinator, forecast, shortage = agents[:3]
        suppliers = dict(zip(SUPPLIERS, agents[3:]))
        user = Agent(name='test-chat-client', seed='public-medstock-test-client', loop=loop,
                     publish_agent_details=False, enable_agent_inspector=False)
    assert len(bureau._agents) == 6
    assert len({agent.address for agent in agents}) == 6
    assert forecast.address == address_for('forecast')
    assert shortage.address == address_for('shortage')
    assert all(agent.address == address_for(name) for name, agent in suppliers.items())
    inbox = asyncio.Queue()
    acknowledgements = []

    @user.on_message(model=ChatMessage, replies=ChatAcknowledgement)
    async def got_chat(ctx, sender, message):
        await ctx.send(sender, ChatAcknowledgement(acknowledged_msg_id=message.msg_id))
        inbox.put_nowait((ctx.session, message))

    @user.on_message(model=ChatAcknowledgement)
    async def got_ack(ctx, sender, message):
        acknowledgements.append(str(message.acknowledged_msg_id))

    all_agents = [*agents, user]
    for agent in all_agents:
        # These are the actual setup operations for production receive handlers;
        # do not start network registration or mailbox polling in this local test.
        agent.include(agent._protocol)
        agent.start_message_receivers()
    chat_context = user._build_context()
    conversation = f'{user.address}:{chat_context.session}'

    async def say(text, ctx=chat_context, message_id=None):
        message = ChatMessage(content=[TextContent(text=text)], msg_id=message_id or uuid4())
        status = await ctx.send(coordinator.address, message)
        assert status.detail == 'Message dispatched locally', status
        key = f'{user.address}:{ctx.session}'
        async with asyncio.timeout(10):
            while (str(message.msg_id) not in acknowledgements
                   or key not in runtime.locks or runtime.locks[key].locked()):
                await asyncio.sleep(0.001)
        # A workflow can produce an inventory report followed by supplier quotes.
        # Read the complete response turn instead of leaving messages for the next prompt.
        await asyncio.sleep(0)
        received = []
        while not inbox.empty():
            response_session, reply = inbox.get_nowait()
            assert response_session == ctx.session
            received.append(reply)
        assert received, 'No chat response after the handler completed'
        text = '\n'.join(content.text for reply in received for content in reply.content if isinstance(content, TextContent))
        reply = received[-1]
        assert 'could not complete that request' not in text.lower(), text
        assert "couldn't finish that request" not in text.lower(), text
        return text, reply

    try:
        # If a supposedly offline handler accidentally reaches an external API,
        # the test fails even if an implementation catches that exception.
        with patch('requests.sessions.Session.request', side_effect=AssertionError('External HTTP disabled in self-test')) as http:
            text, _ = await say('@drpill Tell me what you were created to do?')
            assert 'Welcome to MedStock' in text, text
            text, _ = await say('Check my inventory')
            assert 'ForecastResponse' in [event[0] for event in runtime.events]
            assert 'ShortageResponse' in [event[0] for event in runtime.events]
            assert runtime.health['Forecast'] == 'responding'
            assert runtime.health['Shortage Watch'] == 'responding'
            assert 'coordinator calculated' not in text.lower()
            assert 'No supplier answered' not in text
            text, _ = await say('Compare supplier quotes')
            assert 'Supplier comparison' in text, text
            assert all(name in text for name in SUPPLIERS), text
            assert sum(event[0] == 'QuoteResponse' for event in runtime.events) == 3
            assert all(runtime.health[name] == 'responding' for name in SUPPLIERS)
            assert not runtime.approved

            # The precise prompt that failed for the user now routes to quotes.
            text, _ = await say('@drpill Can QuickCare deliver saline bags urgently?')
            assert '**QuickCare Dist:**' in text, text
            bot = runtime.bots[conversation]
            session = bot.sessions[conversation]
            assert [item.item_id for item in session.selected] == ['SALINE1L']
            assert session.stage == 'quotes'
            assert not runtime.approved

            text, _ = await say('Can ValueMed Supply provide nitrile gloves or saline bags at a lower price?')
            assert 'Cannot fill: Nitrile gloves size M' in text, text
            assert 'Cheapest complete basket:** MedLine Direct' in text, text
            assert not runtime.approved
            text, _ = await say('Choose the cheapest')
            session = bot.sessions[conversation]
            assert session.po['supplier'] == 'MedLine Direct'
            assert session.stage == 'review'
            po = json.loads(json.dumps(session.po))

            # Questions and stale UI clicks must not create orders.
            _, review_reply = await say('Can you approve this order?')
            assert not any(isinstance(block, EndSessionContent) for block in review_reply.content), 'A pending order must keep its ASI chat session open'
            await say('do not approve this order')
            await say(json.dumps({'action': 'approve', 'po_id': 'PO-STALE'}))
            await say(json.dumps({'action': 'approve'}))
            assert not runtime.approved
            text, _ = await say(json.dumps({'action': 'approve', 'po_id': po['po_id']}))
            assert 'Simulated order confirmed' in text, text
            assert len(runtime.approved) == 1
            approved = runtime.approved[po['po_id']]
            assert approved['paid'] is True, approved
            assert approved['txn'].startswith('demo-')
            assert any(event[0] == 'POConfirm' for event in runtime.events)
            assert any(event[0] == 'CompletePayment' for event in runtime.events)
            supplier_agent = suppliers['MedLine Direct']
            supplier_scope = f'supplier:{supplier_agent.address}'
            supplier_orders = StateStore(STATE_PATH).values(supplier_scope)
            assert len(supplier_orders) == 1
            assert supplier_orders[0]['paid'] is True
            assert supplier_orders[0]['txn'] == approved['txn']
            initial_txn = approved['txn']
            await say('Approve the simulated order')
            assert len(runtime.approved) == 1
            assert len(store.values(supplier_scope)) == 1
            assert runtime.approved[po['po_id']]['txn'] == initial_txn

            # Same sender but another chat session cannot approve this draft.
            separate_context = user._build_context()
            await say(json.dumps({'action': 'approve', 'po_id': po['po_id']}), separate_context)
            assert len(runtime.approved) == 1
            assert len(runtime.bots) == 2

            # Same-session concurrent requests to the SAME specialist have their
            # own request IDs; replies must not overwrite each other.
            co_ctx = coordinator._build_context()
            requests = [HealthRequest(request_id=uuid4().hex) for _ in range(8)]
            answers = await asyncio.gather(*(runtime.ask(co_ctx, supplier_agent.address, request, HealthResponse)
                                             for request in requests))
            assert [answer.request_id for answer in answers] == [request.request_id for request in requests]

            # Payment protection runs through the production buyer handler.
            supplier_context = supplier_agent._build_context()
            invalid_invoices = [
                (str(po['total'] + 1), 'USD', 'demo', 'Invoice amount differs'),
                (str(po['total']), 'USD', 'fet_direct', 'Only simulated'),
                (str(po['total']), 'EUR', 'demo', 'Only simulated'),
            ]
            for amount, currency, method, reason in invalid_invoices:
                invoice = RequestPayment(accepted_funds=[Funds(amount=amount,currency=currency,payment_method=method)],
                                         recipient=supplier_agent.address,deadline_seconds=30,reference=po['po_id'])
                rejection, _ = await supplier_context.send_and_receive(coordinator.address, invoice, RejectPayment, timeout=2)
                assert isinstance(rejection, RejectPayment), (amount,currency,method)
                assert reason in rejection.reason
            assert runtime.approved[po['po_id']]['txn'] == initial_txn
            assert len(store.values(supplier_scope)) == 1
            # The supplier independently checks price; tampering cannot alter an
            # already accepted order with the same reference.
            changed = PORequest(po_id=po['po_id'], request_id=po['request_id'], total=po['total'] + 1,
                                lines=[QuoteLine(item_id=l['item_id'],name=l['name'],qty=l['qty']) for l in po['lines']])
            rejected_po, _ = await co_ctx.send_and_receive(supplier_agent.address, changed, POConfirm, timeout=2)
            assert rejected_po.status == 'rejected'
            assert store.values(supplier_scope)[0]['txn'] == initial_txn
            assert http.call_count == 0, 'An offline handler attempted external HTTP'
            assert not runtime.pending
            print('REAL NETWORK TEST PASSED: six production agents, chat, forecast, shortage, three supplier quotes, safe approvals, simulated payment, persistence and concurrent correlation.')
    finally:
        tasks = []
        for agent in all_agents:
            tasks.extend([task for task in [agent._message_queue_task, *agent._message_tasks] if task is not None])
            dispatcher.unregister(agent.address, agent)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


def lifecycle(tmp):
    """Run the production Bureau lifecycle and its real shared HTTP server."""
    import http.client
    import socket
    import traceback
    with socket.socket() as available:
        available.bind(('127.0.0.1', 0))
        port = available.getsockname()[1]
    os.environ.update({
        'MEDSTOCK_TEST_MODE': '1', 'MEDSTOCK_LIVE_DATA': 'false',
        'AGENT_SEED_SECRET': 'public-medstock-lifecycle-test-only',
        'MEDSTOCK_DB_PATH': str(tmp / 'inventory.db'),
        'MEDSTOCK_STATE_PATH': str(tmp / 'orders.db'),
        'PAYMENT_METHOD': 'demo', 'COORDINATOR_PORT': str(port),
    })
    os.environ.pop('COORDINATOR_SEED', None)
    os.chdir(tmp)
    sys.path.insert(0, str(ROOT))
    from uagents import Agent
    from uagents.dispatch import dispatcher
    from uagents.registration import BatchAlmanacApiRegistrationPolicy
    from run_network import build_network
    from data_gen import main as create_database
    create_database()
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    outcome = {}
    with patch('uagents.agent.get_almanac_contract', return_value=None), \
         patch.object(Agent, '_update_agent_status', new_callable=AsyncMock) as statuses, \
         patch.object(BatchAlmanacApiRegistrationPolicy, 'register', new_callable=AsyncMock):
        bureau, runtime, agents = build_network(mailbox=False, loop=loop)

        def get_info(address):
            connection = http.client.HTTPConnection('127.0.0.1', port, timeout=3)
            try:
                connection.request('GET', '/agent_info', headers={'x-uagents-address': address})
                response = connection.getresponse()
                body = response.read()
                assert response.status == 200, (response.status, body)
                return json.loads(body)
            finally:
                connection.close()

        async def check_lifecycle():
            try:
                async with asyncio.timeout(10):
                    while not bureau._server.server or not bureau._server.server.started:
                        await asyncio.sleep(.01)
                    while len(runtime.health) < 5:
                        await asyncio.sleep(.01)
                    assert all(status == 'responding' for status in runtime.health.values())
                    for agent in agents:
                        info = await asyncio.to_thread(get_info, agent.address)
                        assert info['address'] == agent.address
                        assert info['port'] == port, ('Inspector advertised wrong port', agent.name, info['port'], port)
                    outcome['ok'] = True
            except Exception:
                outcome['error'] = traceback.format_exc()
            finally:
                if bureau._server.server:
                    bureau._server.server.should_exit = True

        loop.create_task(check_lifecycle())
        bureau.run()
        assert outcome.get('ok'), outcome.get('error', 'Lifecycle check did not complete')
        assert statuses.await_count >= 12, 'All six agents must run startup and shutdown status hooks'
        for agent in agents:
            assert agent._message_queue_task.done()
            dispatcher.unregister(agent.address, agent)
    with socket.socket() as check:
        check.settimeout(.5)
        assert check.connect_ex(('127.0.0.1', port)) != 0, 'HTTP listener survived shutdown'
    print('BUREAU LIFECYCLE PASSED: production network, six health replies, six inspector HTTP endpoints and clean shutdown.')


if __name__ == '__main__':
    if '--scenario' in sys.argv or '--lifecycle' in sys.argv:
        previous_directory = Path.cwd()
        with tempfile.TemporaryDirectory(prefix='medstock-real-network-') as directory:
            try:
                if '--lifecycle' in sys.argv:
                    lifecycle(Path(directory))
                else:
                    asyncio.run(scenario(Path(directory)))
            finally:
                # Windows cannot remove a directory used as the current working directory.
                os.chdir(previous_directory)
    else:
        unittest.main()
