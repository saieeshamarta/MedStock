# MedStock: exact checklist (6 hours)

The code is done. Your 6 hours go to **getting it live, testing it in ASI:One, and packaging it.**

P1 = coordinator + Agentverse · P2 = forecast + data + pitch number · P3 = suppliers, shortage, payments · P4 = cards, README, video

## Before the clock (15 min)
- [ ] ALL: Python 3.10–3.12 (`python --version`). **Not 3.13.**
- [ ] ALL: `pip install -r requirements.txt`
- [ ] ALL: `python data_gen.py && python test_offline.py && python tests/sim_all_agents.py`: you should see an order placed and a 💳 payment confirmed
- [ ] P1: Agentverse + ASI:One accounts
- [ ] P4: public GitHub repo, push this folder (`.env` and `clinic.db` are git-ignored)

## Hour 0–1: Go live (nothing else matters until this works)
- [ ] P1: `cp .env.example .env`, set `AGENT_SEED_SECRET`. **Run all agents on ONE laptop** (the one that will stay on for judging)
- [ ] P1: `./run_all.sh`, then open every Inspector link (`grep -h inspector logs/*.log`) → **Connect → Mailbox** (6 agents)
- [ ] P1: on Agentverse, name the coordinator "MedStock", add description + keywords: clinic, pharmacy, medical supplies, inventory, reorder, drug shortage
- [ ] P1: ASI:One → `@medstock what do I need to reorder?` → risk report appears. **Checkpoint 1**
- [ ] P4: paste the 3 payloads from `cards.py` into the **ASI:One Card Playground**; fix any field names it rejects, tell P1
- [ ] P3: check `logs/shortage.log` and `python shortage.py`: openFDA answers? If none of your items is on the live list, set `DEMO_FORCE_SHORTAGE=AMOX500`

## Hour 1–2.5: Full flow in ASI:One
- [ ] P1: full run in ASI:One: report → pick items → quotes → review → approve → 💳 payment message. **Checkpoint 2**
- [ ] P1: test BOTH ways in: `@medstock` directly, and a plain question ("my clinic needs to reorder supplies") so ASI:One finds it
- [ ] P3: confirm "QuickCare Dist didn't respond" appears and the flow continues
- [ ] P3: stop the forecast agent (`kill` its pid) → MedStock should say it ran the forecast itself. Restart it after.
- [ ] P2: tune `data_gen.py` so the report shows 4–5 clear, believable problems

## Hour 2.5–4: Polish
- [ ] P1: ugly inputs: "asdf", approve twice, "cancel", "start over"
- [ ] P2: pitch number: count stockout days in the synthetic history with "reorder when empty" vs. MedStock's reorder point
- [ ] P3 (stretch): real settlement with `PAYMENT_METHOD=fet_direct` on testnet. **Stop at hour 4 if not working: demo mode is fine and labelled.**
- [ ] P4: Agentverse profile text for all 6 agents; architecture slide (diagram in README)

## Hour 4: FEATURE FREEZE. Bugs only from here.

## Hour 4–5: Package
- [ ] P4: record the demo video in ASI:One (2 takes, 2–3 min)
- [ ] P1: create a shared ASI:One chat link of a clean full run
- [ ] P4: fill in the README links (agent URLs, chat link, video)
- [ ] ALL: fresh clone on a second laptop → `test_offline.py` + `tests/sim_all_agents.py` pass

## Hour 5–5:30: Submit
- [ ] Submit through the ASI:One submission agent: Agentverse URL(s), video, GitHub, problem statement
- [ ] Keep the agent laptop on, plugged in, sleep disabled, during judging

## If you're stuck more than 20 minutes
- Card won't render → the typed fallback still works; keep going
- Agent shows "unresponsive" on Agentverse → `./run_all.sh stop && ./run_all.sh`, reconnect mailbox
- `send_and_receive` errors → `pip show uagents` must say 0.25.5
- Agents can't find each other → all teammates must use the same `AGENT_SEED_SECRET`, or run everything on one laptop

## Pitch (2 min)
1. "Small clinics have no inventory staff. They run out of saline and throw away expired vaccines."
2. Live: report (FDA shortage + flu trend) → pick items → 3 suppliers quoted (QuickCare times out, MedStock carries on) → review with budget warning → approve → payment settled
3. "6 agents on Agentverse, live FDA and CDC data, Payment Protocol, and it never spends a cent without your approval. Any clinic can hire it from the AI it already uses."
