"""Shared health protocol and money calculations for the demo network."""
from decimal import Decimal, ROUND_HALF_UP
from models import HealthRequest, HealthResponse
from config import VERSION


def money(value) -> Decimal:
    result = Decimal(str(value))
    if not result.is_finite():
        raise ValueError("Amount must be finite")
    return result.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def add_health(agent, name: str, role: str):
    @agent.on_message(model=HealthRequest, replies=HealthResponse)
    async def health(ctx, sender, request):
        await ctx.send(sender, HealthResponse(request_id=request.request_id,
                       name=name, role=role, version=VERSION))
