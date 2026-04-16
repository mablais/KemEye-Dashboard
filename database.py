# database.py
# SQLite database operations for caching sensor data

import sqlite3
import threading
import json as _json
import os
from datetime import datetime
import pandas as pd
from config import (
    _DB_FILE, _CACHE_FILE, _PREFS_FILE, ALL_COLS,
    C_EWON_ID, C_EWON_NAME, C_TAG_ID, C_TAG_NAME,
    C_EWON_TAG_ID, C_TIMESTAMP, C_VALUE, C_QUALITY,
    C_DATA_TYPE, DEFAULT_PREFS,
)

_DB_LOCK = threading.Lock()

# État partagé de progression — défini ICI pour être importé par azure_client et callbacks
_tag_fetch_state  = {"running": False, "count": 0, "done": False, "total_est": 0}
_resolve_state    = {"running": False, "done": False, "resolved": 0, "total": 0}


def _db_connect() -> sqlite3.Connection:
    """SQLite connection with WAL + generous timeout."""
    conn = sqlite3.connect(_DB_FILE, timeout=30, check_same_thread=False)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA cache_size=-32000")  # 32 MB cache
    conn.row_factory = sqlite3.Row
    return conn


def _db_init() -> None:
    """Create tables if they don't exist."""
    with _DB_LOCK, _db_connect() as conn:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS tag_meta (
                pk          TEXT PRIMARY KEY,
                ewon_name   TEXT,
                tag_id      TEXT,
                tag_name    TEXT,
                label       TEXT,
                resolved    INTEGER DEFAULT 0,
                updated_at  TEXT
            );

            CREATE TABLE IF NOT EXISTS sensor_data (
                pk          TEXT    NOT NULL,
                date_str    TEXT    NOT NULL,
                ts          TEXT    NOT NULL,
                value       REAL,
                quality     TEXT,
                ewon_id     TEXT,
                ewon_name   TEXT,
                tag_id      TEXT,
                tag_name    TEXT,
                data_type   TEXT,
                ewon_tag_id TEXT,
                PRIMARY KEY (pk, ts)
            );
            CREATE INDEX IF NOT EXISTS idx_sensor_date ON sensor_data(date_str, pk);

            CREATE TABLE IF NOT EXISTS day_complete (
                pk          TEXT NOT NULL,
                date_str    TEXT NOT NULL,
                fetched_at  TEXT NOT NULL,
                PRIMARY KEY (pk, date_str)
            );

            CREATE TABLE IF NOT EXISTS kv_store (
                key         TEXT PRIMARY KEY,
                value       TEXT,
                updated_at  TEXT
            );
        """)
    print(f"✅ SQLite initialisé : {_DB_FILE}")


# ── kv_store ──────────────────────────────────────────────────────────────────
def _kv_get(key: str, default=None):
    try:
        with _db_connect() as conn:
            row = conn.execute("SELECT value FROM kv_store WHERE key=?", (key,)).fetchone()
            if row:
                return _json.loads(row["value"])
    except Exception:
        pass
    return default

def _kv_set(key: str, value) -> None:
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with _DB_LOCK, _db_connect() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO kv_store(key,value,updated_at) VALUES(?,?,?)",
            (key, _json.dumps(value, ensure_ascii=False), now)
        )


# ── tag_meta ──────────────────────────────────────────────────────────────────
def _db_get_all_pks() -> list[str]:
    """Return all known PartitionKeys from DB."""
    with _db_connect() as conn:
        rows = conn.execute("SELECT pk FROM tag_meta ORDER BY pk").fetchall()
    return [r["pk"] for r in rows]

def _db_upsert_tag_meta(pk: str, ewon_name: str = "", tag_id: str = "",
                         tag_name: str = "", label: str = "",
                         resolved: bool = False) -> None:
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with _DB_LOCK, _db_connect() as conn:
        conn.execute("""
            INSERT INTO tag_meta(pk, ewon_name, tag_id, tag_name, label, resolved, updated_at)
            VALUES(?,?,?,?,?,?,?)
            ON CONFLICT(pk) DO UPDATE SET
                ewon_name  = COALESCE(NULLIF(excluded.ewon_name,''),  ewon_name),
                tag_id     = COALESCE(NULLIF(excluded.tag_id,''),     tag_id),
                tag_name   = COALESCE(NULLIF(excluded.tag_name,''),   tag_name),
                label      = COALESCE(NULLIF(excluded.label,''),      label),
                resolved   = MAX(resolved, excluded.resolved),
                updated_at = excluded.updated_at
        """, (pk, ewon_name, tag_id, tag_name, label, int(resolved), now))

def _db_get_tag_meta_all() -> dict:
    """Return {pk: {ewon_name, tag_id, tag_name, label, resolved}} for all tags."""
    with _db_connect() as conn:
        rows = conn.execute("SELECT * FROM tag_meta").fetchall()
    return {r["pk"]: dict(r) for r in rows}


# ── sensor_data ───────────────────────────────────────────────────────────────
def _db_is_day_complete(pk: str, date_str: str) -> bool:
    """True if the day has been fully downloaded from Azure."""
    with _db_connect() as conn:
        row = conn.execute(
            "SELECT 1 FROM day_complete WHERE pk=? AND date_str=?", (pk, date_str)
        ).fetchone()
    return row is not None

def _db_mark_day_complete(pk: str, date_str: str) -> None:
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with _DB_LOCK, _db_connect() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO day_complete(pk,date_str,fetched_at) VALUES(?,?,?)",
            (pk, date_str, now)
        )

def _db_invalidate_day(date_str: str) -> None:
    """Force re-download of a day from Azure."""
    with _DB_LOCK, _db_connect() as conn:
        n = conn.execute(
            "DELETE FROM day_complete WHERE date_str=?", (date_str,)
        ).rowcount
    print(f"🗑  DB : {n} marqueur(s) supprimé(s) pour {date_str}")

def _db_save_rows(rows: list[dict], pk: str, date_str: str) -> None:
    """Insert rows into sensor_data (INSERT OR IGNORE for duplicates)."""
    if not rows:
        return
    records = [
        (pk, date_str,
         # Stocker en format ISO standard avec T et Z pour parsing fiable
         (r.get(C_TIMESTAMP).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
          if hasattr(r.get(C_TIMESTAMP, ""), "strftime")
          else str(r.get(C_TIMESTAMP, ""))),
         float(r.get(C_VALUE) or 0),
         str(r.get(C_QUALITY, "")),
         str(r.get(C_EWON_ID, "")),
         str(r.get(C_EWON_NAME, "")),
         str(r.get(C_TAG_ID, "")),
         str(r.get(C_TAG_NAME, "")),
         str(r.get(C_DATA_TYPE, "")),
         str(r.get(C_EWON_TAG_ID, "")),
        ) for r in rows
    ]
    with _DB_LOCK, _db_connect() as conn:
        conn.executemany("""
            INSERT OR IGNORE INTO sensor_data
            (pk,date_str,ts,value,quality,ewon_id,ewon_name,tag_id,tag_name,data_type,ewon_tag_id)
            VALUES(?,?,?,?,?,?,?,?,?,?,?)
        """, records)

def _db_load_day(pk: str, date_str: str) -> pd.DataFrame | None:
    """
    Load data from SQLite for a (pk, date).
    Returns DataFrame if cached, None if not yet downloaded.
    Returns empty DataFrame if day was downloaded but had no data.
    """
    if not _db_is_day_complete(pk, date_str):
        return None
    with _db_connect() as conn:
        rows = conn.execute("""
            SELECT ts        AS RowKey,
                   value     AS ValueFloat,
                   quality   AS Quality,
                   ewon_id   AS EwonId,
                   ewon_name AS EwonName,
                   tag_id    AS TagId,
                   tag_name  AS TagName,
                   data_type AS DataType,
                   ewon_tag_id AS EwonTagId
            FROM sensor_data
            WHERE pk=? AND date_str=?
            ORDER BY ts
        """, (pk, date_str)).fetchall()
    if not rows:
        return pd.DataFrame(columns=ALL_COLS)
    df = pd.DataFrame([dict(r) for r in rows])
    df[C_TIMESTAMP] = pd.to_datetime(df[C_TIMESTAMP], utc=True, errors="coerce")
    return df

def cache_stats() -> str:
    with _db_connect() as conn:
        n_days = conn.execute("SELECT COUNT(*) FROM day_complete").fetchone()[0]
        n_rows = conn.execute("SELECT COUNT(*) FROM sensor_data").fetchone()[0]
        n_tags = conn.execute("SELECT COUNT(*) FROM tag_meta").fetchone()[0]
    return f"SQLite: {n_tags} tags · {n_days} jours en cache · {n_rows:,} pts"


# ── Legacy JSON (migration) ───────────────────────────────────────────────────
def _load_cache() -> list[str] | None:
    if not os.path.exists(_CACHE_FILE):
        return None
    try:
        with open(_CACHE_FILE, "r", encoding="utf-8") as f:
            data = _json.load(f)
        pks = data.get("partition_keys", [])
        print(f"📦 Cache JSON chargé : {len(pks)} tags")
        return pks if pks else None
    except Exception as e:
        print(f"⚠  Cache illisible : {e}")
        return None

def _load_prefs() -> dict:
    """Charge les prefs depuis SQLite, fallback fichier JSON, fallback DEFAULT_PREFS."""
    prefs = _kv_get("user_prefs")
    if prefs:
        return {**DEFAULT_PREFS, **prefs}
    # Fallback fichier JSON legacy
    try:
        if os.path.exists(_PREFS_FILE):
            with open(_PREFS_FILE, "r", encoding="utf-8") as f:
                legacy = _json.load(f)
            _kv_set("user_prefs", legacy)
            print("    📦 Préférences migrées JSON → SQLite")
            return {**DEFAULT_PREFS, **legacy}
    except Exception:
        pass
    return dict(DEFAULT_PREFS)


# Initialiser la DB au chargement du module
_db_init()


# ── Vérification d'intégrité du cache ────────────────────────────────────────
def _db_get_incomplete_days(min_rows: int = 1) -> list[tuple[str, str]]:
    """
    Retourne les (pk, date_str) marqués day_complete mais avec moins de
    min_rows lignes dans sensor_data — indique une journée potentiellement
    corrompue ou partiellement téléchargée.
    Utiliser min_rows=0 pour trouver les journées vides marquées complètes.
    """
    with _db_connect() as conn:
        rows = conn.execute("""
            SELECT dc.pk, dc.date_str, COUNT(sd.ts) as n
            FROM day_complete dc
            LEFT JOIN sensor_data sd
                ON sd.pk = dc.pk AND sd.date_str = dc.date_str
            GROUP BY dc.pk, dc.date_str
            HAVING n < ?
            ORDER BY dc.date_str DESC, dc.pk
        """, (min_rows,)).fetchall()
    return [(r["pk"], r["date_str"]) for r in rows]

def _db_repair_incomplete_days(min_rows: int = 1) -> int:
    """
    Supprime les marqueurs day_complete pour les journées avec moins de
    min_rows lignes — elles seront re-téléchargées au prochain CHARGER.
    Retourne le nombre de marqueurs supprimés.
    """
    incomplete = _db_get_incomplete_days(min_rows)
    if not incomplete:
        print("✅  Aucune journée incomplète détectée")
        return 0
    with _DB_LOCK, _db_connect() as conn:
        for pk, date_str in incomplete:
            conn.execute(
                "DELETE FROM day_complete WHERE pk=? AND date_str=?", (pk, date_str)
            )
    print(f"🔧 {len(incomplete)} marqueur(s) supprimés — "
          f"ces journées seront re-téléchargées depuis Azure")
    for pk, ds in incomplete[:10]:
        print(f"   [{pk}] {ds}")
    if len(incomplete) > 10:
        print(f"   … et {len(incomplete)-10} autres")
    return len(incomplete)

def db_integrity_report() -> str:
    """Rapport complet de l'état du cache SQLite."""
    with _db_connect() as conn:
        n_tags  = conn.execute("SELECT COUNT(*) FROM tag_meta").fetchone()[0]
        n_days  = conn.execute("SELECT COUNT(*) FROM day_complete").fetchone()[0]
        n_rows  = conn.execute("SELECT COUNT(*) FROM sensor_data").fetchone()[0]
        n_empty = conn.execute("""
            SELECT COUNT(*) FROM day_complete dc
            WHERE NOT EXISTS (
                SELECT 1 FROM sensor_data sd
                WHERE sd.pk=dc.pk AND sd.date_str=dc.date_str
            )
        """).fetchone()[0]
        date_range = conn.execute(
            "SELECT MIN(date_str), MAX(date_str) FROM sensor_data"
        ).fetchone()
    report = (
        f"SQLite Integrity Report\n"
        f"  Tags      : {n_tags}\n"
        f"  Jours     : {n_days} marqués complets\n"
        f"  Lignes    : {n_rows:,}\n"
        f"  Vides     : {n_empty} journées sans données\n"
        f"  Plage     : {date_range[0]} → {date_range[1]}"
    )
    return report
