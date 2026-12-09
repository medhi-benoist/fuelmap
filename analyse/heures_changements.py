"""
FuelMap : à quelle heure les stations changent-elles leurs prix ?

Question de départ : « les mises à jour des prix se font-elles au hasard,
ou à une heure fixe ? ». Ce script répond avec un graphique heure par heure.

Deux sources possibles :
  - "depot"   : nos propres relevés (data/prix/...), collectés depuis le 4 décembre 2026 ;
  - "archive" : l'archive annuelle officielle, qui contient TOUS les changements
                de l'année jusqu'à la veille (beaucoup plus de recul).

Chaque prix porte sa date « maj » (date de mise à jour) écrite par la station
elle-même dans la source. C'est cette date qu'on analyse, pas l'heure à laquelle
notre robot est passé : les collectes ratées par GitHub ne faussent donc pas l'heure.

Utilisation (terminal ou Colab) :
  python analyse/heures_changements.py                    # nos relevés, dossier data/ local
  python analyse/heures_changements.py --source archive   # archive officielle de l'année en cours
  python analyse/heures_changements.py --source archive --annee 2025

Dans Colab : copie ce fichier dans une cellule (ou télécharge-le), puis lance
  !python heures_changements.py --source archive
ou importe les fonctions et appelle analyser(...) toi-même.
"""

# --- Bibliothèques -----------------------------------------------------------
import argparse                      # lire les options de la ligne de commande
import datetime as dt                # manipuler les dates (aujourd'hui, J-1...)
import io                            # traiter des octets en mémoire comme un fichier
import zipfile                       # ouvrir l'archive .zip téléchargée
import xml.etree.ElementTree as ET   # lire le XML (inclus dans Python)
from pathlib import Path             # chemins de fichiers propres

import matplotlib                    # bibliothèque de graphiques
matplotlib.use("Agg")                # dessine dans un fichier, sans fenêtre (marche partout)
import matplotlib.pyplot as plt      # l'interface pratique de matplotlib
import pandas as pd                  # les tableaux de données
import requests                      # télécharger sur Internet

# --- Réglages ----------------------------------------------------------------
FUSEAU = "Europe/Paris"              # toutes les heures de la source sont en heure de Paris
URL_ARCHIVE = "https://donnees.roulez-eco.fr/opendata/annee/{annee}"   # archive annuelle officielle
URL_DEPOT = "https://raw.githubusercontent.com/medhi-benoist/fuelmap/main/data/prix"  # nos relevés en ligne
DEBUT_DEPOT = dt.date(2026, 12, 4)   # premier jour de notre collecte

# Couleurs du graphique (palette validée pour les daltoniens : bleu puis orange).
BLEU = "#257de0"                     # les changements « normaux »
ORANGE = "#f47230"                   # le gros lot de 00 h 01
TEXTE_SECONDAIRE = "#666666"         # axes et légendes discrets


# --- 1a. Charger nos propres relevés -----------------------------------------
def charger_depot(dossier: str | None = "data/prix") -> pd.DataFrame:
    """Lit nos fichiers Parquet journaliers (en local, ou sur GitHub si le dossier n'existe pas)."""
    if dossier and Path(dossier).exists():                       # cas 1 : le dépôt est cloné ici
        fichiers = sorted(Path(dossier).glob("*/*/*.parquet"))   # data/prix/AAAA/MM/AAAA-MM-JJ.parquet
        df = pd.concat([pd.read_parquet(f) for f in fichiers], ignore_index=True)
    else:                                                        # cas 2 (Colab) : on lit sur GitHub
        morceaux = []
        jour = DEBUT_DEPOT
        while jour <= dt.date.today():                           # un fichier par jour
            url = f"{URL_DEPOT}/{jour:%Y/%m/%Y-%m-%d}.parquet"
            try:
                morceaux.append(pd.read_parquet(url))            # pandas sait lire une URL directement
            except Exception:                                    # jour sans fichier (pas encore collecté)
                pass
            jour += dt.timedelta(days=1)
        df = pd.concat(morceaux, ignore_index=True)

    # Le tout premier relevé est une « photo » complète : il contient aussi des prix
    # anciens (parfois de plusieurs mois). Ce ne sont pas des changements observés : on l'enlève.
    premier = df["releve"].min()
    df = df[df["releve"] > premier].copy()

    # On met la date de mise à jour en heure de Paris, puis on enlève le fuseau
    # pour avoir la même forme que l'archive (heure locale « naïve »).
    df["maj"] = df["maj"].dt.tz_convert(FUSEAU).dt.tz_localize(None)

    # Le premier et le dernier jour sont incomplets (collecte commencée en cours de journée,
    # journée d'aujourd'hui pas finie) : on les retire pour ne pas fausser les moyennes par jour.
    jours = df["maj"].dt.date
    df = df[(jours > jours.min()) & (jours < jours.max())]
    return df[["station_id", "carburant", "prix", "maj"]]


# --- 1b. Charger l'archive annuelle officielle --------------------------------
def charger_archive(annee: int) -> pd.DataFrame:
    """Télécharge l'archive de l'année et renvoie une ligne par changement de prix."""
    url = URL_ARCHIVE.format(annee=annee)
    print(f"Téléchargement de {url} (plusieurs dizaines de Mo, patience)...")
    reponse = requests.get(url, timeout=600)                     # 10 minutes maximum
    reponse.raise_for_status()                                   # erreur claire si le site refuse
    print(f"  {len(reponse.content) / 1e6:.0f} Mo reçus.")

    zip_ = zipfile.ZipFile(io.BytesIO(reponse.content))          # on ouvre le zip en mémoire
    nom_xml = zip_.namelist()[0]                                  # il contient un seul fichier XML

    lignes = []                                                  # on accumule les changements ici
    with zip_.open(nom_xml) as fichier:
        # iterparse lit le XML morceau par morceau : pas besoin de tout charger en mémoire.
        for _, element in ET.iterparse(fichier, events=("end",)):
            if element.tag != "pdv":                             # on attend la fin d'une station
                continue
            station_id = int(element.get("id"))
            for p in element.iter("prix"):                       # un <prix> par changement
                if p.get("maj") and p.get("valeur"):
                    lignes.append((station_id, p.get("nom"), p.get("valeur"), p.get("maj")))
            element.clear()                                      # libère la mémoire de cette station

    df = pd.DataFrame(lignes, columns=["station_id", "carburant", "prix", "maj"])
    df["prix"] = pd.to_numeric(df["prix"], errors="coerce")
    # Les dates peuvent s'écrire "2026-01-02T09:12:00" ou "2026-01-02 09:12:00" : ISO8601 gère les deux.
    df["maj"] = pd.to_datetime(df["maj"], format="ISO8601")
    print(f"  {nombre(len(df))} changements lus, {nombre(df['station_id'].nunique())} stations.")
    return df


# --- 2. Préparer les colonnes utiles ------------------------------------------
def preparer(df: pd.DataFrame) -> pd.DataFrame:
    """Ajoute l'heure, la minute exacte et deux étiquettes pour repérer les « lots »."""
    df = df.copy()
    df["heure"] = df["maj"].dt.hour                              # 0 à 23
    df["hhmmss"] = df["maj"].dt.strftime("%H:%M:%S")             # ex. "00:01:00"
    df["lot_0001"] = df["hhmmss"] == "00:01:00"                  # le gros lot repéré à 00 h 01
    df["minuit_pile"] = df["hhmmss"].isin(["00:00:00", "01:00:00"])  # date sans heure ? (voir plus bas)
    df["jour"] = df["maj"].dt.date
    return df


# --- 3. Le graphique ----------------------------------------------------------
def graphique(df: pd.DataFrame, titre: str, chemin: str) -> None:
    """Barres empilées : nombre moyen de changements par jour, pour chaque heure."""
    nb_jours = df["jour"].nunique()                              # pour avoir une moyenne par jour
    par_heure = (
        df.groupby(["heure", "lot_0001"]).size()                 # compte par heure et par type
        .unstack(fill_value=0)                                   # une colonne par type
        .reindex(range(24), fill_value=0)                        # les 24 heures, même vides
        / nb_jours
    )
    autres = par_heure.get(False, pd.Series(0, index=range(24)))
    lot = par_heure.get(True, pd.Series(0, index=range(24)))

    fig, ax = plt.subplots(figsize=(10, 4.8), dpi=150)
    ax.bar(par_heure.index, autres, width=0.8, color=BLEU, label="Changements à une autre minute",
           edgecolor="white", linewidth=1)
    ax.bar(par_heure.index, lot, bottom=autres, width=0.8, color=ORANGE,
           label="Lot automatique de 00 h 01 pile", edgecolor="white", linewidth=1)

    ax.set_xticks(range(24))                                     # une graduation par heure
    ax.set_xticklabels([f"{h}h" for h in range(24)], fontsize=8)
    ax.set_xlabel("Heure de la mise à jour (heure de Paris)", color=TEXTE_SECONDAIRE)
    ax.set_ylabel("Changements de prix par jour (moyenne)", color=TEXTE_SECONDAIRE)
    ax.set_title(titre, loc="left", fontsize=11)
    ax.grid(axis="y", color="#e6e6e6", linewidth=0.8)            # grille discrète
    ax.set_axisbelow(True)                                       # la grille passe sous les barres
    for cote in ["top", "right", "left"]:
        ax.spines[cote].set_visible(False)                       # on enlève les cadres inutiles
    ax.tick_params(colors=TEXTE_SECONDAIRE, length=0)
    ax.legend(frameon=False, fontsize=9, loc="upper right")
    fig.tight_layout()
    fig.savefig(chemin)
    plt.close(fig)
    print(f"Graphique enregistré : {chemin}")


def nombre(x: int) -> str:
    """Écrit un nombre à la française : 12345 -> "12 345"."""
    return f"{x:,}".replace(",", " ")


# --- 4. Les chiffres clés en phrases -------------------------------------------
def resume(df: pd.DataFrame) -> str:
    """Calcule les chiffres qui servent à la conclusion et les écrit en phrases."""
    n = len(df)
    nb_jours = df["jour"].nunique()
    part = lambda masque: 100 * masque.mean()                    # pourcentage de lignes vraies
    lot = df["lot_0001"]
    hors_lot = df[~lot]
    heures_pic = hors_lot["heure"].value_counts(normalize=True).sort_index()
    matin = 100 * heures_pic.loc[5:11].sum()                     # 5 h -> 11 h 59
    nuit = 100 * heures_pic.loc[[1, 2, 3, 4]].sum() if len(heures_pic) else 0
    top_minutes = df["maj"].dt.strftime("%H:%M").value_counts().head(5)

    lignes = [
        f"Période : {df['jour'].min()} -> {df['jour'].max()} ({nb_jours} jours), "
        f"{nombre(n)} changements de prix, {nombre(df['station_id'].nunique())} stations.",
        f"Lot de 00 h 01 pile : {part(lot):.1f} % des changements, "
        f"venant de {nombre(df.loc[lot, 'station_id'].nunique())} stations.",
        f"Heures pile 00:00:00 ou 01:00:00 (date sans heure ?) : {part(df['minuit_pile']):.2f} %.",
        f"Hors lot de minuit : {matin:.0f} % des changements entre 5 h et midi, "
        f"{nuit:.1f} % entre 1 h et 5 h.",
        "Minutes les plus fréquentes : " + ", ".join(f"{m} ({nombre(c)})" for m, c in top_minutes.items()),
    ]
    return "\n".join(lignes)


# --- 5. Tout enchaîner --------------------------------------------------------
def analyser(source: str = "depot", annee: int | None = None, sortie: str = "analyse/resultats") -> pd.DataFrame:
    Path(sortie).mkdir(parents=True, exist_ok=True)              # crée le dossier de sortie
    if source == "archive":
        annee = annee or dt.date.today().year
        df = charger_archive(annee)
        titre = f"Heure des changements de prix des carburants, archive officielle {annee}"
        nom = f"heures_archive_{annee}"
    else:
        df = charger_depot()
        titre = "Heure des changements de prix des carburants, relevés FuelMap"
        nom = "heures_depot"

    df = preparer(df)
    graphique(df, titre, f"{sortie}/{nom}.png")
    texte = resume(df)
    print(texte)
    Path(f"{sortie}/{nom}.txt").write_text(texte + "\n", encoding="utf-8")
    # Petit tableau heure par heure, pour ceux qui préfèrent les chiffres au graphique.
    tableau = df.groupby(["heure", "lot_0001"]).size().unstack(fill_value=0).reindex(range(24), fill_value=0)
    tableau.columns = ["autres" if not c else "lot_0001" for c in tableau.columns]
    tableau.to_csv(f"{sortie}/{nom}.csv")
    return df


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Répartition horaire des changements de prix.")
    parser.add_argument("--source", choices=["depot", "archive"], default="depot")
    parser.add_argument("--annee", type=int, default=None, help="année de l'archive (défaut : année en cours)")
    parser.add_argument("--sortie", default="analyse/resultats", help="dossier des résultats")
    args = parser.parse_args()
    analyser(args.source, args.annee, args.sortie)
