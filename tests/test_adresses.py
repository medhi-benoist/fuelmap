"""Tests de la lecture des réponses du service d'adresses (sans appel réseau)."""

import sys
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parent.parent / "app"))
from adresses import lire_reponse  # noqa: E402

# Extrait d'une vraie réponse de https://data.geopf.fr/geocodage/search?q=rennes (21/12/2026),
# réduit aux champs utiles. Le 2e résultat montre que le service propose aussi des rues homonymes.
REPONSE_RENNES = {
    "type": "FeatureCollection",
    "features": [
        {"type": "Feature", "geometry": {"type": "Point", "coordinates": [-1.68365, 48.110899]},
         "properties": {"label": "Rennes", "type": "municipality", "postcode": "35000", "city": "Rennes"}},
        {"type": "Feature", "geometry": {"type": "Point", "coordinates": [0.886494, 44.193781]},
         "properties": {"label": "Rennes 47270 Saint-Maurin", "type": "street", "postcode": "47270"}},
    ],
    "query": "rennes",
}


def test_lire_reponse_remet_latitude_et_longitude_dans_le_bon_ordre():
    df = lire_reponse(REPONSE_RENNES)
    assert len(df) == 2
    premier = df.iloc[0]
    assert premier["libelle"] == "Rennes"
    assert premier["type"] == "commune"                   # "municipality" traduit en français
    assert df.iloc[1]["type"] == "rue"
    assert premier["latitude"] == 48.110899               # GeoJSON donne [longitude, latitude]
    assert premier["longitude"] == -1.68365


def test_lire_reponse_vide():
    df = lire_reponse({"type": "FeatureCollection", "features": [], "query": "zzzz"})
    assert df.empty
    assert list(df.columns) == ["libelle", "type", "code_postal", "latitude", "longitude"]
