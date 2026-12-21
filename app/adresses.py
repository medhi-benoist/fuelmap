"""
Recherche d'adresses et de communes avec le service de géocodage public de l'IGN.

Service : Géoplateforme, https://data.geopf.fr/geocodage/search
(successeur de l'API Adresse api-adresse.data.gouv.fr, transférée à l'IGN en 2025).
- Gratuit, sans clé, limité à 50 requêtes par seconde par adresse IP.
- Couvre toutes les communes et adresses de la Base Adresse Nationale (BAN).
- Réponse au format GeoJSON : une liste de « features », chacune avec
  geometry.coordinates = [longitude, latitude] et des propriétés (label, type, city…).
  Format vérifié sur de vraies réponses le 09/12/2026.

On n'enregistre rien : le texte tapé est envoyé au service public, le résultat sert
seulement à placer le point de départ sur la carte.
"""

import pandas as pd
import requests

URL_GEOCODAGE = "https://data.geopf.fr/geocodage/search"

# Traduction des types de résultat renvoyés par le service.
TYPES_LISIBLES = {
    "housenumber": "adresse",
    "street": "rue",
    "locality": "lieu-dit",
    "municipality": "commune",
}


def lire_reponse(reponse_json: dict) -> pd.DataFrame:
    """Transforme la réponse GeoJSON du service en tableau simple (une ligne par résultat)."""
    lignes = []
    for feature in reponse_json.get("features", []):
        longitude, latitude = feature["geometry"]["coordinates"]   # attention : longitude d'abord
        proprietes = feature["properties"]
        lignes.append({
            "libelle": proprietes.get("label", ""),                 # ex. "Rennes" ou "21 Rue du Bignon 35135 Chantepie"
            "type": TYPES_LISIBLES.get(proprietes.get("type"), proprietes.get("type", "")),
            "code_postal": proprietes.get("postcode", ""),
            "latitude": latitude,
            "longitude": longitude,
        })
    return pd.DataFrame(lignes, columns=["libelle", "type", "code_postal", "latitude", "longitude"])


def chercher_adresses(texte: str, nombre: int = 5, delai_s: float = 5) -> pd.DataFrame:
    """Envoie le texte au service de géocodage et renvoie les meilleurs résultats.

    Lève une exception si le service ne répond pas (l'application prévoit alors un plan B).
    """
    reponse = requests.get(
        URL_GEOCODAGE,
        params={"q": texte, "limit": nombre},                      # requests encode le texte dans l'URL
        timeout=delai_s,                                           # on n'attend pas plus de 5 s
    )
    reponse.raise_for_status()                                     # erreur si le code HTTP n'est pas 200
    return lire_reponse(reponse.json())
