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
- fichiers générés dans `./_mock_drive/` (ignoré par git).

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
