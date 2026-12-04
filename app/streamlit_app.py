"""
FuelMap : page principale de l'application Streamlit.

Lancer en local, depuis la racine du dépôt :
    pip install -r app/requirements.txt
    streamlit run app/streamlit_app.py

Contenu de la page (volontairement simple) :
  1. un filtre carburant (liste déroulante) et un choix de lieu + rayon ;
  2. le meilleur prix et le top 5 des stations les moins chères ;
  3. une carte des stations, points colorés du vert (pas cher) au rouge (cher).
"""

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pydeck as pdk
import streamlit as st

# Streamlit lance ce fichier depuis la racine du dépôt : on ajoute le dossier app/
# à la liste des dossiers où Python cherche les modules, pour pouvoir importer donnees.py.
sys.path.append(str(Path(__file__).resolve().parent))
from donnees import (  # noqa: E402  (import placé après la ligne ci-dessus, c'est voulu)
    AGE_MAX_JOURS,
    FUSEAU,
    NOMS_CARBURANTS,
    couleurs_prix,
    distance_km,
    garder_prix_recents,
    lire_prix_actuels,
    texte_anciennete,
)

# --- Réglages de la page ------------------------------------------------------------
# Doit être la toute première commande Streamlit du script.
st.set_page_config(page_title="FuelMap", page_icon="⛽", layout="wide")

st.title("⛽ FuelMap")
st.caption("Suivi des prix des carburants en France en quasi temps réel")


# --- Chargement des données (mis en cache) -------------------------------------------
# @st.cache_data garde le résultat en mémoire : la requête DuckDB ne tourne pas à chaque
# clic de l'utilisateur. ttl=600 : on relit les fichiers au plus toutes les 10 minutes,
# pour profiter des nouvelles collectes horaires sans redémarrer l'application.
@st.cache_data(ttl=600, show_spinner="Chargement des prix…")
def charger_donnees() -> pd.DataFrame:
    return lire_prix_actuels()


tous_les_prix = charger_donnees()
maintenant = pd.Timestamp.now(tz=FUSEAU)                     # heure actuelle à Paris


# --- Filtres ---------------------------------------------------------------------------
# Trois colonnes côte à côte (elles s'empilent automatiquement sur téléphone).
col_carburant, col_lieu, col_rayon = st.columns([1, 2, 1])

with col_carburant:
    carburant = st.selectbox(
        "Carburant",
        options=list(NOMS_CARBURANTS),                       # valeurs internes : "gazole", "sp95"…
        format_func=lambda c: NOMS_CARBURANTS[c],            # texte affiché : "Gazole", "SP95"…
    )

# Liste des lieux possibles : une entrée par couple (code postal, ville) qui a une station.
# On calcule le centre de chaque lieu comme la moyenne des coordonnées de ses stations.
lieux = (
    tous_les_prix.drop_duplicates("station_id")
    .groupby(["cp", "ville"], as_index=False)[["latitude", "longitude"]]
    .mean()
    .sort_values(["cp", "ville"])
)
lieux["libelle"] = lieux["cp"] + " " + lieux["ville"].str.title()   # ex. "69001 Lyon"

with col_lieu:
    # index=None : aucun lieu choisi au départ, on montre toute la France.
    # La liste est « tapable » : on écrit le code postal ou la ville pour filtrer.
    lieu = st.selectbox(
        "Autour de",
        options=lieux["libelle"].tolist(),
        index=None,
        placeholder="Toute la France (tape un code postal ou une ville)",
    )

with col_rayon:
    rayon = st.slider("Rayon (km)", min_value=2, max_value=50, value=10, disabled=lieu is None)


# --- Sélection des stations à afficher ----------------------------------------------------
# 1) le carburant choisi ; 2) seulement les prix mis à jour récemment (voir donnees.py).
prix = tous_les_prix[tous_les_prix["carburant"] == carburant]
nb_avant_filtre = len(prix)
prix = garder_prix_recents(prix, maintenant).copy()
nb_perimes = nb_avant_filtre - len(prix)                     # combien on a écarté

if lieu is not None:
    centre = lieux.loc[lieux["libelle"] == lieu].iloc[0]     # la ligne du lieu choisi
    # Distance de chaque station au centre du lieu, calculée en une fois pour toutes.
    prix["distance_km"] = distance_km(centre["latitude"], centre["longitude"], prix["latitude"], prix["longitude"])
    prix = prix[prix["distance_km"] <= rayon]                # on garde celles dans le rayon
    # Niveau de zoom : plus le rayon est grand, plus on dézoome (échelle logarithmique).
    vue = pdk.ViewState(latitude=centre["latitude"], longitude=centre["longitude"],
                        zoom=float(12.8 - np.log2(rayon / 2.5)))
    zone = f"à moins de {rayon} km de {lieu}"
else:
    vue = pdk.ViewState(latitude=46.6, longitude=2.4, zoom=4.8)   # centre de la France
    zone = "en France"

if prix.empty:
    st.warning(f"Aucune station ne propose du {NOMS_CARBURANTS[carburant]} {zone}. Essaie un rayon plus grand.")
    st.stop()                                                # on arrête le script ici

# Top 5 : les moins chers d'abord ; à prix égal, la plus proche (si un lieu est choisi).
tri = ["prix", "distance_km"] if lieu is not None else ["prix"]
top5 = prix.sort_values(tri).head(5)


# --- Chiffres clés -------------------------------------------------------------------------
c1, c2, c3 = st.columns(3)
c1.metric("Meilleur prix", f"{top5['prix'].iloc[0]:.3f} €/L")
c2.metric("Prix médian", f"{prix['prix'].median():.3f} €/L",
          help="La moitié des stations est moins chère que ce prix, l'autre moitié plus chère.")
c3.metric("Stations", f"{len(prix):,}".replace(",", " "), help=f"Stations {zone} qui vendent ce carburant.")


# --- Top 5 (avant la carte : c'est l'information la plus utile) ---------------------------
st.subheader(f"Top 5 {NOMS_CARBURANTS[carburant]}")
# Adresse et ville réunies dans une seule colonne pour que le tableau reste lisible.
tableau = pd.DataFrame({
    "Prix (€/L)": top5["prix"],
    "Station": top5["adresse"].str.title() + ", " + top5["cp"] + " " + top5["ville"].str.title(),
    "Mis à jour": top5["maj"].map(lambda m: texte_anciennete(m, maintenant)),
})
if lieu is not None:                                         # la distance n'a de sens qu'autour d'un lieu
    tableau.insert(1, "Km", top5["distance_km"].round(1))
st.dataframe(
    tableau,
    hide_index=True,
    column_config={"Prix (€/L)": st.column_config.NumberColumn(format="%.3f")},
)


# --- Carte -------------------------------------------------------------------------------------
# Colonnes de texte pour l'infobulle de la carte (pydeck ne sait pas formater les nombres).
prix["prix_txt"] = prix["prix"].map(lambda p: f"{p:.3f} €/L")
prix["age_txt"] = prix["maj"].map(lambda m: texte_anciennete(m, maintenant))
prix["ville_txt"] = prix["cp"] + " " + prix["ville"].str.title()
prix["couleur"] = couleurs_prix(prix["prix"])                # [R, V, B] pour chaque station

# Pydeck n'accepte que des colonnes simples (pas de dates) : on ne lui donne que l'utile.
colonnes_carte = ["longitude", "latitude", "couleur", "prix_txt", "age_txt", "adresse", "ville_txt"]
points = prix[colonnes_carte]
points_top5 = points.loc[top5.index]

couche_stations = pdk.Layer(
    "ScatterplotLayer",                                  # un disque par station
    data=points,
    get_position=["longitude", "latitude"],
    get_fill_color="couleur",
    get_radius=150,                                      # rayon en mètres…
    radius_min_pixels=3,                                 # …mais jamais moins de 3 pixels à l'écran
    radius_max_pixels=8,
    pickable=True,                                       # active l'infobulle au survol / toucher
    opacity=0.85,
)
couche_top5 = pdk.Layer(
    "ScatterplotLayer",                                  # les 5 meilleures, plus grosses et entourées
    data=points_top5,
    get_position=["longitude", "latitude"],
    get_fill_color="couleur",
    get_line_color=[20, 20, 20],
    stroked=True,
    line_width_min_pixels=2,
    get_radius=300,
    radius_min_pixels=8,
    pickable=True,
)
infobulle = {
    "html": "<b>{prix_txt}</b><br/>{adresse}<br/>{ville_txt}<br/><i>mis à jour {age_txt}</i>",
    "style": {"fontSize": "13px"},
}
# map_style=None : Streamlit choisit un fond de carte (Carto) clair ou sombre selon le thème.
st.pydeck_chart(
    pdk.Deck(layers=[couche_stations, couche_top5], initial_view_state=vue,
             tooltip=infobulle, map_style=None),
    height=520,
)
st.caption("🟢 pas cher → 🔴 cher (comparé aux autres stations affichées). "
           "Les points entourés sont le top 5. Survole ou touche un point pour voir le détail.")


# --- Pied de page : fraîcheur et source --------------------------------------------------------
derniere_collecte = tous_les_prix["releve"].max()
st.caption(
    f"Dernière collecte : {derniere_collecte:%d/%m/%Y à %H:%M} (heure de Paris). "
    f"{nb_perimes} prix non mis à jour depuis plus de {AGE_MAX_JOURS} jours sont masqués. "
    "Distances à vol d'oiseau."
)
st.caption(
    "Source : Ministère de l'Économie, [prix-carburants.gouv.fr](https://www.prix-carburants.gouv.fr/rubrique/opendata/), "
    "sous [Licence Ouverte v2.0](https://www.etalab.gouv.fr/licence-ouverte-open-licence/) (Etalab)."
)
