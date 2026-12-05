"""Demand forecasting as a distinct uAgent; start all agents with run_network.py."""
import asyncio
from dataclasses import asdict
from uagents import Agent
from agent_common import add_health
from config import BUREAU_PORT, agent_options, seed_for
from forecast import analyze
from models import ForecastRequest, ForecastResponse, RiskItem


def create_forecast(*, mailbox=True, loop=None):
    agent = Agent(name="medstock-forecast", seed=seed_for("forecast"),
                  port=BUREAU_PORT, **agent_options(mailbox, loop=loop))
    add_health(agent, "Forecast", "Demand and stockout forecasts")

    @agent.on_message(model=ForecastRequest, replies=ForecastResponse)
    async def forecast(ctx, sender, req):
        ctx.logger.info("REQUEST Forecast %s", req.request_id)
        try:
            risks, info = await asyncio.to_thread(analyze, use_live_flu=req.use_live_flu)
            reply = ForecastResponse(request_id=req.request_id,
                    risks=[RiskItem(**asdict(r)) for r in risks], flu_note=info["flu_note"])
        except Exception as exc:
            ctx.logger.exception("Forecast calculation failed")
            reply = ForecastResponse(request_id=req.request_id, risks=[], flu_note="", error=type(exc).__name__)
        await ctx.send(sender, reply)
        ctx.logger.info("RESPONSE Forecast %s", req.request_id)
    return agent


if __name__ == "__main__":
    from run_network import main
    main()
