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

import unicodedata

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
        libelle = proprietes.get("label", "")                       # ex. "Rennes" ou "21 Rue du Bignon 35135 Chantepie"
        if proprietes.get("type") == "municipality" and proprietes.get("postcode"):
            # Pour une commune, le service ne donne que le nom : on ajoute le code postal
            # pour distinguer les homonymes (ex. plusieurs communes « Saint-Aubin »).
            libelle = f"{libelle} {proprietes['postcode']}"
        lignes.append({
            "libelle": libelle,
            "type": TYPES_LISIBLES.get(proprietes.get("type"), proprietes.get("type", "")),
            "code_postal": proprietes.get("postcode", ""),
            "latitude": latitude,
            "longitude": longitude,
        })
    return pd.DataFrame(lignes, columns=["libelle", "type", "code_postal", "latitude", "longitude"])


def simplifier(texte: str) -> str:
    """Met un nom sous une forme comparable : minuscules, sans accents, sans tirets ni chiffres.

    Ex. "Saint-Thual" et "saint thual 35190" deviennent tous les deux "saint thual".
    """
    texte = unicodedata.normalize("NFD", texte.lower())            # "é" devient "e" + un accent séparé
    texte = "".join(c for c in texte if not unicodedata.combining(c))   # on retire les accents séparés
    texte = "".join(c if c.isalpha() else " " for c in texte)      # tirets, apostrophes, chiffres -> espaces
    return " ".join(texte.split())                                 # un seul espace entre les mots


def communes_en_tete(texte: str, communes: pd.DataFrame, autres: pd.DataFrame) -> pd.DataFrame:
    """Range les résultats : d'abord les communes qui portent exactement le nom tapé, puis le reste.

    Pourquoi : pour « Chantepie », le service classe 5 rues « Chantepie » (Vallet, Le Pallet…)
    devant la commune près de Rennes, qui n'apparaît même pas dans ses 5 premiers résultats
    (vérifié le 21/12/2026). Quelqu'un qui tape seulement un nom de ville cherche la ville.
    """
    nom_tape = simplifier(texte)
    # Communes dont le nom (sans le code postal ajouté) est exactement le texte tapé.
    meme_nom = communes[communes["libelle"].map(simplifier) == nom_tape]
    resultat = pd.concat([meme_nom, autres], ignore_index=True)
    # Une même commune peut venir des deux recherches : on la garde une seule fois.
    return resultat.drop_duplicates(["libelle", "type"]).reset_index(drop=True)


def interroger_service(params: dict, delai_s: float) -> pd.DataFrame:
    """Un appel au service de géocodage, transformé en tableau."""
    reponse = requests.get(URL_GEOCODAGE, params=params, timeout=delai_s)   # requests encode le texte dans l'URL
    reponse.raise_for_status()                                     # erreur si le code HTTP n'est pas 200
    return lire_reponse(reponse.json())


def chercher_adresses(texte: str, nombre: int = 5, delai_s: float = 5) -> pd.DataFrame:
    """Envoie le texte au service de géocodage et renvoie les meilleurs résultats.

    Deux appels : une recherche normale (adresses, rues, communes…) et une recherche limitée
    aux communes, pour ne pas rater la ville quand des rues portent le même nom.
    Lève une exception si le service ne répond pas (l'application prévoit alors un plan B).
    """
    autres = interroger_service({"q": texte, "limit": nombre}, delai_s)
    communes = interroger_service({"q": texte, "limit": nombre, "type": "municipality"}, delai_s)
    return communes_en_tete(texte, communes, autres).head(nombre)  # on garde les 5 premiers
