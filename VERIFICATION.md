# MedStock 5.0 verification

## Result

**39 tests passed** on Python 3.12 with the installed real `uagents==0.25.5` and `uagents-core==0.4.9`.

```text
Ran 39 tests
OK
```

The test runner uses temporary databases and public test-only seeds. It does not load or replace the user's `.env`, keys, inventory, or saved order ledger.

## What was executed

| Area | Verification |
|---|---|
| Production network assembly | `run_network.build_network()` creates six distinct real Agent objects in a real Bureau |
| Real message path | ChatMessage → coordinator → serialized SDK dispatcher → registered specialist handlers → correlated responses |
| Inventory services | Forecast and Shortage Watch actually respond; no in-process coordinator fallback in the success scenario |
| Supplier services | MedLine, ValueMed and QuickCare all return quotes through their real handlers |
| Reported user questions | Exact QuickCare saline and ValueMed gloves/saline questions succeed |
| Procurement | Quote selection → matching POConfirm → RequestPayment → CommitPayment → CompletePayment |
| State safety | Same session follow-ups, isolated users, explicit approval, stale-card checks, persistent order identity, duplicate protection |
| Uncertain results | Failed/interrupted submissions retain the same order ID; cannot be silently replaced or described as cancelled |
| Quote correctness | Partial baskets excluded from cheapest complete comparison; malformed quantities/totals rejected |
| Payment checks | Overcharge, wrong currency, non-demo payment and modified order totals rejected |
| Real server lifecycle | Production Bureau.run() starts its HTTP server; /agent_info responds for all six addresses on the shared port; shutdown releases the port |
| Conversation continuity | Plain follow-up replies do not automatically end the session |
| Cards | Documented V1 fields, metadata and action IDs checked; text fallbacks always supplied |
| Launcher | Narrow process ownership, unrelated-process protection, real parent/child cleanup, duplicate locks and protected local-file validation |

## Test composition

- **29 workflow tests**, covering navigation, exact problem prompts, quote fairness and approval state.
- **8 launcher/process tests**, including real temporary child processes.
- **2 production network integration scenarios**, each containing multiple assertions across the real SDK and/or actual local HTTP server.

## Exact boundary

The deterministic integration tests exclude external ledger discovery, remote registration/status, mailbox service and live external data. Only those external boundaries are substituted or disabled. The six production agents, model serialization, SDK dispatcher, real message queues, application handlers and payment exchange are not replaced by fake agents.

The lifecycle test runs the production Bureau with a real local HTTP listener, mocks external registry/status calls, and verifies clean shutdown. This is stronger than syntax checking or an offline fake message-bus simulation, but it does not prove Internet mailbox delivery.

The following still require the user's computer and signed-in service:

- Windows CMD/PowerShell shell execution (Python process control was verified on Linux).
- Existing Agentverse mailbox authentication and public profile claim status.
- The signed-in ASI:One conversation and final native-card rendering.
- Current openFDA/flu API availability.

No claim of full live ASI:One deployment is made by this package. Installation keeps the existing agent seed derivation and profile connection; a new identity is not required.

## Reproduce

From the project folder:

```powershell
C:\MedStock-venv\Scripts\python.exe self_test.py
```

The command is optional for ordinary use. Start MedStock with `START_MEDSTOCK.cmd`; the application also performs a real five-specialist health check at startup.
