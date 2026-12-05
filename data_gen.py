"""Generate the demo clinic database (clinic.db).

20 items, 180 days of usage history, stock on hand and expiry lots.
A few problems are planted on purpose so the demo always has something to find:
  - AMOX500  : flu-season demand spike, about to run out
  - SALINE1L : stock very low
  - GLOVEM   : runs out before the supplier can deliver
  - FLUVAX   : a large lot expiring in 12 days (waste risk)
  - ALBUT    : rising usage (respiratory season)

Run:  python data_gen.py
"""
import random
import sqlite3
from datetime import date, timedelta
from pathlib import Path

from config import DB_PATH

DAYS = 180
random.seed(42)

# id, name, generic_name (for openFDA), category, unit, unit_cost, base_daily_use, controlled
ITEMS = [
    ("AMOX500", "Amoxicillin 500mg caps", "amoxicillin", "respiratory", "capsule", 0.12, 40, 0),
    ("AZITH250", "Azithromycin 250mg tabs", "azithromycin", "respiratory", "tablet", 0.35, 18, 0),
    ("ALBUT", "Albuterol inhaler 90mcg", "albuterol", "respiratory", "inhaler", 9.50, 3, 0),
    ("FLUVAX", "Influenza vaccine dose", "influenza vaccine", "vaccine", "dose", 14.00, 6, 0),
    ("IBU400", "Ibuprofen 400mg tabs", "ibuprofen", "analgesic", "tablet", 0.04, 60, 0),
    ("ACET500", "Acetaminophen 500mg tabs", "acetaminophen", "analgesic", "tablet", 0.03, 70, 0),
    ("SALINE1L", "Sodium chloride 0.9% 1L bag", "sodium chloride", "iv", "bag", 2.10, 8, 0),
    ("LIDO1", "Lidocaine 1% 20mL vial", "lidocaine", "procedure", "vial", 3.20, 4, 0),
    ("CEPH500", "Cephalexin 500mg caps", "cephalexin", "antibiotic", "capsule", 0.18, 22, 0),
    ("PRED10", "Prednisone 10mg tabs", "prednisone", "respiratory", "tablet", 0.06, 15, 0),
    ("ONDAN4", "Ondansetron 4mg ODT", "ondansetron", "gi", "tablet", 0.40, 10, 0),
    ("TRAM50", "Tramadol 50mg tabs", "tramadol", "analgesic", "tablet", 0.15, 5, 1),
    ("GLOVEM", "Nitrile gloves size M", "", "supply", "box", 8.00, 6, 0),
    ("GAUZE4", "Gauze pads 4x4", "", "supply", "pack", 4.50, 5, 0),
    ("SYR3", "Syringe 3mL", "", "supply", "box", 12.00, 2, 0),
    ("MASKN95", "N95 respirator", "", "supply", "box", 22.00, 2, 0),
    ("BANDAGE", "Adhesive bandages", "", "supply", "box", 3.00, 3, 0),
    ("ALCPAD", "Alcohol prep pads", "", "supply", "box", 2.50, 4, 0),
    ("RAPIDFLU", "Rapid flu test kit", "", "diagnostic", "kit", 18.00, 5, 0),
    ("STREPKIT", "Rapid strep test kit", "", "diagnostic", "kit", 9.00, 4, 0),
]

# on-hand stock in days of normal use; planted problems get low numbers
COVER_DAYS = {"AMOX500": 4, "SALINE1L": 2, "GLOVEM": 3, "ALBUT": 6}


def seasonal_factor(category: str, day_index: int) -> float:
    """Respiratory items ramp up over the last ~60 days (flu season)."""
    if category in ("respiratory", "diagnostic", "vaccine"):
        ramp = max(0, day_index - (DAYS - 60)) / 60
        return 1 + 0.6 * ramp
    return 1.0


def main(db_path=None) -> None:
    """Create the demo data only if missing; never overwrite an existing database."""
    path = Path(db_path) if db_path is not None else DB_PATH
    if path.exists():
        print(f"Kept existing database: {path}")
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    random.seed(42)
    con = sqlite3.connect(path)
    cur = con.cursor()
    cur.executescript(
        """
        CREATE TABLE items (id TEXT PRIMARY KEY, name TEXT, generic_name TEXT, category TEXT,
                            unit TEXT, unit_cost REAL, on_hand INTEGER, controlled INTEGER);
        CREATE TABLE usage (item_id TEXT, day TEXT, qty INTEGER);
        CREATE TABLE lots (item_id TEXT, lot TEXT, qty INTEGER, expiry TEXT);
        """
    )
    today = date.today()
    start = today - timedelta(days=DAYS)

    for item_id, name, generic, cat, unit, cost, base, controlled in ITEMS:
        recent = []
        for i in range(DAYS):
            d = start + timedelta(days=i)
            weekday = 0.5 if d.weekday() >= 5 else 1.0  # quieter weekends
            mean = base * seasonal_factor(cat, i) * weekday
            qty = max(0, int(random.gauss(mean, mean * 0.2)))
            if random.random() < 0.02:  # occasional spike
                qty *= 2
            cur.execute("INSERT INTO usage VALUES (?,?,?)", (item_id, d.isoformat(), qty))
            recent.append(qty)

        avg_recent = sum(recent[-14:]) / 14
        cover = COVER_DAYS.get(item_id, random.randint(20, 45))
        on_hand = int(avg_recent * cover)
        cur.execute(
            "INSERT INTO items VALUES (?,?,?,?,?,?,?,?)",
            (item_id, name, generic, cat, unit, cost, on_hand, controlled),
        )

        # split stock into lots with expiry dates
        if item_id == "FLUVAX":
            lots = [(int(on_hand * 0.8), 12), (on_hand - int(on_hand * 0.8), 200)]
        else:
            first = int(on_hand * 0.6)
            lots = [(first, random.randint(90, 300)), (on_hand - first, random.randint(300, 700))]
        for n, (qty, days_to_exp) in enumerate(lots, start=1):
            cur.execute(
                "INSERT INTO lots VALUES (?,?,?,?)",
                (item_id, f"{item_id}-L{n}", qty, (today + timedelta(days=days_to_exp)).isoformat()),
            )

    con.commit()
    con.close()
    print(f"Created demo database with {len(ITEMS)} items and {DAYS} days of usage.")


if __name__ == "__main__":
    main()
