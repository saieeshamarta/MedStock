from uagents import Model
class Funds(Model):
    amount: str; currency: str; payment_method: str = "fet_direct"
class RequestPayment(Model):
    accepted_funds: list[Funds]; recipient: str; deadline_seconds: int
    reference: str | None = None; description: str | None = None; metadata: dict | None = None
class CommitPayment(Model):
    funds: Funds; recipient: str; transaction_id: str
    reference: str | None = None; description: str | None = None; metadata: dict | None = None
class RejectPayment(Model):
    reason: str | None = None
class CompletePayment(Model):
    transaction_id: str | None = None
class CancelPayment(Model):
    transaction_id: str | None = None; reason: str | None = None
payment_protocol_spec = object()
