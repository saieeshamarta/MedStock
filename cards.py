"""ASI:One card declarations following the published V1 card contract.

Source: https://innovationlab.fetch.ai/resources/docs/interactive-cards/asi-interactive-cards
Every card is paired with a complete readable text response by workflow.py.
Rendering is a client capability; these declarations do not assume it is available.
"""
import json


def _meta(kind: str, payload: dict, terminal: bool = False) -> dict[str, str]:
    meta = {
        "card_protocol_version": "1",
        "requires_card_interaction": "false" if terminal else "true",
        "card_kind": kind,
        "card_payload": json.dumps(payload, ensure_ascii=False),
        "preferred_drawer_width_px": "540",
    }
    if terminal:
        meta["is_terminal"] = "true"
    return meta


def home() -> dict[str, str]:
    actions = [
        ("Check inventory", "inventory"),
        ("Forecast demand", "forecast"),
        ("Check expiring supplies", "expiry"),
        ("Check drug shortages", "shortages"),
        ("Compare suppliers", "compare"),
        ("View agent network", "network"),
    ]
    return _meta("custom", {"root": {
        "type": "section", "title": "MedStock", "subtitle": "Your clinic's inventory assistant",
        "children": [
            {"type": "text", "value": "Review stock, compare supplier offers, and approve a simulated order."},
            *[{"type": "button", "label": label, "action": {"selection": {"action": action}}}
              for label, action in actions],
        ],
    }})


def item_select_form(risks, report_id: str = "") -> dict[str, str]:
    fields = [{
        "name": f"item_{r.item_id}", "kind": "checkbox",
        "label": f"{r.name} — suggested quantity {r.reorder_qty} {r.unit}(s)",
    } for r in risks if r.reorder_qty > 0]
    return _meta("form", {
        "title": "Choose supplies to compare",
        "fields": fields,
        "submit_cta": {"label": "Compare supplier offers", "selection": {
            "action": "get_quotes", "report_id": report_id,
        }},
    })


def quotes_carousel(quotes: list[dict], earliest_stockout_days: float,
                    request_id: str = "") -> dict[str, str]:
    items = []
    for q in sorted(quotes, key=lambda x: (not x.get("complete", False), x["total"])):
        missing = q.get("missing_names", [str(l["item_id"]) for l in q["lines"] if not l["available"]])
        notes = []
        if missing:
            notes.append("Partial basket: missing " + ", ".join(missing))
        else:
            notes.append("Every requested item available")
        if q["lead_days"] > earliest_stockout_days:
            notes.append("Delivery may be after your first stockout")
        items.append({
            "id": q["supplier"], "title": q["supplier"],
            "subtitle": f"${q['total']:,.2f} · {q['lead_days']} day(s) · simulation",
            "secondary_text": ". ".join(notes),
            "primary_cta": {"label": "Review this supplier", "selection": {
                "action": "choose_supplier", "supplier": q["supplier"], "request_id": request_id,
            }},
        })
    return _meta("carousel", {"title": "Supplier comparison", "subtitle": "Complete baskets first", "items": items})


def po_review(po: dict, warnings: list[str]) -> dict[str, str]:
    rows = [{"label": "Supplier", "value": po["supplier"]}]
    rows += [{"label": line["name"], "value": f"{line['qty']} × ${line['unit_price']:.2f}"}
             for line in po["lines"]]
    rows += [{"label": "Simulated total", "value": f"USD {po['total']:,.2f}"},
             {"label": "Delivery", "value": f"{po['lead_days']} day(s)"}]
    rows += [{"label": "Please review", "value": warning} for warning in warnings]
    return _meta("review", {
        "title": f"Review simulated order {po['po_id']}",
        "summary_rows": rows,
        "approve_cta": {"label": "Approve simulated order", "primary": True,
                        "selection": {"action": "approve", "po_id": po["po_id"]}},
        "reject_cta": {"label": "Cancel draft", "selection": {"action": "reject", "po_id": po["po_id"]}},
    })
