"""Messages exchanged between MedStock agents."""
from uagents import Model


# ---- Coordinator <-> Supplier ----------------------------------------------------
class QuoteLine(Model):
    item_id: str
    name: str
    qty: int


class QuoteRequest(Model):
    request_id: str
    lines: list[QuoteLine]


class QuotedLine(Model):
    item_id: str
    qty: int
    unit_price: float
    available: bool


class QuoteResponse(Model):
    request_id: str
    supplier: str
    lines: list[QuotedLine]
    total: float
    lead_days: int


class PORequest(Model):
    po_id: str
    request_id: str
    lines: list[QuoteLine]
    total: float


class POConfirm(Model):
    po_id: str
    supplier: str
    status: str  # "accepted" | "rejected"
    eta: str


# ---- Coordinator <-> Forecast agent ------------------------------------------------
class ForecastRequest(Model):
    request_id: str
    use_live_flu: bool = True


class RiskItem(Model):
    item_id: str
    name: str
    unit: str
    unit_cost: float
    controlled: bool
    on_hand: int
    daily_forecast: float
    days_cover: float
    reorder_qty: int
    reasons: list[str]
    severity: int


class ForecastResponse(Model):
    request_id: str
    risks: list[RiskItem]
    flu_note: str
    error: str = ""


# ---- Coordinator <-> Shortage Watch agent ------------------------------------------
class ShortageQuery(Model):
    item_id: str
    generic_name: str


class ShortageRequest(Model):
    request_id: str
    items: list[ShortageQuery]


class ShortageResult(Model):
    item_id: str
    status: str  # "shortage" | "ok" | "unavailable"
    detail: str


class ShortageResponse(Model):
    request_id: str
    results: list[ShortageResult]


class HealthRequest(Model):
    request_id: str


class HealthResponse(Model):
    request_id: str
    name: str
    role: str
    version: str
