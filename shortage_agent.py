"""Shortage Watch agent: checks items against the live openFDA drug shortage list.

  python shortage_agent.py
Any agent can use it, not only MedStock - send a ShortageRequest.
"""
import asyncio

from uagents import Agent, Context

from config import PORTS, seed_for
from models import ShortageRequest, ShortageResponse, ShortageResult
from shortage import check_generics

agent = Agent(name="medstock-shortage-watch", seed=seed_for("shortage"), port=PORTS["shortage"], mailbox=True)


@agent.on_event("startup")
async def hello(ctx: Context):
    ctx.logger.info(f"Shortage Watch address: {agent.address}")


@agent.on_message(model=ShortageRequest, replies=ShortageResponse)
async def check(ctx: Context, sender: str, req: ShortageRequest):
    generics = {q.item_id: q.generic_name for q in req.items}
    results = await asyncio.to_thread(check_generics, generics)  # blocking HTTP, run in a thread
    await ctx.send(sender, ShortageResponse(
        request_id=req.request_id,
        results=[ShortageResult(item_id=k, status=v["status"], detail=v["detail"]) for k, v in results.items()],
    ))


if __name__ == "__main__":
    agent.run()
