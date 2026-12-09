"""Tests des fonctions de préparation des données de l'application (app/donnees.py)."""

import sys
from pathlib import Path

import pandas as pd
import pytest

# On rend le dossier app/ importable, comme le fait streamlit_app.py.
sys.path.append(str(Path(__file__).resolve().parent.parent / "app"))
from donnees import (  # noqa: E402
    chercher_lieu_local, couleurs_prix, distance_km, garder_prix_recents, lire_prix_actuels, litres_detour, phrase_conseil, texte_anciennete, vrai_cout,
)

PARIS = "Europe/Paris"


def test_prix_actuel_est_la_derniere_ligne(tmp_path):
    """Avec deux relevés, le prix actuel doit être celui du relevé le plus récent."""
    dossier_jour = tmp_path / "prix" / "2026" / "12"
    dossier_jour.mkdir(parents=True)
    t1 = pd.Timestamp("2026-12-03 10:00", tz=PARIS)
    t2 = pd.Timestamp("2026-12-04 10:00", tz=PARIS)
    # Jour 1 : photo complète (gazole 1,90 et sp98 2,00). Jour 2 : seul le gazole change (1,85).
    pd.DataFrame({"releve": [t1, t1], "station_id": [1, 1], "carburant": ["gazole", "sp98"],
                  "prix": [1.90, 2.00], "maj": [t1, t1]}).to_parquet(dossier_jour / "2026-12-03.parquet")
    pd.DataFrame({"releve": [t2], "station_id": [1], "carburant": ["gazole"],
                  "prix": [1.85], "maj": [t2]}).to_parquet(dossier_jour / "2026-12-04.parquet")
    pd.DataFrame({"station_id": [1], "latitude": [45.76], "longitude": [4.84], "cp": ["69001"],
                  "ville": ["LYON"], "adresse": ["1 rue X"], "autoroute": [False],
                  "automate_24_24": [False], "horaires": [""], "services": [""]}
                 ).to_parquet(tmp_path / "stations.parquet")

    df = lire_prix_actuels(tmp_path).set_index("carburant")
    assert len(df) == 2                                   # une ligne par carburant, pas de doublon
    assert df.loc["gazole", "prix"] == 1.85               # le changement du jour 2 a gagné
    assert df.loc["sp98", "prix"] == 2.00                 # inchangé : on garde le prix du jour 1
    assert df.loc["gazole", "ville"] == "LYON"            # la jointure avec les stations marche


def test_distance_paris_lyon():
    # Paris (Notre-Dame) → Lyon (Bellecour) : environ 392 km à vol d'oiseau.
    assert distance_km(48.853, 2.349, 45.758, 4.832) == pytest.approx(392, abs=3)


def test_couleurs_vert_pour_moins_cher_rouge_pour_plus_cher():
    couleurs = couleurs_prix(pd.Series([1.80, 1.90, 2.00, 2.10, 2.20]))
    assert couleurs[0] == [26, 150, 65]                   # le moins cher est vert
    assert couleurs[-1] == [215, 48, 39]                  # le plus cher est rouge
    assert couleurs_prix(pd.Series([1.9, 1.9])) == [[26, 150, 65]] * 2   # prix égaux : pas d'erreur


def test_prix_perimes_retires():
    maintenant = pd.Timestamp("2026-12-04 12:00", tz=PARIS)
    df = pd.DataFrame({"maj": [maintenant - pd.Timedelta(days=2), maintenant - pd.Timedelta(days=60)]})
    assert len(garder_prix_recents(df, maintenant, age_max_jours=30)) == 1


def test_texte_anciennete():
    maintenant = pd.Timestamp("2026-12-04 12:00", tz=PARIS)
    assert texte_anciennete(maintenant - pd.Timedelta(minutes=20), maintenant) == "il y a 20 min"
    assert texte_anciennete(maintenant - pd.Timedelta(hours=5), maintenant) == "il y a 5 h"
    assert texte_anciennete(maintenant - pd.Timedelta(days=3), maintenant) == "il y a 3 j"


def test_litres_detour_aller_retour():
    # 10 km de distance = 20 km aller-retour ; à 5 L/100 km, cela fait 1 litre.
    assert litres_detour(10, 5) == pytest.approx(1.0)


def test_vrai_cout_exemple_tinteniac_combourg():
    """L'exemple de Medhi : Combourg est moins cher au litre, mais le détour de 12 km le rend perdant."""
    tinteniac = vrai_cout(1.999, 0, litres_plein=40, conso_l_100km=6.5)     # station sur place
    combourg = vrai_cout(1.939, 12, litres_plein=40, conso_l_100km=6.5)     # 12 km plus loin
    assert tinteniac == pytest.approx(79.96)
    assert combourg == pytest.approx(1.939 * (40 + 1.56))                   # 24 km × 6,5 L/100 = 1,56 L
    assert combourg > tinteniac                                             # le détour ne vaut pas le coup


def test_vrai_cout_sur_des_colonnes():
    # Même calcul sur plusieurs stations d'un coup : la moins chère au litre n'est pas forcément la gagnante.
    couts = vrai_cout(pd.Series([1.90, 1.95]), pd.Series([20.0, 1.0]), litres_plein=30, conso_l_100km=7)
    assert couts.idxmin() == 1


def test_chercher_lieu_local_sans_accents_ni_tirets():
    lieux = pd.DataFrame({"libelle": ["35190 Tinteniac", "35190 Saint-Thual", "35270 Combourg"]})
    assert chercher_lieu_local("saint thual", lieux)["libelle"].tolist() == ["35190 Saint-Thual"]
    assert chercher_lieu_local("Tinténiac", lieux)["libelle"].tolist() == ["35190 Tinteniac"]


def _station(station_id, prix, distance, cout, adresse, ville):
    return pd.Series({"station_id": station_id, "prix": prix, "distance_km": distance,
                      "vrai_cout": cout, "adresse": adresse, "ville": ville})


def test_phrase_conseil_quand_la_plus_proche_gagne():
    proche = _station(1, 1.969, 0.4, 78.76, "RUE DU PAPEGAULT", "TINTENIAC")
    phrase = phrase_conseil(proche, proche, 40, "Gazole")
    assert "la plus proche" in phrase and "Rue Du Papegault" in phrase
    assert "aucune station plus loin" in phrase


def test_phrase_conseil_quand_une_autre_station_gagne():
    proche = _station(1, 2.05, 1.0, 82.26, "RUE A", "VILLE A")
    loin = _station(2, 1.95, 5.0, 78.63, "RUE B", "VILLE B")
    phrase = phrase_conseil(loin, proche, 40, "Gazole")
    assert "Rue B, Ville B" in phrase and "78.63 €" in phrase
    assert "3.63 € de moins" in phrase                      # 82,26 − 78,63
    assert "écart est faible" not in phrase                  # plus d'un euro : pas de réserve
