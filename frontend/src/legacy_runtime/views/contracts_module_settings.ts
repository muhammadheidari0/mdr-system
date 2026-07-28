// @ts-nocheck
(() => {
    function normalizeTabKey(value) {
        return String(value || '').trim().toLowerCase();
    }

    function switchContractsSettingsTab(requestedTab = 'payment-boq') {
        const view = document.getElementById('view-contracts-settings');
        if (!view) return;
        const buttons = Array.from(view.querySelectorAll('.settings-nav-card[data-contracts-settings-tab]'));
        const panels = Array.from(view.querySelectorAll('[data-contracts-settings-tab-content]'));
        if (!buttons.length || !panels.length) return;

        const available = buttons
            .map((btn) => normalizeTabKey(btn?.dataset?.contractsSettingsTab))
            .filter(Boolean);
        const activeTab = available.includes(normalizeTabKey(requestedTab))
            ? normalizeTabKey(requestedTab)
            : available[0];

        buttons.forEach((btn) => {
            const key = normalizeTabKey(btn?.dataset?.contractsSettingsTab);
            const isActive = key === activeTab;
            btn.classList.toggle('active', isActive);
            btn.setAttribute('aria-selected', isActive ? 'true' : 'false');
        });

        panels.forEach((panel) => {
            const key = normalizeTabKey(panel?.dataset?.contractsSettingsTabContent);
            const isActive = key === activeTab;
            panel.classList.toggle('active', isActive);
            panel.setAttribute('aria-hidden', isActive ? 'false' : 'true');
        });
    }

    function initPaymentBoqSettings() {
        if (typeof window.initContractsPaymentBoqSettings !== 'function') return;
        const result = window.initContractsPaymentBoqSettings(false);
        if (result && typeof result.then === 'function') {
            result.catch(() => {});
        }
    }

    function bindContractsSettingsTabs() {
        const view = document.getElementById('view-contracts-settings');
        if (!view || view.dataset.contractsSettingsTabsBound === '1') return;
        view.addEventListener('click', (event) => {
            const button = event?.target?.closest?.('.settings-nav-card[data-contracts-settings-tab]');
            if (!button || !view.contains(button)) return;
            event.preventDefault();
            switchContractsSettingsTab(button.dataset.contractsSettingsTab || 'payment-boq');
            if (normalizeTabKey(button.dataset.contractsSettingsTab) === 'payment-boq') {
                initPaymentBoqSettings();
            }
        });
        view.dataset.contractsSettingsTabsBound = '1';
    }

    function initContractsModuleSettingsView() {
        bindContractsSettingsTabs();
        switchContractsSettingsTab('payment-boq');
        initPaymentBoqSettings();
    }

    window.initContractsModuleSettingsView = initContractsModuleSettingsView;

    if (window.AppEvents?.on) {
        window.AppEvents.on('view:activated', ({ viewId }) => {
            if (String(viewId || '').trim() === 'view-contracts-settings') {
                initContractsModuleSettingsView();
            }
        });
    }

    if (document.getElementById('view-contracts-settings')?.classList.contains('active')) {
        initContractsModuleSettingsView();
    }
})();
