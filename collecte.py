"""
FuelMap : script de collecte des prix des carburants.

Ce script est lancé toutes les heures par GitHub Actions. À chaque passage, il :
  1. télécharge le flux officiel « instantané » (un fichier XML zippé d'environ 1 Mo) ;
  2. le transforme en deux tables propres :
       - les stations (adresse, coordonnées, horaires, services),
       - les prix (une ligne par station et par carburant) ;
  3. ne garde que les prix qui ont changé depuis le dernier passage ;
  4. ajoute ces changements dans le fichier Parquet du jour :
       data/prix/AAAA/MM/AAAA-MM-JJ.parquet
  5. réécrit data/stations.parquet seulement si une fiche station a changé.

Source : Ministère de l'Économie, https://www.prix-carburants.gouv.fr/rubrique/opendata/
Licence Ouverte / Open Licence (Etalab v2).

Utilisation :
  python collecte.py                     # collecte réelle, écrit dans data/
  python collecte.py --essai             # télécharge et analyse, mais n'écrit rien
  python collecte.py --fichier flux.xml  # lit un fichier XML local au lieu de télécharger
"""

# --- Bibliothèques -----------------------------------------------------------
import argparse                     # lire les options passées en ligne de commande (--essai, ...)
import io                           # traiter des octets en mémoire comme un fichier
import time                         # faire une pause entre deux essais de téléchargement
import zipfile                      # ouvrir le fichier .zip téléchargé
import xml.etree.ElementTree as ET  # lire le XML (inclus dans Python, rien à installer)
from pathlib import Path            # manipuler les chemins de fichiers proprement

import duckdb                       # interroger tous les fichiers Parquet d'un coup en SQL
import numpy as np                  # utilisé pour gérer le changement d'heure (voir plus bas)
import pandas as pd                 # les tableaux de données (DataFrame)
import requests                     # télécharger le flux sur Internet

# --- Réglages ----------------------------------------------------------------
# Adresse officielle du flux instantané (mis à jour toutes les 10 minutes).
URL_FLUX = "https://donnees.roulez-eco.fr/opendata/instantane"

# Toutes les dates de la source sont en heure de Paris : on les garde dans ce fuseau.
FUSEAU = "Europe/Paris"

# Nom des carburants dans la source -> nom court qu'on utilise partout dans le projet.
CARBURANTS = {
    "Gazole": "gazole",
    "SP95": "sp95",
    "SP98": "sp98",
    "E10": "e10",
    "E85": "e85",
    "GPLc": "gplc",
}

# Dossier où sont rangées les données (dans le dépôt GitHub).
DOSSIER_DATA = Path("data")


# --- 1. Téléchargement -------------------------------------------------------
def telecharger_flux(url: str = URL_FLUX, essais: int = 3) -> bytes:
    """Télécharge le zip du flux et renvoie le contenu du fichier XML qu'il contient."""
    for numero in range(1, essais + 1):                  # on essaie jusqu'à 3 fois
        try:
            reponse = requests.get(
                url,
                timeout=60,                              # on abandonne après 60 s sans réponse
                headers={"User-Agent": "FuelMap (projet open source)"},
            )
            reponse.raise_for_status()                   # erreur si le serveur répond 404, 500...
            break                                        # succès : on sort de la boucle
        except requests.RequestException as erreur:
            print(f"Essai {numero}/{essais} échoué : {erreur}")
            if numero == essais:                         # dernier essai raté : on abandonne
                raise
            time.sleep(30 * numero)                      # on attend 30 s, puis 60 s, avant de réessayer

    # Le zip contient un seul fichier : PrixCarburants_instantane.xml
    with zipfile.ZipFile(io.BytesIO(reponse.content)) as archive:
        nom_xml = archive.namelist()[0]                  # le nom du premier (et seul) fichier
        return archive.read(nom_xml)                     # son contenu, sous forme d'octets


# --- 2. Lecture du XML ---------------------------------------------------------
def lire_xml(contenu: bytes) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Transforme le XML en deux tables : stations et prix."""
    # Piège de la source : le fichier annonce l'encodage ISO-8859-1, mais il contient
    # des caractères Windows (par exemple le tiret long « – »). On le décode donc nous-mêmes
    # en « cp1252 » (l'encodage Windows), qui couvre ISO-8859-1 et ces caractères en plus.
    texte = contenu.decode("cp1252", errors="replace")
    texte = texte.split("?>", 1)[1]                      # on retire la 1re ligne <?xml ... ?> devenue inutile
    racine = ET.fromstring(texte)                        # on construit l'arbre XML en mémoire

    stations = []                                        # une liste de dictionnaires, un par station
    prix = []                                            # une liste de dictionnaires, un par prix

    for pdv in racine.iter("pdv"):                       # chaque <pdv> est un point de vente
        station_id = int(pdv.get("id"))

        # Horaires : on les résume en texte lisible, ex. "Lundi 07.00-19.00 ; Dimanche fermé".
        horaires = []
        noeud_horaires = pdv.find("horaires")            # certaines stations n'ont pas d'horaires
        if noeud_horaires is not None:
            for jour in noeud_horaires.iter("jour"):
                if jour.get("ferme") == "1":
                    horaires.append(f"{jour.get('nom')} fermé")
                else:
                    plages = [f"{h.get('ouverture')}-{h.get('fermeture')}" for h in jour.iter("horaire")]
                    if plages:                           # jour ouvert avec des plages horaires connues
                        horaires.append(f"{jour.get('nom')} {' '.join(plages)}")

        stations.append({
            "station_id": station_id,
            # Les coordonnées sont fournies multipliées par 100 000 (doc officielle).
            "latitude": float(pdv.get("latitude") or "nan") / 100_000,
            "longitude": float(pdv.get("longitude") or "nan") / 100_000,
            "cp": pdv.get("cp"),
            "ville": (pdv.findtext("ville") or "").strip(),
            "adresse": (pdv.findtext("adresse") or "").strip(),
            "autoroute": pdv.get("pop") == "A",          # A = autoroute, R = route
            "automate_24_24": noeud_horaires is not None and noeud_horaires.get("automate-24-24") == "1",
            "horaires": " ; ".join(horaires),
            "services": " ; ".join(s.text for s in pdv.iter("service") if s.text),
        })

        for p in pdv.iter("prix"):                       # un <prix> par carburant vendu
            if p.get("nom") not in CARBURANTS or not p.get("valeur"):
                continue                                 # carburant inconnu ou prix vide : on ignore
            prix.append({
                "station_id": station_id,
                "carburant": CARBURANTS[p.get("nom")],
                "prix": float(p.get("valeur")),          # prix au litre, en euros
                "maj": p.get("maj"),                     # date de mise à jour, ex. "2026-12-03 19:09:07"
            })

    df_stations = pd.DataFrame(stations)
    df_prix = pd.DataFrame(prix)

    # On transforme le texte "2026-12-03 19:09:07" en vraie date, en heure de Paris.
    # Changement d'heure d'octobre : 02:30 existe deux fois. On choisit l'heure d'hiver
    # (ambiguous=False) : au pire 1 h d'écart, une heure par an, sans perdre de ligne.
    df_prix["maj"] = pd.to_datetime(df_prix["maj"]).dt.tz_localize(
        FUSEAU,
        ambiguous=np.zeros(len(df_prix), dtype=bool),
        nonexistent="shift_forward",                     # 02:30 en mars n'existe pas : on avance
    )
    return df_stations, df_prix


# --- 3. Ne garder que les changements --------------------------------------------
def garder_changements(df_prix: pd.DataFrame, dossier: Path = DOSSIER_DATA) -> pd.DataFrame:
    """Renvoie seulement les prix dont la date de mise à jour est plus récente que ce qu'on a déjà."""
    fichiers = list((dossier / "prix").glob("*/*/*.parquet"))
    if not fichiers:                                     # tout premier passage : on garde tout
        return df_prix

    # DuckDB lit tous les fichiers Parquet comme une seule table, et calcule pour chaque
    # couple (station, carburant) la date de mise à jour la plus récente déjà enregistrée.
    motif = str(dossier / "prix" / "*" / "*" / "*.parquet")
    deja_vu = duckdb.sql(f"""
        SELECT station_id, carburant, max(maj) AS maj_connue
        FROM read_parquet('{motif}')
        GROUP BY station_id, carburant
    """).df()
    deja_vu["maj_connue"] = deja_vu["maj_connue"].dt.tz_convert(FUSEAU)

    # On colle cette date connue à côté de chaque prix du flux (jointure à gauche).
    fusion = df_prix.merge(deja_vu, on=["station_id", "carburant"], how="left")

    # Un prix est nouveau si on ne le connaissait pas, ou s'il a été mis à jour depuis.
    nouveau = fusion["maj_connue"].isna() | (fusion["maj"] > fusion["maj_connue"])
    return fusion.loc[nouveau, df_prix.columns].reset_index(drop=True)


# --- 4. Écriture des prix du jour ---------------------------------------------------
def ecrire_prix(changements: pd.DataFrame, releve: pd.Timestamp, dossier: Path = DOSSIER_DATA) -> Path:
    """Ajoute les changements au fichier Parquet du jour (créé s'il n'existe pas)."""
    # Chemin du fichier du jour, ex. data/prix/2026/12/2026-12-03.parquet
    chemin = dossier / "prix" / f"{releve:%Y}" / f"{releve:%m}" / f"{releve:%Y-%m-%d}.parquet"
    chemin.parent.mkdir(parents=True, exist_ok=True)     # crée les dossiers année/mois si besoin

    nouveau = changements.assign(releve=releve)          # on note l'heure de notre relevé
    nouveau = nouveau[["releve", "station_id", "carburant", "prix", "maj"]]  # ordre fixe des colonnes

    if chemin.exists():                                  # le fichier du jour existe déjà :
        ancien = pd.read_parquet(chemin)                 # on le relit...
        nouveau = pd.concat([ancien, nouveau], ignore_index=True)  # ...et on ajoute à la suite

    # Parquet compressé en zstd : petit fichier, lecture rapide.
    nouveau.to_parquet(chemin, index=False, compression="zstd")
    return chemin


# --- 5. Écriture des stations ---------------------------------------------------------
def ecrire_stations(df_stations: pd.DataFrame, releve: pd.Timestamp, dossier: Path = DOSSIER_DATA) -> bool:
    """Réécrit data/stations.parquet au plus une fois par jour. Renvoie True si le fichier est écrit.

    Pourquoi une fois par jour : une fiche station change presque à chaque heure (horaires,
    services...). Réécrire le fichier à chaque passage ajouterait ~0,6 Mo à l'historique Git
    toutes les heures. Les adresses et coordonnées bougent rarement : un rafraîchissement
    quotidien suffit pour la carte.
    """
    chemin = dossier / "stations.parquet"
    # Petit fichier texte qui garde la date (AAAA-MM-JJ) de la dernière mise à jour des stations.
    chemin_date = dossier / "stations_maj.txt"
    aujourdhui = f"{releve:%Y-%m-%d}"

    if chemin.exists() and chemin_date.exists() and chemin_date.read_text().strip() == aujourdhui:
        return False                                     # déjà mis à jour aujourd'hui : on ne touche à rien

    df_stations = df_stations.sort_values("station_id").reset_index(drop=True)  # ordre stable
    if chemin.exists() and pd.read_parquet(chemin).equals(df_stations):
        return False                                     # rien n'a changé depuis la dernière fois
    chemin.parent.mkdir(parents=True, exist_ok=True)
    df_stations.to_parquet(chemin, index=False, compression="zstd")
    chemin_date.write_text(aujourdhui + "\n")           # on note la date du jour
    return True


# --- Programme principal ----------------------------------------------------------------
def main() -> None:
    parser = argparse.ArgumentParser(description="Collecte des prix des carburants")
    parser.add_argument("--essai", action="store_true", help="analyse sans rien écrire")
    parser.add_argument("--fichier", type=Path, help="lire un XML local au lieu de télécharger")
    parser.add_argument("--dossier", type=Path, default=DOSSIER_DATA, help="dossier des données")
    args = parser.parse_args()

    # Heure du relevé, en heure de Paris, arrondie à la seconde.
    releve = pd.Timestamp.now(tz=FUSEAU).floor("s")

    contenu = args.fichier.read_bytes() if args.fichier else telecharger_flux()
    df_stations, df_prix = lire_xml(contenu)
    print(f"Flux lu : {len(df_stations)} stations, {len(df_prix)} prix.")

    changements = garder_changements(df_prix, args.dossier)
    print(f"Prix nouveaux ou modifiés depuis le dernier passage : {len(changements)}")

    if args.essai:                                       # mode essai : on s'arrête là
        print("Mode essai : rien n'est écrit.")
        return

    if len(changements):
        chemin = ecrire_prix(changements, releve, args.dossier)
        print(f"Ajouté à {chemin}")
    if ecrire_stations(df_stations, releve, args.dossier):
        print("Fiches stations mises à jour.")


if __name__ == "__main__":                               # vrai seulement si on lance ce fichier directement
    main()
