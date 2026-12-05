"""Shared settings: agent identities, ports and supplier profiles.

Agent addresses are derived from seeds, so the coordinator can work out every
other agent's address itself - nothing to copy and paste between terminals.
"""
import hashlib
import os

from dotenv import load_dotenv

load_dotenv()

SEED_SECRET = os.getenv("AGENT_SEED_SECRET", "change-me-to-a-long-random-phrase")

# name -> settings for each simulated distributor
SUPPLIERS = {
    "MedLine Direct": {"port": 8101, "price": 1.00, "lead": 2, "out_of_stock": [], "slow": False},
    "ValueMed Supply": {"port": 8102, "price": 0.85, "lead": 6, "out_of_stock": ["GLOVEM"], "slow": False},
    # --slow: never answers quotes, to show error recovery in the demo
    "QuickCare Dist": {"port": 8103, "price": 1.15, "lead": 1, "out_of_stock": [], "slow": True},
}

PORTS = {"coordinator": 8000, "forecast": 8001, "shortage": 8002}

# Payment settlement. "demo" = simulated transaction ids, clearly labelled.
# Switch to "fet_direct" (testnet FET) or "skyfire" once you have wallets set up.
PAYMENT_METHOD = os.getenv("PAYMENT_METHOD", "demo")
PAYMENT_CURRENCY = os.getenv("PAYMENT_CURRENCY", "USD")


def seed_for(name: str) -> str:
    return hashlib.sha256(f"{SEED_SECRET}:{name}".encode()).hexdigest()


def address_for(name: str) -> str:
    from uagents.crypto import Identity  # same derivation uagents.Agent uses

    return Identity.from_seed(seed_for(name), 0).address


def coordinator_seed() -> str:
    return os.getenv("COORDINATOR_SEED") or seed_for("medstock-coordinator")
