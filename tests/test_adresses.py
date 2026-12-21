"""Tests de la lecture des réponses du service d'adresses (sans appel réseau)."""

import sys
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parent.parent / "app"))
from adresses import communes_en_tete, lire_reponse, simplifier  # noqa: E402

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
    assert premier["libelle"] == "Rennes 35000"           # code postal ajouté aux communes
    assert premier["type"] == "commune"                   # "municipality" traduit en français
    assert df.iloc[1]["type"] == "rue"
    assert premier["latitude"] == 48.110899               # GeoJSON donne [longitude, latitude]
    assert premier["longitude"] == -1.68365


def test_lire_reponse_vide():
    df = lire_reponse({"type": "FeatureCollection", "features": [], "query": "zzzz"})
    assert df.empty
    assert list(df.columns) == ["libelle", "type", "code_postal", "latitude", "longitude"]


# Extraits de vraies réponses du service pour « Chantepie » (21/12/2026), réduits aux champs utiles.
# Recherche normale : 5 rues « Chantepie » ailleurs en France, la commune n'y est pas.
def rue(ville, cp, lon, lat):
    return {"type": "Feature", "geometry": {"type": "Point", "coordinates": [lon, lat]},
            "properties": {"label": f"chantepie {cp} {ville}", "type": "street", "postcode": cp}}


REPONSE_CHANTEPIE = {"type": "FeatureCollection", "query": "Chantepie", "features": [
    rue("Vallet", "44330", -1.252221, 47.154546),
    rue("Le Pallet", "44330", -1.346326, 47.147998),
    rue("Erdre-en-Anjou", "49220", -0.786337, 47.564885),
    rue("Sèvremoine", "49230", -1.215225, 47.115707),
    rue("Orée d'Anjou", "49530", -1.194856, 47.344593),
]}
# Même texte avec type=municipality : la commune d'Ille-et-Vilaine.
COMMUNE_CHANTEPIE = {"type": "FeatureCollection", "query": "Chantepie", "features": [
    {"type": "Feature", "geometry": {"type": "Point", "coordinates": [-1.609773, 48.083291]},
     "properties": {"label": "Chantepie", "type": "municipality", "postcode": "35135"}},
]}


def test_simplifier_ignore_accents_tirets_et_code_postal():
    assert simplifier("Saint-Thual") == simplifier("saint thual 35190") == "saint thual"
    assert simplifier("Orée d'Anjou") == "oree d anjou"


def test_la_commune_passe_devant_les_rues_du_meme_nom():
    df = communes_en_tete("Chantepie", lire_reponse(COMMUNE_CHANTEPIE), lire_reponse(REPONSE_CHANTEPIE))
    assert df.iloc[0]["libelle"] == "Chantepie 35135"
    assert df.iloc[0]["type"] == "commune"
    assert df.iloc[0]["latitude"] == 48.083291
    assert df.iloc[1]["libelle"] == "chantepie 44330 Vallet"   # les rues suivent, dans l'ordre du service


def test_une_adresse_complete_garde_l_ordre_du_service():
    # Pour une adresse précise, la commune ne doit pas passer devant l'adresse trouvée.
    adresse = {"type": "FeatureCollection", "query": "21 rue du Bignon, 35135 Chantepie", "features": [
        {"type": "Feature", "geometry": {"type": "Point", "coordinates": [-1.6, 48.08]},
         "properties": {"label": "21 Rue du Bignon 35135 Chantepie", "type": "housenumber", "postcode": "35135"}},
    ]}
    df = communes_en_tete("21 rue du Bignon, 35135 Chantepie",
                          lire_reponse(COMMUNE_CHANTEPIE), lire_reponse(adresse))
    assert df["libelle"].tolist() == ["21 Rue du Bignon 35135 Chantepie"]


def test_une_commune_trouvee_deux_fois_n_apparait_qu_une_fois():
    df = communes_en_tete("Rennes", lire_reponse(REPONSE_RENNES), lire_reponse(REPONSE_RENNES))
    assert df["libelle"].tolist() == ["Rennes 35000", "Rennes 47270 Saint-Maurin"]
