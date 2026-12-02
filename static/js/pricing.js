/* ==========================================================================
   Navigation entre les vues + tableau de bord « Consultation de prix »
   ========================================================================== */

// ----------------------------------------------------------------- navigation
document.querySelectorAll('.nav-btn').forEach(btn => {
    btn.addEventListener('click', () => {
        document.querySelectorAll('.nav-btn').forEach(b => b.classList.toggle('active', b === btn));
        document.querySelectorAll('.view-section').forEach(s => s.classList.toggle('active', s.id === btn.dataset.target));
        history.replaceState(null, '', `#${btn.dataset.target}`);
        if (btn.dataset.target === 'consultation') PricingDashboard.show();
    });
});

// Ouverture directe d'une vue par l'URL (ex : /#consultation)
window.addEventListener('DOMContentLoaded', () => {
    const target = location.hash.slice(1);
    const btn = target && document.querySelector(`.nav-btn[data-target="${CSS.escape(target)}"]`);
    if (btn) btn.click();
});

const PricingDashboard = (() => {
    // Palette validée (validate_palette.js : adjacent + 3 premières en all-pairs)
    const COLORS = {
        c_zd01: '#257de0',      // bleu
        c_zd03_ph6: '#f47230',  // orange
        c_zd03_art: '#00b894',  // aqua
        c_derog: '#f2a600',     // jaune
        total: '#6b7280',       // neutre : prix (pas un type de remise)
        other: '#b8bcc4',       // "Autres"
        series: ['#257de0', '#f47230', '#00b894'],
    };
    const INK = '#191919', INK_2 = '#666666', GRID = '#e7e7e7', AXIS = '#c2c2c2', SURFACE = '#ffffff';
    const FONT = 'system-ui, -apple-system, "Segoe UI", sans-serif';
    const PLOTLY_SRC = '/static/vendor/plotly-cartesian-2.35.2.min.js';

    const fmtPct = new Intl.NumberFormat('fr-FR', { style: 'percent', minimumFractionDigits: 1, maximumFractionDigits: 1 });
    const fmtEur = new Intl.NumberFormat('fr-FR', { style: 'currency', currency: 'EUR', minimumFractionDigits: 2, maximumFractionDigits: 2 });
    const fmtInt = new Intl.NumberFormat('fr-FR');
    const pct = v => (v === null || v === undefined) ? '–' : fmtPct.format(v);
    const eur = v => (v === null || v === undefined) ? '–' : fmtEur.format(v);
    const int = v => (v === null || v === undefined) ? '–' : fmtInt.format(v);

    const $ = id => document.getElementById(id);
    const state = { unit: 'pct', sort: 'remise', desc: true, data: null, meta: null, ready: false };
    let controller = null;

    // ------------------------------------------------------------- utilitaires
    function el(tag, text, className) {
        const node = document.createElement(tag);
        if (text !== undefined && text !== null) node.textContent = text;
        if (className) node.className = className;
        return node;
    }

    function loadPlotly() {
        if (window.Plotly) return Promise.resolve();
        return new Promise((resolve, reject) => {
            const script = document.createElement('script');
            script.src = PLOTLY_SRC;
            script.onload = resolve;
            script.onerror = () => reject(new Error('Plotly introuvable'));
            document.head.appendChild(script);
        });
    }

    const baseLayout = (extra = {}) => ({
        font: { family: FONT, size: 12, color: INK_2 },
        paper_bgcolor: SURFACE,
        plot_bgcolor: SURFACE,
        margin: { l: 60, r: 20, t: 10, b: 50 },
        hoverlabel: { bgcolor: '#ffffff', bordercolor: AXIS, font: { family: FONT, color: INK, size: 12 } },
        showlegend: false,
        ...extra,
    });
    const axis = (extra = {}) => ({
        gridcolor: GRID, gridwidth: 1, linecolor: AXIS, zeroline: false,
        tickfont: { color: INK_2 }, title: { font: { color: INK_2, size: 12 } }, automargin: true,
        ...extra,
    });
    const PLOT_CONFIG = { displayModeBar: false, responsive: true, locale: 'fr' };

    function makeTable(columns, rows) {
        // columns : [{label, num?, swatch?}], rows : [[...]]
        const table = document.createElement('table');
        const tr = document.createElement('tr');
        columns.forEach(c => tr.appendChild(el('th', c.label, c.num ? 'num' : '')));
        table.appendChild(el('thead')).appendChild(tr);
        const tbody = el('tbody');
        rows.forEach(r => {
            const row = document.createElement('tr');
            r.forEach((v, i) => {
                const td = el('td', null, columns[i].num ? 'num' : '');
                if (columns[i].swatch && v && v.color) {
                    const sw = el('span', null, 'swatch');
                    sw.style.background = v.color;
                    td.appendChild(sw);
                    td.appendChild(document.createTextNode(v.text));
                } else {
                    td.textContent = v;
                }
                row.appendChild(td);
            });
            tbody.appendChild(row);
        });
        table.appendChild(tbody);
        return table;
    }

    // ------------------------------------------------------------- paramètres
    function currentFilters() {
        if (state.initialFilters) {           // premier chargement : filtres lus dans l'URL
            const f = state.initialFilters;
            state.initialFilters = null;
            return f;
        }
        const filters = {};
        document.querySelectorAll('#consultation [data-filter]').forEach(sel => {
            if (sel.value) filters[sel.dataset.filter] = sel.value;
        });
        return filters;
    }

    function queryString(withView = true) {
        const params = new URLSearchParams(currentFilters());
        params.set('derog', $('pt-derog').checked ? '1' : '0');
        if (withView) {
            params.set('granularity', $('pt-granularity').value);
            params.set('scatter', $('pt-scatter').value);
            params.set('sort', state.sort);
            params.set('desc', state.desc ? '1' : '0');
        }
        return params.toString();
    }

    function populateFilters(options, selected) {
        document.querySelectorAll('#consultation [data-filter]').forEach(sel => {
            const current = selected[sel.dataset.filter] || '';
            const values = options[sel.dataset.filter] || [];
            const fragment = document.createDocumentFragment();
            const all = el('option', 'Tous');
            all.value = '';
            fragment.appendChild(all);
            values.forEach(v => {
                const opt = el('option', v);
                opt.value = v;
                if (v === current) opt.selected = true;
                fragment.appendChild(opt);
            });
            sel.replaceChildren(fragment);
        });
    }

    // ------------------------------------------------------------- chargement
    async function refresh() {
        if (controller) controller.abort();   // une seule requête en vol
        controller = new AbortController();
        const body = $('pricing-body');
        body.classList.add('loading');         // garde le rendu précédent, atténué
        try {
            const qs = queryString();
            const exportParams = new URLSearchParams(qs);
            ['granularity', 'scatter', 'sort', 'desc'].forEach(k => exportParams.delete(k));
            $('pt-export').href = `/api/pricing/export.csv?${exportParams}`;
            history.replaceState(null, '', `?${qs}#consultation`);   // lien partageable de la vue
            const response = await fetch(`/api/pricing/dashboard?${qs}`, { signal: controller.signal });
            const data = await response.json();
            if (!response.ok) throw new Error(data.message || response.status);
            state.data = data;
            render(data);
        } catch (err) {
            if (err.name !== 'AbortError') {
                console.error(err);
                alert(`Erreur de chargement du tableau de bord : ${err.message}`);
            }
        } finally {
            body.classList.remove('loading');
        }
    }

    function render(data) {
        populateFilters(data.options, data.filters);
        const empty = data.empty;
        $('pricing-empty').classList.toggle('hidden', !empty);
        document.querySelectorAll('#pricing-body > :not(#pricing-empty)').forEach(n => n.classList.toggle('hidden', empty));
        if (empty) return;
        renderKpis(data.kpis);
        renderBridge(data.bridge);
        renderBreakdown(data.breakdown, data.include_derog);
        renderBox(data.breakdown);
        renderScatter(data.scatter);
        renderDetail(data.detail);
    }

    // ------------------------------------------------------------- KPIs
    function renderKpis(k) {
        const tiles = [
            { label: 'Remise totale moyenne', value: pct(k.remise_moyenne), sub: `médiane ${pct(k.remise_mediane)} · P25–P75 ${pct(k.remise_p25)} – ${pct(k.remise_p75)}`, hero: true },
            { label: 'Prix public moyen', value: eur(k.prix_public_moyen), sub: 'par ligne client × article' },
            { label: 'Prix net moyen', value: eur(k.prix_net_moyen), sub: $('pt-derog').checked ? 'dérogations incluses' : 'prix diffus' },
            { label: 'Lignes avec ZD03', value: pct(k.part_zd03), sub: 'remise famille ou article' },
            { label: 'Lignes en dérogation', value: pct(k.part_derog), sub: 'table 73/74' },
            { label: 'Périmètre', value: int(k.lignes), sub: `${int(k.clients)} clients · ${int(k.articles)} articles` },
        ];
        const fragment = document.createDocumentFragment();
        tiles.forEach(t => {
            const tile = el('div', null, `kpi${t.hero ? ' hero' : ''}`);
            tile.appendChild(el('div', t.label, 'kpi-label'));
            tile.appendChild(el('div', t.value, 'kpi-value'));
            tile.appendChild(el('div', t.sub, 'kpi-sub'));
            fragment.appendChild(tile);
        });
        $('kpi-row').replaceChildren(fragment);
    }

    // ------------------------------------------------------------- bridge
    const BRIDGE_TICKS = {
        'Prix public': 'Prix<br>public', 'Prix diffus': 'Prix<br>diffus', 'Prix net': 'Prix<br>net',
        c_zd01: 'Remise<br>ZD01', c_zd03_ph6: 'ZD03<br>famille', c_zd03_art: 'ZD03<br>article', c_derog: 'Dérog.<br>73/74',
    };

    function renderBridge(steps) {
        const unit = state.unit;
        const fmt = unit === 'pct' ? pct : eur;
        let level = 0;
        const x = [], y = [], base = [], colors = [], text = [], hover = [];
        steps.forEach(s => {
            const v = s[unit];
            x.push(BRIDGE_TICKS[s.key || s.label] || s.label);
            if (s.kind === 'total') {
                base.push(0); y.push(v); level = v;
                colors.push(COLORS.total);
                text.push(fmt(v));
            } else {
                base.push(level); y.push(v); level += v;   // v négatif : la barre descend
                colors.push(COLORS[s.key]);
                text.push(v === 0 ? fmt(0) : `−${fmt(Math.abs(v))}`);
            }
            hover.push(`<b>${text[text.length - 1]}</b><br>${s.label}`);
        });

        Plotly.react('chart-bridge', [{
            type: 'bar', x, y, base,
            marker: { color: colors, line: { color: SURFACE, width: 2 } },
            text, textposition: 'outside', cliponaxis: false,
            textfont: { color: INK, size: 12 },
            hovertext: hover, hoverinfo: 'text',
            width: 0.5,
        }], baseLayout({
            barcornerradius: 4,
            xaxis: axis({ tickangle: 0, automargin: true }),
            yaxis: axis({ tickformat: unit === 'pct' ? '.0%' : ',.0f', ticksuffix: unit === 'eur' ? ' €' : '', rangemode: 'tozero' }),
            margin: { l: 60, r: 20, t: 30, b: 90 },
        }), PLOT_CONFIG);

        $('sub-bridge').textContent = unit === 'pct'
            ? 'Part moyenne du prix public retirée par chaque remise (moyenne par ligne client × article).'
            : 'Montant moyen par ligne client × article, en euros.';

        $('table-bridge').replaceChildren(makeTable(
            [{ label: 'Étape' }, { label: '% du prix public', num: true }, { label: '€ moyen / ligne', num: true }],
            steps.map(s => [s.label, pct(s.pct), eur(s.eur)])
        ));
    }

    // ------------------------------------------------------------- décomposition
    function components(includeDerog) {
        return state.meta.components.filter(c => includeDerog || c.key !== 'c_derog');
    }

    function chartHeight(n) { return Math.max(320, n * 30 + 110); }

    function truncationNote(b) {
        return b.truncated
            ? ` ${b.chart.length} groupes affichés sur ${int(b.total_groups)} : les ${b.chart.length / 2} plus remisés et les ${b.chart.length / 2} moins remisés (tous dans le tableau).`
            : '';
    }

    function renderBreakdown(b, includeDerog) {
        const labels = b.chart.map(g => g.label);
        const traces = components(includeDerog).map(c => ({
            type: 'bar', orientation: 'h', name: c.label,
            y: labels, x: b.chart.map(g => g[c.key]),
            marker: { color: COLORS[c.key], line: { color: SURFACE, width: 2 } },
            text: b.chart.map(g => g[c.key] >= 0.04 ? pct(g[c.key]) : ''),
            textposition: 'inside', insidetextanchor: 'middle',
            textfont: { color: c.key === 'c_derog' ? '#0b0b0b' : '#ffffff', size: 11 },
            hovertemplate: `<b>%{x:.1%}</b> ${c.label}<br>%{y}<extra></extra>`,
        }));
        // Remise totale au bout de la barre
        traces.push({
            type: 'scatter', mode: 'text', y: labels, x: b.chart.map(g => g.remise),
            text: b.chart.map(g => pct(g.remise)), textposition: 'middle right',
            textfont: { color: INK, size: 11 }, hoverinfo: 'skip', showlegend: false, cliponaxis: false,
        });

        Plotly.react('chart-breakdown', traces, baseLayout({
            barmode: 'relative', barcornerradius: 4, bargap: 0.35,
            height: chartHeight(labels.length),
            showlegend: true,
            legend: { orientation: 'h', y: 1.02, yanchor: 'bottom', x: 0, font: { color: INK_2 } },
            xaxis: axis({ tickformat: '.0%', rangemode: 'tozero' }),
            yaxis: axis({ autorange: 'reversed', ticks: '', linecolor: AXIS }),
            margin: { l: 10, r: 60, t: 40, b: 40 },
            uniformtext: { mode: 'hide', minsize: 10 },
        }), PLOT_CONFIG);

        $('sub-breakdown').textContent = `Par ${b.label.toLowerCase()}, classé de la plus forte à la plus faible remise.${truncationNote(b)}`;

        const comps = components(includeDerog);
        $('table-breakdown').replaceChildren(makeTable(
            [{ label: b.label }, { label: 'Lignes', num: true }, { label: 'Clients', num: true },
             ...comps.map(c => ({ label: c.label, num: true })), { label: 'Remise totale', num: true },
             { label: 'Prix public moyen', num: true }, { label: 'Prix net moyen', num: true }],
            b.table.map(g => [g.label, int(g.n), int(g.clients), ...comps.map(c => pct(g[c.key])),
                              pct(g.remise), eur(g.prix_public), eur(g.prix_final)])
        ));
    }

    // ------------------------------------------------------------- box plot
    function renderBox(b) {
        const g = b.chart;
        Plotly.react('chart-box', [{
            type: 'box', orientation: 'h', name: 'Remise totale',
            y: g.map(r => r.label),
            q1: g.map(r => r.box.q1), median: g.map(r => r.box.median), q3: g.map(r => r.box.q3),
            lowerfence: g.map(r => r.box.lowerfence), upperfence: g.map(r => r.box.upperfence),
            mean: g.map(r => r.remise),
            fillcolor: 'rgba(37,125,224,0.12)',
            line: { color: COLORS.c_zd01, width: 2 },
            hoverinfo: 'x+y',
        }], baseLayout({
            height: chartHeight(g.length),
            xaxis: axis({ tickformat: '.0%', title: { text: 'Remise totale', font: { color: INK_2, size: 12 } } }),
            yaxis: axis({ autorange: 'reversed', ticks: '' }),
            margin: { l: 10, r: 20, t: 10, b: 50 },
        }), PLOT_CONFIG);

        $('sub-box').textContent = `Boîte : 25 % – 75 % des lignes · trait plein : médiane · pointillé : moyenne · moustaches : 1,5 × l'écart interquartile.${truncationNote(b)}`;

        $('table-box').replaceChildren(makeTable(
            [{ label: b.label }, { label: 'Min', num: true }, { label: 'P25', num: true }, { label: 'Médiane', num: true },
             { label: 'P75', num: true }, { label: 'Max', num: true }, { label: 'Moyenne', num: true }, { label: 'Valeurs atypiques', num: true }],
            b.table.map(r => [r.label, pct(r.box.min), pct(r.box.q1), pct(r.box.median), pct(r.box.q3),
                              pct(r.box.max), pct(r.remise), int(r.outliers)])
        ));
    }

    // ------------------------------------------------------------- nuage de points
    function renderScatter(s) {
        const isArticle = s.level === 'article';
        // La couleur suit la famille (ordre global fixe renvoyé par l'API), pas son rang dans la sélection
        const families = state.meta.scatter_families || [];
        const colorOf = name => {
            if (!isArticle) return COLORS.series[0];   // une seule série : les clients
            const i = families.indexOf(name);
            return i >= 0 ? COLORS.series[i] : COLORS.other;
        };
        const traces = s.series.map((name, i) => {
            const pts = s.points.filter(p => p.serie === name);
            return {
                type: 'scatter',
                mode: 'markers', name,
                x: pts.map(p => p.x), y: pts.map(p => p.y),
                text: pts.map(p => p.label), customdata: pts.map(p => p.n),
                marker: { size: 9, color: colorOf(name), opacity: 0.85, line: { color: SURFACE, width: 1.5 } },
                hovertemplate: isArticle
                    ? `<b>%{y:.1%}</b> remise moyenne<br>%{x:,.2f} € prix public<br>%{text}<br>%{customdata} clients<extra></extra>`
                    : `<b>%{y:.1%}</b> remise totale<br>%{x:.1%} remise de base ZD01<br>%{text}<br>%{customdata} lignes<extra></extra>`,
            };
        });

        const layout = baseLayout({
            showlegend: s.series.length > 1,
            legend: { orientation: 'h', y: 1.02, yanchor: 'bottom', x: 0 },
            hovermode: 'closest',
            xaxis: axis(isArticle
                ? { type: 'log', title: { text: s.x_label }, ticksuffix: ' €',
                    tickvals: [0.1, 0.2, 0.5, 1, 2, 5, 10, 20, 50, 100, 200, 500, 1000, 2000, 5000, 10000] }
                : { tickformat: '.0%', title: { text: s.x_label } }),
            yaxis: axis({ tickformat: '.1%', title: { text: s.y_label } }),
            margin: { l: 60, r: 20, t: 40, b: 50 },
        });
        if (!isArticle && s.points.length) {
            // Diagonale : remise totale = remise de base. L'écart au-dessus = ZD03 + dérogations
            const xs = s.points.map(p => p.x);
            const lo = Math.min(...xs), hi = Math.max(...xs);
            layout.shapes = [{ type: 'line', x0: lo, y0: lo, x1: hi, y1: hi, line: { color: AXIS, width: 1 } }];
            const ax = lo + (hi - lo) * 0.55;
            layout.annotations = [{ x: ax, y: ax, text: 'remise totale = ZD01', showarrow: false, xanchor: 'left', yanchor: 'top', xshift: 6, yshift: -6, textangle: 0, font: { color: INK_2, size: 11 }, bgcolor: 'rgba(255,255,255,0.8)' }];
        }
        Plotly.react('chart-scatter', traces, layout, PLOT_CONFIG);

        const sampled = s.sampled ? ` Échantillon de ${int(s.points.length)} points sur ${int(s.total_points)}.` : '';
        $('sub-scatter').textContent = (isArticle
            ? 'Un point par article : prix public moyen et remise moyenne accordée (couleur : famille H1).'
            : 'Un point par client : remise de base ZD01 et remise totale moyenne. Au-dessus de la diagonale : effet des ZD03 et dérogations.') + sampled;

        const sorted = [...s.points].sort((a, b) => b.y - a.y);
        $('table-scatter').replaceChildren(makeTable(
            [{ label: isArticle ? 'Article' : 'Client', swatch: s.series.length > 1 }, { label: s.x_label, num: true },
             { label: s.y_label, num: true }, { label: isArticle ? 'Clients' : 'Lignes', num: true }],
            sorted.map(p => [
                s.series.length > 1 ? { text: p.label, color: colorOf(p.serie) } : p.label,
                isArticle ? eur(p.x) : pct(p.x), pct(p.y), int(p.n)])
        ));
    }

    // ------------------------------------------------------------- détail
    const DETAIL_SORT_KEYS = {
        'Client': 'client', 'Article': 'article', 'Prix public': 'prix_public',
        'ZD01': 'zd01', 'Prix net': 'prix_net', 'Remise totale': 'remise',
    };
    const DETAIL_FORMATS = {
        'Prix public': eur, 'Prix diffus': eur, 'Prix net': eur,
        'ZD01': pct, 'ZD03 famille': pct, 'ZD03 article': pct, 'Dérog': pct, 'Remise totale': pct,
    };

    function renderDetail(d) {
        const table = document.createElement('table');
        const tr = document.createElement('tr');
        d.columns.forEach(col => {
            const num = col in DETAIL_FORMATS;
            const th = el('th', col, num ? 'num' : '');
            const key = DETAIL_SORT_KEYS[col];
            if (key) {
                th.classList.add('sortable');
                th.title = 'Trier';
                if (key === d.sort) th.appendChild(el('span', d.descending ? '▼' : '▲', 'sort-mark'));
                th.addEventListener('click', () => {
                    state.desc = key === state.sort ? !state.desc : !['client', 'article'].includes(key);
                    state.sort = key;
                    refresh();
                });
            }
            tr.appendChild(th);
        });
        table.appendChild(el('thead')).appendChild(tr);
        const tbody = el('tbody');
        const fragment = document.createDocumentFragment();
        d.rows.forEach(r => {
            const row = document.createElement('tr');
            r.forEach((v, i) => {
                const f = DETAIL_FORMATS[d.columns[i]];
                row.appendChild(el('td', f ? (v === null ? '' : f(v)) : v, f ? 'num' : ''));
            });
            fragment.appendChild(row);
        });
        tbody.appendChild(fragment);
        table.appendChild(tbody);
        $('table-detail').replaceChildren(table);
        $('sub-detail').textContent = d.total > d.rows.length
            ? `${int(d.rows.length)} premières lignes sur ${int(d.total)} (clic sur un en-tête pour trier). L'export CSV contient toutes les lignes.`
            : `${int(d.total)} lignes (clic sur un en-tête pour trier).`;
    }

    // ------------------------------------------------------------- init
    async function init() {
        await loadPlotly();
        state.meta = await (await fetch('/api/pricing/meta')).json();

        const gran = $('pt-granularity');
        state.meta.dimensions.forEach(d => { const o = el('option', d.label); o.value = d.key; gran.appendChild(o); });
        const sc = $('pt-scatter');
        state.meta.scatter_levels.forEach(d => { const o = el('option', d.label); o.value = d.key; sc.appendChild(o); });

        document.querySelectorAll('#consultation [data-filter]').forEach(sel => sel.addEventListener('change', refresh));
        [gran, sc, $('pt-derog')].forEach(c => c.addEventListener('change', refresh));

        document.querySelectorAll('#consultation .segmented button').forEach(btn => {
            btn.addEventListener('click', () => {
                state.unit = btn.dataset.unit;
                document.querySelectorAll('#consultation .segmented button').forEach(b => b.classList.toggle('active', b === btn));
                if (state.data && !state.data.empty) renderBridge(state.data.bridge);   // pas de rechargement
            });
        });

        $('pt-reset').addEventListener('click', () => {
            document.querySelectorAll('#consultation [data-filter]').forEach(sel => { sel.value = ''; });
            refresh();
        });

        // Bascule graphique <-> tableau (vue accessible de chaque graphique)
        document.querySelectorAll('#consultation [data-toggle-table]').forEach(btn => {
            btn.setAttribute('aria-pressed', 'false');
            btn.addEventListener('click', () => {
                const card = btn.closest('.chart-card');
                const showTable = btn.getAttribute('aria-pressed') !== 'true';
                btn.setAttribute('aria-pressed', String(showTable));
                btn.textContent = showTable ? 'Graphique' : 'Tableau';
                card.querySelector('.chart').classList.toggle('hidden', showTable);
                card.querySelector('.chart-table').classList.toggle('hidden', !showTable);
                if (!showTable) Plotly.Plots.resize(card.querySelector('.chart'));
            });
        });

        // Vue initiale depuis l'URL (?h1=...&granularity=...#consultation)
        const params = new URLSearchParams(location.search);
        const pick = (select, key) => { const v = params.get(key); if (v && [...select.options].some(o => o.value === v)) select.value = v; };
        pick(gran, 'granularity');
        pick(sc, 'scatter');
        if (params.get('derog') === '0') $('pt-derog').checked = false;
        if (params.get('sort')) state.sort = params.get('sort');
        if (params.get('desc') === '0') state.desc = false;
        state.initialFilters = Object.fromEntries(
            [...document.querySelectorAll('#consultation [data-filter]')]
                .map(sel => [sel.dataset.filter, params.get(sel.dataset.filter)])
                .filter(([, v]) => v));

        state.ready = true;
        await refresh();
    }

    return {
        show() {
            if (!state.ready && !state.initializing) {
                state.initializing = true;
                init().catch(err => {
                    console.error(err);
                    alert(`Impossible d'initialiser la consultation de prix : ${err.message}`);
                    state.initializing = false;
                });
            }
        },
    };
})();
