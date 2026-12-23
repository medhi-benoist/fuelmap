"""Tests de la lecture du fichier des enseignes (sans appel réseau)."""

import bz2
import sys
from pathlib import Path

import pandas as pd

sys.path.append(str(Path(__file__).resolve().parent.parent))
sys.path.append(str(Path(__file__).resolve().parent.parent / "app"))
from donnees import ajouter_enseignes, nom_station  # noqa: E402
from enseignes import lire_enseignes  # noqa: E402

# Extrait au format du vrai fichier (colonnes relevées le 22/12/2026), avec les cas difficiles :
# variantes d'écriture, station en double, numéro mal saisi, marque absente.
CSV = """ref:FR:prix-carburants,brand,name,operator,branch
22100004,Intermarché,Intermarché,,
65310001,Carrefour,Carrefour,Casino,
36000016,Total,Relais Total,Total,
36000009,E. Leclerc,,,
36000009,E.Leclerc,,,
1234AB,Esso,,,
11000018,,Station sans marque,,
""".encode()


def test_lire_enseignes_unifie_les_noms_et_nettoie():
    df = lire_enseignes(CSV)
    enseignes = dict(zip(df["station_id"], df["enseigne"]))
    assert enseignes == {
        22100004: "Intermarché",
        65310001: "Carrefour",
        36000016: "TotalEnergies",      # « Total » unifié
        36000009: "E.Leclerc",          # « E. Leclerc » unifié, doublon retiré
    }                                    # numéro « 1234AB » et station sans marque écartés
    assert df["station_id"].dtype == "int64"   # même type que nos numéros de station


def test_lire_enseignes_accepte_le_fichier_compresse():
    assert lire_enseignes(bz2.compress(CSV)).equals(lire_enseignes(CSV))


def test_ajouter_enseignes_sans_fichier(tmp_path):
    df = pd.DataFrame({"station_id": [1, 2]})
    assert ajouter_enseignes(df, tmp_path)["enseigne"].isna().all()


def test_ajouter_enseignes_avec_fichier(tmp_path):
    lire_enseignes(CSV).to_parquet(tmp_path / "enseignes.parquet")
    df = ajouter_enseignes(pd.DataFrame({"station_id": [22100004, 2]}), tmp_path)
    assert df["enseigne"].iloc[0] == "Intermarché"
    assert pd.isna(df["enseigne"].iloc[1])


def test_nom_station_avec_et_sans_enseigne():
    station = pd.Series({"adresse": "Le Pré des Landes", "ville": "TADEN", "enseigne": "Intermarché"})
    assert nom_station(station) == "Intermarché, Le Pré Des Landes, Taden"
    assert nom_station(station.drop("enseigne")) == "Le Pré Des Landes, Taden"
    assert nom_station(station.replace({"Intermarché": pd.NA})) == "Le Pré Des Landes, Taden"
