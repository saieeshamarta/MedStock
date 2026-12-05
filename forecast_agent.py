"""Forecast agent: demand forecast + risk analysis for the clinic.

  python forecast_agent.py
Reads the clinic inventory (clinic.db) and live CDC flu activity, returns at-risk items.
"""
import asyncio
from dataclasses import asdict

from uagents import Agent, Context

from config import PORTS, seed_for
from forecast import analyze
from models import ForecastRequest, ForecastResponse, RiskItem

agent = Agent(name="medstock-forecast", seed=seed_for("forecast"), port=PORTS["forecast"], mailbox=True)


@agent.on_event("startup")
async def hello(ctx: Context):
    ctx.logger.info(f"Forecast agent address: {agent.address}")


@agent.on_message(model=ForecastRequest, replies=ForecastResponse)
async def forecast(ctx: Context, sender: str, req: ForecastRequest):
    try:
        # analyze() makes a blocking HTTP call for flu data, so keep it off the event loop
        risks, info = await asyncio.to_thread(analyze, use_live_flu=req.use_live_flu)
        items = [RiskItem(**asdict(r)) for r in risks]
        await ctx.send(sender, ForecastResponse(request_id=req.request_id, risks=items, flu_note=info["flu_note"]))
    except Exception as e:
        ctx.logger.error(f"forecast failed: {e}")
        await ctx.send(sender, ForecastResponse(request_id=req.request_id, risks=[], flu_note="",
                                                error=f"{type(e).__name__}: {e}"))


if __name__ == "__main__":
    agent.run()
