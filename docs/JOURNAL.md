# Journal de bord FuelMap

Ce fichier raconte le projet étape par étape, en mots simples.
Pour chaque étape : **ce qu'on a fait**, **pourquoi**, **comment ça marche** et **ce qui reste**.
On ajoute une section à chaque nouvelle étape.

---

## Étape 0 : l'idée (3 décembre 2026)

**Ce qu'on a fait.** On a fixé le projet dans une fiche : suivre le prix des carburants dans toute la France, quasi en temps réel, et aider quelqu'un à trouver vite la station la moins chère près de chez lui.

**Pourquoi.** Décider avant de coder évite de changer d'avis en plein milieu. La page principale restera simple : une carte, le meilleur prix, un filtre par carburant.

**Les outils choisis.**
- **Python** pour récupérer et nettoyer les données.
- **GitHub Actions** pour lancer la collecte toute seule, toutes les heures, même ordinateur éteint.
- **Google Colab** pour explorer les données.
- **Streamlit** pour l'application avec la carte.

---

## Étape 1 : le dépôt GitHub (3 décembre 2026)

**Ce qu'on a fait.** On a créé le dépôt public [medhi-benoist/fuelmap](https://github.com/medhi-benoist/fuelmap).

**Pourquoi ces réglages.**
- **Public** : c'est un projet de portfolio, il doit être visible.
- **Licence MIT** : tout le monde peut réutiliser le code, à condition de citer l'auteur.
- **.gitignore Python** : une liste de fichiers que Git doit ignorer (fichiers temporaires de Python, environnements virtuels). Le dépôt reste propre.

---

## Étape 2 : vérifier la source des données (3 décembre 2026)

**Ce qu'on a fait.** On a téléchargé un vrai relevé de la source officielle pour vérifier les chiffres au lieu de les supposer.

**Ce qu'on a appris.**
- La source est le flux open data du gouvernement (`donnees.roulez-eco.fr`). Il est **mis à jour toutes les 10 minutes**.
- Il contient environ **9 800 stations** et **33 500 couples station × carburant**.
- Les prix bougent peu : environ **2 % des prix changent en une heure** (à peu près 13 900 changements par jour).
- La licence est la **Licence Ouverte Etalab v2** : on peut tout réutiliser, à condition de **citer la source**.

**Pourquoi c'est important.** Collecter toutes les heures une source qui change toutes les 10 minutes est raisonnable. Et comme peu de prix bougent, cela a orienté le choix du stockage (étape suivante).

---

## Étape 3 : choisir comment stocker l'historique (3 décembre 2026)

**Le problème.** Si on enregistre à chaque heure la photo complète des 33 500 prix, on obtient 24 millions de lignes par mois, alors que 98 % sont identiques à l'heure d'avant.

**La décision.** On ne garde **que les prix qui ont changé**.

| | Photo complète chaque heure | Changements seuls |
|---|---|---|
| Lignes par mois | ~24 millions | ~450 000 |
| Taille par mois (Parquet) | ~130 Mo | ~4 Mo |

On ne perd aucune information : pour connaître le prix à une heure donnée, on prend le dernier changement avant cette heure.

**Comment c'est rangé.**
- **Un fichier par jour**, dans des dossiers année / mois : `data/prix/2026/12/2026-12-04.parquet`.
- **Parquet** est un format de fichier « en colonnes », compressé. Il est beaucoup plus léger qu'un CSV et se lit très vite.
- **DuckDB** est une petite base de données qui sait lire tous ces fichiers Parquet d'un coup, avec du SQL, sans serveur. Elle marche aussi bien dans Colab que dans Streamlit.
- Les infos fixes des stations (adresse, coordonnées GPS, horaires, services) sont dans une petite table à part : `data/stations.parquet`.

---

## Étape 4 : le script de collecte automatique (3 et 4 décembre 2026)

**Ce qu'on a fait.** Trois briques, proposées dans la [pull request #1](https://github.com/medhi-benoist/fuelmap/pull/1) :

1. **`collecte.py`**, le script Python (commenté ligne par ligne). À chaque passage, il :
   - télécharge le fichier officiel (un zip d'environ 1 Mo qui contient un XML) ;
   - le transforme en deux tableaux : les stations et les prix ;
   - compare les prix avec ceux déjà enregistrés et **garde seulement ceux qui ont changé** ;
   - les ajoute au fichier Parquet du jour.
2. **`.github/workflows/collecte.yml`**, la « recette » pour GitHub Actions. Elle dit à GitHub : toutes les heures (à la 17e minute), démarre une machine dans le cloud, installe Python, lance les tests, lance la collecte, puis enregistre les nouveaux fichiers dans le dépôt. Un bouton « Run workflow » permet aussi de lancer une collecte à la main.
3. **3 tests automatiques** (`tests/`), sur un petit extrait réel de 6 stations. Ils vérifient que le script lit bien le fichier et ne garde que les vrais changements.

**Deux pièges trouvés et corrigés.**
- **Les accents** : le fichier dit être encodé en ISO-8859-1, mais contient en fait des caractères Windows (cp1252). On le lit donc en cp1252, sinon certains noms de villes sortent abîmés.
- **Les heures** : les dates de mise à jour sont en heure de Paris. On les enregistre avec le fuseau `Europe/Paris` pour ne pas se tromper d'une ou deux heures.

**Ce qu'on a vérifié.** Sur la pull request, GitHub a lancé les tests et un essai à blanc sur le vrai flux (sans rien enregistrer) : **tout est passé au vert**. Les serveurs de GitHub arrivent donc bien à télécharger la source.

**Ce qui reste.**
- **Fusionner la pull request #1** (c'est toi qui cliques sur « Merge » sur GitHub). La collecte horaire ne démarre qu'une fois le code sur la branche `main`.
- **Vérifier les premiers relevés** : quelques heures après, regarder l'onglet « Actions » du dépôt (chaque passage doit être vert) et le dossier `data/` (les premiers fichiers Parquet doivent apparaître).
- À savoir : GitHub ne garantit pas l'heure exacte des tâches planifiées. Un passage peut arriver avec quelques minutes de retard, ou plus rarement être sauté. Comme la source garde la date de chaque changement, ce n'est pas grave pour nos données.

---

## Prochaines étapes (d'après la fiche projet)

5. Laisser tourner la collecte environ une semaine, puis explorer les données dans Google Colab.
6. Première version Streamlit : la carte des stations et le meilleur prix, avec un filtre par carburant.
7. Le bandeau d'alerte dans l'application et les réglages retenus dans le navigateur.
8. Plus tard : page pétrole brut et autres pages secondaires.
