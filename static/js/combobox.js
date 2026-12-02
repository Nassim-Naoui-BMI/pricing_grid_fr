/* ==========================================================================
   Combobox : recherche textuelle dans une liste déroulante
   --------------------------------------------------------------------------
   Combobox.enhance(select) remplace visuellement un <select> par un champ de
   recherche avec liste filtrée. Le <select> reste dans la page (caché) et reste
   la source de vérité : sa valeur, ses options et son événement "change" ne
   changent pas, donc le code existant (filtres, appels API) fonctionne tel quel.

   Recherche : insensible à la casse et aux accents, plusieurs mots dans
   n'importe quel ordre ("romane ardoise" trouve "Tuile Romane - Ardoise").
   Clavier : ↑ ↓ pour naviguer, Entrée pour choisir, Échap pour annuler.
   ========================================================================== */

const Combobox = (() => {
    const MAX_RESULTS = 200;   // au-delà : inviter à préciser la recherche
    let uid = 0;

    const normalize = text => String(text)
        .normalize('NFD').replace(/[̀-ͯ]/g, '')
        .toLowerCase();

    function enhance(select) {
        if (select.dataset.combobox) return;   // déjà enrichi
        select.dataset.combobox = '1';
        const id = `combo-${++uid}`;

        // --- structure
        const wrapper = document.createElement('div');
        wrapper.className = 'combo';
        const input = document.createElement('input');
        input.type = 'text';
        input.className = 'combo-input';
        input.id = `${select.id || id}-search`;
        input.autocomplete = 'off';
        input.spellcheck = false;
        input.setAttribute('role', 'combobox');
        input.setAttribute('aria-autocomplete', 'list');
        input.setAttribute('aria-expanded', 'false');
        input.setAttribute('aria-controls', `${id}-list`);

        const clear = document.createElement('button');
        clear.type = 'button';
        clear.className = 'combo-clear hidden';
        clear.setAttribute('aria-label', 'Effacer le filtre');
        clear.textContent = '×';

        const list = document.createElement('ul');
        list.className = 'combo-list hidden';
        list.id = `${id}-list`;
        list.setAttribute('role', 'listbox');

        select.parentNode.insertBefore(wrapper, select);
        wrapper.append(input, clear, list, select);
        select.classList.add('combo-native');
        select.tabIndex = -1;
        select.setAttribute('aria-hidden', 'true');

        // Le <label for="..."> pointe désormais vers le champ de recherche
        const label = select.id && document.querySelector(`label[for="${CSS.escape(select.id)}"]`);
        if (label) label.htmlFor = input.id;

        let items = [];        // options affichées : [{value, text}]
        let active = -1;       // index surligné
        let open = false;

        // --- synchronisation avec le <select>
        function allOptions() {
            return [...select.options].map(o => ({ value: o.value, text: o.textContent }));
        }

        function sync() {
            const options = allOptions();
            const empty = options.find(o => o.value === '');
            input.placeholder = empty ? empty.text : '';
            const current = options.find(o => o.value === select.value && o.value !== '');
            if (!open) input.value = current ? current.text : '';
            clear.classList.toggle('hidden', !select.value);
            wrapper.classList.toggle('has-value', !!select.value);
        }

        // --- liste
        function render(query) {
            const terms = normalize(query).split(/\s+/).filter(Boolean);
            const options = allOptions();
            const matches = terms.length
                ? options.filter(o => o.value !== '' && terms.every(t => normalize(o.text).includes(t)))
                : options;
            items = matches.slice(0, MAX_RESULTS);
            active = items.findIndex(o => o.value === select.value);
            if (active < 0 && terms.length && items.length) active = 0;

            const fragment = document.createDocumentFragment();
            items.forEach((o, i) => {
                const li = document.createElement('li');
                li.id = `${id}-opt-${i}`;
                li.setAttribute('role', 'option');
                li.textContent = o.text;
                if (o.value === '') li.classList.add('combo-all');
                if (o.value === select.value) li.setAttribute('aria-selected', 'true');
                // mousedown (et pas click) : se déclenche avant la perte de focus
                li.addEventListener('mousedown', e => { e.preventDefault(); choose(o); });
                li.addEventListener('mousemove', () => highlight(i, false));
                fragment.appendChild(li);
            });
            if (!items.length) {
                const li = document.createElement('li');
                li.className = 'combo-note';
                li.textContent = 'Aucun résultat';
                fragment.appendChild(li);
            } else if (matches.length > MAX_RESULTS) {
                const li = document.createElement('li');
                li.className = 'combo-note';
                li.textContent = `${matches.length - MAX_RESULTS} autres résultats : précisez la recherche`;
                fragment.appendChild(li);
            }
            list.replaceChildren(fragment);
            highlight(active, true);
        }

        function highlight(i, scroll) {
            active = i;
            list.querySelectorAll('[role="option"]').forEach((li, j) => li.classList.toggle('active', j === i));
            const li = i >= 0 ? list.querySelector(`#${CSS.escape(`${id}-opt-${i}`)}`) : null;
            if (li) {
                input.setAttribute('aria-activedescendant', li.id);
                if (scroll) li.scrollIntoView({ block: 'nearest' });
            } else {
                input.removeAttribute('aria-activedescendant');
            }
        }

        function show() {
            if (open) return;
            open = true;
            list.classList.remove('hidden');
            input.setAttribute('aria-expanded', 'true');
            render('');
        }

        function hide() {
            if (!open) return;
            open = false;
            list.classList.add('hidden');
            input.setAttribute('aria-expanded', 'false');
            input.removeAttribute('aria-activedescendant');
            sync();   // remet le libellé de la valeur courante
        }

        function choose(option) {
            const changed = select.value !== option.value;
            select.value = option.value;
            hide();
            if (changed) select.dispatchEvent(new Event('change', { bubbles: true }));
        }

        // --- événements
        input.addEventListener('focus', () => { show(); input.select(); });
        input.addEventListener('click', show);
        input.addEventListener('input', () => { if (!open) show(); render(input.value); });
        input.addEventListener('blur', hide);
        input.addEventListener('keydown', e => {
            if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
                e.preventDefault();
                if (!open) show();
                if (!items.length) return;
                const step = e.key === 'ArrowDown' ? 1 : -1;
                highlight((active + step + items.length) % items.length, true);
            } else if (e.key === 'Enter') {
                if (open && active >= 0 && items[active]) {
                    e.preventDefault();
                    choose(items[active]);
                }
            } else if (e.key === 'Escape') {
                if (open) { e.preventDefault(); hide(); input.blur(); }
            }
        });
        clear.addEventListener('click', () => choose({ value: '' }));

        // Options remplacées par le code des filtres, ou valeur changée par
        // programme (ex : bouton Réinitialiser) : on resynchronise l'affichage
        new MutationObserver(() => { sync(); if (open) render(input.value); })
            .observe(select, { childList: true, subtree: true, attributes: true });
        select.addEventListener('change', sync);

        sync();
        return { sync };
    }

    return { enhance };
})();
