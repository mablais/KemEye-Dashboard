# demo_data.py
# Demo data generation for when Azure is not available

import numpy as np
from datetime import datetime, timedelta, timezone
import pandas as pd
from config import ALL_COLS, C_EWON_ID, C_EWON_NAME, C_TAG_ID, C_TAG_NAME, C_DATA_TYPE, C_QUALITY, C_EWON_TAG_ID, C_TIMESTAMP, C_VALUE

def _generate_demo_data() -> pd.DataFrame:
    np.random.seed(42)
    ewons = [
        {"ewon_id": "EW001", "ewon_name": "Machine_Ligne_A"},
        {"ewon_id": "EW002", "ewon_name": "Machine_Ligne_B"},
    ]
    tags = [
        {"tag_id": "T01", "tag_name": "Temperature",  "ewon_tag_id": "EW001_T01", "base": 22.0,  "ewon": "EW001"},
        {"tag_id": "T02", "tag_name": "Pression",     "ewon_tag_id": "EW001_T02", "base": 4.5,   "ewon": "EW001"},
        {"tag_id": "T03", "tag_name": "Humidite",     "ewon_tag_id": "EW001_T03", "base": 55.0,  "ewon": "EW001"},
        {"tag_id": "T04", "tag_name": "Debit",        "ewon_tag_id": "EW002_T04", "base": 120.0, "ewon": "EW002"},
        {"tag_id": "T05", "tag_name": "Vibration",    "ewon_tag_id": "EW002_T05", "base": 0.8,   "ewon": "EW002"},
        {"tag_id": "T06", "tag_name": "Vitesse",      "ewon_tag_id": "EW002_T06", "base": 1450,  "ewon": "EW002"},
    ]
    ewon_map = {e["ewon_id"]: e["ewon_name"] for e in ewons}
    rows = []
    now = datetime.now(timezone.utc)
    for t in tags:
        vals = t["base"] + np.cumsum(np.random.randn(500)) * (t["base"] * 0.02)
        for i in range(500):
            ts = now - timedelta(minutes=5 * (500 - i))
            rows.append({
                C_EWON_ID:     t["ewon"],
                C_EWON_NAME:   ewon_map[t["ewon"]],
                C_TAG_ID:      t["tag_id"],
                C_TAG_NAME:    t["tag_name"],
                C_DATA_TYPE:   "Float",
                C_QUALITY:     "good",
                C_EWON_TAG_ID: t["ewon_tag_id"],
                C_TIMESTAMP:   ts,
                C_VALUE:       round(float(vals[i]), 4),
            })
    return pd.DataFrame(rows)