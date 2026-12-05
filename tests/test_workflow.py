"""Regression tests for the exact chat failures seen in the user's demo."""
import asyncio
import copy
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from forecast import Risk
from workflow import MedStock, Session
import cards


def risks():
    return [
        Risk("SALINE1L", "Sodium chloride 0.9% 1L bag", "bag", 2.1, False, 16, 8, 2, 100, ["runs out in 2 days"], 3),
        Risk("GLOVEM", "Nitrile gloves size M", "box", 8.0, False, 18, 6, 3, 20, ["runs out in 3 days"], 3),
        Risk("AMOX500", "Amoxicillin 500mg caps", "capsule", .12, False, 120, 40, 3, 200, ["runs out in 3 days"], 3),
        Risk("FLUVAX", "Influenza vaccine dose", "dose", 14, False, 53, 3, 17.7, 0, ["lot FLUVAX-L1: 17 doses expire in 12 days"], 2),
    ]


class Service:
    def __init__(self):
        self.quote_calls = []
        self.po_calls = []
        self.fail_quotes = False
        self.fail_po_once = False

    async def analysis(self):
        return risks(), "flu data skipped", {"AMOX500": {"status": "unavailable", "detail": "external data unavailable"}}, ["Forecast: specialist agent responded.", "Shortage Watch: specialist agent responded."]

    async def quotes(self, rid, lines):
        self.quote_calls.append((rid, copy.deepcopy(lines)))
        if self.fail_quotes:
            return [], ["MedLine Direct", "ValueMed Supply", "QuickCare Dist"]
        offers = []
        for name, factor, lead, missing in (("MedLine Direct", 1, 2, ()), ("ValueMed Supply", .85, 6, ("GLOVEM",)), ("QuickCare Dist", 1.15, 1, ())):
            qlines = [{"item_id": l["item_id"], "qty": l["qty"], "unit_price": round({"SALINE1L": 2.1, "GLOVEM": 8, "AMOX500": .12}[l["item_id"]] * factor, 2), "available": l["item_id"] not in missing} for l in lines]
            offers.append({"request_id": rid, "supplier": name, "lines": qlines, "total": round(sum(l["qty"] * l["unit_price"] for l in qlines if l["available"]), 2), "lead_days": lead})
        return offers, []

    async def order(self, supplier, po, user):
        self.po_calls.append(copy.deepcopy(po))
        if self.fail_po_once:
            self.fail_po_once = False
            return None
        return {"po_id": po["po_id"], "supplier": supplier, "status": "accepted", "eta": "in 2 days"}


class WorkflowTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.service = Service()
        self.bot = MedStock(self.service.quotes, self.service.order, run_analysis=self.service.analysis)
        self.user = "test-conversation"

    async def ask(self, text):
        replies = await self.bot.handle(self.user, text)
        joined = "\n".join(r.text for r in replies)
        self.assertNotIn("I couldn't finish that request", joined)
        return joined

    async def draft(self):
        await self.ask("Compare suppliers for saline and gloves")
        await self.ask("Choose MedLine Direct")

    async def test_handles_help_and_punctuation_every_stage(self):
        for stage in ("idle", "select", "quotes", "review", "done"):
            self.bot.sessions[self.user] = Session(stage=stage, user=self.user)
            self.assertIn("Welcome to MedStock", await self.ask("@drpill Hi!!!"))
            self.assertIn("Welcome to MedStock", await self.ask("@drpill Tell me what you were created to do?"))
            self.assertIn("Welcome to MedStock", await self.ask("@drpill Show me the main menu."))

    async def test_quickcare_direct_question_fetches_saline(self):
        answer = await self.ask("@drpill Can QuickCare deliver saline bags urgently?")
        self.assertIn("QuickCare Dist", answer)
        self.assertIn("**QuickCare Dist:**", answer)
        self.assertEqual([x["item_id"] for x in self.service.quote_calls[-1][1]], ["SALINE1L"])
        self.assertEqual(self.bot.sessions[self.user].stage, "quotes")
        self.assertEqual(self.service.po_calls, [])

    async def test_valuemed_question_shows_missing_gloves(self):
        answer = await self.ask("@drpill Can ValueMed Supply provide nitrile gloves or saline bags at a lower price?")
        self.assertIn("Cannot fill: Nitrile gloves size M", answer)
        self.assertIn("**Cheapest complete basket:** MedLine Direct", answer)
        self.assertEqual({x["item_id"] for x in self.service.quote_calls[-1][1]}, {"SALINE1L", "GLOVEM"})

    async def test_comparison_question_does_not_force_item_stage(self):
        await self.ask("Check my inventory")
        answer = await self.ask("Compare supplier quotes")
        self.assertIn("Supplier comparison", answer)
        self.assertEqual(len(self.service.quote_calls), 1)
        answer = await self.ask("Which supplier is cheapest?")
        self.assertIn("Cheapest complete basket", answer)
        self.assertEqual(len(self.service.quote_calls), 1)
        self.assertEqual(self.bot.sessions[self.user].stage, "quotes")

    async def test_failed_quotes_preserve_basket_and_retry(self):
        self.service.fail_quotes = True
        answer = await self.ask("Can QuickCare deliver saline bags urgently?")
        self.assertIn("basket is saved", answer)
        self.service.fail_quotes = False
        answer = await self.ask("retry")
        self.assertIn("Supplier comparison", answer)
        self.assertEqual(self.service.quote_calls[0][1], self.service.quote_calls[1][1])

    async def test_questions_at_review_preserve_draft(self):
        await self.draft()
        po_id = self.bot.sessions[self.user].po["po_id"]
        self.assertIn("Expiring inventory", await self.ask("What is expiring soon?"))
        self.assertIn("Cheapest complete basket", await self.ask("Which is cheapest?"))
        self.assertIn("Welcome to MedStock", await self.ask("home"))
        self.assertEqual(self.bot.sessions[self.user].po["po_id"], po_id)
        self.assertEqual(self.service.po_calls, [])

    async def test_explicit_approval_only_and_idempotent(self):
        await self.draft()
        await self.ask("don't approve this order")
        await self.ask("Can you approve this order?")
        await self.ask("Is this a real payment or a simulation?")
        self.assertEqual(len(self.service.po_calls), 0)
        self.assertIn("Simulated order confirmed", await self.ask("Approve the simulated order"))
        await self.ask("Approve the simulated order")
        self.assertEqual(len(self.service.po_calls), 1)

    async def test_stale_and_missing_card_approval_blocked(self):
        await self.draft()
        await self.ask(json.dumps({"action": "approve", "po_id": "PO-OLD"}))
        await self.ask(json.dumps({"action": "approve"}))
        self.assertEqual(self.service.po_calls, [])
        po_id = self.bot.sessions[self.user].po["po_id"]
        await self.ask(json.dumps({"action": "approve", "po_id": po_id}))
        self.assertEqual(len(self.service.po_calls), 1)

    async def test_stale_selection_and_offer_do_not_mutate(self):
        await self.ask("Check my inventory")
        result = await self.ask(json.dumps({"action": "get_quotes", "report_id": "old", "item_SALINE1L": True}))
        self.assertIn("older inventory report", result)
        self.assertFalse(self.service.quote_calls)
        await self.ask("Compare suppliers for saline")
        result = await self.ask(json.dumps({"action": "choose_supplier", "request_id": "old", "supplier": "MedLine Direct"}))
        self.assertIn("older comparison", result)
        self.assertIsNone(self.bot.sessions[self.user].po)

    async def test_incomplete_basket_not_cheapest(self):
        await self.ask("Compare suppliers for saline and gloves")
        await self.ask("Choose the cheapest")
        self.assertEqual(self.bot.sessions[self.user].po["supplier"], "MedLine Direct")

    async def test_missing_quote_lines_and_short_quantities_count_as_partial(self):
        await self.ask("Compare suppliers for saline and gloves")
        s = self.bot.sessions[self.user]
        q = copy.deepcopy(s.quotes[0])
        q["lines"] = q["lines"][:1]
        q["total"] = round(q["lines"][0]["qty"] * q["lines"][0]["unit_price"], 2)
        result = self.bot._validate_quote(s, q)
        self.assertFalse(result["complete"])
        q["lines"][0]["qty"] -= 1
        q["total"] = round(q["lines"][0]["qty"] * q["lines"][0]["unit_price"], 2)
        self.assertFalse(self.bot._validate_quote(s, q)["complete"])

    async def test_invalid_quote_totals_and_items_rejected(self):
        await self.ask("Compare suppliers for saline and gloves")
        s = self.bot.sessions[self.user]
        q = copy.deepcopy(s.quotes[0]); q["total"] = -1
        self.assertIsNone(self.bot._validate_quote(s, q))
        q = copy.deepcopy(s.quotes[0]); q["lines"][0]["item_id"] = "UNKNOWN"
        self.assertIsNone(self.bot._validate_quote(s, q))

    async def test_number_inside_question_not_item_selection(self):
        await self.ask("Check my inventory")
        await self.ask("Do we have enough supplies for 2 days?")
        self.assertFalse(self.service.quote_calls)
        await self.ask("1, 2")
        self.assertEqual(len(self.service.quote_calls[-1][1]), 2)

    async def test_state_isolated_per_conversation(self):
        await self.draft()
        result = await self.bot.handle("another-conversation", "Approve the simulated order")
        self.assertIn("no order draft", result[0].text)
        self.assertFalse(self.service.po_calls)

    async def test_uncertain_order_retry_keeps_id(self):
        await self.draft()
        self.service.fail_po_once = True
        self.assertIn("unconfirmed", await self.ask("approve"))
        await self.ask("retry")
        self.assertEqual(self.service.po_calls[0]["po_id"], self.service.po_calls[1]["po_id"])

    async def test_cancel_clears_unsubmitted_draft(self):
        await self.draft()
        await self.ask("Cancel my order")
        self.assertIsNone(self.bot.sessions[self.user].po)
        self.assertFalse(self.service.po_calls)

    async def test_concurrent_duplicate_approval_submits_once(self):
        await self.draft()
        await asyncio.gather(self.bot.handle(self.user, "approve"), self.bot.handle(self.user, "approve"))
        self.assertEqual(len(self.service.po_calls), 1)

    async def test_cancel_does_not_erase_uncertain_order(self):
        await self.draft()
        self.service.fail_po_once = True
        await self.ask("approve")
        po_id = self.bot.sessions[self.user].po["po_id"]
        result = await self.ask("cancel")
        self.assertIn("unconfirmed", result)
        self.assertEqual(self.bot.sessions[self.user].po["po_id"], po_id)

    async def test_order_exception_after_possible_send_retains_uncertain_id(self):
        await self.draft()
        original = self.bot.place_po
        async def possible_send(supplier, po, user):
            await original(supplier, po, user)
            raise TimeoutError("response lost after possible delivery")
        self.bot.place_po = possible_send
        po_id = self.bot.sessions[self.user].po["po_id"]
        with self.assertLogs("medstock.workflow", level="ERROR"):
            result = await self.ask("approve")
        self.assertIn("unconfirmed", result)
        self.assertEqual(self.bot.sessions[self.user].stage, "uncertain")
        self.assertEqual(self.bot.sessions[self.user].po["po_id"], po_id)
        result = await self.ask("cancel")
        self.assertIn("unconfirmed", result)
        self.assertNotIn("No order was submitted", result)
        self.bot.place_po = original
        await self.ask("retry")
        self.assertEqual(self.service.po_calls[0]["po_id"], self.service.po_calls[1]["po_id"])

    async def test_uncertain_order_blocks_new_quotes_and_supplier_selection(self):
        await self.draft()
        self.service.fail_po_once = True
        await self.ask("approve")
        s = self.bot.sessions[self.user]
        po = copy.deepcopy(s.po)
        initial_quotes = len(self.service.quote_calls)
        prompts = [
            "Choose QuickCare Dist",
            "Can QuickCare deliver saline bags urgently?",
            "Compare suppliers for amoxicillin",
            "all", "best", "back",
            json.dumps({"action": "choose_supplier", "supplier": "QuickCare Dist", "request_id": s.request_id}),
            json.dumps({"action": "get_quotes", "report_id": s.report_id, "item_AMOX500": True}),
        ]
        for prompt in prompts:
            result = await self.ask(prompt)
            self.assertIn("unconfirmed", result)
            self.assertEqual(self.bot.sessions[self.user].po, po)
            self.assertEqual(self.bot.sessions[self.user].stage, "uncertain")
        self.assertEqual(len(self.service.quote_calls), initial_quotes)

    async def test_uncertain_order_allows_read_only_questions_without_mutation(self):
        await self.draft()
        self.service.fail_po_once = True
        await self.ask("approve")
        po = copy.deepcopy(self.bot.sessions[self.user].po)
        for prompt in ("help", "home", "Which agents are available?", "Check my inventory", "What is expiring soon?", "review order", "don't approve this order"):
            result = await self.ask(prompt)
            self.assertEqual(self.bot.sessions[self.user].po, po)
            self.assertEqual(self.bot.sessions[self.user].stage, "uncertain")
            self.assertNotIn("I haven't submitted anything", result)
            self.assertNotIn("No order was submitted", result)
        await self.ask("retry")
        self.assertEqual(self.service.po_calls[0]["po_id"], self.service.po_calls[1]["po_id"])

    async def test_cancelled_submission_leaves_uncertain_state(self):
        await self.draft()
        async def interrupted(supplier, po, user):
            raise asyncio.CancelledError()
        self.bot.place_po = interrupted
        po_id = self.bot.sessions[self.user].po["po_id"]
        with self.assertRaises(asyncio.CancelledError):
            await self.bot.handle(self.user, "approve")
        self.assertEqual(self.bot.sessions[self.user].stage, "uncertain")
        self.assertEqual(self.bot.sessions[self.user].po["po_id"], po_id)
        self.assertFalse(self.bot.sessions[self.user].submitting)

    async def test_mismatched_order_confirmation_remains_uncertain(self):
        await self.draft()
        async def mismatched(supplier, po, user):
            return {"status": "accepted", "po_id": "WRONG", "supplier": supplier}
        self.bot.place_po = mismatched
        result = await self.ask("approve")
        self.assertIn("unconfirmed", result)
        self.assertEqual(self.bot.sessions[self.user].stage, "uncertain")

    async def test_explicit_quantity_not_silently_replaced(self):
        result = await self.ask("Get a quote for 2 bags of saline")
        self.assertIn("custom quantities", result)
        self.assertFalse(self.service.quote_calls)

    async def test_payment_pending_not_claimed_paid(self):
        await self.draft()
        result = await self.ask("approve")
        self.assertIn("Payment simulation: awaiting confirmation", result)
        self.assertNotIn("Simulated payment confirmed", result)

    async def test_confirmed_payment_display(self):
        original = self.bot.place_po
        async def paid(supplier, po, user):
            result = await original(supplier, po, user)
            return {**result, "payment_status": "simulated payment confirmed", "transaction_id": "demo-test"}
        self.bot.place_po = paid
        await self.draft()
        result = await self.ask("approve")
        self.assertIn("Simulated payment confirmed", result)
        self.assertIn("demo-test", result)

    async def test_item_question_shows_specific_on_hand(self):
        result = await self.ask("How much amoxicillin do I have left?")
        self.assertIn("120 capsule(s)", result)
        self.assertNotIn("Sodium chloride", result)
        self.assertFalse(self.service.quote_calls)

    async def test_agent_status_uses_real_check_labels(self):
        async def status():
            return [{"name": "Forecast", "role": "Demand", "status": "responding", "detail": "Reply received", "address": "agent1example"}]
        self.bot.get_status = status
        result = await self.ask("Which agents are available?")
        self.assertIn("Forecast | Demand | Responding", result)
        self.assertNotIn("agent1example", result)

    def test_native_cards_use_documented_schema(self):
        meta = cards.item_select_form(risks(), "report")
        payload = json.loads(meta["card_payload"])
        self.assertTrue(all("name" in f and "id" not in f for f in payload["fields"]))
        self.assertEqual(payload["submit_cta"]["selection"]["report_id"], "report")
        self.assertEqual(meta["card_protocol_version"], "1")
        self.assertEqual(json.loads(cards.home()["card_payload"])["root"]["type"], "section")


if __name__ == "__main__":
    unittest.main(verbosity=2)
