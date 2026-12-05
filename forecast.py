"""Demand forecast and risk analysis for the demo clinic.

Method (simple on purpose, explainable to judges):
  daily forecast = recent average x trend x flu multiplier (respiratory items only)
  days of cover  = on hand / daily forecast
  at risk        = days of cover < supplier lead time + safety days
  reorder qty    = forecast x (lead time + cover target) - on hand
  expiry risk    = lots that expire before they can be used up
"""
import math
import sqlite3
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path

import requests

from config import DB_PATH

LEAD_DAYS = 5          # typical supplier lead time
SAFETY_DAYS = 7        # buffer on top of lead time
COVER_TARGET_DAYS = 30 # how many days an order should cover
EXPIRY_WINDOW_DAYS = 45
FLU_SENSITIVE = {"respiratory", "diagnostic"}


@dataclass
class Risk:
    item_id: str
    name: str
    unit: str
    unit_cost: float
    controlled: bool
    on_hand: int
    daily_forecast: float
    days_cover: float
    reorder_qty: int
    reasons: list[str] = field(default_factory=list)
    severity: int = 0  # higher is worse

    @property
    def est_cost(self) -> float:
        return round(self.reorder_qty * self.unit_cost, 2)


def flu_multiplier() -> tuple[float, str]:
    """Live national flu activity (CMU Delphi Epidata, CDC FluView %wILI).

    Returns (multiplier, note). Falls back to 1.0 if the API is unreachable.
    """
    try:
        today = date.today()
        start = today - timedelta(weeks=6)
        ew = lambda d: f"{d.isocalendar()[0]}{d.isocalendar()[1]:02d}"
        r = requests.get(
            "https://api.delphi.cmu.edu/epidata/fluview/",
            params={"regions": "nat", "epiweeks": f"{ew(start)}-{ew(today)}"},
            timeout=5,
        )
        rows = r.json().get("epidata") or []
        if not rows:
            return 1.0, "flu data unavailable"
        latest = sorted(rows, key=lambda x: x["epiweek"])[-1]
        wili = float(latest["wili"])
        mult = max(0.9, min(1.5, wili / 2.5))  # ~2.5% wILI is roughly the seasonal baseline
        return round(mult, 2), f"national flu activity {wili:.1f}% ILI (week {latest['epiweek']})"
    except Exception:
        return 1.0, "flu data unavailable"


def _usage(con, item_id: str) -> list[int]:
    rows = con.execute(
        "SELECT qty FROM usage WHERE item_id=? ORDER BY day DESC LIMIT 28", (item_id,)
    ).fetchall()
    return [r[0] for r in rows][::-1]  # oldest -> newest


def analyze(db_path: Path = DB_PATH, use_live_flu: bool = True) -> tuple[list[Risk], dict]:
    """Return at-risk items (worst first) and a context dict for explanations."""
    if not Path(db_path).exists():
        raise FileNotFoundError("clinic.db not found - run `python data_gen.py` first")
    flu_mult, flu_note = flu_multiplier() if use_live_flu else (1.0, "flu data skipped")
    con = sqlite3.connect(f"file:{Path(db_path).resolve().as_posix()}?mode=ro", uri=True)
    items = con.execute(
        "SELECT id, name, category, unit, unit_cost, on_hand, controlled FROM items"
    ).fetchall()
    risks: list[Risk] = []
    today = date.today()

    for item_id, name, cat, unit, cost, on_hand, controlled in items:
        hist = _usage(con, item_id)
        if len(hist) < 14:
            continue  # not enough history to forecast honestly
        last14, prev14 = sum(hist[-14:]) / 14, sum(hist[:14]) / 14
        trend = max(0.8, min(1.4, last14 / prev14)) if prev14 > 0 else 1.0
        mult = flu_mult if cat in FLU_SENSITIVE else 1.0
        daily = last14 * trend * mult
        if daily <= 0:
            continue
        days_cover = on_hand / daily
        reasons, severity = [], 0

        if days_cover < LEAD_DAYS + SAFETY_DAYS:
            severity += 3 if days_cover < LEAD_DAYS else 2
            reasons.append(f"runs out in ~{days_cover:.0f} days (supplier lead time ~{LEAD_DAYS} days)")
            if trend > 1.1:
                reasons.append(f"usage up {int((trend - 1) * 100)}% over the last 2 weeks")
            if mult > 1.0:
                reasons.append(f"flu season adjustment x{mult}")

        # expiry: stock in lots that won't be used before they expire
        for lot, qty, exp in con.execute(
            "SELECT lot, qty, expiry FROM lots WHERE item_id=? ORDER BY expiry", (item_id,)
        ):
            days_left = (datetime.fromisoformat(exp).date() - today).days
            if days_left <= EXPIRY_WINDOW_DAYS:
                usable = daily * max(days_left, 0)
                waste = int(max(0, qty - usable))
                if waste > 0:
                    severity += 2
                    reasons.append(
                        f"lot {lot}: {waste} {unit}s (~${waste * cost:,.0f}) expire in {days_left} days "
                        f"- move to a busier site or use first"
                    )

        if severity == 0:
            continue
        reorder = 0
        if days_cover < LEAD_DAYS + SAFETY_DAYS:
            reorder = math.ceil(daily * (LEAD_DAYS + COVER_TARGET_DAYS) - on_hand)
        risks.append(
            Risk(item_id, name, unit, cost, bool(controlled), on_hand, round(daily, 1),
                 round(days_cover, 1), max(reorder, 0), reasons, severity)
        )

    con.close()
    risks.sort(key=lambda r: (-r.severity, r.days_cover))
    return risks, {"flu_note": flu_note, "flu_multiplier": flu_mult}


if __name__ == "__main__":
    risks, ctx = analyze()
    print(ctx)
    for r in risks:
        print(f"{r.item_id:9} cover={r.days_cover:5} reorder={r.reorder_qty:5} ${r.est_cost:8} | " + "; ".join(r.reasons))
