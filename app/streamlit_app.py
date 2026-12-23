"""
FuelMap : page principale de l'application Streamlit.

Lancer en local, depuis la racine du dépôt :
    pip install -r app/requirements.txt
    streamlit run app/streamlit_app.py

Contenu de la page (volontairement simple) :
  1. un filtre carburant (liste déroulante), une adresse ou une commune, et un rayon ;
     puis une phrase de conseil qui dit où aller faire le plein ;
  2. le top 5 des stations : classées par « vrai coût » (plein + détour) autour d'un lieu,
     ou par prix au litre sur toute la France ;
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
from adresses import chercher_adresses  # noqa: E402
from donnees import (  # noqa: E402  (import placé après la ligne ci-dessus, c'est voulu)
    AGE_MAX_JOURS,
    CONSO_DEFAUT,
    FUSEAU,
    LITRES_PLEIN_DEFAUT,
    SEUIL_DETOUR_DEFAUT,
    NOMS_CARBURANTS,
    chercher_lieu_local,
    couleurs_prix,
    distance_km,
    garder_prix_recents,
    lire_prix_actuels,
    phrase_conseil,
    station_conseillee,
    texte_anciennete,
    vrai_cout,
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


# Même idée pour les adresses : un texte déjà cherché n'est pas redemandé au service
# pendant 24 h (ttl en secondes). Moins d'attente, et moins d'appels au service public.
@st.cache_data(ttl=86400, show_spinner="Recherche de l'adresse…")
def chercher_adresses_en_cache(texte: str) -> pd.DataFrame:
    return chercher_adresses(texte)


def texte_station(lignes: pd.DataFrame) -> pd.Series:
    """Texte de la colonne Station : « Intermarché · Taden, Le Pré Des Landes ».

    L'enseigne d'abord (quand on la connaît), puis la ville, puis l'adresse : sur un téléphone,
    seul le début du texte est visible, et c'est la partie la plus parlante.
    """
    lieu_station = lignes["ville"].str.title() + ", " + lignes["adresse"].str.title()
    prefixe = (lignes["enseigne"].astype("string") + " · ").fillna("")   # vide si enseigne inconnue
    return prefixe + lieu_station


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

# Plan B : la liste des villes qui ont une station (comme dans la v1). Elle ne sert que si
# le service d'adresses ne répond pas. Centre d'une ville = moyenne des coordonnées de ses stations.
lieux_locaux = (
    tous_les_prix.drop_duplicates("station_id")
    .groupby(["cp", "ville"], as_index=False)[["latitude", "longitude"]]
    .mean()
)
lieux_locaux["libelle"] = lieux_locaux["cp"] + " " + lieux_locaux["ville"].str.title()   # ex. "69001 Lyon"

with col_lieu:
    # Champ de texte libre : une commune (« Rennes ») ou une adresse complète.
    # Le texte est envoyé quand on appuie sur Entrée ou qu'on quitte le champ.
    texte_lieu = st.text_input(
        "Autour de",
        placeholder="Adresse ou commune, ex. « Rennes » ou « 21 rue du Bignon, Chantepie »",
    ).strip()

# On cherche le texte tapé et on propose les résultats dans une liste.
centre = None                                                # point de départ (None = toute la France)
lieu = None                                                  # nom lisible du point de départ
if texte_lieu:
    try:
        resultats = chercher_adresses_en_cache(texte_lieu)
    except Exception:                                        # service injoignable, trop lent, en panne…
        st.warning("Le service d'adresses ne répond pas : recherche limitée aux villes qui ont une station.")
        resultats = chercher_lieu_local(texte_lieu, lieux_locaux).assign(type="ville")

    if resultats.empty:
        st.warning(f"Aucun lieu trouvé pour « {texte_lieu} ». Vérifie l'orthographe ou ajoute le code postal.")
    else:
        # Le service peut hésiter (la ville de Rennes, mais aussi une « rue de Rennes » ailleurs…) :
        # on montre ses 5 meilleures propositions, la plus probable en premier.
        choix = st.selectbox(
            "Lieu trouvé (le plus probable en premier)",
            options=resultats.index,
            format_func=lambda i: f"{resultats.loc[i, 'libelle']} ({resultats.loc[i, 'type']})",
        )
        centre = resultats.loc[choix]
        lieu = centre["libelle"]

with col_rayon:
    rayon = st.slider("Rayon (km)", min_value=2, max_value=50, value=10, disabled=lieu is None)


# --- Sélection des stations à afficher ----------------------------------------------------
# 1) le carburant choisi ; 2) seulement les prix mis à jour récemment (voir donnees.py).
prix = tous_les_prix[tous_les_prix["carburant"] == carburant]
nb_avant_filtre = len(prix)
prix = garder_prix_recents(prix, maintenant).copy()
nb_perimes = nb_avant_filtre - len(prix)                     # combien on a écarté

if lieu is not None:
    # Distance de chaque station au lieu choisi, calculée en une fois pour toutes.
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

# --- Hypothèses du « vrai coût » ----------------------------------------------------------
# Une station moins chère mais loin peut coûter plus cher au final, à cause du carburant
# brûlé pour y aller et revenir. Ce calcul n'a de sens qu'autour d'un lieu choisi.
if lieu is not None:
    # st.expander : un bloc repliable, pour ne pas encombrer la page principale.
    with st.expander("⚙️ Hypothèses du calcul (plein, consommation, détour)"):
        h1, h2, h3 = st.columns(3)
        litres_plein = h1.number_input(
            "Litres mis dans le réservoir", min_value=5, max_value=120,
            value=LITRES_PLEIN_DEFAUT, step=5,
        )
        conso = h2.number_input(
            "Consommation (L/100 km)", min_value=2.0, max_value=25.0,
            value=CONSO_DEFAUT, step=0.5,
        )
        # En dessous de ce gain, on conseille la plus proche : le temps passé à rouler compte aussi.
        seuil = h3.number_input(
            "Gain minimum pour un détour (€)", min_value=0.0, max_value=20.0,
            value=SEUIL_DETOUR_DEFAUT, step=0.5,
            help="Une station plus loin n'est conseillée que si elle fait gagner au moins ce montant.",
        )
        st.caption(
            "Vrai coût = prix au litre × (litres du plein + litres brûlés pour l'aller-retour). "
            "Distances à vol d'oiseau : la vraie route est un peu plus longue, "
            "donc le coût réel du détour est en général un peu plus élevé."
        )

    # Calcul pour toutes les stations du rayon d'un coup (colonnes entières, sans boucle).
    prix["vrai_cout"] = vrai_cout(prix["prix"], prix["distance_km"], litres_plein, conso)

    # La station la plus proche sert de point de comparaison : c'est celle où l'on irait
    # « par défaut », sans réfléchir. idxmin() donne l'étiquette de la ligne de distance minimale.
    plus_proche = prix.loc[prix["distance_km"].idxmin()]
    # Économie = ce que coûte la plus proche − ce que coûte cette station (positif = on gagne).
    prix["economie"] = plus_proche["vrai_cout"] - prix["vrai_cout"]

    # Top 5 : le vrai coût le plus bas d'abord ; à égalité, la plus proche.
    top5 = prix.sort_values(["vrai_cout", "distance_km"]).head(5)
else:
    plus_proche = None
    top5 = prix.sort_values("prix").head(5)                  # toute la France : prix au litre seul


# --- Phrase de conseil (sous les champs, au-dessus du reste : c'est la réponse à la question) ---
if lieu is not None:
    meilleure = top5.iloc[0]                                 # 1re ligne du classement par vrai coût
    st.success(phrase_conseil(meilleure, plus_proche, litres_plein, NOMS_CARBURANTS[carburant], seuil))
    conseillee = station_conseillee(meilleure, plus_proche, seuil)   # pour le 🏆 du tableau
else:
    st.info("👉 Indique une adresse ou une commune pour savoir où faire le plein au meilleur prix, détour compris.")


# --- Chiffres clés -------------------------------------------------------------------------
# Un conteneur « horizontal » plutôt que st.columns : sur téléphone, st.columns empile les
# 3 chiffres l'un sous l'autre (presque un écran entier). Ici ils restent côte à côte
# tant qu'ils tiennent, et passent à la ligne seulement si l'écran est vraiment trop étroit.
with st.container(horizontal=True, gap="medium"):
    # L'unité va dans le titre (« €/L ») pour des nombres courts : les 3 tiennent sur un téléphone.
    st.metric("Meilleur prix (€/L)", f"{prix['prix'].min():.3f}", width="content")
    st.metric("Prix médian (€/L)", f"{prix['prix'].median():.3f}", width="content",
              help="La moitié des stations est moins chère que ce prix, l'autre moitié plus chère.")
    st.metric("Stations", f"{len(prix):,}".replace(",", " "), width="content",
              help=f"Stations {zone} qui vendent ce carburant.")


# --- Top 5 (avant la carte : c'est l'information la plus utile) ---------------------------
if lieu is not None:
    st.subheader(f"Top 5 {NOMS_CARBURANTS[carburant]} : plein de {litres_plein} L, détour compris")
    # La plus proche est toujours affichée : si elle n'est pas dans le top 5, on l'ajoute en bas.
    lignes = top5
    if plus_proche.name not in top5.index:                   # .name = étiquette de la ligne
        lignes = pd.concat([top5, prix.loc[[plus_proche.name]]])
    # Petit repère pour la meilleure station et la plus proche (parfois la même).
    # Juste un symbole, pour garder la colonne étroite sur téléphone (légende sous le tableau).
    reperes = pd.Series("", index=lignes.index)
    reperes[conseillee.name] = "🏆"                          # la station conseillée (seuil compris)
    reperes[plus_proche.name] = reperes[plus_proche.name] + "📍"
    # Ordre des colonnes : la station juste après le repère, pour qu'on la voie même sur
    # un écran étroit ; les détails suivent (on les fait défiler sur le côté si besoin).
    tableau = pd.DataFrame({
        "": reperes,
        "Station": texte_station(lignes),                    # enseigne, puis ville, puis adresse
        "Vrai coût (€)": lignes["vrai_cout"],
        "Prix (€/L)": lignes["prix"],
        "Km": lignes["distance_km"].round(1),
        "Économie vs la plus proche (€)": lignes["economie"],
        "Mis à jour": lignes["maj"].map(lambda m: texte_anciennete(m, maintenant)),
    })
    formats = {
        # pinned=True : colonne « épinglée », elle reste visible quand on fait défiler le tableau
        # sur le côté (utile sur téléphone, où toutes les colonnes ne tiennent pas).
        "": st.column_config.TextColumn(width=40, pinned=True),
        "Station": st.column_config.TextColumn(width=220, pinned=True),   # en pixels : un compromis téléphone / ordinateur
        "Vrai coût (€)": st.column_config.NumberColumn(format="%.2f"),
        # %+.2f affiche toujours le signe : +1.20 (on gagne) ou -0.85 (on perd).
        "Économie vs la plus proche (€)": st.column_config.NumberColumn(format="%+.2f"),
        "Prix (€/L)": st.column_config.NumberColumn(format="%.3f"),
    }
else:
    st.subheader(f"Top 5 {NOMS_CARBURANTS[carburant]} en France (prix au litre)")
    st.caption("Choisis un lieu dans « Autour de » pour classer les stations par vrai coût, détour compris.")
    tableau = pd.DataFrame({
        "Prix (€/L)": top5["prix"],
        "Station": texte_station(top5) + " (" + top5["cp"] + ")",
        "Mis à jour": top5["maj"].map(lambda m: texte_anciennete(m, maintenant)),
    })
    formats = {"Prix (€/L)": st.column_config.NumberColumn(format="%.3f")}
st.dataframe(tableau, hide_index=True, column_config=formats)
if lieu is not None:
    st.caption("🏆 station conseillée, 📍 la plus proche. "
               "Économie positive : cette station revient moins cher que la plus proche, détour compris. "
               "Négative : le détour coûte plus qu'il ne fait gagner.")


# --- Carte -------------------------------------------------------------------------------------
# Colonnes de texte pour l'infobulle de la carte (pydeck ne sait pas formater les nombres).
prix["prix_txt"] = prix["prix"].map(lambda p: f"{p:.3f} €/L")
prix["age_txt"] = prix["maj"].map(lambda m: texte_anciennete(m, maintenant))
prix["ville_txt"] = prix["cp"] + " " + prix["ville"].str.title()
# Enseigne en gras sur sa propre ligne, ou rien si on ne la connaît pas.
prix["enseigne_txt"] = ("<b>" + prix["enseigne"].astype("string") + "</b><br/>").fillna("")
# Couleur [R, V, B] de chaque station : selon le vrai coût autour d'un lieu (pour que la carte
# raconte la même chose que le tableau), sinon selon le prix au litre.
prix["couleur"] = couleurs_prix(prix["vrai_cout"] if lieu is not None else prix["prix"])
# Ligne en plus dans l'infobulle quand un lieu est choisi (sinon texte vide).
if lieu is not None:
    prix["cout_txt"] = prix.apply(
        lambda r: f"Vrai coût : {r['vrai_cout']:.2f} € ({r['distance_km']:.1f} km)<br/>", axis=1)
else:
    prix["cout_txt"] = ""

# Pydeck n'accepte que des colonnes simples (pas de dates) : on ne lui donne que l'utile.
colonnes_carte = ["longitude", "latitude", "couleur", "prix_txt", "cout_txt", "age_txt", "enseigne_txt", "adresse", "ville_txt"]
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
couches = [couche_stations, couche_top5]
if lieu is not None:
    # La station la plus proche : un anneau bleu (sans remplissage) autour de son point.
    couches.append(pdk.Layer(
        "ScatterplotLayer",
        data=points.loc[[plus_proche.name]],
        get_position=["longitude", "latitude"],
        filled=False,
        stroked=True,
        get_line_color=[30, 100, 220],
        line_width_min_pixels=3,
        get_radius=450,
        radius_min_pixels=12,
        pickable=False,
    ))
    # Le lieu choisi : un petit point bleu plein, comme « vous êtes ici ».
    couches.append(pdk.Layer(
        "ScatterplotLayer",
        data=pd.DataFrame({"longitude": [centre["longitude"]], "latitude": [centre["latitude"]]}),
        get_position=["longitude", "latitude"],
        get_fill_color=[30, 100, 220],
        get_line_color=[255, 255, 255],
        stroked=True,
        line_width_min_pixels=2,
        get_radius=100,
        radius_min_pixels=6,
        pickable=False,
    ))

infobulle = {
    "html": "<b>{prix_txt}</b><br/>{cout_txt}{enseigne_txt}{adresse}<br/>{ville_txt}<br/><i>mis à jour {age_txt}</i>",
    "style": {"fontSize": "13px"},
}
# Fond de carte « Voyager » de Carto : clair, avec les noms des rues et des villes.
# Gratuit et sans clé (c'est le même fournisseur que le fond par défaut de Streamlit).
st.pydeck_chart(
    pdk.Deck(layers=couches, initial_view_state=vue,
             tooltip=infobulle, map_style=pdk.map_styles.CARTO_ROAD),
    height=520,
)
st.caption(("🟢 vrai coût bas → 🔴 vrai coût élevé" if lieu is not None else "🟢 pas cher → 🔴 cher")
           + " (comparé aux autres stations affichées). "
           "Les points entourés de noir sont le top 5"
           + (", l'anneau bleu la station la plus proche, le point bleu le lieu choisi" if lieu is not None else "")
           + ". Survole ou touche un point pour voir le détail.")


# --- Pied de page : fraîcheur et source --------------------------------------------------------
derniere_collecte = tous_les_prix["releve"].max()
st.caption(
    f"Dernière collecte : {derniere_collecte:%d/%m/%Y à %H:%M} (heure de Paris). "
    f"{nb_perimes} prix non mis à jour depuis plus de {AGE_MAX_JOURS} jours sont masqués. "
    "Distances à vol d'oiseau."
)
st.caption(
    "Adresses : service de géocodage de la Géoplateforme (IGN, Base Adresse Nationale). "
    "Le texte tapé est envoyé à ce service public pour trouver le lieu ; FuelMap n'enregistre rien. "
    "Fond de carte © [CARTO](https://carto.com/attributions), © [OpenStreetMap](https://www.openstreetmap.org/copyright). "
    "Enseignes des stations : © les contributeurs d'[OpenStreetMap](https://www.openstreetmap.org/copyright) "
    "(licence ODbL), via [data.gouv.fr](https://www.data.gouv.fr/datasets/stations-service-1)."
)
st.caption(
    "Source : Ministère de l'Économie, [prix-carburants.gouv.fr](https://www.prix-carburants.gouv.fr/rubrique/opendata/), "
    "sous [Licence Ouverte v2.0](https://www.etalab.gouv.fr/licence-ouverte-open-licence/) (Etalab)."
)
