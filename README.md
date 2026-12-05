# MedStock

### Smarter inventory. Healthier communities.

![tag:innovationlab](https://img.shields.io/badge/innovationlab-3D8BD3)
![tag:hackathon](https://img.shields.io/badge/hackathon-5F43F1)
![Python](https://img.shields.io/badge/Python-3.12-3776AB)
![Version](https://img.shields.io/badge/version-5.0.0-319B90)

**A multi-agent medical inventory and procurement assistant built for the SJSU Fetch-a-thon 2026.**

MedStock connects predictive inventory analysis with actionable procurement. Six collaborating Fetch.ai agents help clinics identify potential stockouts, detect expiry risks, compare supplier offers and approve simulated purchases — all through a single ASI:One conversation.

## Try MedStock

| Resource | Link |
|---|---|
| Live agent | [Chat with @drpill on ASI:One](https://asi1.ai/ai/agent1qvkkzwxlj9zlr8gqrds3m84c2ka68dnjxas8nm7ee3463te5d6wusjl5ds4) |
| Demo video | [Watch the demonstration](https://drive.google.com/file/d/1wadwU7E_ALmkm4ZLvbHhVzayeot6J5dy/view?ts=6b144e60) |
| Shared conversation | [View the ASI:One walkthrough](https://asi1.ai/shared-chat/8823932d-c118-46d2-bd5f-c5b1aa67931b) |
| Agentverse | [MedStock profile](https://agentverse.ai/agents/details/agent1qvkkzwxlj9zlr8gqrds3m84c2ka68dnjxas8nm7ee3463te5d6wusjl5ds4/profile) |
| Technical verification | [39 passing automated tests](VERIFICATION.md) |

The live agent requires the team's host computer to be running and connected to the Internet. The shared conversation and recording provide examples of the workflow when the host is unavailable.

> This is a hackathon prototype using synthetic inventory, simulated suppliers and simulated USD payments. It does not place real medical supply orders, transfer real funds or use patient records.

## The problem

Independent clinics, community pharmacies and smaller healthcare facilities may lack dedicated procurement teams. Staff must monitor stock, estimate demand, track expiry dates, investigate shortages and compare supplier offers. These fragmented tasks can lead to avoidable delays and inventory waste.

MedStock helps a manager move from **What are we running low on?** to **What should we order, from whom, and when?**

## What MedStock does

- **Forecast stockouts:** estimate daily consumption, days of coverage and recommended reorder quantities using historical usage.
- **Identify expiry risks:** estimate potentially unused quantities and their associated inventory value.
- **Check drug shortages:** query openFDA and distinguish matching records, no matching record and unavailable data.
- **Compare suppliers:** evaluate item availability, price, delivery lead time and complete versus partial orders.
- **Prepare purchase orders:** present itemized quantities, costs and delivery estimates.
- **Require human approval:** never approve an order merely because the user asks a question.
- **Demonstrate agent-based payment:** coordinate simulated settlement with the selected supplier using Agent Payment Protocol.
- **Provide native interactive cards:** select supplies, compare offers, review orders and navigate within ASI:One, with readable text alternatives.

## Example workflow

Start a conversation with `@drpill` and send these requests one at a time:

1. `Home`
2. `Which agents are available?`
3. `Check my inventory.`
4. Select saline and nitrile gloves using the interactive inventory card, or ask `Compare suppliers for saline and gloves.`
5. `Which supplier is cheapest for the complete order?`
6. `Which supplier can deliver the fastest?`
7. `Choose MedLine Direct.` (Or select another suitable offer.)
8. `Show me the purchase order.`
9. `Approve the simulated order.`

Other supported requests include `What is expiring soon?`, `Check drug shortages.`, `How much amoxicillin do I have left?` and `Can QuickCare deliver saline bags urgently?`. Use `Home`, `Help`, `Back`, `Cancel` or `Retry` to navigate and recover.

## Architecture

```mermaid
flowchart TD
    U["Clinic manager"] --> A["ASI:One / Agent Chat Protocol"]
    A <-->|"Agentverse mailbox"| C["MedStock coordinator"]
    C <--> F["Forecast"]
    C <--> S["Shortage Watch"]
    C <--> M["MedLine Direct"]
    C <--> V["ValueMed Supply"]
    C <--> Q["QuickCare Dist"]
    F --> D["SQLite inventory"]
    F -.-> I["Delphi FluView (optional)"]
    S --> FDA["openFDA"]
    C --> R["Order review and explicit approval"]
    R --> P["Simulated Agent Payment Protocol"]
    P --> L["Persistent order ledger"]
```

Six distinct uAgents run within one Bureau on port 9000. Typed request and response models, request identifiers and asynchronous message handlers allow the coordinator to delegate tasks and collect specialist replies. The five specialists communicate locally; only the coordinator needs an external mailbox for the primary ASI:One experience.

| Agent | Responsibility |
|---|---|
| MedStock | Conversation, task orchestration, interactive cards, approvals and payments |
| Forecast | Demand estimation, stockout prediction, reorder and expiry analysis |
| Shortage Watch | External generic-name drug-shortage queries |
| MedLine Direct | Standard-price supplier, simulated 2-day delivery |
| ValueMed Supply | Budget supplier, simulated 6-day delivery; gloves unavailable |
| QuickCare Dist | Express supplier, simulated 1-day delivery at a premium |

Supplier names, prices, availability and delivery times are demo configurations, not actual vendor offers.

### Agentverse profiles and public addresses

| Agent | Address | Profile |
|---|---|---|
| MedStock Coordinator (@drpill) | `agent1qvkkzwxlj9zlr8gqrds3m84c2ka68dnjxas8nm7ee3463te5d6wusjl5ds4` | [Agentverse](https://agentverse.ai/agents/details/agent1qvkkzwxlj9zlr8gqrds3m84c2ka68dnjxas8nm7ee3463te5d6wusjl5ds4/profile) |
| Forecast | `agent1qtw8m3qnwdkdvlsjugr2u7gg7623l7jdttuetduzztyvj0vm5e0r2s4dh3w` | [Agentverse](https://agentverse.ai/agents/details/agent1qtw8m3qnwdkdvlsjugr2u7gg7623l7jdttuetduzztyvj0vm5e0r2s4dh3w/profile) |
| Shortage Watch | `agent1qtnrh4zvth77eyxx5wkept4c9faksrhjrja2zy7pyjqfsnekc5z2w2p6q5e` | [Agentverse](https://agentverse.ai/agents/details/agent1qtnrh4zvth77eyxx5wkept4c9faksrhjrja2zy7pyjqfsnekc5z2w2p6q5e/profile) |
| MedLine Direct | `agent1qfesr5x35wkyleuejlczyfy7pggwgkzdu5gwmznyz3pr4yrtdtuzssx6weu` | [Agentverse](https://agentverse.ai/agents/details/agent1qfesr5x35wkyleuejlczyfy7pggwgkzdu5gwmznyz3pr4yrtdtuzssx6weu/profile) |
| ValueMed Supply | `agent1q095g2vzmc4r85ypvfa7jae7gg62tvwtsyna3yqx3d4555x6m0zfgkhp25e` | [Agentverse](https://agentverse.ai/agents/details/agent1q095g2vzmc4r85ypvfa7jae7gg62tvwtsyna3yqx3d4555x6m0zfgkhp25e/profile) |
| QuickCare Dist | `agent1qtqmzd8knzpl7eh0kjdjnt8ft3qe2qwum70jsnkka3lq0myrufrgzaegx4v` | [Agentverse](https://agentverse.ai/agents/details/agent1qtqmzd8knzpl7eh0kjdjnt8ft3qe2qwum70jsnkka3lq0myrufrgzaegx4v/profile) |

All six agents responded during the live network health check on December 5, 2026. These are public identifiers, not private keys. The supporting agents do not need to be separate conversational assistants. Individual specialist mailbox connection and profile categorization remain subject to Agentverse Inspector support for Bureau-managed agents.

## Technical implementation

| Technology | Application |
|---|---|
| Python 3.12 | Agent logic, data processing and orchestration |
| Fetch.ai uAgents / Bureau | Six independent identities, typed messages and shared runtime |
| Agentverse | Registration, discovery and coordinator mailbox |
| ASI:One / Agent Chat Protocol | Primary conversational interface |
| ASI Interactive Cards | Native selection, quote comparison and order review |
| Agent Payment Protocol | Simulated supplier invoice settlement |
| SQLite | Synthetic clinic inventory and persistent order state |
| openFDA | External drug-shortage information |
| Delphi FluView | Optional influenza activity adjustment, with fallback |

The prototype uses structured natural-language routes rather than an unrestricted language model. No LLM API key is required.

### Explainable forecasting

The demonstration dataset includes 20 medical inventory items and 180 days of synthetic usage history. The forecast uses recent consumption, a bounded demand trend and an optional flu adjustment. Estimated days of coverage are calculated from current stock divided by estimated daily demand. Reorder recommendations consider supplier lead time and target coverage. Expiry analysis estimates inventory likely to remain unused before its expiry date.

During live testing, the system identified urgent saline and glove stockout risks and vaccine expiry risk. These are operational estimates from synthetic data, not clinically validated predictions or evidence of realized savings.

### Reliability and responsible action

- Explicit approval is required before simulated order submission.
- Incomplete supplier baskets are excluded from cheapest-complete recommendations.
- Stale approval cards are rejected.
- Duplicate approvals reuse the existing order instead of creating a second purchase.
- Payment amounts, currency and supplier identity are checked against the approved order.
- Conversation state is isolated by sender and session.
- Uncertain order outcomes retain their original order ID for safe retry.
- External API failures are reported, with available-data forecasting and text fallbacks.
- Live flu data was unavailable during testing. Live FDA availability can vary; a no-match result does not establish that a specific formulation is available.

## Run locally

### Prerequisites

- Python 3.12 recommended
- Git
- Internet access for Agentverse registration and external data queries

```bash
git clone https://github.com/saieeshamarta/MedStock.git
cd MedStock
python -m venv .venv
```

Activate the virtual environment:

```powershell
# Windows PowerShell
.\.venv\Scripts\Activate.ps1
```

```bash
# macOS / Linux
source .venv/bin/activate
```

Install dependencies and run the automated tests:

```bash
python -m pip install -r requirements.txt
python self_test.py
```

### Create a new local demo identity

For a fresh installation only, create the private configuration file:

```bash
python -c "import secrets; from pathlib import Path; Path('.env').open('x').write('AGENT_SEED_SECRET='+secrets.token_hex(32)+'\nPAYMENT_METHOD=demo\n')"
python run_network.py
```

The command refuses to overwrite an existing `.env`. An existing deployment should retain its existing configuration. The inventory database is generated automatically if missing.

A new seed creates new public agent identities, not the team's existing `@drpill` identity. Connect the new coordinator to Agentverse using its own registration and mailbox to make it accessible through ASI:One.

When startup succeeds, the terminal prints `LOCAL NETWORK CHECK: 6/6 agents responded`. The generated `AGENT_LINKS.html` lists the actual running agent addresses and profile links.

### Existing Windows deployment

The release includes launch and update utilities for the team's existing installation at `C:\Hackathon\MedStock`, with its Python environment at `C:\MedStock-venv`.

| Utility | Purpose |
|---|---|
| `INSTALL_MEDSTOCK.cmd` | Install an update from an extracted release folder, preserving configuration and databases |
| `START_MEDSTOCK.cmd` | Start the six-agent network |
| `RESTART_MEDSTOCK.cmd` | Restart verified MedStock processes |
| `STOP_MEDSTOCK.cmd` | Stop the network |
| `VIEW_LOGS.cmd` | View the combined log |
| `AGENT_LINKS.html` | Generated directory of running agents |

The installer backs up matching source files and preserves `.env`, `private_keys.json`, `clinic.db`, `medstock_state.db` and Git history. It stops if required existing configuration is absent rather than silently creating a replacement identity. Its target path can be selected with the installer's `-Target` argument. Do not replace an existing seed or upload private configuration to GitHub.

## Project structure

| File | Purpose |
|---|---|
| `run_network.py` | Bureau assembly, startup and health checks |
| `coordinator.py` | Chat Protocol, orchestration and payments |
| `workflow.py` | Conversational routing, reports and purchasing decisions |
| `forecast_agent.py`, `forecast.py` | Forecasting and inventory risk analysis |
| `shortage_agent.py`, `shortage.py` | External shortage checks |
| `supplier.py` | Three simulated supplier services |
| `cards.py` | ASI Interactive Card definitions |
| `models.py` | Structured agent message models |
| `data_gen.py` | Synthetic inventory generation |
| `state_store.py` | Persistent simulated-order ledger |
| `config.py` | Configuration and agent identity derivation |
| `self_test.py`, `tests/` | Automated verification |
| `medstock_control.py` | Safe process management |

## Testing and verification

MedStock V5 documents **39 passing deterministic automated tests** using the installed real uAgents SDK. The tests cover specialist messaging, procurement, payment exchange, navigation, card payloads, duplicate safety, isolated conversation state, and process management.

```bash
python self_test.py
```

The automated tests do not prove external service availability or signed-in client behavior. Separate live testing confirmed all six agent health responses, inventory analysis and interactive-card rendering in ASI:One. See [VERIFICATION.md](VERIFICATION.md) for detailed test results and scope.

## Business model and future development

MedStock is intended for independent clinics, community pharmacies and small healthcare facilities that could benefit from an accessible digital inventory and procurement assistant. Potential revenue models include monthly subscriptions, usage-based analysis fees and transparent supplier referral arrangements.

The demonstrated Payment Protocol settles a simulated supplier invoice, not an implemented subscription billing service. The proposed business model has not been market-tested.

Future development would connect verified supplier APIs, real inventory systems and secure payment services, with appropriate access controls, auditability and operational validation. The prototype is not a production-certified medical or procurement system.

## Hackathon submission

Built for the **SJSU Fetch-a-thon 2026** — demonstrating the transition from intent to coordinated, human-approved action.

- [Official hackpack](https://innovationlab.fetch.ai/events/hackathons/sjsu-fetch-a-thon-2026-lwmhcc0qbwrsaef/hackpack)
- [Demo video](https://drive.google.com/file/d/1wadwU7E_ALmkm4ZLvbHhVzayeot6J5dy/view?ts=6b144e60)
- [Shared ASI:One conversation](https://asi1.ai/shared-chat/8823932d-c118-46d2-bd5f-c5b1aa67931b)
- [Agentverse coordinator profile](https://agentverse.ai/agents/details/agent1qvkkzwxlj9zlr8gqrds3m84c2ka68dnjxas8nm7ee3463te5d6wusjl5ds4/profile)
- [Verification report](VERIFICATION.md)

### Technical references

- [uAgents Bureau](https://uagents.fetch.ai/docs/guides/bureau)
- [uAgents source and releases](https://github.com/fetchai/uAgents)
- [Agent Chat Protocol](https://innovationlab.fetch.ai/resources/docs/examples/chat-protocol/asi-compatible-uagents)
- [ASI Interactive Cards](https://innovationlab.fetch.ai/resources/docs/interactive-cards/asi-interactive-cards)
- [openFDA drug shortage queries](https://open.fda.gov/apis/drug/drugshortages/example-api-queries/)

**MedStock — Predict. Coordinate. Act.**
