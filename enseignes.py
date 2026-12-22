"""
Enseigne (marque) de chaque station : Intermarché, TotalEnergies, E.Leclerc...

Pourquoi ce script : le flux officiel des prix ne donne ni le nom ni la marque des stations,
seulement leur adresse (parfois un simple lieu-dit, ex. « Le Pré des Landes, Taden »).
OpenStreetMap, lui, connaît la marque de la plupart des stations, et chacune y porte son
numéro officiel prix-carburants (clé ref:FR:prix-carburants) : on peut donc les relier
sans risque de confondre deux stations.

Source : jeu de données « Stations service » publié sur data.gouv.fr par OpenStreetMap France
(appariement quotidien entre les données de l'État et OpenStreetMap, via Osmose).
Licence : ODbL. Le fichier data/enseignes.parquet qu'on en tire reste sous ODbL,
et l'application doit citer « © les contributeurs d'OpenStreetMap ».

Mesuré le 22/12/2026 sur une copie récente de ce fichier : 99,7 % de nos stations y sont,
et 93,6 % ont une marque.

Lancement : python enseignes.py          (télécharge et écrit data/enseignes.parquet)
            python enseignes.py --essai  (télécharge et affiche un résumé, sans rien écrire)
"""

import bz2
import io
import sys
import time
from pathlib import Path

import pandas as pd
import requests

# Lien stable de data.gouv.fr vers la ressource « Stations service » (CSV, compressé en bz2).
URL_ENSEIGNES = "https://www.data.gouv.fr/api/1/datasets/r/fcab3bd4-6c6d-4b73-95d2-cfd5e04ee651"
FICHIER_ENSEIGNES = Path("data") / "enseignes.parquet"

# Les contributeurs d'OpenStreetMap n'écrivent pas tous la marque de la même façon.
# On regroupe les variantes sous un seul nom (à gauche : comme dans OSM ; à droite : ce qu'on affiche).
# Les variantes ont été relevées le 22/12/2026 (140 marques différentes, 20 couvrent 95 % des stations).
NOMS_UNIFIES = {
    "Total": "TotalEnergies",
    "Total Energies": "TotalEnergies",
    "TotalEnergies Access": "Total Access",
    "TotalÉnergies Access": "Total Access",
    "E. Leclerc": "E.Leclerc",
    "E.Leclerc Carburant": "E.Leclerc",
    "U": "Système U",
    "Station U": "Système U",
    "La Station U": "Système U",
    "Hyper-U": "Hyper U",
    "Élan": "Elan",
    "AVIA": "Avia",
    "Avia Xpress": "Avia",
    "Avia XPress": "Avia",
    "AviaXpress": "Avia",
    "AS 24": "AS24",
    "Station service intermarché": "Intermarché",
    "Independent": "Indépendant",
}


def telecharger(url: str = URL_ENSEIGNES, essais: int = 3) -> bytes:
    """Télécharge le fichier, avec quelques nouvelles tentatives si le serveur ne répond pas."""
    for essai in range(1, essais + 1):
        try:
            reponse = requests.get(url, timeout=60)   # requests suit tout seul la redirection de data.gouv.fr
            reponse.raise_for_status()                  # erreur si le code HTTP n'est pas 200
            return reponse.content
        except requests.RequestException:
            if essai == essais:
                raise                                   # dernier essai raté : on abandonne
            time.sleep(10 * essai)                      # pause de plus en plus longue avant de réessayer
    raise RuntimeError("inaccessible")                  # jamais atteint (pour les outils d'analyse)


def lire_enseignes(contenu: bytes) -> pd.DataFrame:
    """Transforme le fichier téléchargé en tableau (station_id, enseigne), une ligne par station."""
    # Le fichier est compressé en bz2 : ses 3 premiers octets sont alors « BZh ».
    if contenu[:3] == b"BZh":
        contenu = bz2.decompress(contenu)
    # On ne lit que les 2 colonnes utiles ; tout est lu comme du texte (dtype=str).
    df = pd.read_csv(io.BytesIO(contenu), usecols=["ref:FR:prix-carburants", "brand"], dtype=str)
    df = df.rename(columns={"ref:FR:prix-carburants": "station_id", "brand": "enseigne"})

    df["enseigne"] = df["enseigne"].str.strip().replace(NOMS_UNIFIES)   # noms unifiés
    df = df.dropna()                                    # sans numéro ou sans marque : inutile
    # Nos numéros de station sont des entiers ; certains numéros OSM sont mal saisis (lettres,
    # espaces) : to_numeric(errors="coerce") les transforme en vide, et on les retire.
    df["station_id"] = pd.to_numeric(df["station_id"].str.replace(" ", ""), errors="coerce")
    df = df.dropna(subset=["station_id"])
    df["station_id"] = df["station_id"].astype("int64")
    # Une même station peut figurer deux fois dans OSM (un point et un bâtiment) : on en garde une.
    df = df.drop_duplicates("station_id")
    return df.sort_values("station_id").reset_index(drop=True)


def main() -> None:
    essai = "--essai" in sys.argv
    enseignes = lire_enseignes(telecharger())
    print(f"{len(enseignes)} stations avec une enseigne.")
    print(enseignes["enseigne"].value_counts().head(10).to_string())
    if essai:
        print("Mode essai : rien n'est écrit.")
        return
    FICHIER_ENSEIGNES.parent.mkdir(exist_ok=True)
    enseignes.to_parquet(FICHIER_ENSEIGNES, index=False)
    print(f"Écrit : {FICHIER_ENSEIGNES}")


if __name__ == "__main__":
    main()
