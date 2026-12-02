/* ==========================================================================
   Suivi de la mise en cache des données (loader)
   DataStatus.ready()  : promesse résolue quand les données sont chargées
   DataStatus.reload() : relit les fichiers sources puis recharge la page
   ========================================================================== */

const DataStatus = (() => {
    const $ = id => document.getElementById(id);
    const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
    let readyPromise = null;

    function render(s) {
        const error = s.status === 'error';
        const overlay = $('data-loader');
        overlay.classList.remove('hidden');
        overlay.classList.toggle('is-error', error);

        $('data-loader-title').textContent = error ? 'Échec du chargement des données' : 'Mise en cache des données';
        $('data-loader-step').textContent = error ? '' : (s.step || 'Démarrage…');

        const pct = s.total ? Math.round((100 * s.done) / s.total) : 0;
        $('data-loader-bar').style.width = `${pct}%`;
        overlay.querySelector('.progress').setAttribute('aria-valuenow', String(pct));
        $('data-loader-meta').textContent = !error && s.total
            ? `Étape ${Math.min(s.done + 1, s.total)} sur ${s.total}`
            : '';

        $('data-loader-error').classList.toggle('hidden', !error);
        $('data-loader-error-msg').textContent = s.error || '';
    }

    function hide() {
        $('data-loader').classList.add('hidden');
    }

    async function poll() {
        for (;;) {
            let s;
            try {
                const response = await fetch('/api/cache/status', { cache: 'no-store' });
                s = await response.json();
            } catch (e) {
                s = { status: 'loading', step: 'Connexion au serveur…' };
            }
            if (s.status === 'ready') {
                hide();   // déjà prêt au premier appel : le loader n'apparaît jamais
                return s;
            }
            render(s);
            await sleep(s.status === 'error' ? 2000 : 400);
        }
    }

    function ready() {
        if (!readyPromise) readyPromise = poll();
        return readyPromise;
    }

    async function load(force) {
        const response = await fetch('/api/cache/load', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ force }),
        });
        if (!response.ok) {
            const body = await response.json().catch(() => ({}));
            alert(body.message || `Erreur ${response.status}`);
            return false;
        }
        return true;
    }

    async function reload() {
        if (!(await load(true))) return;
        readyPromise = null;
        render({ status: 'loading', step: 'Démarrage…', done: 0, total: 0 });
        await ready();
        location.reload();   // l'interface repart sur les nouvelles données
    }

    document.addEventListener('DOMContentLoaded', () => {
        $('data-loader-retry').addEventListener('click', async () => {
            if (await load(false)) render({ status: 'loading', step: 'Nouvelle tentative…', done: 0, total: 0 });
        });
    });

    return { ready, reload };
})();
