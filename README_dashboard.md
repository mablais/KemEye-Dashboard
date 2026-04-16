# KemEye Sensor Dashboard

Interface web de visualisation des données de capteurs eWON stockées dans Azure Table Storage.

---

## Prérequis

- **Python 3.12+** recommandé (3.9+ minimum pour `zoneinfo`)
- Compte Azure Storage avec une table de données de capteurs
- Optionnel : Docker pour le déploiement en production

---

## Installation

```bash
pip install -r requirements.txt
```

---

## Configuration

Créez un fichier `.env` dans le répertoire du projet :

```env
AZURE_STORAGE_CONNECTION_STRING=DefaultEndpointsProtocol=https;AccountName=VOTRE_COMPTE;AccountKey=VOTRE_CLÉ;EndpointSuffix=core.windows.net
AZURE_TABLE_NAME=SensorHistory
```

> Sans fichier `.env`, l'application démarre en **mode démo** avec des données générées localement.

---

## Lancement

```bash
python main.py
```

Ouvrez **http://127.0.0.1:8050** dans votre navigateur.

---

## Structure du projet

| Fichier | Rôle |
|---|---|
| `main.py` | Point d'entrée — chargement initial, résolution des labels |
| `config.py` | Constantes, colonnes Azure, palette, conversions |
| `ui.py` | Layout Dash — sidebar, graphique, barre de stats |
| `callbacks.py` | Callbacks Dash — chargement, graphique, slider, préférences |
| `azure_client.py` | Requêtes Azure Table Storage, scan des PartitionKeys |
| `database.py` | Cache SQLite local — données et métadonnées |
| `server_store.py` | Cache mémoire serveur (évite le transit JSON navigateur) |
| `demo_data.py` | Génération de données de démonstration |

---

## Structure de la table Azure

| Colonne | Type | Description |
|---|---|---|
| `PartitionKey` | string | Clé de partition Azure — identifie un tag unique |
| `RowKey` | string | Timestamp ISO 8601 UTC — utilisé comme clé de tri |
| `EwonId` | string | Identifiant de l'eWON |
| `EwonName` | string | Nom lisible de l'eWON |
| `TagId` | string | Identifiant du tag |
| `TagName` | string | Nom du tag (affiché dans l'UI) |
| `DataType` | string | Type de donnée (`Float`, `Int`…) |
| `Quality` | string | Qualité du signal (`good` / `bad` / `uncertain`) |
| `EwonTagId` | string | Identifiant composite eWON + tag |
| `ValueFloat` | float | Valeur numérique (float) |
| `ValueInt` | int | Valeur numérique (int) — fallback si ValueFloat absent |

> **Note :** Le `RowKey` contient le timestamp — les requêtes exploitent cet index pour filtrer par plage temporelle sans full scan.

---

## Cache local SQLite

Le fichier `sensor_cache.db` est créé automatiquement dans le répertoire du projet. Il contient :

| Table | Contenu |
|---|---|
| `tag_meta` | Métadonnées des tags (PK, EwonName, TagName, label résolu) |
| `sensor_data` | Données historiques téléchargées depuis Azure |
| `day_complete` | Marqueurs de journées complètement téléchargées |
| `kv_store` | Préférences utilisateur et autres clés/valeurs |

**Comportement du cache :**
- Les journées passées sont téléchargées une seule fois et conservées indéfiniment
- La journée courante est toujours re-téléchargée depuis Azure (données en temps réel)
- En cas d'erreur Azure, la journée n'est pas marquée complète → retentée au prochain chargement

**Supprimer le cache :**
```bash
rm sensor_cache.db
```
L'application reconstruira le cache depuis Azure au prochain démarrage.

---

## Fonctionnalités

### Sélection de données
- **Filtre eWON** — Dropdown multi-sélection pour filtrer par machine
- **Checklist de capteurs** — Labels `EwonName · TagName`, maximum 5 tags simultanés
- **Plage de dates** — Sélection début/fin avec raccourcis 1J / 7J / 14J / 30J / 90J
- **Filtre qualité** — Inclure/exclure les points `good`, `bad`, `uncertain`

### Visualisation
- **Axe Y** — Indépendant par tag, normalisé [0–1], ou valeurs brutes partagées
- **Slider temporel** — Zoom sur une plage horaire + boutons 1H / 2H / 4H / 8H / Tout
- **Agrégation / Box plot** — Brut, 1min, 5min, 15min, 1h (diagramme en boîte)
- **Rendu** — Ligne, ligne + points, points seuls
- **Hover** — Affiche tag, eWON, valeur avec unité
- **Barre de stats** — Valeur actuelle, min, max, nombre de points par tag
- **Export PNG** — Via la barre d'outils Plotly

### Interface
- **Thème système** — Suit automatiquement le mode clair/sombre de l'OS
- **Fuseau horaire** — Affichage en heure locale (America/Montreal — EST/EDT)
- **Persistance** — Les préférences (tags, dates, mode) sont sauvegardées entre sessions
- **MAJ tags** — Scan Azure en arrière-plan avec barre de progression

---

## Conversions configurées

Définies dans `config.py` → `TAG_CONVERSIONS` :

| Tag | Conversion | Unité |
|---|---|---|
| `plant_pressure` | mA → PSI (9.0625×mA − 36.25) | PSI |

Pour ajouter une conversion :
```python
TAG_CONVERSIONS["nom_du_tag"] = {
    "slope": 1.0, "offset": 0.0,
    "unit": "°C", "fmt": ".1f",
}
```

---

## Déploiement en production (Azure Container Apps)

```bash
# Build et push de l'image Docker
az acr build --registry MON_REGISTRY --image sensor-dashboard:latest .

# Mettre à jour le container
az containerapp update --name sensor-dashboard \
  --resource-group MON_RG \
  --image MON_REGISTRY.azurecr.io/sensor-dashboard:latest
```

> ⚠️ Utiliser `--workers 1` avec gunicorn — l'état partagé (server store, cache SQLite) n'est pas compatible avec plusieurs workers.

---

## Variables d'environnement

| Variable | Obligatoire | Description |
|---|---|---|
| `AZURE_STORAGE_CONNECTION_STRING` | Oui (prod) | Chaîne de connexion Azure Storage |
| `AZURE_TABLE_NAME` | Non | Nom de la table (défaut : `SensorHistory`) |
| `CACHE_DIR` | Non | Répertoire pour `sensor_cache.db` (défaut : répertoire du script) |
