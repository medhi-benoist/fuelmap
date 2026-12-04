"""Tests des fonctions de préparation des données de l'application (app/donnees.py)."""

import sys
from pathlib import Path

import pandas as pd
import pytest

# On rend le dossier app/ importable, comme le fait streamlit_app.py.
sys.path.append(str(Path(__file__).resolve().parent.parent / "app"))
from donnees import couleurs_prix, distance_km, garder_prix_recents, lire_prix_actuels, texte_anciennete  # noqa: E402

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
