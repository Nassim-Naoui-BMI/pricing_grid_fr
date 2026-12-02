document.addEventListener("DOMContentLoaded", async () => {

    // 0. BOUTONS DU CACHE (actifs même pendant le chargement)
    document.getElementById('btn-load-cache').addEventListener('click', () => {
        if (confirm("Recharger toutes les données depuis les fichiers sources ?\nL'application sera indisponible pendant le chargement.")) {
            DataStatus.reload();
        }
    });
    document.getElementById('btn-clear-cache').addEventListener('click', async () => {
        if (!confirm('Vider le cache Redis ?\nLes données actuelles restent utilisées ; elles seront relues depuis les fichiers sources au prochain démarrage.')) return;
        const res = await fetch('/api/clear-cache');
        alert(res.ok ? 'Cache Redis vidé.' : `Erreur ${res.status} lors du vidage du cache.`);
    });

    // 1. CHARGEMENT DES DONNÉES
    // On attend la fin de la mise en cache (loader affiché pendant ce temps).
    // (plus de copie dans localStorage : inutile et limité à ~5 Mo par navigateur)
    await DataStatus.ready();
    const [clients, groupLevels] = await Promise.all([
        getJSON("/customer/catalogue").then(d => d || []),
        getJSON("/api/group-levels").then(d => d || []),
    ]);
    const levelsByKey = Object.fromEntries(groupLevels.map(l => [l.key, l]));

    const DESTINATIONS = {
        national: "Grilles Nationales",
        regional: "Grilles Régionales",
        dr: "Racine des dossiers DR",
        dc: "Racine des dossiers DC",
    };

    // Éléments du DOM
    const elements = {
        search: document.getElementById('search-client'),
        autocompleteList: document.getElementById('autocomplete-list'),
        dr: document.getElementById('filter-dr'),
        dc: document.getElementById('filter-dc'),
        dep: document.getElementById('filter-dep'),
        h1: document.getElementById('filter-h1'),
        h2: document.getElementById('filter-h2'),
        h3: document.getElementById('filter-h3'),
        typeGrille: document.getElementById('type-grille'),
        niveau: document.getElementById('niveau'),
        niveauGroup: document.getElementById('niveau-group'),
        consolideeInfo: document.getElementById('consolidee-info'),
        destinationLabel: document.getElementById('destination-label'),
        tableTitle: document.getElementById('table-title'),
        tableHead: document.querySelector('#clients-table thead'),
        tableBody: document.querySelector('#clients-table tbody'),
    };

    // Recherche textuelle dans chaque filtre
    ['dr', 'dc', 'dep', 'h1', 'h2', 'h3'].forEach(key => Combobox.enhance(elements[key]));

    // État de l'écran
    let filteredClients = [];
    let currentGroups = [];             // [{key, label, ids, dr}]
    const excludedGroups = new Set();   // groupes décochés par l'utilisateur

    const isConsolidee = () => elements.typeGrille.value === 'consolidee';
    const currentLevel = () => levelsByKey[elements.niveau.value];

    // Sélecteur "Regroupement" (alimenté par l'API -> une seule source de vérité)
    groupLevels.forEach(level => {
        const opt = document.createElement('option');
        opt.value = level.key;
        opt.textContent = level.label;
        elements.niveau.appendChild(opt);
    });

    // Petit utilitaire : crée un élément avec du texte (pas d'innerHTML sur les données)
    function el(tag, text, className) {
        const node = document.createElement(tag);
        if (text !== undefined && text !== null) node.textContent = text;
        if (className) node.className = className;
        return node;
    }

    // 2. LOGIQUE D'AUTOCOMPLÉTION
    elements.search.addEventListener('input', function () {
        const val = this.value.toLowerCase();
        elements.autocompleteList.innerHTML = '';

        if (!val) {
            applyFilters();
            return;
        }

        const matches = clients.filter(c => {
            const nomClient = c.nom_client ? String(c.nom_client).toLowerCase() : "";
            const idExterne = c.id_externe ? String(c.id_externe).toLowerCase() : "";
            return nomClient.includes(val) || idExterne.includes(val);
        }).slice(0, 10);

        matches.forEach(match => {
            const li = document.createElement('li');
            li.appendChild(el('strong', match.id_externe));
            li.appendChild(document.createTextNode(` - ${match.nom_client}`));
            li.addEventListener('click', () => {
                elements.search.value = match.id_externe; // Rempli avec l'ID précis
                elements.autocompleteList.innerHTML = '';
                applyFilters(); // Déclenche le filtre général
            });
            elements.autocompleteList.appendChild(li);
        });

        applyFilters(); // Applique le filtre en cours de frappe
    });

    // Fermer l'autocomplétion si on clique en dehors
    document.addEventListener('click', (e) => {
        if (!e.target.closest('.autocomplete-container')) {
            elements.autocompleteList.innerHTML = '';
        }
    });

    // 3. LOGIQUE DES FILTRES
    function getUniqueValues(data, key) {
        return [...new Set(data.map(item => item[key]))].filter(Boolean).sort();
    }

    function populateSelect(selectElement, options, currentValue) {
        selectElement.innerHTML = '<option value="">Toutes / Tous</option>';
        options.forEach(opt => {
            const optionEl = el('option', opt);
            optionEl.value = opt;
            if (opt === currentValue) optionEl.selected = true;
            selectElement.appendChild(optionEl);
        });
    }

    function applyFilters() {
        const searchVal = elements.search.value.toLowerCase();
        const drVal = elements.dr.value;
        const dcVal = elements.dc.value;
        const depVal = elements.dep.value;
        const h1Val = elements.h1.value;
        const h2Val = elements.h2.value;
        const h3Val = elements.h3.value;

        filteredClients = clients.filter(client => {
            const nomClient = client.nom_client ? String(client.nom_client).toLowerCase() : "";
            const idExterne = client.id_externe ? String(client.id_externe).toLowerCase() : "";
            const matchSearch = nomClient.includes(searchVal) || idExterne.includes(searchVal);
            const matchDr = drVal ? client.dr === drVal : true;
            const matchDc = dcVal ? client.dc === dcVal : true;
            const matchDep = depVal ? client.code_dep === depVal : true;
            const matchH1 = h1Val ? client.cust_sales_level_1 === h1Val : true;
            const matchH2 = h2Val ? client.cust_sales_level_2 === h2Val : true;
            const matchH3 = h3Val ? client.cust_sales_level_3 === h3Val : true;

            return matchSearch && matchDr && matchDc && matchDep && matchH1 && matchH2 && matchH3;
        });

        populateSelect(elements.dr, getUniqueValues(filteredClients, 'dr'), drVal);
        populateSelect(elements.dc, getUniqueValues(filteredClients, 'dc'), dcVal);
        populateSelect(elements.dep, getUniqueValues(filteredClients, 'code_dep'), depVal);
        populateSelect(elements.h1, getUniqueValues(filteredClients, 'cust_sales_level_1'), h1Val);
        populateSelect(elements.h2, getUniqueValues(filteredClients, 'cust_sales_level_2'), h2Val);
        populateSelect(elements.h3, getUniqueValues(filteredClients, 'cust_sales_level_3'), h3Val);

        render();
    }

    // 4. REGROUPEMENT (GRILLES CONSOLIDÉES)
    // Chaque valeur distincte du niveau choisi parmi les clients filtrés = 1 groupe.
    // Pour Niv 2 / Niv 3, le groupe est identifié par son chemin complet
    // (Niv 1 > Niv 2 > Niv 3) : un même nom sous deux parents = deux groupes,
    // affichés avec leur parent en préfixe (même règle que le serveur).
    // Les clients sans valeur pour ce niveau ne peuvent pas être regroupés.
    const pathOf = (client, level) => [...(level.parents || []), level.column].map(c => client[c] ?? '');

    function ambiguousValues(level) {
        const paths = new Map();   // valeur -> ensemble des chemins de parents
        clients.forEach(c => {
            const value = c[level.column];
            if (!value) return;
            if (!paths.has(value)) paths.set(value, new Set());
            paths.get(value).add(JSON.stringify(pathOf(c, level).slice(0, -1)));
        });
        return new Set([...paths].filter(([, p]) => p.size > 1).map(([v]) => v));
    }

    function computeGroups(data, level) {
        const ambiguous = ambiguousValues(level);
        const groups = new Map();
        data.forEach(client => {
            const value = client[level.column];
            if (!value) return;
            const path = pathOf(client, level);
            const key = JSON.stringify(path);
            if (!groups.has(key)) {
                const label = ambiguous.has(value) ? path.filter(Boolean).join(' - ') : value;
                groups.set(key, { key, label, ids: [], dr: client.dr });
            }
            groups.get(key).ids.push(client.id_externe);
        });
        return [...groups.values()].sort((a, b) => String(a.label).localeCompare(String(b.label)));
    }

    function selectedGroups() {
        return currentGroups.filter(g => !excludedGroups.has(g.key));
    }

    // 5. AFFICHAGE DU TABLEAU
    function setHead(columns) {
        elements.tableHead.innerHTML = '';
        const tr = document.createElement('tr');
        columns.forEach(col => tr.appendChild(col instanceof Node ? col : el('th', col)));
        elements.tableHead.appendChild(tr);
    }

    function render() {
        const consolidee = isConsolidee();
        elements.niveauGroup.classList.toggle('hidden', !consolidee);
        elements.consolideeInfo.classList.toggle('hidden', !consolidee);
        consolidee ? renderGroupsTable() : renderClientsTable();
    }

    function renderClientsTable() {
        currentGroups = [];
        setHead(['ID Externe', 'Nom Client', 'Dép.', 'DC']);
        elements.tableTitle.textContent = `Clients correspondants (${filteredClients.length})`;

        // Construction hors DOM puis insertion unique (évite un reflow par ligne)
        const fragment = document.createDocumentFragment();
        filteredClients.forEach(client => {
            const tr = document.createElement('tr');
            [client.id_externe, client.nom_client, client.code_dep, client.dc]
                .forEach(v => tr.appendChild(el('td', v)));
            fragment.appendChild(tr);
        });
        elements.tableBody.replaceChildren(fragment);
    }

    function renderGroupsTable() {
        const level = currentLevel();
        if (!level) return;
        currentGroups = computeGroups(filteredClients, level);
        elements.destinationLabel.textContent = DESTINATIONS[level.destination] || level.destination;

        // Case "tout cocher"
        const thCheck = el('th', null, 'col-check');
        const checkAll = document.createElement('input');
        checkAll.type = 'checkbox';
        const nbSelected = selectedGroups().length;
        checkAll.checked = currentGroups.length > 0 && nbSelected === currentGroups.length;
        checkAll.indeterminate = nbSelected > 0 && nbSelected < currentGroups.length;
        checkAll.addEventListener('change', () => {
            currentGroups.forEach(g => checkAll.checked ? excludedGroups.delete(g.key) : excludedGroups.add(g.key));
            renderGroupsTable();
        });
        thCheck.appendChild(checkAll);

        const showDr = level.destination === 'dc';
        setHead([thCheck, level.label, 'Nb agences', ...(showDr ? ['DR'] : []), 'Aperçu des agences']);

        const fragment = document.createDocumentFragment();
        currentGroups.forEach(group => {
            const excluded = excludedGroups.has(group.key);
            const tr = el('tr', null, excluded ? 'group-excluded' : '');

            const tdCheck = el('td', null, 'col-check');
            const cb = document.createElement('input');
            cb.type = 'checkbox';
            cb.checked = !excluded;
            cb.addEventListener('change', () => {
                cb.checked ? excludedGroups.delete(group.key) : excludedGroups.add(group.key);
                renderGroupsTable();
            });
            tdCheck.appendChild(cb);
            tr.appendChild(tdCheck);

            tr.appendChild(el('td', group.label));
            tr.appendChild(el('td', group.ids.length));
            if (showDr) tr.appendChild(el('td', group.dr));
            const preview = group.ids.slice(0, 5).join(', ') + (group.ids.length > 5 ? ', …' : '');
            tr.appendChild(el('td', preview));
            fragment.appendChild(tr);
        });
        elements.tableBody.replaceChildren(fragment);

        const selected = selectedGroups();
        const nbAgences = selected.reduce((n, g) => n + g.ids.length, 0);
        const sansNiveau = filteredClients.filter(c => !c[level.column]).length;
        elements.tableTitle.textContent =
            `Groupes sélectionnés (${selected.length} / ${currentGroups.length}) · ${nbAgences} agence(s)` +
            (sansNiveau ? ` · ${sansNiveau} client(s) sans ${level.label} ignoré(s)` : '');
    }

    // Attacher les événements aux filtres
    ['dr', 'dc', 'dep', 'h1', 'h2', 'h3'].forEach(key => {
        elements[key].addEventListener('change', applyFilters);
    });
    elements.typeGrille.addEventListener('change', render);
    elements.niveau.addEventListener('change', () => {
        excludedGroups.clear(); // les groupes changent de nature avec le niveau
        render();
    });

    applyFilters(); // Initialisation au démarrage

    // 6. GESTION DU TERMINAL ET DU JOB
    const terminal = document.getElementById('terminal-sidebar');
    const terminalContent = document.getElementById('terminal-content');
    const btnLaunchJob = document.getElementById('btn-launch-job');

    function logToTerminal(message, type = 'info') {
        const div = el('div', `[${new Date().toLocaleTimeString()}] ${message}`, `log log-${type}`);
        terminalContent.appendChild(div);
        terminalContent.scrollTop = terminalContent.scrollHeight; // Auto-scroll
    }

    document.getElementById('close-terminal').addEventListener('click', () => {
        terminal.classList.remove('open');
    });

    function buildPayload() {
        const base = {
            marque: document.getElementById('marque').value,
            type_grille: elements.typeGrille.value,
        };
        if (isConsolidee()) {
            // [[group_1], [group_2], ...] : 1 sous-liste = 1 grille consolidée
            return { ...base, niveau: elements.niveau.value, clients_ids: selectedGroups().map(g => g.ids) };
        }
        return { ...base, clients_ids: filteredClients.map(c => c.id_externe) };
    }

    btnLaunchJob.addEventListener('click', () => {
        const payload = buildPayload();
        if (payload.clients_ids.length === 0) {
            alert(isConsolidee()
                ? "Veuillez sélectionner au moins un groupe pour générer une grille consolidée."
                : "Veuillez sélectionner au moins un client pour générer une grille.");
            return;
        }
        console.log(payload);

        // Ouverture du terminal et préparation de l'UI
        terminal.classList.add('open');
        terminalContent.innerHTML = '';
        btnLaunchJob.disabled = true;   // Empêche le double clic pendant le traitement

        const description = isConsolidee()
            ? `${payload.clients_ids.length} grille(s) consolidée(s) par ${currentLevel().label}`
            : `${payload.clients_ids.length} client(s)`;
        logToTerminal('Initialisation de la requête...', 'info');
        logToTerminal(`Génération pour ${description} (Marque: ${payload.marque}, Type: ${payload.type_grille})...`, 'warning');

        const finish = (evtSource) => {
            evtSource.close();
            btnLaunchJob.disabled = false;
        };

        // 1. On ouvre d'abord le flux de logs, puis on lance le job une fois le flux
        //    connecté : aucun log émis par le worker au démarrage n'est perdu.
        const evtSource = new EventSource("/api/progress");
        let jobStarted = false;

        evtSource.onopen = () => {
            if (jobStarted) return;   // reconnexion automatique : ne pas relancer le job
            jobStarted = true;

            fetch('/api/edit-grid', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(payload)
            }).then(async response => {
                if (!response.ok) {
                    const body = await response.json().catch(() => ({}));
                    logToTerminal(`Erreur serveur HTTP ${response.status} : ${body.message || ''}`, 'error');
                    finish(evtSource);
                }
            }).catch(err => {
                logToTerminal(`Erreur réseau: ${err.message}`, 'error');
                finish(evtSource);
            });
        };

        // 2. Logs en temps réel
        const LOG_TYPES = { START: 'warning', PROGRESS: 'success', DONE: 'success', WARNING: 'warning', ERROR: 'error' };
        evtSource.onmessage = function (event) {
            const logData = JSON.parse(event.data);
            logToTerminal(`[${logData.step}] ${logData.message}`, LOG_TYPES[logData.step] || 'info');

            // Si le job est terminé (succès ou échec), on ferme la connexion
            if (logData.step === "DONE" || logData.step === "ERROR") finish(evtSource);
        };

        evtSource.onerror = function (err) {
            console.error("Erreur de flux SSE:", err);
            logToTerminal("Erreur de connexion au flux de logs Redis.", "error");
            finish(evtSource);
        };
    });
});


async function getJSON(url) {
    try {
        const response = await fetch(url);
        if (!response.ok) {
            throw new Error(`Response status: ${response.status}`);
        }
        return await response.json();
    } catch (error) {
        console.error(url, error.message);
    }
}
