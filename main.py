# main.py
# Point d'entrée principal du sensor dashboard

import os
from database import _load_prefs, cache_stats, _db_init   # _db_init déjà appelé à l'import
from azure_client import get_all_partition_keys, AZURE_AVAILABLE, CONNECTION_STRING, load_azure_data
from demo_data import _generate_demo_data
from config import _INIT_WINDOW_DAYS, _now_utc, ALL_COLS, C_TIMESTAMP, C_EWON_ID, C_TAG_NAME
import pandas as pd
from datetime import timedelta

# ── Préférences ───────────────────────────────────────────────────────────────
_PREFS = _load_prefs()
print(f"⚙  Préférences : tags={len(_PREFS.get('tags', []))}, "
      f"mode={_PREFS.get('y_axis_mode')}, resample={_PREFS.get('resample')}")

# ── Partition keys ────────────────────────────────────────────────────────────
print("⏳ Récupération de la liste des tags…")
ALL_PARTITION_KEYS = get_all_partition_keys(force_refresh=False)
print(f"    {len(ALL_PARTITION_KEYS)} tags → "
      f"{ALL_PARTITION_KEYS[:5]}{'…' if len(ALL_PARTITION_KEYS) > 5 else ''}")

# ── Chargement initial ────────────────────────────────────────────────────────
_init_start = _now_utc - timedelta(days=_INIT_WINDOW_DAYS)
print(f"⏳ Chargement initial ({_INIT_WINDOW_DAYS}j) pour {len(ALL_PARTITION_KEYS)} tags…")

_initial_df = (
    load_azure_data(
        partition_keys=ALL_PARTITION_KEYS,
        start=_init_start,
        end=_now_utc,
    )
    if AZURE_AVAILABLE and CONNECTION_STRING
    else _generate_demo_data()
)
_initial_df[C_TIMESTAMP] = pd.to_datetime(_initial_df[C_TIMESTAMP], utc=True, errors="coerce")
_initial_df = _initial_df.dropna(subset=[C_TIMESTAMP])

if _initial_df.empty:
    print("    ⚠  Aucune donnée — démarrage en mode vide.")
    TIME_MIN = _now_utc - timedelta(days=1)
    TIME_MAX = _now_utc
else:
    TIME_MIN = _initial_df[C_TIMESTAMP].min()
    TIME_MAX = _initial_df[C_TIMESTAMP].max()
    if TIME_MIN == TIME_MAX:
        TIME_MIN = TIME_MAX - timedelta(hours=1)

ALL_LABELS = (
    sorted(_initial_df["_label"].unique().tolist())
    if "_label" in _initial_df.columns else []
)

print(f"✅ {len(_initial_df):,} enregistrements | {len(ALL_LABELS)} séries | {len(ALL_PARTITION_KEYS)} tags")
print(f"    Plage : {TIME_MIN} → {TIME_MAX}")
print(f"    {cache_stats()}")

# ── Vérification d'intégrité du cache au démarrage ───────────────────────────
from database import _db_repair_incomplete_days, db_integrity_report
print("\n🔍 Vérification de l'intégrité du cache…")
print(db_integrity_report())
n_repaired = _db_repair_incomplete_days(min_rows=1)
if n_repaired:
    print(f"⚠   {n_repaired} journée(s) incomplète(s) — seront re-téléchargées au prochain CHARGER")

# ── Résolution des TagNames manquants en arrière-plan ────────────────────────
import threading as _t_labels
from database import _db_get_tag_meta_all, _db_upsert_tag_meta

def _resolve_missing_labels():
    """
    Pour chaque PK sans TagName, interroge Azure TOP 1 pour obtenir le vrai nom.
    Fonctionne indépendamment du mode DÉMO — la connexion Azure est utilisée
    uniquement pour les métadonnées, pas pour les données affichées.
    """
    from database import _resolve_state

    meta       = _db_get_tag_meta_all()
    unresolved = [pk for pk, m in meta.items()
                  if not m.get("tag_name") or not m.get("resolved")]

    if not unresolved:
        print("✅  Tous les labels sont déjà résolus")
        _resolve_state.update({"running": False, "done": True, "resolved": 0, "total": 0})
        return

    print(f"🔍  Résolution de {len(unresolved)} label(s) manquant(s)…")
    _resolve_state.update({"running": True, "done": False,
                            "resolved": 0, "total": len(unresolved)})

    # Essayer Azure si disponible
    _conn_resolve = CONNECTION_STRING
    if AZURE_AVAILABLE and _conn_resolve:
        try:
            from azure.data.tables import TableServiceClient as _TSC
            from config import TABLE_NAME as _TN
            svc   = _TSC.from_connection_string(_conn_resolve)
            table = svc.get_table_client(_TN)
            resolved = 0
            for pk in unresolved:
                try:
                    entities = list(table.query_entities(
                        query_filter=f"PartitionKey eq '{pk}'",
                        select=["TagName", "EwonName"],
                        results_per_page=1,
                    ))[:1]
                    if entities:
                        e         = entities[0]
                        tag_name  = e.get("TagName", "")
                        ewon_name = e.get("EwonName", meta[pk].get("ewon_name", ""))
                        if tag_name:
                            _db_upsert_tag_meta(
                                pk=pk, ewon_name=ewon_name,
                                tag_name=tag_name,
                                label=f"{ewon_name}  ·  {tag_name}",
                                resolved=True)
                            resolved += 1
                            _resolve_state["resolved"] = resolved
                except Exception as ex:
                    print(f"    ⚠  [{pk}] {ex}")
            print(f"✅  {resolved}/{len(unresolved)} labels résolus depuis Azure")
            _resolve_state.update({"running": False, "done": True})
            return
        except Exception as ex:
            print(f"⚠  Connexion Azure échouée pour labels : {ex}")

    # Fallback : générer des labels lisibles depuis le TagId dans la PK
    # Format PK : "EwonName_TagId" → "EwonName · TagId"
    import re as _re
    resolved = 0
    for pk in unresolved:
        m = _re.match(r"^(.+)_(\d+)$", pk)
        if m:
            ewon_name = m.group(1)
            tag_id    = m.group(2)
            # Garder le label existant s'il n'est pas le fallback #ID
            existing = meta[pk].get("label", "")
            if not existing or existing.startswith(f"{ewon_name}  ·  #"):
                _db_upsert_tag_meta(pk=pk, ewon_name=ewon_name,
                                    tag_id=tag_id,
                                    label=f"{ewon_name}  ·  ID:{tag_id}",
                                    resolved=False)
                resolved += 1
    print(f"⚠  Mode démo : {resolved} labels générés depuis les PKs (sans vrai TagName)")
    _resolve_state.update({"running": False, "done": True})

_t_labels.Thread(target=_resolve_missing_labels, daemon=True).start()

# ── App Dash — initialisée APRÈS le chargement ────────────────────────────────
from ui import create_app_layout
from callbacks import register_callbacks

app = create_app_layout()
register_callbacks(app)

# ── Serveur Flask pour gunicorn ───────────────────────────────────────────────
server = app.server

if __name__ == "__main__":
    mode = "AZURE" if CONNECTION_STRING else "DÉMO"
    print(f"\n🚀 Sensor Dashboard — mode {mode}")
    print(f"    Séries disponibles : {len(ALL_LABELS)}")
    print(f"    eWONs              : {_initial_df[C_EWON_ID].nunique() if C_EWON_ID in _initial_df.columns else '?'}")
    print(f"    Plage de données   : {TIME_MIN} → {TIME_MAX}")
    print(f"\n    Ouvrir http://127.0.0.1:8050\n")
    app.run(debug=False, host="0.0.0.0", port=8050)
