# pricing-grid-fr

Édition des grilles tarifaires Monier (Flask + Redis + openpyxl).

## Lancer l'application

```bash
poetry install
poetry run python app.py          # nécessite Redis + G_DRIVE dans .env
```

## Mode mock (sans Drive, sans exports SAP, sans Redis)

```bash
MOCK_MODE=1 poetry run python app.py
```

- données clients / produits / conditions SAP fictives (`src/pricing_grid_fr/mock_data.py`) ;
- Redis simulé en mémoire (`fakeredis`, dépendance de dev) ;
- fichiers générés dans `./_mock_drive/` (ignoré par git) ;
- `MOCK_LOAD_DELAY=1` (en plus de `MOCK_MODE=1`) ralentit le chargement d'une seconde par étape, pour voir le loader.

## Chargement des données

Au démarrage, le serveur répond tout de suite et charge les données en arrière-plan
(cache Redis, sinon fichiers sources). L'interface affiche un loader avec l'étape en cours ;
en cas d'échec, le message indique le fichier ou le service en cause et propose de réessayer.
Pendant le chargement, les routes de données répondent `503`.

- `GET /api/cache/status` : état du chargement (`idle`, `loading`, `ready`, `error`).
- `POST /api/cache/load` avec `{"force": true}` : relit les fichiers sources (bouton « Charger le cache »).
- `GET /api/clear-cache` : vide le cache Redis (bouton « Vider le cache »).

## Tests

```bash
poetry run pytest -q
```

## Types de grilles

| Type | Payload `/api/edit-grid` | Sortie |
|---|---|---|
| Individuelle | `{"type_grille": "individuelle", "clients_ids": [id, ...]}` | 1 fichier par client (+ grille dérog si applicable), dans `GM<année> - DR/GM<année> - DC/<dép>` |
| Consolidée | `{"type_grille": "consolidee", "niveau": "h1", "clients_ids": [[id, ...], [id, ...]]}` | 1 fichier par sous-liste (une ligne par agence × article, onglets Grille / Synthèse / Agences), pas de grille dérog |

Niveaux de regroupement (`niveau`) et dossier de dépôt :

| `niveau` | Regroupement | Dossier |
|---|---|---|
| `h1` | Hiérarchie Niv 1 | `Grilles Nationales` |
| `h2`, `h3` | Hiérarchie Niv 2 / 3 | `Grilles Régionales` |
| `dr` | Directeur Régional | racine du dossier DR |
| `dc` | Délégué Commercial | racine du dossier DC |

## Consultation de prix (tableau de bord)

Onglet « Consultation de prix » (lien direct : `/#consultation`, les filtres sont repris dans l'URL).

- **Décomposition du prix** (en part du prix public, remises en cascade) : remise de base ZD01,
  remise famille ZD03 PH6, remise article ZD03 article, effet des dérogations 73/74
  (case à cocher). La somme des contributions est exactement la remise totale.
- **Filtres interconnectés** : produit (H1, H2, H3, article) et client (DR, DC, hiérarchie Niv 1-3, client).
- **Granularité** de la décomposition et du box plot : H1, H2, H3, article, DR, DC, hiérarchie client, client.
  Au-delà de 24 groupes, les graphiques montrent les 12 plus et les 12 moins remisés ; la vue tableau les liste tous.
- Bridge (% ou € moyen par ligne), remise moyenne par type, dispersion (box plot), nuage de points
  (par client : ZD01 vs remise totale ; par article : prix public vs remise), détail trié, export CSV.
- Chaque graphique a une vue tableau (bouton « Tableau »).

Les moyennes sont des moyennes simples par ligne client × article : les volumes de vente ne sont
pas dans les données, aucune pondération n'est appliquée.

API : `GET /api/pricing/meta`, `GET /api/pricing/dashboard?<filtres>&granularity=&scatter=&derog=&sort=&desc=`,
`GET /api/pricing/export.csv?<filtres>&derog=`. Filtres : `h1 h2 h3 article dr dc ch1 ch2 ch3 client`.

Plotly (MIT) est embarqué dans `static/vendor/` : aucun accès à un CDN n'est nécessaire.
