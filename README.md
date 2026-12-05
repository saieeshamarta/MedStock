# MedStock: the inventory agent small clinics hire

**The problem:** Independent pharmacies and small clinics have no supply-chain staff. They find out they're out of saline or amoxicillin when a patient needs it, and they throw away expired vaccines nobody tracked.

**The job MedStock is hired for:** forecast what the clinic will run out of, catch national drug shortages and expiring stock early, collect quotes from suppliers, place the order once a human approves it, and settle the supplier's invoice. All of it happens inside one ASI:One conversation.

**Why hire it instead of doing it by hand:** a clinic manager spends hours a week counting shelves, checking the FDA shortage list and calling distributors. MedStock does it in one chat, explains every recommendation, and never spends money without approval.

## Architecture (6 agents)

```
                       ┌─► Forecast agent ─────── clinic usage + live CDC flu activity (Delphi Epidata)
                       ├─► Shortage Watch agent ─ live openFDA drug shortage list
User ──ASI:One──► MedStock Coordinator
  (Chat Protocol +     ├─► MedLine Direct  ┐
   Interactive Cards)  ├─► ValueMed Supply ├─ quotes, purchase orders,
                       └─► QuickCare Dist  ┘  Payment Protocol invoices
```

| Agent | Protocols | Job |
|---|---|---|
| `coordinator.py` (MedStock) | Chat Protocol, Payment Protocol (buyer) | Talks to the user, sends cards, orchestrates the others, pays approved invoices |
| `forecast_agent.py` | custom `ForecastRequest` | Demand forecast, days of stock left, reorder quantity, expiry risk |
| `shortage_agent.py` | custom `ShortageRequest` | Checks items against the live openFDA shortage list |
| `supplier.py` ×3 | quotes/PO, Payment Protocol (seller) | Simulated distributors with different prices, lead times and stock |

## The workflow in ASI:One

1. **"@medstock what do I need to reorder?"** → risk report (stockouts, expiring lots, FDA shortages, flu-season trend) + **form card** to pick items
2. MedStock asks all suppliers in parallel → **carousel card** comparing price and delivery time. It flags a supplier that would deliver after you run out, and one that's missing items.
3. Pick a supplier → **review card**: the purchase order with budget-cap and controlled-substance warnings
4. **Approve** → PO sent → supplier sends a `RequestPayment` → MedStock checks it against the approved amount → `CommitPayment` → `CompletePayment` → payment confirmation in chat

## Reliability

- **Nothing is ordered or paid without approval.** MedStock rejects any invoice that is higher than the approved total, comes from a different supplier, or has no matching PO.
- **Agents fail gracefully.** A supplier that times out is skipped and named (QuickCare is slow on purpose to show this). If the Forecast or Shortage agent is down, MedStock runs that step itself and says so.
- **External API failures are reported, not hidden** (openFDA, flu data).
- **No duplicate orders:** the same PO id never creates a second order or a second payment.
- **Every card also accepts typed replies** ("1, 3", "best", "approve"), in case a card doesn't render.

## Run it

Python 3.10–3.12.

```bash
pip install -r requirements.txt
cp .env.example .env              # set AGENT_SEED_SECRET to a long random phrase
python data_gen.py                # builds clinic.db (demo clinic)

python test_offline.py            # conversation logic only, fake suppliers, 1 second
python tests/sim_all_agents.py    # all 6 agents in one process on a fake bus, no network

./run_all.sh                      # start all 6 real agents (logs in logs/); ./run_all.sh stop
```

Agent addresses are derived from `AGENT_SEED_SECRET`, so the coordinator finds the other agents by itself. Open each agent's **Agent Inspector** link (`grep -h inspector logs/*.log`) and click **Connect → Mailbox** so it's registered on Agentverse. Then chat with MedStock in ASI:One.

Windows: run each command in `run_all.sh` in its own terminal.

## Business model

- Clinics pay MedStock a monthly subscription, or a fee per inventory check.
- Suppliers pay a referral fee per order routed to them through the Payment Protocol.
- The pitch: a clinic loses thousands a year to expired stock and emergency orders; MedStock costs a fraction of that.

## Data and limits

- **Live:** openFDA drug shortages, CMU Delphi / CDC FluView flu activity.
- **Synthetic:** the demo clinic's usage history (`data_gen.py`). A real clinic would connect its pharmacy system or a spreadsheet instead of `clinic.db`.
- **Simulated:** supplier agents and payment settlement (`PAYMENT_METHOD=demo` gives labelled fake transaction ids). Set `fet_direct` or `skyfire` and add the real transfer in `coordinator.py → on_payment_request` to settle for real.
- No patient data is used.
- Sessions are keyed by the sender's agent address and kept in memory.

## Files

| File | What it does |
|---|---|
| `coordinator.py` | MedStock agent: Chat Protocol, cards, orchestration, payments |
| `workflow.py` | Conversation state machine (no uagents imports, testable offline) |
| `forecast.py` / `forecast_agent.py` | Forecast logic / the agent wrapping it |
| `shortage.py` / `shortage_agent.py` | openFDA lookup / the agent wrapping it |
| `supplier.py` | Simulated distributor agent |
| `cards.py` | ASI:One Interactive Card payloads |
| `models.py` | Messages between agents |
| `config.py` | Seeds, ports, supplier profiles, payment settings |
| `data_gen.py` | Synthetic clinic data with planted problems |
| `run_all.sh` | Start/stop every agent |
| `test_offline.py`, `tests/` | Offline tests (no network needed) |

## Links

- MedStock on Agentverse: (fill in)
- Other agents: (fill in)
- Shared ASI:One chat: (fill in)
- Demo video: (fill in)
