# Minimal in-process stand-in for uagents, for wiring tests only.
import asyncio, hashlib, logging
from pydantic import BaseModel
logging.basicConfig(level=logging.INFO, format="%(name)s: %(message)s")
class Model(BaseModel):
    pass
BUS = {}       # address -> Agent
WAITERS = {}   # (from, to, type) -> future
LOG = []
class Protocol:
    def __init__(self, spec=None, role=None):
        self.handlers = {}
    def on_message(self, model, replies=None):
        def deco(fn):
            self.handlers[model] = fn; return fn
        return deco
class Context:
    def __init__(self, agent):
        self.agent = agent; self.logger = logging.getLogger(agent.name)
    async def send(self, dest, msg):
        LOG.append((self.agent.name, BUS[dest].name if dest in BUS else dest[:10], type(msg).__name__))
        key = (self.agent.address, dest, type(msg))
        if key in WAITERS and not WAITERS[key].done():
            WAITERS.pop(key).set_result(msg); return
        target = BUS.get(dest)
        if target:
            asyncio.get_event_loop().create_task(target._dispatch(self.agent.address, msg))
    async def send_and_receive(self, dest, msg, response_type, **kw):
        fut = asyncio.get_event_loop().create_future()
        WAITERS[(dest, self.agent.address, response_type)] = fut
        await self.send(dest, msg)
        return await fut, "ok"
class Agent(Protocol):
    def __init__(self, name, seed, port=None, mailbox=False, **kw):
        super().__init__(); self.name = name
        from uagents.crypto import Identity
        self.address = Identity.from_seed(seed, 0).address
        BUS[self.address] = self; self.events = {}
    def on_event(self, ev):
        def deco(fn):
            self.events[ev] = fn; return fn
        return deco
    def include(self, proto, publish_manifest=False):
        self.handlers.update(proto.handlers)
    async def _dispatch(self, sender, msg):
        h = self.handlers.get(type(msg))
        if h: await h(Context(self), sender, msg)
    async def startup(self):
        if "startup" in self.events: await self.events["startup"](Context(self))
    def run(self): pass
