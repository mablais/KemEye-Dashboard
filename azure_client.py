# azure_client.py
# Azure Table Storage client — synchronisation robuste avec SQLite

import re as _re
import os
from datetime import datetime, timedelta, timezone
from typing import List, Dict, Any, Tuple
import pandas as pd
from config import (
    CONNECTION_STRING, TABLE_NAME, ALL_COLS,
    C_EWON_ID, C_EWON_NAME, C_TAG_ID, C_TAG_NAME, C_DATA_TYPE,
    C_QUALITY, C_EWON_TAG_ID, C_TIMESTAMP, C_VALUE, _CACHE_FILE,
)

try:
    from azure.data.tables import TableServiceClient
    AZURE_AVAILABLE = True
except ImportError:
    AZURE_AVAILABLE = False
    print("⚠  azure-data-tables non installé. Mode démo activé.")

from database import _tag_fetch_state, _resolve_state


def _parse_entity(entity) -> dict | None:
    ts_raw = entity.get("RowKey", "")
    if isinstance(ts_raw, datetime):
        ts = ts_raw if ts_raw.tzinfo else ts_raw.replace(tzinfo=timezone.utc)
    else:
        try:
            s = _re.sub(r'(\.\d{6})\d+', r'\1', str(ts_raw).strip())
            ts = datetime.fromisoformat(s.replace("Z", "+00:00"))
        except Exception:
            return None
    return {
        C_EWON_ID:     entity.get(C_EWON_ID, ""),
        C_EWON_NAME:   entity.get(C_EWON_NAME, ""),
        C_TAG_ID:      str(entity.get(C_TAG_ID, "")),
        C_TAG_NAME:    entity.get(C_TAG_NAME, ""),
        C_DATA_TYPE:   entity.get(C_DATA_TYPE, ""),
        C_QUALITY:     entity.get(C_QUALITY, ""),
        C_EWON_TAG_ID: str(entity.get(C_EWON_TAG_ID, "")),
        C_TIMESTAMP:   ts,
        C_VALUE:       float(entity.get(C_VALUE) or entity.get("ValueInt") or 0),
    }


def _query_partition(table, partition_key: str,
                     start: datetime, end: datetime,
                     max_rows: int = None) -> Tuple[List[Dict[str, Any]], bool]:
    """
    Retourne (rows, success).
    success=False si une erreur Azure s'est produite.
    """
    ts_fmt = "%Y-%m-%dT%H:%M:%SZ"
    query = (
        f"PartitionKey eq '{partition_key}' "
        f"and RowKey ge '{start.strftime(ts_fmt)}' "
        f"and RowKey le '{end.strftime(ts_fmt)}'"
    )
    rows = []
    try:
        for entity in table.query_entities(query_filter=query):
            row = _parse_entity(entity)
            if row:
                rows.append(row)
            if max_rows and len(rows) >= max_rows:
                print(f"    ⚠  [{partition_key}] limite {max_rows} pts atteinte")
                break
        return rows, True
    except Exception as e:
        print(f"    ❌ Erreur Azure [{partition_key}] : {e}")
        return rows, False  # rows peut être partiellement rempli


def _fetch_one_day(table, pk: str, date_str: str,
                   max_rows: int = None) -> Tuple[List[Dict], bool]:
    """
    Charge une journée complète pour une PK depuis Azure.
    Retourne (rows, success).
    """
    from database import _db_save_rows, _db_mark_day_complete, _db_upsert_tag_meta

    try:
        day = datetime.strptime(date_str, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    except ValueError:
        return [], False

    t_s = day.replace(hour=0,  minute=0,  second=0,  microsecond=0)
    t_e = day.replace(hour=23, minute=59, second=59, microsecond=999999)

    rows, success = _query_partition(table, pk, t_s, t_e, max_rows)

    if not success:
        # Erreur Azure — ne pas marquer comme complet
        print(f"    ⚠  [{pk}] {date_str} — non marqué (erreur Azure)")
        # Sauvegarder quand même les lignes partiellement récupérées
        if rows:
            _db_save_rows(rows, pk, date_str)
        return rows, False

    # Succès — sauvegarder les données
    _db_save_rows(rows, pk, date_str)

    # Ne PAS marquer today comme complet — les données continuent d'arriver
    # Seuls les jours passés sont définitivement complets
    _today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    if date_str != _today:
        _db_mark_day_complete(pk, date_str)
    else:
        print(f"       [{pk}] {date_str} : {len(rows)} lignes (aujourd'hui — non mis en cache définitif)")

    if rows:
        r0 = rows[0]
        _db_upsert_tag_meta(
            pk        = pk,
            ewon_name = str(r0.get(C_EWON_NAME, "")),
            tag_id    = str(r0.get(C_TAG_ID, "")),
            tag_name  = str(r0.get(C_TAG_NAME, "")),
            label     = f"{r0.get(C_EWON_NAME, '')}  ·  {r0.get(C_TAG_NAME, '')}",
            resolved  = True,
        )
        print(f"       [{pk}] {date_str} : {len(rows)} lignes ✅")
    else:
        print(f"       [{pk}] {date_str} : 0 lignes (journée vide) ✅")

    return rows, True


def load_azure_data(partition_keys: List[str] | None = None,
                    start: datetime | None = None,
                    end: datetime | None = None,
                    max_rows_per_partition: int = None) -> pd.DataFrame:
    """
    Charge les données — SQLite d'abord, Azure pour les jours manquants.

    Robustesse :
    - Une erreur Azure sur une PK ne bloque pas les autres
    - day_complete n'est marqué QUE si Azure répond avec succès
    - Les jours légitimement vides sont marqués complets (évite les retries)
    - Les journées partielles (erreur) seront retentées au prochain chargement
    """
    from database import (
        _db_load_day, _db_is_day_complete, cache_stats,
    )

    if not partition_keys:
        return pd.DataFrame(columns=ALL_COLS)

    # Recharger CONNECTION_STRING à chaque appel — peut avoir changé
    # si le .env a été modifié ou si load_dotenv() n'était pas encore appelé
    _conn = os.environ.get("AZURE_STORAGE_CONNECTION_STRING", "") or CONNECTION_STRING
    if not _conn:
        # Vraiment pas de connexion — retourner vide sans marquer le cache
        print("    ⚠  AZURE_STORAGE_CONNECTION_STRING non défini — aucune donnée chargée")
        print("    💡 Vérifiez votre fichier .env")
        return pd.DataFrame(columns=ALL_COLS)

    _start = start or (datetime.now(timezone.utc) - timedelta(days=1))
    _end   = end   or datetime.now(timezone.utc)

    # Générer toutes les dates de la plage
    today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    dates = [
        d.strftime("%Y-%m-%d")
        for d in pd.date_range(_start.date(), _end.date(), freq="D")
    ]

    # Invalider le cache pour TODAY — les données continuent d'arriver
    # Les jours passés restent en cache (immuables)
    from database import _db_invalidate_day
    if today_str in dates:
        _db_invalidate_day(today_str)
        print(f"    🔄 Aujourd'hui ({today_str}) invalidé — re-téléchargement frais")

    all_dfs      = []
    cached_count = 0
    azure_count  = 0
    error_count  = 0

    azure_table = None  # connexion lazy

    for date_str in dates:
        for pk in partition_keys:
            # ── Cache SQLite ──────────────────────────────────────────────────
            df_cached = _db_load_day(pk, date_str)
            if df_cached is not None:
                cached_count += 1
                if not df_cached.empty:
                    all_dfs.append(df_cached)
                continue

            # ── Télécharger depuis Azure ──────────────────────────────────────
            if not AZURE_AVAILABLE or not CONNECTION_STRING:
                # Pas de connexion Azure — on ne peut rien faire pour cette PK
                # Ne pas marquer day_complete pour permettre un retry quand
                # la connexion sera disponible
                continue

            # Connexion lazy (une seule fois)
            if azure_table is None:
                try:
                    service = TableServiceClient.from_connection_string(_conn)
                    azure_table = service.get_table_client(TABLE_NAME)
                    print(f"    🔌 Connexion Azure établie")
                except Exception as e:
                    print(f"    ❌ Impossible de se connecter à Azure : {e}")
                    error_count += len(partition_keys) * len(dates)
                    break

            rows, success = _fetch_one_day(azure_table, pk, date_str, max_rows_per_partition)
            if success:
                azure_count += 1
                if rows:
                    df_pk = pd.DataFrame(rows)
                    df_pk[C_TIMESTAMP] = pd.to_datetime(df_pk[C_TIMESTAMP], utc=True, errors="coerce")
                    all_dfs.append(df_pk)
            else:
                error_count += 1

    # Résumé
    total = cached_count + azure_count + error_count
    print(f"    📊 {total} combinaisons (pk×jour) : "
          f"💾 {cached_count} cache · 🌐 {azure_count} Azure · ❌ {error_count} erreurs")
    print(f"    {cache_stats()}")

    if not all_dfs:
        return pd.DataFrame(columns=ALL_COLS)
    return pd.concat(all_dfs, ignore_index=True)


def _pk_to_meta(pk: str) -> Dict[str, Any]:
    import re as _re2
    m = _re2.match(r"^(.+)_(\d+)$", pk)
    if m:
        return {"ewon_name": m.group(1), "tag_id": m.group(2), "_pk": pk,
                "label": f"{m.group(1)}  ·  #{m.group(2)}", "resolved": False}
    return {"ewon_name": pk, "tag_id": "", "_pk": pk, "label": pk, "resolved": False}


def _fetch_partition_keys_from_azure() -> List[str]:
    """
    Récupère les PartitionKeys — stratégie à deux vitesses :
    1. Scan 48h (rapide) — fusionne avec le cache SQLite existant
    2. Full scan uniquement si aucun cache (premier démarrage)
    """
    from database import _db_get_all_pks

    prev_pks   = set(_db_get_all_pks())
    prev_total = len(prev_pks)
    _tag_fetch_state.update({"running": True, "count": 0, "done": False, "total_est": prev_total})

    _conn_fetch = os.environ.get("AZURE_STORAGE_CONNECTION_STRING", "") or CONNECTION_STRING
    if not AZURE_AVAILABLE or not _conn_fetch:
        _tag_fetch_state.update({"running": False, "count": 0, "done": True, "total_est": 0})
        return []

    try:
        service = TableServiceClient.from_connection_string(_conn_fetch)
        table   = service.get_table_client(TABLE_NAME)
    except Exception as e:
        print(f"    ❌ Connexion Azure impossible : {e}")
        _tag_fetch_state.update({"running": False, "done": True, "total_est": prev_total})
        return sorted(prev_pks)

    ts_fmt     = "%Y-%m-%dT%H:%M:%SZ"
    now_utc    = datetime.now(timezone.utc)
    cutoff_48h = (now_utc - timedelta(hours=48)).strftime(ts_fmt)
    cutoff_now = now_utc.strftime(ts_fmt)

    print(f"    ⚡ Phase 1 : scan 48h ({cutoff_48h[:10]} → aujourd'hui)…")
    pks_recent = set()
    try:
        for entity in table.query_entities(
            query_filter=f"RowKey ge '{cutoff_48h}' and RowKey le '{cutoff_now}'",
            select=["PartitionKey"],
        ):
            pks_recent.add(entity["PartitionKey"])
            _tag_fetch_state["count"] = len(pks_recent | prev_pks)
    except Exception as e:
        print(f"    ⚠  Phase 1 échouée : {e}")

    pks_merged = pks_recent | prev_pks
    new_tags   = pks_recent - prev_pks
    print(f"    ✅ Phase 1 : {len(pks_recent)} récentes, {len(pks_merged)} total")

    if not prev_pks:
        print("    🔍 Phase 2 : full scan (premier démarrage)…")
        try:
            pks_full = set()
            for entity in table.list_entities(select=["PartitionKey"]):
                pks_full.add(entity["PartitionKey"])
                _tag_fetch_state["count"] = len(pks_full)
            pks_merged = pks_full
            print(f"    ✅ Phase 2 : {len(pks_merged)} PKs distinctes")
        except Exception as e:
            print(f"    ⚠  Phase 2 échouée : {e}")
    elif new_tags:
        print(f"    🆕 {len(new_tags)} nouveau(x) tag(s) : {sorted(new_tags)[:5]}")
    else:
        print("    ⏭  Aucun nouveau tag — cache réutilisé")

    result = sorted(pks_merged)
    _tag_fetch_state.update({"running": False, "count": len(result),
                              "done": True, "total_est": len(result)})
    return result


def get_all_partition_keys(force_refresh: bool = False) -> List[str]:
    from database import _db_get_all_pks, _db_upsert_tag_meta, _load_cache

    if not force_refresh:
        # 1. SQLite
        db_pks = _db_get_all_pks()
        if db_pks:
            print(f"    💾 SQLite : {len(db_pks)} PKs chargées")
            return db_pks
        # 2. JSON legacy
        cached = _load_cache()
        if cached:
            print(f"    📦 JSON legacy : {len(cached)} PKs — migration SQLite…")
            for pk in cached:
                meta = _pk_to_meta(pk)
                _db_upsert_tag_meta(pk=pk, ewon_name=meta["ewon_name"],
                                    tag_id=meta["tag_id"], label=meta["label"])
            return cached
        # 3. DB et cache vides → forcer Azure automatiquement
        print("    ⚠  DB vide — premier démarrage, interrogation Azure…")

    print("    🔍 Requête Azure pour la liste des tags…")
    pks = _fetch_partition_keys_from_azure()
    for pk in pks:
        meta = _pk_to_meta(pk)
        _db_upsert_tag_meta(pk=pk, ewon_name=meta["ewon_name"],
                            tag_id=meta["tag_id"], label=meta["label"])
    return pks
