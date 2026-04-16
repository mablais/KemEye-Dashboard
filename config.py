# config.py
# Constants and configuration for the sensor dashboard

import os
from datetime import datetime, timezone

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

# Charger le fichier .env si présent (avant toute lecture d'env vars)
try:
    from dotenv import load_dotenv as _load_dotenv
    _load_dotenv()
except ImportError:
    pass  # python-dotenv non installé — variables d'env système utilisées

# Azure Table Storage configuration
CONNECTION_STRING = os.getenv("AZURE_STORAGE_CONNECTION_STRING", "")
TABLE_NAME = os.getenv("AZURE_TABLE_NAME", "SensorHistory")

# Column mappings (PascalCase from Azure Table Storage)
C_EWON_ID = "EwonId"
C_EWON_NAME = "EwonName"
C_TAG_ID = "TagId"
C_TAG_NAME = "TagName"
C_DATA_TYPE = "DataType"
C_QUALITY = "Quality"
C_EWON_TAG_ID = "EwonTagId"
C_TIMESTAMP = "RowKey"  # Timestamp is the RowKey
C_VALUE = "ValueFloat"  # Use ValueFloat or ValueInt if needed

ALL_COLS = [C_EWON_ID, C_EWON_NAME, C_TAG_ID, C_TAG_NAME,
            C_DATA_TYPE, C_QUALITY, C_EWON_TAG_ID, C_TIMESTAMP, C_VALUE]

# Default user preferences
DEFAULT_PREFS = {
    "date": None,
    "date_end": None,
    "date_mode": "day",
    "ewon_filter": [],
    "tags": [],
    "y_axis_mode": "independent",
    "chart_type": "lines",
    "resample": "raw",
    "quality": ["good"],
}

# Tag conversions (linear transformations)
# Conversions linéaires (mA → unité physique)
# Les unités des autres tags seront lues depuis Azure une fois la colonne disponible
TAG_CONVERSIONS = {
    "plant_pressure": {
        "slope": 9.0625,   # (145 PSI) / (16 mA)
        "offset": -36.25,  # 0 PSI at 4 mA
        "unit": "PSI",
        "y_min": 0,
        "y_max": 145,
        "fmt": ".1f",
    },
}

# Tag filters (outlier removal)
TAG_FILTERS = {
    "fe2": {"max": 100},
    "fe3": {"max": 100},
    "hcl": {"max": 100},
}

# Tags dont la valeur numérique est en réalité un code ASCII (texte encodé)
# Le hover affichera la valeur décodée plutôt que le nombre brut
TAG_TEXT_ENCODED = {
    "barcode",          # valeur float = code ASCII du caractère courant
}

# Décodage bit par bit pour certains tags
# Format : {nom_tag: [label_bit0, label_bit1, ..., label_bit15]}
TAG_BIT_FIELDS = {
    "system_error_status_1": [
        "Sensor Error",
        "Communication Error",
        "Enclosure High Temp",
        "Enclosure Low Temp",
        "No Host",
        "Invalid Process State",
        "HCl Level Empty",
        "HCl Sensor BO Flag",
        "P_Plant Sensor BO Flag",
        "T_LUT_Plant Sensor BO Flag",
        "Valve Limit Switch Fault",
        "C28 Not Used",
        "T_LUT Sensor BO Flag",
        "T_BLOC S Sensor BO Flag",
        "T_BLOC V Sensor BO Flag",
        "T_Air_Plant Sensor BO Flag",
    ],
}

# Tags avec style de trace renforcé (ligne plus épaisse, points plus gros)
TAG_EMPHASIS = {
    "fe2": {"line_width": 2.5, "marker_size": 7},
    "fe3": {"line_width": 2.5, "marker_size": 7},
    "hcl": {"line_width": 2.5, "marker_size": 7},
}

# UI constants
PALETTE = [
    "#00C8FF", "#FF6B6B", "#4ECDC4", "#FFE66D", "#A78BFA",
    "#F97316", "#22D3EE", "#EC4899", "#84CC16", "#FB923C",
]

DARK = "#0D1117"
SURFACE = "#161B22"
BORDER = "#30363D"
TEXT = "#E6EDF3"
MUTED = "#8B949E"
ACCENT = "#00C8FF"

# Logo (base64 encoded SVG)
LOGO_B64 = "data:image/svg+xml;base64,PHN2ZyB3aWR0aD0iMTIwIiBoZWlnaHQ9IjM2IiB2aWV3Qm94PSIwIDAgMTIwIDM2IiBmaWxsPSJub25lIiB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciPgogIDx0ZXh0IHg9IjQiIHk9IjI2IiBmb250LWZhbWlseT0iQXJpYWwgQmxhY2ssIEFyaWFsLCBzYW5zLXNlcmlmIiBmb250LXNpemU9IjI0IiBmb250LXdlaWdodD0iOTAwIiBmaWxsPSIjMDBDOEZGIiBsZXR0ZXItc3BhY2luZz0iLTEiPktlbUV5ZTwvdGV4dD4KPC9zdmc+"

MAX_SELECTED_TAGS = 5
_MAX_ROWS_PER_TAG = None  # No limit, day is the filter
_INIT_WINDOW_DAYS = 1

# Database file path
_DATA_DIR = os.environ.get("CACHE_DIR", os.path.dirname(os.path.abspath(__file__)))
os.makedirs(_DATA_DIR, exist_ok=True)
_DB_FILE = os.path.join(_DATA_DIR, "sensor_cache.db")
_CACHE_FILE = os.path.join(_DATA_DIR, "tags_cache.json")
_PREFS_FILE = os.path.join(_DATA_DIR, "user_prefs.json")

# Timezone
_now_utc = datetime.now(timezone.utc)