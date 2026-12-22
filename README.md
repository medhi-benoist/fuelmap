# FuelMap

Suivi des prix des carburants en France en quasi temps réel.

Projet de portfolio : une collecte automatique toutes les heures, un historique qui s'accumule, et une application Streamlit avec une carte des stations les moins chères.

## Comment ça marche

1. **Collecte** : toutes les heures, GitHub Actions lance [`collecte.py`](collecte.py) (voir [le workflow](.github/workflows/collecte.yml)).
2. Le script télécharge le flux officiel, garde **seulement les prix qui ont changé** depuis le passage précédent (environ 2 % par heure) et les ajoute au fichier du jour.
3. Les données sont enregistrées dans le dépôt :

```
data/
├── stations.parquet                 # une ligne par station : adresse, coordonnées, horaires, services (mis à jour une fois par jour)
├── stations_maj.txt                 # date de la dernière mise à jour des stations
└── prix/
    └── 2026/
        └── 12/
            └── 2026-12-03.parquet   # changements de prix du jour
```

Colonnes des fichiers de prix :

| Colonne | Contenu |
|---|---|
| `releve` | heure de notre collecte (heure de Paris) |
| `station_id` | identifiant de la station (lien avec `stations.parquet`) |
| `carburant` | `gazole`, `sp95`, `sp98`, `e10`, `e85` ou `gplc` |
| `prix` | prix au litre, en euros |
| `maj` | heure à laquelle la station a mis à jour ce prix (heure de Paris) |

Le premier fichier contient la photo complète de départ, les suivants seulement les changements. Pour retrouver le prix en vigueur à un instant donné, on prend la dernière ligne connue de chaque couple station / carburant.

## Lire les données

Avec DuckDB, tous les fichiers se lisent comme une seule table :

```python
import duckdb
duckdb.sql("""
    SELECT carburant, round(avg(prix), 3) AS prix_moyen
    FROM read_parquet('data/prix/*/*/*.parquet')
    GROUP BY carburant
""").show()
```

## Application Streamlit

La page principale ([`app/streamlit_app.py`](app/streamlit_app.py)) montre, pour le carburant choisi :
- le top 5 des stations : sur toute la France, classées par prix au litre ; autour d'une adresse ou d'une commune (rayon de 2 à 50 km), classées par **vrai coût** : prix × (litres du plein + litres brûlés pour l'aller-retour), avec des réglages à remplir directement sur la page (40 L, 6,5 L/100 km et 1 € de gain minimum pour un détour par défaut). La station la plus proche est toujours affichée pour comparer ;
- une phrase de conseil qui dit où aller faire le plein ;
- une carte de toutes les stations (fond avec les noms de rues), colorées du vert (pas cher) au rouge (cher).

Le lieu de départ se tape librement (commune ou adresse complète) : il est trouvé par le [service de géocodage de la Géoplateforme](https://geoservices.ign.fr/documentation/services/services-geoplateforme/geocodage) (IGN, Base Adresse Nationale), gratuit et sans clé. S'il ne répond pas, l'appli cherche parmi les villes qui ont une station.

Le prix actuel d'une station est la dernière ligne connue de son historique. Les prix non mis à jour depuis plus de 30 jours sont masqués (station qui ne vend plus ce carburant, par exemple).

```bash
pip install -r app/requirements.txt
streamlit run app/streamlit_app.py      # à lancer depuis la racine du dépôt
```

## Lancer la collecte en local

```bash
pip install -r requirements.txt
python -m pytest              # tests sur un petit extrait réel du flux
python collecte.py --essai    # télécharge et analyse, sans rien écrire
python collecte.py            # vraie collecte dans data/
```

## Source des données

Données : **Ministère de l'Économie, des Finances et de la Souveraineté industrielle et numérique**, site [prix-carburants.gouv.fr](https://www.prix-carburants.gouv.fr/rubrique/opendata/), flux instantané `https://donnees.roulez-eco.fr/opendata/instantane` (mis à jour toutes les 10 minutes).
Réutilisées sous la [Licence Ouverte / Open Licence version 2.0](https://www.etalab.gouv.fr/licence-ouverte-open-licence/) (Etalab). Fiche sur [data.gouv.fr](https://www.data.gouv.fr/datasets/6407d088d4e23dc662022e2c).

Les prix sont déclarés par les stations elles-mêmes : ils peuvent parfois différer du prix affiché sur place.

## Licence du code

MIT, voir [LICENSE](LICENSE).
