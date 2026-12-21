"""
Tests du script de collecte, sur un petit extrait réel du flux (6 stations, relevé du 03/12/2026).
Lancer avec :  python -m pytest
"""
from pathlib import Path

import pandas as pd

import collecte

# Le petit fichier XML d'exemple, rangé à côté de ce test.
EXEMPLE = Path(__file__).parent / "exemple_flux.xml"


def test_lecture_du_xml():
    stations, prix = collecte.lire_xml(EXEMPLE.read_bytes())
    assert len(stations) == 6                                 # 6 stations dans l'extrait
    assert len(prix) == 19                                    # 19 prix (une station n'a aucun prix)
    # Coordonnées remises en degrés (divisées par 100 000).
    damps = stations.set_index("station_id").loc[27340001]
    assert round(damps["latitude"], 4) == 49.3016
    # Le tiret long « – » (caractère Windows) est bien lu, sans caractère cassé.
    assert "–" in stations.set_index("station_id").loc[18200011, "adresse"]
    # Les dates sont en heure de Paris.
    assert str(prix["maj"].dt.tz) == "Europe/Paris"


def test_on_ne_garde_que_les_changements(tmp_path):
    stations, prix = collecte.lire_xml(EXEMPLE.read_bytes())
    releve = pd.Timestamp("2026-12-03 19:17", tz="Europe/Paris")

    # 1er passage : rien n'est encore enregistré, tout est nouveau.
    premiers = collecte.garder_changements(prix, tmp_path)
    assert len(premiers) == 19
    collecte.ecrire_prix(premiers, releve, tmp_path)

    # 2e passage avec le même flux : aucun changement.
    assert len(collecte.garder_changements(prix, tmp_path)) == 0

    # 3e passage : une station change son prix du gazole.
    prix2 = prix.copy()
    ligne = (prix2["station_id"] == 5100009) & (prix2["carburant"] == "gazole")
    prix2.loc[ligne, "prix"] = 2.079
    prix2.loc[ligne, "maj"] = pd.Timestamp("2026-12-03 20:05", tz="Europe/Paris")
    changements = collecte.garder_changements(prix2, tmp_path)
    assert len(changements) == 1
    assert changements.iloc[0]["prix"] == 2.079

    # Le fichier du jour contient les 19 premiers prix + le changement.
    chemin = collecte.ecrire_prix(changements, releve + pd.Timedelta(hours=1), tmp_path)
    assert chemin == tmp_path / "prix" / "2026" / "12" / "2026-12-03.parquet"
    assert len(pd.read_parquet(chemin)) == 20


def test_stations_mises_a_jour_une_fois_par_jour(tmp_path):
    stations, _ = collecte.lire_xml(EXEMPLE.read_bytes())
    matin = pd.Timestamp("2026-12-09 07:23", tz="Europe/Paris")
    assert collecte.ecrire_stations(stations, matin, tmp_path) is True     # 1re fois : fichier créé

    # Plus tard le même jour, une fiche change : on ne réécrit pas (une fois par jour suffit).
    modifiees = stations.copy()
    modifiees.loc[0, "horaires"] = "Lundi fermé"
    midi = matin + pd.Timedelta(hours=5)
    assert collecte.ecrire_stations(modifiees, midi, tmp_path) is False

    # Le lendemain, la fiche modifiée est bien enregistrée.
    lendemain = matin + pd.Timedelta(days=1)
    assert collecte.ecrire_stations(modifiees, lendemain, tmp_path) is True
    assert pd.read_parquet(tmp_path / "stations.parquet")["horaires"].eq("Lundi fermé").any()

    # Si rien n'a changé, même un nouveau jour, on ne réécrit pas.
    assert collecte.ecrire_stations(modifiees, lendemain + pd.Timedelta(days=1), tmp_path) is False
