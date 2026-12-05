# MedStock · Multi-agent medical inventory assistant

![tag:innovationlab](https://img.shields.io/badge/innovationlab-3D8BD3)
![tag:hackathon](https://img.shields.io/badge/hackathon-5F43F1)

MedStock helps a clinic review synthetic inventory, forecast low stock, check external drug-shortage information, compare three simulated suppliers, and approve a simulated purchase order through ASI:One. It uses **six real Fetch.ai uAgents in one Bureau**. The coordinator is the user-facing chatbot; the other five agents provide typed services behind it.

This release corrects message delivery, conversation navigation, native card fields, quote comparison and Windows startup. It is a structured domain assistant with tested natural-language routes, not an unrestricted language model. No LLM API key is required.

## Quick start for judges and new developers

**Live demo:** open [MedStock on Agentverse](https://agentverse.ai/agents/details/agent1qvkkzwxlj9zlr8gqrds3m84c2ka68dnjxas8nm7ee3463te5d6wusjl5ds4/profile), then use [ASI:One](https://asi1.ai) and message `@drpill`. The team's host computer must be running. The live ASI:One network-status check confirmed all six agents responded on December 5, 2026.

**Run a fresh local copy:** Python 3.12 is recommended. Clone this repository, enter its directory and create a virtual environment.

```bash
python -m venv .venv
# Windows PowerShell: .\.venv\Scripts\Activate.ps1
# macOS/Linux: source .venv/bin/activate
python -m pip install -r requirements.txt
python self_test.py
```

For a **new, separate demo identity only**, run the following once (it refuses to overwrite an existing `.env`):

```bash
python -c "import secrets; from pathlib import Path; Path('.env').open('x').write('AGENT_SEED_SECRET='+secrets.token_hex(32)+'\nPAYMENT_METHOD=demo\n')"
python run_network.py
```

An existing deployment should keep its existing `.env` instead. The database is generated automatically if missing. A new identity has a different public address and needs its own Agentverse registration and mailbox for ASI:One access; it will not inherit the team's `@drpill` handle. The local six-agent network runs independently of the specialists' external mailboxes. The Inspector may have limited support for Bureau-managed agents.

## Install the complete update on an existing Windows deployment

1. Extract the downloaded ZIP into a folder outside the running project, such as Downloads.
2. Double-click **INSTALL_MEDSTOCK.cmd** in the extracted folder.
3. Keep its single MedStock window open and use the existing **@drpill** chat in ASI:One.

The installer targets `C:\Hackathon\MedStock`, uses the existing Python 3.12 environment at `C:\MedStock-venv`, validates the incoming source, stops only verified MedStock scripts from that project, and backs up matching source under `backups/source-<timestamp>`. It retains `.env`, `private_keys.json`, `clinic.db`, `.git` and `medstock_state.db`.

Do not overlay old V3/V4 patches afterward. If the saved `.env` is missing, installation stops instead of silently changing identities. A different existing project location can be selected with the installer's `-Target` argument.

The program prints **LOCAL NETWORK CHECK: 6/6 agents responded** after actual health replies. This verifies internal communication. External ASI:One delivery additionally needs the coordinator's existing Agentverse mailbox and Internet access.

### Everyday commands

| File | Purpose |
|---|---|
| `START_MEDSTOCK.cmd` | Start one network window; leaves an already-running network alone |
| `RESTART_MEDSTOCK.cmd` | Stop verified project processes and load updated source |
| `STOP_MEDSTOCK.cmd` | Stop this project's agents |
| `VIEW_LOGS.cmd` | Tail `logs/medstock.log` |
| `AGENT_LINKS.html` | Generated at startup; six friendly names with exact Agentverse and Inspector links |

The old `start_all.ps1`, `restart_medstock.ps1`, `stop_all.ps1` commands remain compatibility wrappers. They use the new launcher. Do not expect six new terminals or six listening ports: the Bureau shares port **9000**.

## Try the workflow in ASI:One

Send one message at a time to `@drpill`:

1. **What can you do?**
2. **Which agents are available?**
3. **Check my inventory.**
4. **Compare suppliers for saline and gloves.**
5. **Which supplier is cheapest for the complete order?**
6. **Choose MedLine Direct.**
7. **Show me the purchase order.**
8. **Approve the simulated order.**

Other tested requests include:

- **Can QuickCare deliver saline bags urgently?**
- **Can ValueMed Supply provide nitrile gloves or saline bags at a lower price?**
- **What is expiring soon?**
- **How much amoxicillin do I have left?**
- **Compare supplier quotes.**
- **Home**, **Help**, **Back**, **Cancel**, **Retry**.

Questions do not approve orders. The assistant presents a draft first and requires an explicit approval. Stale card approvals are rejected. A duplicate approval reuses the original order. If submission has an uncertain outcome, it keeps the same order ID for retry instead of claiming the order was cancelled.

## Six agents and what each proves

| Agent | Service | Evidence in combined log |
|---|---|---|
| MedStock | Conversation, orchestration and approval | `CHAT handled`, PO/payment events |
| Forecast | Demand and stockout estimates from SQLite | `REQUEST Forecast` / `RESPONSE Forecast` |
| Shortage Watch | External generic-name shortage queries | `REQUEST Shortage Watch` / `RESPONSE Shortage Watch` |
| MedLine Direct | Standard simulated quotes, 2-day lead time | Supplier quote/confirmation messages |
| ValueMed Supply | Lower prices, 6-day lead time, gloves unavailable | Quote explicitly shows incomplete basket |
| QuickCare Dist | Higher prices, 1-day lead time | Fast supplier quote and payment messages |

These prices and lead times are demo configurations, not real vendor offers. Each agent keeps the original seed derivation and a distinct public address. Running them in one process does not merge their identities.

```mermaid
flowchart TD
    ASI["ASI:One · @drpill"] --> C["MedStock coordinator"]
    C --> F["Forecast"]
    C --> S["Shortage Watch"]
    C --> V["Three supplier agents"]
    F --> D["SQLite inventory"]
    S --> FDA["openFDA"]
    V --> P["Quotes → approval → simulated payment"]
```

All internal requests use the real uAgents dispatcher and typed models with request IDs. Explicit response handlers and concurrent coordinator message handling allow responses to arrive while a chat awaits them. Conversation locks are per sender and session; two users cannot approve each other's draft. Local requests no longer depend on five separately connected remote mailboxes.

### Agentverse and profiles

#### Live deployment: six public agent addresses

Addresses confirmed by the team's V5 startup and six-agent health check on December 5, 2026. These are public identifiers, not secret seeds.

| Agent | Public address | Agentverse |
|---|---|---|
| MedStock (Coordinator · @drpill) | `agent1qvkkzwxlj9zlr8gqrds3m84c2ka68dnjxas8nm7ee3463te5d6wusjl5ds4` | [Profile](https://agentverse.ai/agents/details/agent1qvkkzwxlj9zlr8gqrds3m84c2ka68dnjxas8nm7ee3463te5d6wusjl5ds4/profile) |
| Forecast | `agent1qtw8m3qnwdkdvlsjugr2u7gg7623l7jdttuetduzztyvj0vm5e0r2s4dh3w` | [Profile](https://agentverse.ai/agents/details/agent1qtw8m3qnwdkdvlsjugr2u7gg7623l7jdttuetduzztyvj0vm5e0r2s4dh3w/profile) |
| Shortage Watch | `agent1qtnrh4zvth77eyxx5wkept4c9faksrhjrja2zy7pyjqfsnekc5z2w2p6q5e` | [Profile](https://agentverse.ai/agents/details/agent1qtnrh4zvth77eyxx5wkept4c9faksrhjrja2zy7pyjqfsnekc5z2w2p6q5e/profile) |
| MedLine Direct | `agent1qfesr5x35wkyleuejlczyfy7pggwgkzdu5gwmznyz3pr4yrtdtuzssx6weu` | [Profile](https://agentverse.ai/agents/details/agent1qfesr5x35wkyleuejlczyfy7pggwgkzdu5gwmznyz3pr4yrtdtuzssx6weu/profile) |
| ValueMed Supply | `agent1q095g2vzmc4r85ypvfa7jae7gg62tvwtsyna3yqx3d4555x6m0zfgkhp25e` | [Profile](https://agentverse.ai/agents/details/agent1q095g2vzmc4r85ypvfa7jae7gg62tvwtsyna3yqx3d4555x6m0zfgkhp25e/profile) |
| QuickCare Dist | `agent1qtqmzd8knzpl7eh0kjdjnt8ft3qe2qwum70jsnkka3lq0myrufrgzaegx4v` | [Profile](https://agentverse.ai/agents/details/agent1qtqmzd8knzpl7eh0kjdjnt8ft3qe2qwum70jsnkka3lq0myrufrgzaegx4v/profile) |

Only the coordinator is intended for direct ASI:One chat. The five specialist agents respond through the local Bureau; their external mailbox/profile accessibility may vary. Keep the host network running during judging.


The existing MedStock profile address is derived from the same local `.env`. The code does not generate a replacement identity. The coordinator's current profile is:

[MedStock on Agentverse](https://agentverse.ai/agents/details/agent1qvkkzwxlj9zlr8gqrds3m84c2ka68dnjxas8nm7ee3463te5d6wusjl5ds4/profile)

At startup, `AGENT_LINKS.html` is generated from the **actual running addresses**, so it is the authoritative local directory. Every Inspector link uses the Bureau's shared port. To add an unclaimed specialist to **My Agents**, open its Inspector link on the computer running MedStock and connect its mailbox. Local agent-to-agent collaboration already works without those extra mailbox connections. Profile visibility and claim status are external settings, not proof of successful requests.

The coordinator still speaks Agent Chat Protocol and uses its mailbox for ASI:One. The suppliers speak the structured quote/order protocols and Agent Payment Protocol; they are not five separate general chatbots. Handles and avatars are managed on Agentverse. Startup does not overwrite profile descriptions, avatars or handles.

## Data and honesty

`clinic.db` contains synthetic supply inventory and usage. It is created only when missing; running `data_gen.py` no longer deletes an existing database. `medstock_state.db` stores approved simulated orders and transaction IDs to prevent duplicate settlement. Neither is included in the downloadable code or should be committed to Git.

Forecasts use the recent usage average, a bounded trend factor and an optional flu activity adjustment. They are transparent estimates for this demo, not clinical recommendations. Expiry and shortage results are separate from procurement approval.

Live openFDA and flu endpoints can be unavailable. A failed query is marked **unavailable**. No matching generic-name record is not a guarantee of supply for every formulation. A demo shortage override is explicitly labelled simulation, never an FDA finding. Set `MEDSTOCK_LIVE_DATA=false` only when intentionally running without live external data; the report says that it was not checked.

Only **demo USD payments** are supported. No on-chain transaction is sent. API registration is used for discovery; this release does not attempt paid on-chain registration. Monetary amounts and supplier identity are checked against the user-approved order. Quotes for missing items are marked partial and excluded from cheapest-complete recommendations.

## Native cards and text fallback

Cards use documented ASI V1 payloads for a home menu, item selection, supplier carousel and order review. Form fields use `name`; the old incorrect `id` field is gone. Buttons carry report, quote or order IDs to reject stale selections. Responses also include readable Markdown tables and complete text actions.

Payload shape is tested locally against the documented contract. The signed-in ASI:One client's actual card rendering has not been verified here. If it renders only text, the documented typed workflow remains usable. A long `agent1...` value is a public address; the generated directory and `@drpill` avoid needing to memorize it.

## Tests

Use the same Python environment:

```powershell
C:\MedStock-venv\Scripts\python.exe self_test.py
```

The test runner uses fresh temporary databases and public test-only seeds, skips loading `.env`, and invokes the **actual installed uAgents SDK**. Tests do not use the earlier `tests/stub` message bus. They verify workflow navigation, real forecast/shortage/supplier messages, order and payment exchanges, duplicate safety, context isolation, card payloads and process ownership.

External registration, mailbox service and live data providers are excluded from deterministic local tests. No claim is made that local tests validate the signed-in ASI:One interface or Windows-specific shell execution. See `VERIFICATION.md` for the exact release result and boundary.

## Developer entry points

- `run_network.py`: production Bureau, profile links, combined logging and startup health check.
- `coordinator.py`: Chat Protocol, request correlation, per-session state and approved payments.
- `workflow.py`: tested conversational routing, readable reports and approval flow.
- `cards.py`: documented native card payloads.
- `forecast_agent.py`, `shortage_agent.py`, `supplier.py`: six-agent service implementations.
- `medstock_control.py`: precise process ownership, safe restart and duplicate prevention.
- `state_store.py`: persistent simulated-order ledger.

Configuration is read from `.env` beside `config.py`; process environment variables retain their usual precedence. Existing `AGENT_SEED_SECRET` and optional `COORDINATOR_SEED` must stay unchanged. This release resolves specialists from the shared saved secret; obsolete address overrides are not used.

## Primary technical references

- [Fetch.ai Bureau](https://uagents.fetch.ai/docs/guides/bureau)
- [uAgents source and releases](https://github.com/fetchai/uAgents)
- [ASI Interactive Cards](https://innovationlab.fetch.ai/resources/docs/interactive-cards/asi-interactive-cards)
- [Agent Chat Protocol integration](https://innovationlab.fetch.ai/resources/docs/examples/chat-protocol/asi-compatible-uagents)
- [openFDA shortage query reference](https://open.fda.gov/apis/drug/drugshortages/example-api-queries/)

## Business model and deployment scope

The proposed customers are independent clinics and small pharmacies without dedicated supply-chain teams. A subscription for inventory monitoring and procurement assistance, or usage-based fees for completed checks, could support a commercial service. Transparent supplier referral fees are another potential revenue stream. The demonstrated Payment Protocol exchange settles a **simulated supplier invoice**, not a production subscription or real payment. A production deployment would need verified vendor integrations, authorization, security, auditability and clinical/operational validation.

## Hackathon submission

- [SJSU Fetch-a-thon hackpack](https://innovationlab.fetch.ai/events/hackathons/sjsu-fetch-a-thon-2026-lwmhcc0qbwrsaef/hackpack)
- [Live agent profile](https://agentverse.ai/agents/details/agent1qvkkzwxlj9zlr8gqrds3m84c2ka68dnjxas8nm7ee3463te5d6wusjl5ds4/profile)
- [Verification and test results](VERIFICATION.md)
- [MedStock demo video](https://drive.google.com/file/d/1wadwU7E_ALmkm4ZLvbHhVzayeot6J5dy/view?ts=6b144e60)
- [Shared ASI:One demonstration conversation](https://asi1.ai/shared-chat/8823932d-c118-46d2-bd5f-c5b1aa67931b)

The primary workflow remains inside ASI:One. The generated local directory is a convenience for opening agent profiles, not a replacement application.
