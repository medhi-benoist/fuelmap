"""
Préparation des données pour l'application FuelMap.

Ce fichier ne contient aucun code Streamlit : seulement des fonctions « pures »
(on leur donne des données, elles renvoient un résultat). Avantage : on peut les
tester facilement avec pytest, sans lancer l'application.
"""

from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

# Dossier data/ du dépôt. __file__ est ce fichier (app/donnees.py) :
# .parent = app/, .parent.parent = la racine du dépôt.
DOSSIER_DATA = Path(__file__).resolve().parent.parent / "data"

# Fuseau horaire utilisé pour tout afficher à l'heure de Paris.
FUSEAU = "Europe/Paris"

# Noms lisibles des carburants (clé = nom stocké dans les fichiers).
NOMS_CARBURANTS = {
    "gazole": "Gazole",
    "sp95": "SP95",
    "sp98": "SP98",
    "e10": "SP95-E10",
    "e85": "E85 (superéthanol)",
    "gplc": "GPL",
}

# Au-delà de ce nombre de jours sans mise à jour, on considère un prix comme périmé.
# Raison : quand une station arrête de vendre un carburant, son dernier prix reste
# dans notre historique. Sans ce filtre, un vieux prix très bas pourrait finir
# dans le top 5 alors qu'il n'existe plus.
AGE_MAX_JOURS = 30

# Hypothèses par défaut du « vrai coût » (modifiables dans l'application).
LITRES_PLEIN_DEFAUT = 40        # un plein « moyen » : réservoir pas complètement vide
CONSO_DEFAUT = 6.5              # consommation en litres pour 100 km, ordre de grandeur d'une voiture récente


def lire_prix_actuels(dossier: Path = DOSSIER_DATA) -> pd.DataFrame:
    """Renvoie le prix en vigueur de chaque couple (station, carburant), avec les infos de la station."""
    # Les fichiers de prix ne contiennent que les CHANGEMENTS. Le prix actuel d'un couple
    # (station, carburant) est donc la ligne la plus récente de tout l'historique.
    motif_prix = (dossier / "prix" / "*" / "*" / "*.parquet").as_posix()
    fichier_stations = (dossier / "stations.parquet").as_posix()

    requete = f"""
        WITH derniers_prix AS (
            SELECT station_id, carburant, prix, maj, releve
            FROM read_parquet('{motif_prix}')
            -- QUALIFY filtre après le calcul de la fenêtre : pour chaque couple
            -- (station, carburant), on numérote les lignes de la plus récente (1)
            -- à la plus ancienne, et on ne garde que la n°1.
            QUALIFY row_number() OVER (
                PARTITION BY station_id, carburant
                ORDER BY releve DESC, maj DESC
            ) = 1
        )
        SELECT p.station_id, p.carburant, p.prix, p.maj, p.releve,
               s.latitude, s.longitude, s.cp, s.ville, s.adresse,
               s.autoroute, s.automate_24_24, s.horaires
        FROM derniers_prix AS p
        -- Jointure : on colle l'adresse et les coordonnées de la station à chaque prix.
        JOIN read_parquet('{fichier_stations}') AS s USING (station_id)
        -- Une station sans coordonnées ne peut pas être placée sur la carte.
        WHERE s.latitude IS NOT NULL AND s.longitude IS NOT NULL
    """
    df = duckdb.sql(requete).df()

    # DuckDB renvoie les dates dans le fuseau de la machine : on les remet à l'heure de Paris.
    df["maj"] = df["maj"].dt.tz_convert(FUSEAU)
    df["releve"] = df["releve"].dt.tz_convert(FUSEAU)
    return df


def garder_prix_recents(df: pd.DataFrame, maintenant: pd.Timestamp, age_max_jours: int = AGE_MAX_JOURS) -> pd.DataFrame:
    """Retire les prix qui n'ont pas été mis à jour depuis plus de age_max_jours jours."""
    limite = maintenant - pd.Timedelta(days=age_max_jours)   # date la plus ancienne acceptée
    return df[df["maj"] >= limite]


def distance_km(lat1, lon1, lat2, lon2):
    """Distance « à vol d'oiseau » en km entre deux points GPS (formule de haversine).

    Fonctionne aussi avec des colonnes entières (tableaux numpy / pandas) : un seul
    calcul pour les 10 000 stations d'un coup, sans boucle.
    """
    rayon_terre = 6371.0                                     # rayon moyen de la Terre, en km
    # Les fonctions trigonométriques travaillent en radians, pas en degrés.
    lat1, lon1, lat2, lon2 = map(np.radians, (lat1, lon1, lat2, lon2))
    dlat = lat2 - lat1                                       # écart de latitude
    dlon = lon2 - lon1                                       # écart de longitude
    a = np.sin(dlat / 2) ** 2 + np.cos(lat1) * np.cos(lat2) * np.sin(dlon / 2) ** 2
    return 2 * rayon_terre * np.arcsin(np.sqrt(a))


def couleurs_prix(prix: pd.Series) -> list[list[int]]:
    """Donne une couleur [rouge, vert, bleu] à chaque prix : vert = pas cher, rouge = cher.

    Les bornes sont les 5e et 95e percentiles des prix affichés (et non le min et le max) :
    ainsi, une seule station hors norme n'écrase pas toutes les autres couleurs.
    """
    if prix.empty:
        return []
    bas, haut = prix.quantile(0.05), prix.quantile(0.95)
    if haut <= bas:                                          # tous les prix (presque) égaux
        t = np.zeros(len(prix))
    else:
        # t vaut 0 pour le prix « bas », 1 pour le prix « haut », borné entre 0 et 1.
        t = ((prix - bas) / (haut - bas)).clip(0, 1).to_numpy()

    # Trois couleurs repères : vert, jaune, rouge. np.interp mélange les couleurs
    # repères voisines selon t (par exemple t = 0,25 → entre vert et jaune).
    reperes = [0.0, 0.5, 1.0]
    rouge = np.interp(t, reperes, [26, 254, 215])
    vert = np.interp(t, reperes, [150, 224, 48])
    bleu = np.interp(t, reperes, [65, 139, 39])
    return np.stack([rouge, vert, bleu], axis=1).round().astype(int).tolist()


def texte_anciennete(maj: pd.Timestamp, maintenant: pd.Timestamp) -> str:
    """Transforme une date en texte lisible : « il y a 3 h », « il y a 2 j »."""
    secondes = (maintenant - maj).total_seconds()
    if secondes < 3600:                                      # moins d'une heure
        return f"il y a {max(int(secondes // 60), 1)} min"
    if secondes < 86400:                                     # moins d'un jour
        return f"il y a {int(secondes // 3600)} h"
    return f"il y a {int(secondes // 86400)} j"


def litres_detour(distance_km, conso_l_100km: float):
    """Litres brûlés pour faire l'aller-retour jusqu'à la station.

    On part du lieu choisi, on va à la station, puis on revient : la distance
    parcourue est donc 2 × distance. La consommation est donnée en litres pour 100 km.
    """
    return 2 * distance_km * conso_l_100km / 100


def vrai_cout(prix, distance_km, litres_plein: float, conso_l_100km: float):
    """Coût total d'un plein dans une station, détour compris (en euros).

    vrai coût = prix au litre × (litres du plein + litres brûlés pour le détour)

    On paie le carburant du détour au prix de la station visitée : c'est une
    simplification honnête (le carburant brûlé à l'aller vient du réservoir, et
    on le remplace en faisant le plein là-bas).
    Fonctionne avec des nombres seuls ou avec des colonnes entières.
    """
    return prix * (litres_plein + litres_detour(distance_km, conso_l_100km))
