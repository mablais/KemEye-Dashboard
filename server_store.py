# server_store.py
# Cache mémoire serveur — remplace le transit JSON par le navigateur
# Le DataFrame vit sur le serveur, seul un UUID circule dans dcc.Store

import uuid
import threading
import time
import pandas as pd
from typing import Optional

_store: dict[str, dict] = {}   # {store_id: {"df": DataFrame, "ts": float}}
_lock  = threading.Lock()
_TTL_SECONDS = 3600            # Expiration après 1h d'inactivité


def store_put(df: pd.DataFrame) -> str:
    """Stocke un DataFrame, retourne un identifiant unique."""
    store_id = str(uuid.uuid4())
    with _lock:
        _store[store_id] = {"df": df, "ts": time.time()}
    _cleanup()
    return store_id


def store_get(store_id: str) -> Optional[pd.DataFrame]:
    """Récupère un DataFrame par son identifiant. None si expiré/inexistant."""
    if not store_id:
        return None
    with _lock:
        entry = _store.get(store_id)
        if entry is None:
            return None
        entry["ts"] = time.time()   # Rafraîchir le TTL à chaque accès
        return entry["df"]


def store_delete(store_id: str) -> None:
    with _lock:
        _store.pop(store_id, None)


def _cleanup() -> None:
    """Supprimer les entrées expirées (appelé à chaque store_put)."""
    now = time.time()
    with _lock:
        expired = [k for k, v in _store.items() if now - v["ts"] > _TTL_SECONDS]
        for k in expired:
            del _store[k]
    if expired:
        print(f"🧹 server_store : {len(expired)} entrée(s) expirée(s) supprimées")


def store_stats() -> str:
    with _lock:
        n = len(_store)
        total_rows = sum(len(v["df"]) for v in _store.values())
    return f"ServerStore: {n} entrée(s) · {total_rows:,} lignes en mémoire"
