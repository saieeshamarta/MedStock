"""Run ALL MedStock agents in one process with a fake message bus - no network,
no Agentverse. Checks the wiring: chat, forecast/shortage agents, quotes, PO,
payment protocol, timeouts, fallbacks and the overcharge guardrail.

  python tests/sim_all_agents.py
(Uses tests/stub instead of the real uagents library, so it can't catch
real-network problems - always also test in ASI:One.)
"""
import asyncio, importlib.util, json, os, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
os.environ["AGENT_TIMEOUT"] = "2"
sys.path[:0] = [str(ROOT / "tests" / "stub"), str(ROOT)]
os.chdir(ROOT)
if not (ROOT / "clinic.db").exists():
    import data_gen; data_gen.main()
import uagents
from uagents import BUS, Agent, LOG, Context
from uagents_core.contrib.protocols.chat import ChatMessage, TextContent, ChatAcknowledgement

def load(path, name, argv=None):
    if argv: sys.argv = ["x", argv]
    spec = importlib.util.spec_from_file_location(name, path); m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m); return m

mods = [load("forecast_agent.py", "fa"), load("shortage_agent.py", "sa"),
        load("supplier.py", "s1", "MedLine Direct"), load("supplier.py", "s2", "ValueMed Supply"),
        load("supplier.py", "s3", "QuickCare Dist"), load("coordinator.py", "co")]
co = mods[-1]
user = Agent("asi-one-user", "user-seed")
inbox = []
@user.on_message(ChatMessage)
async def got(ctx, sender, msg):
    for c in msg.content:
        if isinstance(c, TextContent): inbox.append(c.text)
        else: inbox.append(f"[CARD {c.metadata['card_kind']}]")

async def say(text):
    from datetime import datetime, timezone; from uuid import uuid4
    inbox.clear()
    await Context(user).send(co.agent.address, ChatMessage(timestamp=datetime.now(timezone.utc), msg_id=uuid4(), content=[TextContent(text=text)]))
    await asyncio.sleep(5)
    print(f"\n>>> {text}"); [print("   ", x[:200].replace("\n"," | ")) for x in inbox]

async def main():
    for m in mods: await m.agent.startup()
    await say("what should I reorder?")
    await say(json.dumps({"action":"get_quotes","item_SALINE1L":True,"item_AMOX500":True}))
    await say("medline")
    await say("approve")
    await say("approve")
    print("\nMESSAGE LOG:"); [print("  ", *l) for l in LOG if l[2] not in ("ChatAcknowledgement",)]
    # fallback: forecast + shortage agents down
    del BUS[mods[0].agent.address]; del BUS[mods[1].agent.address]
    await say("start over")
asyncio.run(main())

async def guard():
    from uagents_core.contrib.protocols.payment import RequestPayment, Funds
    po = next(iter(co.APPROVED))
    s1 = mods[2].agent
    inbox.clear()
    await Context(s1).send(co.agent.address, RequestPayment(accepted_funds=[Funds(amount="99999", currency="USD")], recipient=s1.address, deadline_seconds=60, reference=po))
    await asyncio.sleep(0.5); print("\n>>> overcharge test:", inbox)
asyncio.run(guard())
