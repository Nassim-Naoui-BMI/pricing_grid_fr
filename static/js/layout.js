/* ==========================================================================
   Mise en page : navigation entre les vues + sidebar repliable
   ========================================================================== */

// ----------------------------------------------------------------- navigation
// Seuls les boutons avec data-target sont des onglets (le bouton Terminal n'en est pas un)
document.querySelectorAll('.nav-btn[data-target]').forEach(btn => {
    btn.addEventListener('click', () => {
        document.querySelectorAll('.nav-btn[data-target]').forEach(b => b.classList.toggle('active', b === btn));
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

// ----------------------------------------------------------------- sidebar
(() => {
    const toggle = document.getElementById('sidebar-toggle');
    const sidebar = document.getElementById('sidebar');
    const label = toggle.querySelector('.sidebar-text');

    function sync() {
        const collapsed = document.body.classList.contains('sidebar-collapsed');
        const text = collapsed ? 'Déplier le menu' : 'Réduire le menu';
        toggle.setAttribute('aria-expanded', String(!collapsed));
        toggle.title = text;
        label.textContent = text;
    }

    toggle.addEventListener('click', () => {
        const collapsed = document.body.classList.toggle('sidebar-collapsed');
        try { localStorage.setItem('sidebarCollapsed', collapsed ? '1' : '0'); } catch (e) { /* navigation privée */ }
        sync();
    });

    // Les graphiques Plotly se recalent sur la nouvelle largeur une fois l'animation finie
    sidebar.addEventListener('transitionend', e => {
        if (e.propertyName === 'width') window.dispatchEvent(new Event('resize'));
    });

    sync();
})();
