"""Tests de la lecture des réponses du service d'adresses (sans appel réseau)."""

import sys
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parent.parent / "app"))
from adresses import lire_reponse  # noqa: E402

# Extrait d'une vraie réponse de https://data.geopf.fr/geocodage/search?q=saint-thual (09/12/2026),
# réduit aux champs utiles.
REPONSE_SAINT_THUAL = {
    "type": "FeatureCollection",
    "features": [
        {"type": "Feature", "geometry": {"type": "Point", "coordinates": [-1.93385, 48.338129]},
         "properties": {"label": "Saint-Thual", "type": "municipality", "postcode": "35190", "city": "Saint-Thual"}},
        {"type": "Feature", "geometry": {"type": "Point", "coordinates": [-1.96142, 48.338261]},
         "properties": {"label": "Tresoleil 35190 Saint-Thual", "type": "street", "postcode": "35190"}},
    ],
    "query": "saint-thual",
}


def test_lire_reponse_remet_latitude_et_longitude_dans_le_bon_ordre():
    df = lire_reponse(REPONSE_SAINT_THUAL)
    assert len(df) == 2
    premier = df.iloc[0]
    assert premier["libelle"] == "Saint-Thual"
    assert premier["type"] == "commune"                   # "municipality" traduit en français
    assert premier["latitude"] == 48.338129               # GeoJSON donne [longitude, latitude]
    assert premier["longitude"] == -1.93385


def test_lire_reponse_vide():
    df = lire_reponse({"type": "FeatureCollection", "features": [], "query": "zzzz"})
    assert df.empty
    assert list(df.columns) == ["libelle", "type", "code_postal", "latitude", "longitude"]
