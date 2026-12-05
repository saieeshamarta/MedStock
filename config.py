"""Shared configuration. Existing seed derivation is deliberately unchanged."""
import hashlib
import os
from pathlib import Path
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent
if os.getenv("MEDSTOCK_TEST_MODE") != "1":
    load_dotenv(ROOT / ".env", override=False)
VERSION = "5.0.0"
SEED_SECRET = os.getenv("AGENT_SEED_SECRET", "change-me-to-a-long-random-phrase")
PORTS = {"coordinator": 9000, "forecast": 8001, "shortage": 8002}
BUREAU_PORT = int(os.getenv("COORDINATOR_PORT", "9000"))
DB_PATH = Path(os.getenv("MEDSTOCK_DB_PATH", str(ROOT / "clinic.db")))
STATE_PATH = Path(os.getenv("MEDSTOCK_STATE_PATH", str(ROOT / "medstock_state.db")))
LIVE_DATA = os.getenv("MEDSTOCK_LIVE_DATA", "true").lower() not in {"0", "false", "off"}
TIMEOUT = max(2.0, float(os.getenv("AGENT_TIMEOUT", "12")))
PAYMENT_METHOD = "demo"
PAYMENT_CURRENCY = "USD"
SUPPLIERS = {
    "MedLine Direct": {"port": 8101, "price": 1.00, "lead": 2, "out_of_stock": [], "slow": False},
    "ValueMed Supply": {"port": 8102, "price": 0.85, "lead": 6, "out_of_stock": ["GLOVEM"], "slow": False},
    "QuickCare Dist": {"port": 8103, "price": 1.15, "lead": 1, "out_of_stock": [], "slow": False},
}


def seed_for(name: str) -> str:
    return hashlib.sha256(f"{SEED_SECRET}:{name}".encode()).hexdigest()


def address_for(name: str) -> str:
    from uagents.crypto import Identity
    return Identity.from_seed(seed_for(name), 0).address


def coordinator_seed() -> str:
    return os.getenv("COORDINATOR_SEED") or seed_for("medstock-coordinator")


def validate_live_config() -> None:
    if SEED_SECRET == "change-me-to-a-long-random-phrase" or not SEED_SECRET.strip():
        raise ValueError("Your existing AGENT_SEED_SECRET was not found. Keep the .env from C:\\Hackathon\\MedStock beside these files; do not create a new identity.")
    if os.getenv("PAYMENT_METHOD", "demo").lower() != "demo":
        raise ValueError("This release supports simulated payments only. Set PAYMENT_METHOD=demo in your existing .env.")
    if not 1024 <= BUREAU_PORT <= 65535:
        raise ValueError("COORDINATOR_PORT must be between 1024 and 65535.")


def agent_options(mailbox: bool = True, **extra) -> dict:
    # Preserve profile details, managed by the user in Agentverse.
    return dict(mailbox=mailbox, network="mainnet", publish_agent_details=False,
                shutdown_timeout=5.0, **extra)
