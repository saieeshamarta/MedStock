"""ASI:One Interactive Card builders.

A card is sent as a MetadataContent block whose metadata is dict[str, str]:
  card_protocol_version = "1"            (omit it and the card is silently dropped)
  requires_card_interaction = "true"
  card_kind = carousel | detail | form | review | custom
  card_payload = JSON string of the payload
  is_terminal = "true"                   (only for cards that expect no input)

!! Paste each payload below into the ASI:One Card Playground before the demo and
!! adjust field names if the playground rejects them:
!! https://innovationlab.fetch.ai/resources/docs/interactive-cards/asi-card-playground
If a payload fails validation, ASI:One shows the plain text instead - every message
here also carries a typed-reply fallback, so the flow still works.
"""
import json


def _meta(kind: str, payload: dict, terminal: bool = False) -> dict[str, str]:
    meta = {
        "card_protocol_version": "1",
        "requires_card_interaction": "false" if terminal else "true",
        "card_kind": kind,
        "card_payload": json.dumps(payload),
    }
    if terminal:
        meta["is_terminal"] = "true"
    return meta


def item_select_form(risks) -> dict[str, str]:
    fields = [
        {
            "id": f"item_{r.item_id}",
            "kind": "checkbox",
            "label": f"{r.name}: order {r.reorder_qty} {r.unit}s (~${r.est_cost:,.0f})"
            + (" [controlled]" if r.controlled else ""),
            "default": True,
        }
        for r in risks
        if r.reorder_qty > 0
    ]
    return _meta(
        "form",
        {
            "title": "Choose items to reorder",
            "fields": fields,
            "submit_cta": {"label": "Get supplier quotes", "selection": {"action": "get_quotes"}},
        },
    )


def quotes_carousel(quotes: list[dict], earliest_stockout_days: float) -> dict[str, str]:
    items = []
    for q in sorted(quotes, key=lambda x: x["total"]):
        late = q["lead_days"] > earliest_stockout_days
        missing = [l["item_id"] for l in q["lines"] if not l["available"]]
        sub = f"${q['total']:,.2f} - arrives in {q['lead_days']} days"
        notes = []
        if late:
            notes.append("may arrive after you run out")
        if missing:
            notes.append(f"out of stock: {', '.join(missing)}")
        items.append(
            {
                "id": q["supplier"],
                "title": q["supplier"],
                "subtitle": sub,
                "description": "; ".join(notes) or "all items available, arrives in time",
                "primary_cta": {
                    "label": "Choose",
                    "selection": {"action": "choose_supplier", "supplier": q["supplier"]},
                },
            }
        )
    return _meta("carousel", {"title": "Supplier quotes", "subtitle": "Cheapest first", "items": items})


def po_review(po: dict, warnings: list[str]) -> dict[str, str]:
    rows = [{"label": "Supplier", "value": po["supplier"]}]
    rows += [{"label": l["name"], "value": f"{l['qty']} x ${l['unit_price']:.2f}"} for l in po["lines"]]
    rows += [
        {"label": "Total", "value": f"${po['total']:,.2f}"},
        {"label": "Expected delivery", "value": f"{po['lead_days']} days"},
    ]
    rows += [{"label": "Warning", "value": w} for w in warnings]
    return _meta(
        "review",
        {
            "title": f"Purchase order {po['po_id']}",
            "summary_rows": rows,
            "approve_cta": {"label": "Approve & send", "selection": {"action": "approve", "po_id": po["po_id"]}},
            "reject_cta": {"label": "Cancel", "selection": {"action": "reject", "po_id": po["po_id"]}},
        },
    )
