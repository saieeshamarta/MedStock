"""Live drug shortage check via the openFDA Drug Shortages API.

https://open.fda.gov/apis/drug/drugshortages/
Every failure is caught: the agent keeps going and says the check was unavailable.

DEMO_FORCE_SHORTAGE (env, comma-separated item ids) lets you guarantee a shortage
flag during the demo. It is labelled as a demo override in the output - say so
if a judge asks.
"""
import os
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests

from config import DB_PATH, LIVE_DATA

API = "https://api.fda.gov/drug/shortages.json"


def check_generic(generic_name: str) -> dict:
    """Return {'status': 'shortage'|'ok'|'unavailable', 'detail': str}."""
    if not generic_name:
        return {"status": "ok", "detail": "Non-drug supply: the drug shortage database does not cover this item"}
    if not LIVE_DATA:
        return {"status": "unavailable", "detail": "External data is disabled for this run; national availability was not checked"}
    params = {"search": f'generic_name:"{generic_name}" AND status:"Current"', "limit": 1}
    key = os.getenv("OPENFDA_API_KEY")
    if key:
        params["api_key"] = key
    try:
        r = requests.get(API, params=params, timeout=5)
        if r.status_code == 404:
            # An API no-match response is different from a missing URL/proxy page.
            error = r.json().get("error", {})
            if error.get("code") == "NOT_FOUND" and "No matches found" in error.get("message", ""):
                return {"status": "ok", "detail": "No current generic-name match in this FDA query; this does not prove availability of a particular formulation"}
            return {"status": "unavailable", "detail": "FDA lookup returned an unexpected not-found response"}
        r.raise_for_status()
        res = r.json().get("results") or []
        if not res:
            return {"status": "ok", "detail": "No current generic-name match in this FDA query"}
        hit = res[0]
        detail = hit.get("shortage_reason") or hit.get("presentation") or "listed as current shortage"
        return {"status": "shortage", "detail": f"FDA shortage list: {str(detail)[:120]}"}
    except Exception as e:
        return {"status": "unavailable", "detail": f"shortage check unavailable ({type(e).__name__})"}


def check_items(item_ids: list[str], db_path: Path = DB_PATH) -> dict[str, dict]:
    return check_generics(generic_names(item_ids, db_path))


def generic_names(item_ids: list[str], db_path: Path = DB_PATH) -> dict[str, str]:
    """item_id -> generic drug name ('' for non-drug supplies)."""
    con = sqlite3.connect(f"file:{Path(db_path).resolve().as_posix()}?mode=ro", uri=True)
    out = {}
    for item_id in item_ids:
        row = con.execute("SELECT generic_name FROM items WHERE id=?", (item_id,)).fetchone()
        out[item_id] = row[0] if row else ""
    con.close()
    return out


def check_generics(generics: dict[str, str]) -> dict[str, dict]:
    """Check many items in parallel. Used by the Shortage Watch agent."""
    forced = {x.strip() for x in os.getenv("DEMO_FORCE_SHORTAGE", "").split(",") if x.strip()}
    out = {i: {"status": "shortage", "detail": "Simulated shortage scenario (demo override; not an FDA finding)"} for i in generics if i in forced}
    todo = [i for i in generics if i not in forced]
    with ThreadPoolExecutor(max_workers=12) as pool:
        for item_id, result in zip(todo, pool.map(lambda i: check_generic(generics[i]), todo)):
            out[item_id] = result
    return out


if __name__ == "__main__":
    print(check_generic("amoxicillin"))
