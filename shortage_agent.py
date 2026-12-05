"""Shortage Watch as a distinct uAgent; start the network with run_network.py."""
import asyncio
from uagents import Agent
from agent_common import add_health
from config import BUREAU_PORT, agent_options, seed_for
from models import ShortageRequest, ShortageResponse, ShortageResult
from shortage import check_generics


def create_shortage(*, mailbox=True, loop=None):
    agent = Agent(name="medstock-shortage-watch", seed=seed_for("shortage"),
                  port=BUREAU_PORT, **agent_options(mailbox, loop=loop))
    add_health(agent, "Shortage Watch", "External shortage information")

    @agent.on_message(model=ShortageRequest, replies=ShortageResponse)
    async def check(ctx, sender, req):
        ctx.logger.info("REQUEST Shortage Watch %s", req.request_id)
        generics = {q.item_id: q.generic_name for q in req.items}
        try:
            results = await asyncio.to_thread(check_generics, generics)
        except Exception as exc:
            ctx.logger.exception("Shortage lookup failed")
            results = {k: {"status": "unavailable", "detail": f"External lookup unavailable ({type(exc).__name__})"} for k in generics}
        await ctx.send(sender, ShortageResponse(request_id=req.request_id,
                       results=[ShortageResult(item_id=k, **v) for k, v in results.items()]))
        ctx.logger.info("RESPONSE Shortage Watch %s", req.request_id)
    return agent


if __name__ == "__main__":
    from run_network import main
    main()
