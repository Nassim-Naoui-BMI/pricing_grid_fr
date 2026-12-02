/* ==========================================================================
   Terminal des jobs (panneau latéral droit)
   --------------------------------------------------------------------------
   - s'ouvre / se ferme à tout moment (bouton « Terminal » de la sidebar) ;
     fermer le panneau ne fait que le masquer : le flux de logs continue ;
   - l'historique est conservé entre les jobs (séparateur par job) et après un
     rechargement de la page (sessionStorage), jusqu'à « Effacer » ;
   - badge des logs non lus quand le panneau est fermé, point « job en cours ».
   ========================================================================== */

const Terminal = (() => {
    const STORAGE_KEY = 'terminalLogs';
    const OPEN_KEY = 'terminalOpen';
    const MAX_LINES = 1000;
    const LOG_TYPES = { START: 'warning', PROGRESS: 'success', DONE: 'success', WARNING: 'warning', ERROR: 'error' };

    const $ = id => document.getElementById(id);
    let lines = [];
    let unread = 0;
    let running = false;

    // ------------------------------------------------------------- stockage
    function load() {
        try { lines = JSON.parse(sessionStorage.getItem(STORAGE_KEY)) || []; } catch (e) { lines = []; }
    }
    function save() {
        try { sessionStorage.setItem(STORAGE_KEY, JSON.stringify(lines)); } catch (e) { /* quota / privé */ }
    }

    // ------------------------------------------------------------- affichage
    function isOpen() {
        return $('terminal-sidebar').classList.contains('open');
    }

    function lineElement(line) {
        const div = document.createElement('div');
        if (line.type === 'section') {
            div.className = 'log log-section';
            div.textContent = line.message;
        } else {
            div.className = `log log-${line.type}`;
            div.textContent = `[${line.time}] ${line.message}`;
        }
        return div;
    }

    function renderAll() {
        const content = $('terminal-content');
        const fragment = document.createDocumentFragment();
        lines.forEach(line => fragment.appendChild(lineElement(line)));
        content.replaceChildren(fragment);
        $('terminal-empty').classList.toggle('hidden', lines.length > 0);
        content.scrollTop = content.scrollHeight;
    }

    function updateIndicators() {
        const badge = $('terminal-badge');
        badge.textContent = unread > 99 ? '99+' : String(unread);
        badge.classList.toggle('hidden', unread === 0 || isOpen());
        $('terminal-toggle').classList.toggle('is-running', running);
        $('terminal-toggle').setAttribute('aria-expanded', String(isOpen()));
        $('terminal-status').textContent = running ? '● Job en cours' : 'Inactif';
        $('terminal-status').classList.toggle('running', running);
        const label = running ? 'Terminal (job en cours)' : 'Terminal';
        $('terminal-toggle').title = unread && !isOpen() ? `${label} : ${unread} nouveau(x) message(s)` : label;
    }

    function append(line) {
        lines.push(line);
        if (lines.length > MAX_LINES) lines = lines.slice(-MAX_LINES);
        save();

        const content = $('terminal-content');
        // Défilement automatique seulement si on était déjà en bas
        // (on peut relire l'historique sans être ramené en bas à chaque log)
        const atBottom = content.scrollHeight - content.scrollTop - content.clientHeight < 40;
        content.appendChild(lineElement(line));
        while (content.childElementCount > MAX_LINES) content.firstElementChild.remove();
        $('terminal-empty').classList.add('hidden');
        if (atBottom || line.type === 'section') content.scrollTop = content.scrollHeight;

        if (!isOpen()) unread++;
        updateIndicators();
    }

    // ------------------------------------------------------------- API
    function log(message, type = 'info') {
        append({ time: new Date().toLocaleTimeString(), message, type });
    }

    function section(title) {
        const stamp = new Date().toLocaleString('fr-FR', { dateStyle: 'short', timeStyle: 'medium' });
        append({ type: 'section', message: `── ${stamp} · ${title}` });
    }

    function open() {
        $('terminal-sidebar').classList.add('open');
        $('terminal-sidebar').setAttribute('aria-hidden', 'false');
        unread = 0;
        try { sessionStorage.setItem(OPEN_KEY, '1'); } catch (e) {}
        updateIndicators();
    }

    function close() {
        $('terminal-sidebar').classList.remove('open');
        $('terminal-sidebar').setAttribute('aria-hidden', 'true');
        try { sessionStorage.setItem(OPEN_KEY, '0'); } catch (e) {}
        updateIndicators();
    }

    function toggle() {
        isOpen() ? close() : open();
    }

    function clear() {
        lines = [];
        unread = 0;
        save();
        renderAll();
        updateIndicators();
    }

    function setRunning(value) {
        running = value;
        updateIndicators();
    }

    /**
     * Suit le flux de logs du worker (SSE) jusqu'au message DONE / ERROR.
     * onOpen(stop) est appelé une fois le flux connecté (c'est là qu'on lance
     * le job : aucun log du démarrage n'est perdu) ; stop() arrête le suivi.
     */
    function follow({ onOpen } = {}) {
        return new Promise(resolve => {
            const source = new EventSource('/api/progress');
            let opened = false;
            const stop = () => {
                source.close();
                setRunning(false);
                resolve();
            };
            setRunning(true);

            source.onopen = () => {
                if (opened) return;   // reconnexion automatique : ne pas relancer le job
                opened = true;
                if (onOpen) onOpen(stop);
            };
            source.onmessage = event => {
                const data = JSON.parse(event.data);
                log(`[${data.step}] ${data.message}`, LOG_TYPES[data.step] || 'info');
                if (data.step === 'DONE' || data.step === 'ERROR') stop();
            };
            source.onerror = err => {
                console.error('Erreur de flux SSE:', err);
                log('Erreur de connexion au flux de logs Redis.', 'error');
                stop();
            };
        });
    }

    // ------------------------------------------------------------- init
    document.addEventListener('DOMContentLoaded', () => {
        load();
        renderAll();
        $('terminal-toggle').addEventListener('click', toggle);
        $('close-terminal').addEventListener('click', close);
        $('clear-terminal').addEventListener('click', () => {
            if (!lines.length || confirm("Effacer l'historique du terminal ?")) clear();
        });
        // Échap ferme le panneau quand le focus est dedans
        $('terminal-sidebar').addEventListener('keydown', e => {
            if (e.key === 'Escape') { close(); $('terminal-toggle').focus(); }
        });
        let wasOpen = false;
        try { wasOpen = sessionStorage.getItem(OPEN_KEY) === '1'; } catch (e) {}
        wasOpen ? open() : close();
    });

    return { log, section, open, close, toggle, clear, setRunning, follow, isRunning: () => running };
})();
