"""
Diagnostic Azure Table Storage
================================
Lancez ce script pour inspecter le contenu exact de votre table.

    python diagnose_azure.py
"""

import os
from dotenv import load_dotenv

load_dotenv()

CONNECTION_STRING = os.getenv("AZURE_STORAGE_CONNECTION_STRING", "")
TABLE_NAME        = os.getenv("AZURE_TABLE_NAME", "SensorHistory")

if not CONNECTION_STRING:
    print("❌  AZURE_STORAGE_CONNECTION_STRING manquant dans le .env")
    exit(1)

print(f"🔍  Connexion à la table : {TABLE_NAME}\n")

try:
    from azure.data.tables import TableServiceClient
except ImportError:
    print("❌  azure-data-tables non installé : pip install azure-data-tables")
    exit(1)

try:
    service = TableServiceClient.from_connection_string(CONNECTION_STRING)
    table   = service.get_table_client(TABLE_NAME)

    # ── 1. Lister toutes les tables disponibles ──────────────────────────────
    print("📋  Tables disponibles dans ce Storage Account :")
    for t in service.list_tables():
        marker = " ◄ (celle configurée)" if t.name == TABLE_NAME else ""
        print(f"    - {t.name}{marker}")
    print()

    # ── 2. Lire les 5 premières entités brutes ───────────────────────────────
    print("📦  5 premières entités brutes :")
    count = 0
    for entity in table.list_entities():
        print(f"\n  Entité #{count + 1}")
        for key, val in entity.items():
            print(f"    {key:20s} = {repr(val)[:80]}")
        count += 1
        if count >= 5:
            break

    if count == 0:
        print("  ⚠  La table est VIDE — aucune entité trouvée.")
    else:
        print(f"\n✅  {count} entité(s) affichée(s).")

    # ── 3. Compter le total ──────────────────────────────────────────────────
    print("\n🔢  Comptage total (peut prendre quelques secondes)…")
    total = sum(1 for _ in table.list_entities(select=["PartitionKey"]))
    print(f"    Total d'entités dans la table : {total}")

except Exception as e:
    print(f"\n❌  Erreur : {e}")
