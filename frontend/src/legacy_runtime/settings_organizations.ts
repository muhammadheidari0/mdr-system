// @ts-nocheck
import { listOrganizations, postOrganizationAction } from "../lib/settings_organizations_api";

(() => {
    const BLOCKS_API = '/api/v1/settings/blocks';
    const PROJECTS_API = '/api/v1/settings/projects';
    const TABLE_COLSPAN = 12;
    const SEARCH_DEBOUNCE_MS = 180;
    const DEFAULT_PAGE_SIZE = 20;

    const state = {
        initialized: false,
        loading: false,
        bound: false,
        bulkRegistered: false,
        blocksLoaded: false,
        blocksLoadingPromise: null,
        projectsLoaded: false,
        projectsLoadingPromise: null,
        items: [],
        catalogItems: [],
        blockItems: [],
        projectItems: [],
        filtered: [],
        page: 1,
        pageSize: DEFAULT_PAGE_SIZE,
        total: 0,
        totalPages: 1,
        count: 0,
        search: '',
        orgType: '',
        status: '',
        searchTimer: null,
        abortController: null,
    };

    function esc(value) {
        return String(value == null ? '' : value)
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;')
            .replace(/'/g, '&#39;');
    }

    function norm(value) {
        return String(value == null ? '' : value).trim();
    }

    function normUpper(value) {
        return norm(value).toUpperCase();
    }

    function normId(value) {
        const n = Number(value || 0);
        if (!Number.isFinite(n) || n <= 0) return '';
        return String(Math.trunc(n));
    }

    function typeLabel(value) {
        const map = {
            system: 'Ø³ÛŒØ³ØªÙ…',
            employer: 'Ú©Ø§Ø±ÙØ±Ù…Ø§',
            consultant: 'Ù…Ø´Ø§ÙˆØ±',
            contractor: 'Ù¾ÛŒÙ…Ø§Ù†Ú©Ø§Ø±',
            dcc: 'DCC',
        };
        const key = norm(value).toLowerCase();
        return map[key] || value || '-';
    }

    function notify(type, message) {
        if (window.UI && typeof window.UI[type] === 'function') {
            window.UI[type](message);
            return;
        }
        if (typeof showToast === 'function') {
            showToast(message, type === 'error' ? 'error' : type === 'warning' ? 'warning' : 'success');
            return;
        }
        alert(message);
    }

    function bulkBridge() {
        if (!window.TableBulk || typeof window.TableBulk !== 'object') return null;
        if (typeof window.TableBulk.register !== 'function') return null;
        return window.TableBulk;
    }

    function parseSelectedOrgIds(selectedKeys = []) {
        return (selectedKeys || [])
            .map((key) => Number(key))
            .filter((id) => Number.isFinite(id) && id > 0)
            .map((id) => Math.trunc(id));
    }

    function summarizeErrors(items) {
        if (!items || !items.length) return '';
        const head = items.slice(0, 3).join(' | ');
        return items.length > 3 ? `${head} | +${items.length - 3} more` : head;
    }

    async function runOrganizationsBulk(actionId, selectedKeys) {
        const ids = parseSelectedOrgIds(selectedKeys);
        if (!ids.length) {
            notify('warning', 'No organization selected.');
            return;
        }

        const rows = ids
            .map((id) => getOrganizationById(id))
            .filter(Boolean);
        if (!rows.length) {
            notify('warning', 'Selected organizations are no longer available.');
            return;
        }

        const protectedRows = rows.filter((item) => isProtectedOrganization(item));
        const allowedRows = rows.filter((item) => !isProtectedOrganization(item));
        if (!allowedRows.length) {
            notify('warning', 'SYSTEM_ROOT cannot be modified.');
            return;
        }

        let task = null;
        let confirmMessage = '';
        let operation = '';
        let targetRows = allowedRows;

        if (actionId === 'org-bulk-deactivate') {
            operation = 'deactivated';
            targetRows = allowedRows.filter((item) => Boolean(item.is_active));
            confirmMessage = `Deactivate ${targetRows.length} selected organization(s)?`;
            task = (row) => postOrganizationAction('delete', { id: Number(row.id), hard_delete: false });
        } else if (actionId === 'org-bulk-restore') {
            operation = 'restored';
            targetRows = allowedRows.filter((item) => !Boolean(item.is_active));
            confirmMessage = `Restore ${targetRows.length} selected organization(s)?`;
            task = (row) => postOrganizationAction('upsert', {
                id: Number(row.id),
                code: normUpper(row.code),
                name: row.name,
                org_type: norm(row.org_type).toLowerCase(),
                parent_id: row.parent_id == null ? null : Number(row.parent_id),
                is_active: true,
                project_codes: Array.isArray(row.project_codes) ? row.project_codes : [],
                contracts: cloneContractsForRequest(row.contracts),
            });
        } else if (actionId === 'org-bulk-hard-delete') {
            operation = 'deleted';
            targetRows = allowedRows;
            confirmMessage = `Hard-delete ${targetRows.length} selected organization(s)? This cannot be undone.`;
            task = (row) => postOrganizationAction('delete', { id: Number(row.id), hard_delete: true });
        }

        if (!task) {
            notify('warning', 'Unknown bulk action.');
            return;
        }
        if (!targetRows.length) {
            notify('warning', 'No eligible rows for this operation.');
            return;
        }
        if (!window.confirm(confirmMessage)) return;

        const failures = [];
        let success = 0;
        for (const row of targetRows) {
            try {
                await task(row);
                success += 1;
            } catch (error) {
                failures.push(`${row.code || row.id}: ${error && error.message ? error.message : 'Request failed'}`);
            }
        }

        if (success > 0) {
            notify('success', `${success} organization(s) ${operation}.`);
        }
        if (protectedRows.length > 0) {
            notify('warning', `${protectedRows.length} protected organization(s) skipped.`);
        }
        if (failures.length > 0) {
            notify('warning', `${failures.length} operation(s) failed. ${summarizeErrors(failures)}`);
        }

        const bulk = bulkBridge();
        if (bulk && typeof bulk.clearSelection === 'function') {
            bulk.clearSelection('organizationsTable');
        }
        await loadOrganizations(true);
    }

    function registerOrganizationsBulkActions() {
        if (state.bulkRegistered) return;
        const bulk = bulkBridge();
        if (!bulk) return;

        bulk.register({
            tableId: 'organizationsTable',
            actions: [
                { id: 'org-bulk-deactivate', label: 'Deactivate selected organizations' },
                { id: 'org-bulk-restore', label: 'Restore selected organizations' },
                { id: 'org-bulk-hard-delete', label: 'Hard-delete selected organizations' },
            ],
            getRowKey(row) {
                return row && row.dataset ? row.dataset.bulkKey : '';
            },
            onAction({ actionId, selectedKeys }) {
                return runOrganizationsBulk(actionId, selectedKeys);
            },
        });
        state.bulkRegistered = true;
    }

    async function request(url, options = {}) {
        const requester = typeof window.fetchWithAuth === 'function' ? window.fetchWithAuth : fetch;
        const hasBody = Object.prototype.hasOwnProperty.call(options || {}, 'body');
        const headers = { ...(options.headers || {}) };
        if (hasBody && !(options.body instanceof FormData) && !headers['Content-Type']) {
            headers['Content-Type'] = 'application/json';
        }
        const response = await requester(url, { ...options, headers });
        if (!response.ok) {
            let message = `Request failed (${response.status})`;
            try {
                const payload = await response.clone().json();
                message = payload.detail || payload.message || message;
            } catch (_) {
                try {
                    const text = await response.text();
                    if (text) message = text;
                } catch (_) {}
            }
            throw new Error(message);
        }
        return response.json();
    }

    function getOrganizationById(id) {
        const key = normId(id);
        if (!key) return null;
        return (
            state.items.find((item) => normId(item && item.id) === key)
            || state.catalogItems.find((item) => normId(item && item.id) === key)
            || null
        );
    }

    function isProtectedOrganization(item) {
        return normUpper(item && item.code) === 'SYSTEM_ROOT';
    }

    function cloneContractsForRequest(contracts = []) {
        return (Array.isArray(contracts) ? contracts : []).map((item) => {
            const id = normId(item && item.id);
            const blockId = normId(item && item.block_id);
            return {
                id: id ? Number(id) : null,
                contract_number: norm(item && item.contract_number),
                subject: norm(item && item.subject),
                project_code: normUpper(item && (item.project_code || item.block_project_code)) || null,
                block_id: blockId ? Number(blockId) : null,
                block_ids: blockId ? [Number(blockId)] : [],
            };
        });
    }

    function blockLabel(item) {
        if (!item) return '';
        const primary = [norm(item.project_code), norm(item.code)].filter(Boolean).join(' / ');
        const title = norm(item.name_p || item.name_e);
        if (!primary) return title;
        return title ? `${primary} - ${title}` : primary;
    }

    function projectLabel(item) {
        if (!item) return '';
        const code = normUpper(item.code || item.project_code);
        const title = norm(item.project_name || item.name_e || item.name_p);
        if (!code) return title;
        return title ? `${code} - ${title}` : code;
    }

    function blockById(blockId) {
        const key = normId(blockId);
        if (!key) return null;
        return state.blockItems.find((item) => normId(item && item.id) === key) || null;
    }

    function blocksForProject(projectCode) {
        const project = normUpper(projectCode);
        if (!project) return [];
        return state.blockItems.filter((item) => normUpper(item && item.project_code) === project);
    }

    function allOrganizationProjectRows() {
        const projectsByCode = new Map();
        state.projectItems.forEach((item) => {
            const code = normUpper(item && (item.code || item.project_code));
            if (code) projectsByCode.set(code, item);
        });
        state.blockItems.forEach((item) => {
            const code = normUpper(item && item.project_code);
            if (code && !projectsByCode.has(code)) {
                projectsByCode.set(code, { code, project_code: code, project_name: code });
            }
        });
        return Array.from(projectsByCode.values())
            .sort((left, right) => normUpper(left.code || left.project_code).localeCompare(normUpper(right.code || right.project_code)));
    }

    function projectOptions(selectedProject = '') {
        const selected = normUpper(selectedProject);
        return allOrganizationProjectRows()
            .map((item) => {
                const code = normUpper(item.code || item.project_code);
                return `<option value="${esc(code)}" ${code === selected ? 'selected' : ''}>${esc(projectLabel(item))}</option>`;
            })
            .join('');
    }

    function organizationProjectOptions(selectedProjects = []) {
        const selected = new Set((Array.isArray(selectedProjects) ? selectedProjects : [])
            .map((code) => normUpper(code))
            .filter(Boolean));
        return allOrganizationProjectRows()
            .map((item) => {
                const code = normUpper(item.code || item.project_code);
                return `<option value="${esc(code)}" ${selected.has(code) ? 'selected' : ''}>${esc(projectLabel(item))}</option>`;
            })
            .join('');
    }

    function selectedProjectCodesFromSelect() {
        const select = document.getElementById('organizationProjectCodes');
        if (!select || !select.selectedOptions) return [];
        return Array.from(select.selectedOptions)
            .map((option) => normUpper(option && option.value))
            .filter(Boolean);
    }

    function projectChoiceRows(searchValue = '') {
        const needle = norm(searchValue).toLowerCase();
        const rows = allOrganizationProjectRows();
        if (!needle) return rows;
        return rows.filter((item) => {
            const text = `${normUpper(item.code || item.project_code)} ${projectLabel(item)}`.toLowerCase();
            return text.includes(needle);
        });
    }

    function renderOrganizationProjectPicker() {
        const select = document.getElementById('organizationProjectCodes');
        const choices = document.getElementById('organizationProjectChoices');
        const selectedBox = document.getElementById('organizationProjectSelected');
        const searchInput = document.querySelector('[data-org-picker-search="projects"]');
        if (!select || !choices || !selectedBox) return;

        const selectedCodes = selectedProjectCodesFromSelect();
        const selectedSet = new Set(selectedCodes);
        const searchValue = searchInput ? searchInput.value : '';
        const rows = projectChoiceRows(searchValue);

        selectedBox.innerHTML = selectedCodes.length
            ? selectedCodes.map((code) => {
                const row = allOrganizationProjectRows().find((item) => normUpper(item.code || item.project_code) === code);
                return `
                    <button type="button" class="org-picker-chip" data-org-action="remove-organization-project" data-project-code="${esc(code)}">
                        <span>${esc(row ? projectLabel(row) : code)}</span>
                        <span class="material-icons-round" aria-hidden="true">close</span>
                    </button>
                `;
            }).join('')
            : '<div class="org-picker-empty">پروژه‌ای انتخاب نشده است.</div>';

        choices.innerHTML = rows.length
            ? rows.map((item) => {
                const code = normUpper(item.code || item.project_code);
                const selectedClass = selectedSet.has(code) ? ' is-selected' : '';
                return `
                    <button type="button" class="org-picker-choice${selectedClass}" data-org-action="toggle-organization-project" data-project-code="${esc(code)}">
                        <span class="org-picker-choice-main">${esc(projectLabel(item))}</span>
                        <span class="material-icons-round" aria-hidden="true">${selectedSet.has(code) ? 'check_circle' : 'radio_button_unchecked'}</span>
                    </button>
                `;
            }).join('')
            : '<div class="org-picker-empty">پروژه‌ای با این جستجو پیدا نشد.</div>';
    }

    function setOrganizationProjectSelected(projectCode, isSelected) {
        const select = document.getElementById('organizationProjectCodes');
        const code = normUpper(projectCode);
        if (!select || !code) return;
        const option = Array.from(select.options || []).find((item) => normUpper(item.value) === code);
        if (option) option.selected = Boolean(isSelected);
        renderOrganizationProjectPicker();
    }

    function selectVisibleOrganizationProjects() {
        const select = document.getElementById('organizationProjectCodes');
        const searchInput = document.querySelector('[data-org-picker-search="projects"]');
        if (!select) return;
        const visibleCodes = new Set(projectChoiceRows(searchInput ? searchInput.value : '').map((item) => normUpper(item.code || item.project_code)));
        Array.from(select.options || []).forEach((option) => {
            if (visibleCodes.has(normUpper(option.value))) option.selected = true;
        });
        renderOrganizationProjectPicker();
    }

    function clearOrganizationProjects() {
        const select = document.getElementById('organizationProjectCodes');
        if (!select) return;
        Array.from(select.options || []).forEach((option) => {
            option.selected = false;
        });
        renderOrganizationProjectPicker();
    }

    function selectedBlockIdsFromContract(contract = {}) {
        const ids = [];
        if (Array.isArray(contract && contract.block_ids)) {
            contract.block_ids.forEach((value) => {
                const id = normId(value);
                if (id) ids.push(id);
            });
        }
        const blockId = normId(contract && contract.block_id);
        if (blockId) ids.push(blockId);
        return Array.from(new Set(ids));
    }

    function contractProjectCode(contract = {}) {
        const explicit = normUpper(contract && (contract.project_code || contract.block_project_code));
        if (explicit) return explicit;
        const blockId = selectedBlockIdsFromContract(contract)[0];
        const block = blockById(blockId);
        return normUpper(block && block.project_code);
    }

    function contractExistingMap(contract = {}) {
        if (contract && typeof contract.existing_contracts === 'object' && contract.existing_contracts !== null) {
            return contract.existing_contracts;
        }
        const blockId = normId(contract && contract.block_id) || '__none__';
        const id = normId(contract && contract.id);
        return id ? { [blockId]: id } : {};
    }

    function safeJsonAttr(value) {
        return esc(JSON.stringify(value || {}));
    }

    async function ensureBlocksLoaded(force = false) {
        if (state.blocksLoaded && !force) return;
        if (state.blocksLoadingPromise && !force) {
            await state.blocksLoadingPromise;
            return;
        }

        state.blocksLoadingPromise = (async () => {
            const payload = await request(BLOCKS_API);
            const items = Array.isArray(payload && payload.items) ? payload.items : [];
            state.blockItems = items
                .map((item) => ({
                    id: Number(item && item.id ? item.id : 0),
                    project_code: norm(item && item.project_code),
                    code: norm(item && item.code),
                    name_e: norm(item && item.name_e),
                    name_p: norm(item && item.name_p),
                    is_active: Boolean(item && item.is_active),
                }))
                .filter((item) => item.id > 0)
                .sort((left, right) => {
                    const leftKey = `${norm(left.project_code).toLowerCase()}|${norm(left.code).toLowerCase()}`;
                    const rightKey = `${norm(right.project_code).toLowerCase()}|${norm(right.code).toLowerCase()}`;
                    return leftKey.localeCompare(rightKey);
                });
            state.blocksLoaded = true;
        })();

        try {
            await state.blocksLoadingPromise;
        } finally {
            state.blocksLoadingPromise = null;
        }
    }

    async function ensureProjectsLoaded(force = false) {
        if (state.projectsLoaded && !force) return;
        if (state.projectsLoadingPromise && !force) {
            await state.projectsLoadingPromise;
            return;
        }

        state.projectsLoadingPromise = (async () => {
            const payload = await request(PROJECTS_API);
            const items = Array.isArray(payload && payload.items) ? payload.items : [];
            state.projectItems = items
                .map((item) => ({
                    id: Number(item && item.id ? item.id : 0),
                    code: normUpper(item && (item.code || item.project_code)),
                    project_code: normUpper(item && (item.project_code || item.code)),
                    project_name: norm(item && (item.project_name || item.name_e || item.name_p)),
                    name_e: norm(item && item.name_e),
                    name_p: norm(item && item.name_p),
                    is_active: item && item.is_active !== false,
                }))
                .filter((item) => item.code)
                .sort((left, right) => normUpper(left.code).localeCompare(normUpper(right.code)));
            state.projectsLoaded = true;
        })();

        try {
            await state.projectsLoadingPromise;
        } finally {
            state.projectsLoadingPromise = null;
        }
    }

    function contractRowHtml(contract = {}) {
        const contractId = normId(contract && contract.id);
        const selectedProject = contractProjectCode(contract);
        const selectedBlockIds = selectedBlockIdsFromContract(contract);
        const selectedBlockSet = new Set(selectedBlockIds);
        const existingContracts = contractExistingMap(contract);
        const projectBlockRows = blocksForProject(selectedProject);
        const missingSelectedBlocks = selectedBlockIds
            .map((blockId) => blockById(blockId))
            .filter((item) => item && !projectBlockRows.some((row) => normId(row && row.id) === normId(item && item.id)));
        const blockRows = [...missingSelectedBlocks, ...projectBlockRows];
        const blockOptions = blockRows.map((item) => {
            const itemId = normId(item.id);
            const label = blockLabel(item);
            return `<option value="${esc(itemId)}" ${selectedBlockSet.has(itemId) ? 'selected' : ''}>${esc(label)}</option>`;
        }).join('');
        const blockHelp = selectedProject
            ? 'می‌توانید چند بلوک از همین پروژه انتخاب کنید.'
            : 'ابتدا پروژه را انتخاب کنید تا بلوک‌ها فیلتر شوند.';
        const blockDisabled = selectedProject ? '' : 'disabled';

        return `
            <div class="organization-contract-card" data-org-contract-row>
                <input type="hidden" data-contract-field="id" value="${esc(contractId)}">
                <input type="hidden" data-contract-field="existing_contracts" value="${safeJsonAttr(existingContracts)}">
                <div class="organization-contract-grid">
                    <div class="form-group">
                        <label class="form-label-sm">پروژه</label>
                        <select class="form-input" data-contract-field="project_code">
                            <option value="">- انتخاب پروژه -</option>
                            ${projectOptions(selectedProject)}
                        </select>
                    </div>
                    <div class="form-group">
                        <label class="form-label-sm">شماره قرارداد</label>
                        <input type="text" class="form-input" data-contract-field="contract_number" value="${esc(contract && contract.contract_number)}" placeholder="مثال: CNT-1403-01">
                    </div>
                    <div class="form-group">
                        <label class="form-label-sm">موضوع قرارداد</label>
                        <input type="text" class="form-input" data-contract-field="subject" value="${esc(contract && contract.subject)}" placeholder="موضوع قرارداد">
                    </div>
                    <div class="form-group">
                        <label class="form-label-sm">بلوک‌ها</label>
                        <select class="form-input org-picker-native-select" data-contract-field="block_ids" multiple size="5" ${blockDisabled} aria-hidden="true" tabindex="-1">
                            ${blockOptions}
                        </select>
                        <div class="org-picker org-block-picker ${selectedProject ? '' : 'is-disabled'}" data-org-block-picker>
                            <div class="org-picker-toolbar">
                                <div class="org-picker-search">
                                    <span class="material-icons-round">search</span>
                                    <input type="search" class="form-input" data-contract-block-search placeholder="جستجوی بلوک" ${blockDisabled}>
                                </div>
                                <div class="org-picker-actions">
                                    <button type="button" class="btn-secondary compact" data-org-action="select-visible-contract-blocks" ${blockDisabled}>انتخاب نمایش‌داده‌شده‌ها</button>
                                    <button type="button" class="btn-secondary compact" data-org-action="clear-contract-blocks" ${blockDisabled}>پاک‌کردن</button>
                                </div>
                            </div>
                            <div class="org-picker-selected" data-contract-block-selected></div>
                            <div class="org-picker-choices" data-contract-block-choices></div>
                        </div>
                        <small class="form-help" data-contract-help="blocks">${esc(blockHelp)}</small>
                    </div>
                </div>
                <div class="organization-contract-actions">
                    <button type="button" class="btn-archive-icon" data-org-action="remove-contract-row">
                        <span class="material-icons-round">delete</span>
                        حذف قرارداد
                    </button>
                </div>
            </div>
        `;
    }

    function syncContractBlockOptions(contractRow, keepSelection = true) {
        if (!contractRow) return;
        const projectCode = normUpper(contractRow.querySelector('[data-contract-field="project_code"]')?.value || '');
        const blockSelect = contractRow.querySelector('[data-contract-field="block_ids"]');
        if (!blockSelect) return;
        const selected = keepSelection ? new Set(selectedValues(blockSelect)) : new Set();
        const rows = blocksForProject(projectCode);
        const searchInput = contractRow.querySelector('[data-contract-block-search]');
        if (searchInput && !keepSelection) searchInput.value = '';
        blockSelect.disabled = !projectCode;
        blockSelect.innerHTML = rows.map((item) => {
            const itemId = normId(item && item.id);
            return `<option value="${esc(itemId)}" ${selected.has(itemId) ? 'selected' : ''}>${esc(blockLabel(item))}</option>`;
        }).join('');
        const help = contractRow.querySelector('.form-help[data-contract-help="blocks"]');
        if (help) {
            help.textContent = projectCode
                ? 'می‌توانید چند بلوک از همین پروژه انتخاب کنید.'
                : 'ابتدا پروژه را انتخاب کنید تا بلوک‌ها فیلتر شوند.';
        }
        renderContractBlockPicker(contractRow);
    }

    function selectedBlockIdsFromSelect(select) {
        if (!select || !select.selectedOptions) return [];
        return Array.from(select.selectedOptions)
            .map((option) => normId(option && option.value))
            .filter(Boolean);
    }

    function contractBlockOptionRows(contractRow, searchValue = '') {
        const blockSelect = contractRow ? contractRow.querySelector('[data-contract-field="block_ids"]') : null;
        if (!blockSelect) return [];
        const needle = norm(searchValue).toLowerCase();
        return Array.from(blockSelect.options || [])
            .map((option) => ({
                id: normId(option.value),
                label: norm(option.textContent || option.label || option.value),
                selected: Boolean(option.selected),
            }))
            .filter((item) => item.id)
            .filter((item) => !needle || `${item.id} ${item.label}`.toLowerCase().includes(needle));
    }

    function renderContractBlockPicker(contractRow) {
        if (!contractRow) return;
        const blockSelect = contractRow.querySelector('[data-contract-field="block_ids"]');
        const picker = contractRow.querySelector('[data-org-block-picker]');
        const choices = contractRow.querySelector('[data-contract-block-choices]');
        const selectedBox = contractRow.querySelector('[data-contract-block-selected]');
        const searchInput = contractRow.querySelector('[data-contract-block-search]');
        if (!blockSelect || !picker || !choices || !selectedBox) return;

        const disabled = Boolean(blockSelect.disabled);
        picker.classList.toggle('is-disabled', disabled);
        contractRow.querySelectorAll('[data-org-action="select-visible-contract-blocks"], [data-org-action="clear-contract-blocks"]').forEach((button) => {
            button.disabled = disabled;
        });
        if (searchInput) searchInput.disabled = disabled;

        if (disabled) {
            selectedBox.innerHTML = '<div class="org-picker-empty">ابتدا پروژه قرارداد را انتخاب کنید.</div>';
            choices.innerHTML = '';
            return;
        }

        const selectedIds = selectedBlockIdsFromSelect(blockSelect);
        const selectedSet = new Set(selectedIds);
        const allRows = contractBlockOptionRows(contractRow, '');
        const visibleRows = contractBlockOptionRows(contractRow, searchInput ? searchInput.value : '');

        selectedBox.innerHTML = selectedIds.length
            ? selectedIds.map((id) => {
                const item = allRows.find((row) => row.id === id);
                return `
                    <button type="button" class="org-picker-chip" data-org-action="remove-contract-block" data-block-id="${esc(id)}">
                        <span>${esc(item ? item.label : id)}</span>
                        <span class="material-icons-round" aria-hidden="true">close</span>
                    </button>
                `;
            }).join('')
            : '<div class="org-picker-empty">بلوک انتخاب نشده است.</div>';

        choices.innerHTML = visibleRows.length
            ? visibleRows.map((item) => {
                const selectedClass = selectedSet.has(item.id) ? ' is-selected' : '';
                return `
                    <button type="button" class="org-picker-choice${selectedClass}" data-org-action="toggle-contract-block" data-block-id="${esc(item.id)}">
                        <span class="org-picker-choice-main">${esc(item.label)}</span>
                        <span class="material-icons-round" aria-hidden="true">${selectedSet.has(item.id) ? 'check_circle' : 'radio_button_unchecked'}</span>
                    </button>
                `;
            }).join('')
            : '<div class="org-picker-empty">بلوک مطابق جستجو پیدا نشد.</div>';
    }

    function renderAllContractBlockPickers() {
        Array.from(document.querySelectorAll('#organizationContractsList [data-org-contract-row]')).forEach((row) => {
            renderContractBlockPicker(row);
        });
    }

    function setContractBlockSelected(contractRow, blockId, isSelected) {
        const blockSelect = contractRow ? contractRow.querySelector('[data-contract-field="block_ids"]') : null;
        const id = normId(blockId);
        if (!blockSelect || !id) return;
        const option = Array.from(blockSelect.options || []).find((item) => normId(item.value) === id);
        if (option) option.selected = Boolean(isSelected);
        renderContractBlockPicker(contractRow);
    }

    function selectVisibleContractBlocks(contractRow) {
        const blockSelect = contractRow ? contractRow.querySelector('[data-contract-field="block_ids"]') : null;
        const searchInput = contractRow ? contractRow.querySelector('[data-contract-block-search]') : null;
        if (!blockSelect || blockSelect.disabled) return;
        const visibleIds = new Set(contractBlockOptionRows(contractRow, searchInput ? searchInput.value : '').map((item) => item.id));
        Array.from(blockSelect.options || []).forEach((option) => {
            if (visibleIds.has(normId(option.value))) option.selected = true;
        });
        renderContractBlockPicker(contractRow);
    }

    function clearContractBlocks(contractRow) {
        const blockSelect = contractRow ? contractRow.querySelector('[data-contract-field="block_ids"]') : null;
        if (!blockSelect) return;
        Array.from(blockSelect.options || []).forEach((option) => {
            option.selected = false;
        });
        renderContractBlockPicker(contractRow);
    }

    function groupContractsForForm(contracts = []) {
        const groups = new Map();
        (Array.isArray(contracts) ? contracts : []).filter(Boolean).forEach((contract) => {
            const contractNumber = norm(contract && contract.contract_number);
            const subject = norm(contract && contract.subject);
            const projectCode = contractProjectCode(contract);
            const blockId = normId(contract && contract.block_id);
            const key = `${contractNumber}\n${subject}\n${projectCode || (blockId ? '' : normId(contract && contract.id))}`;
            if (!groups.has(key)) {
                groups.set(key, {
                    id: contract && contract.id,
                    contract_number: contractNumber,
                    subject,
                    project_code: projectCode,
                    block_ids: [],
                    existing_contracts: {},
                });
            }
            const group = groups.get(key);
            if (blockId && !group.block_ids.includes(blockId)) {
                group.block_ids.push(blockId);
            }
            const contractId = normId(contract && contract.id);
            if (contractId) {
                group.existing_contracts[blockId || '__none__'] = contractId;
            }
        });
        return Array.from(groups.values());
    }

    function renderContractRows(contracts = []) {
        const list = document.getElementById('organizationContractsList');
        if (!list) return;
        const grouped = groupContractsForForm(contracts);
        const rows = grouped.length ? grouped : [{}];
        list.innerHTML = rows.map((item) => contractRowHtml(item)).join('');
        renderAllContractBlockPickers();
    }

    function addContractRow(contract = {}) {
        const list = document.getElementById('organizationContractsList');
        if (!list) return;
        if (list.querySelector('.organization-contract-empty')) {
            list.innerHTML = '';
        }
        list.insertAdjacentHTML('beforeend', contractRowHtml(contract));
        renderContractBlockPicker(list.lastElementChild);
    }

    function removeContractRow(buttonEl) {
        const row = buttonEl && buttonEl.closest ? buttonEl.closest('[data-org-contract-row]') : null;
        if (row && row.parentNode) {
            row.parentNode.removeChild(row);
        }
        const list = document.getElementById('organizationContractsList');
        if (list && !list.querySelector('[data-org-contract-row]')) {
            renderContractRows([]);
        }
    }

    function renderOrganizationProjects(projectCodes = []) {
        const select = document.getElementById('organizationProjectCodes');
        if (!select) return;
        const codes = Array.isArray(projectCodes)
            ? projectCodes.map((code) => normUpper(code)).filter(Boolean)
            : [];
        select.innerHTML = organizationProjectOptions(codes);
        const searchInput = document.querySelector('[data-org-picker-search="projects"]');
        if (searchInput) searchInput.value = '';
        renderOrganizationProjectPicker();
    }

    function collectOrganizationProjectCodes() {
        const select = document.getElementById('organizationProjectCodes');
        if (!select || !select.selectedOptions) return [];
        return Array.from(select.selectedOptions)
            .map((option) => normUpper(option && option.value))
            .filter(Boolean);
    }

    function parseExistingContracts(row) {
        const raw = row.querySelector('[data-contract-field="existing_contracts"]')?.value || '{}';
        try {
            const parsed = JSON.parse(raw);
            return parsed && typeof parsed === 'object' ? parsed : {};
        } catch (_) {
            return {};
        }
    }

    function selectedValues(select) {
        if (!select || !select.selectedOptions) return [];
        return Array.from(select.selectedOptions)
            .map((option) => normId(option && option.value))
            .filter(Boolean);
    }

    function collectOrganizationContracts() {
        const rows = Array.from(document.querySelectorAll('#organizationContractsList [data-org-contract-row]'));
        const payload = [];
        rows.forEach((row) => {
            const id = normId(row.querySelector('[data-contract-field="id"]')?.value || '');
            const contractNumber = norm(row.querySelector('[data-contract-field="contract_number"]')?.value || '');
            const subject = norm(row.querySelector('[data-contract-field="subject"]')?.value || '');
            const projectCode = normUpper(row.querySelector('[data-contract-field="project_code"]')?.value || '');
            const blockIds = Array.from(new Set(selectedValues(row.querySelector('[data-contract-field="block_ids"]'))));
            const existingContracts = parseExistingContracts(row);

            if (!contractNumber && !subject && !projectCode && !blockIds.length) return;
            if (!contractNumber) {
                throw new Error('Contract number is required for each contract row.');
            }
            if (!subject) {
                throw new Error('Contract subject is required for each contract row.');
            }
            if (blockIds.length && !projectCode) {
                throw new Error('Project is required before selecting contract blocks.');
            }

            if (!blockIds.length) {
                const rowId = existingContracts.__none__ || id;
                payload.push({
                    id: rowId ? Number(rowId) : null,
                    contract_number: contractNumber,
                    subject,
                    project_code: projectCode || null,
                    block_id: null,
                    block_ids: [],
                });
                return;
            }

            let reusableId = id && !Object.values(existingContracts).includes(id) ? id : '';
            blockIds.forEach((blockId, index) => {
                const rowId = existingContracts[blockId] || (index === 0 ? (existingContracts.__none__ || reusableId) : '');
                payload.push({
                    id: rowId ? Number(rowId) : null,
                    contract_number: contractNumber,
                    subject,
                    project_code: projectCode,
                    block_id: Number(blockId),
                    block_ids: [Number(blockId)],
                });
                reusableId = '';
            });
        });
        return payload;
    }

    function approvalRouteCandidateOrgs(selectedId = '') {
        const selected = normId(selectedId);
        const currentOrgId = normId(document.getElementById('organizationId')?.value || '');
        const allowedTypes = new Set(['consultant', 'employer']);
        return state.catalogItems
            .filter((item) => {
                const itemId = normId(item && item.id);
                if (!itemId || itemId === currentOrgId) return false;
                if (!Boolean(item && item.is_active) && itemId !== selected) return false;
                const itemType = norm(item && item.org_type).toLowerCase();
                return allowedTypes.has(itemType) || itemId === selected;
            })
            .sort((left, right) => {
                const leftLabel = `${norm(left && left.name)} ${norm(left && left.code)}`.toLowerCase();
                const rightLabel = `${norm(right && right.name)} ${norm(right && right.code)}`.toLowerCase();
                return leftLabel.localeCompare(rightLabel);
            });
    }

    function currentContractOptionRows() {
        const options = [];
        Array.from(document.querySelectorAll('#organizationContractsList [data-org-contract-row]'))
            .forEach((row) => {
                const id = normId(row.querySelector('[data-contract-field="id"]')?.value || '');
                const number = norm(row.querySelector('[data-contract-field="contract_number"]')?.value || '');
                const subject = norm(row.querySelector('[data-contract-field="subject"]')?.value || '');
                const existingContracts = parseExistingContracts(row);
                const baseLabel = [number, subject].filter(Boolean).join(' - ') || 'Contract';
                Object.entries(existingContracts).forEach(([blockKey, contractId]) => {
                    const optionId = normId(contractId);
                    if (!optionId) return;
                    const block = blockKey === '__none__' ? null : blockById(blockKey);
                    const label = block ? `${baseLabel} - ${blockLabel(block)}` : baseLabel;
                    options.push({ id: optionId, label });
                });
                if (!Object.keys(existingContracts).length && id) {
                    options.push({ id, label: baseLabel });
                }
            });
        return options;
    }

    function approvalRouteRowHtml(route = {}) {
        const routeId = normId(route && route.id);
        const selectedApproverId = normId(route && route.approver_org_id);
        const selectedContractId = normId(route && route.organization_contract_id);
        const approverRows = approvalRouteCandidateOrgs(selectedApproverId);
        const hasSelectedApprover = approverRows.some((item) => normId(item && item.id) === selectedApproverId);
        const approverFallback = selectedApproverId && !hasSelectedApprover
            ? `<option value="${esc(selectedApproverId)}" selected>${esc(route.approver_org_name || route.approver_org_code || `Organization ${selectedApproverId}`)}</option>`
            : '';
        const approverOptions = approverRows.map((item) => {
            const itemId = normId(item && item.id);
            const label = [norm(item && item.name), norm(item && item.code), typeLabel(item && item.org_type)].filter(Boolean).join(' - ');
            return `<option value="${esc(itemId)}" ${itemId === selectedApproverId ? 'selected' : ''}>${esc(label)}</option>`;
        }).join('');

        const contractRows = currentContractOptionRows();
        const hasSelectedContract = contractRows.some((item) => normId(item && item.id) === selectedContractId);
        const contractFallback = selectedContractId && !hasSelectedContract
            ? `<option value="${esc(selectedContractId)}" selected>${esc(route.contract_number || `Contract ${selectedContractId}`)}</option>`
            : '';
        const contractOptions = contractRows.map((item) =>
            `<option value="${esc(item.id)}" ${item.id === selectedContractId ? 'selected' : ''}>${esc(item.label)}</option>`
        ).join('');

        return `
            <div class="organization-approval-route-card" data-org-approval-route-row>
                <input type="hidden" data-route-field="id" value="${esc(routeId)}">
                <div class="organization-approval-route-grid">
                    <div class="form-group">
                        <label class="form-label-sm">سازمان تاییدکننده</label>
                        <select class="form-input" data-route-field="approver_org_id">
                            <option value="">- انتخاب مشاور / کارفرما -</option>
                            ${approverFallback}
                            ${approverOptions}
                        </select>
                    </div>
                    <div class="form-group">
                        <label class="form-label-sm">قرارداد مرتبط</label>
                        <select class="form-input" data-route-field="organization_contract_id">
                            <option value="">همه قراردادهای این سازمان</option>
                            ${contractFallback}
                            ${contractOptions}
                        </select>
                    </div>
                    <div class="form-group">
                        <label class="form-label-sm">پروژه</label>
                        <input type="text" class="form-input" data-route-field="project_code" value="${esc(route && route.project_code)}" placeholder="همه پروژه‌ها">
                    </div>
                    <div class="form-group">
                        <label class="form-label-sm">ترتیب</label>
                        <input type="number" class="form-input" data-route-field="sort_order" value="${esc(route && route.sort_order != null ? route.sort_order : 0)}">
                    </div>
                </div>
                <div class="organization-approval-route-flags">
                    <label class="checkbox-label compact">
                        <input type="checkbox" data-route-field="applies_to_permit_qc" ${route.applies_to_permit_qc === false ? '' : 'checked'}>
                        <span class="checkmark"></span>
                        Permit / درخواست مصالح
                    </label>
                    <label class="checkbox-label compact">
                        <input type="checkbox" data-route-field="applies_to_site_log" ${route.applies_to_site_log === false ? '' : 'checked'}>
                        <span class="checkmark"></span>
                        گزارش کارگاهی
                    </label>
                    <label class="checkbox-label compact">
                        <input type="checkbox" data-route-field="applies_to_comm_items" ${route.applies_to_comm_items === false ? '' : 'checked'}>
                        <span class="checkmark"></span>
                        RFI / NCR
                    </label>
                    <label class="checkbox-label compact">
                        <input type="checkbox" data-route-field="is_default" ${route.is_default ? 'checked' : ''}>
                        <span class="checkmark"></span>
                        پیش‌فرض
                    </label>
                    <label class="checkbox-label compact">
                        <input type="checkbox" data-route-field="is_active" ${route.is_active === false ? '' : 'checked'}>
                        <span class="checkmark"></span>
                        فعال
                    </label>
                    <button type="button" class="btn-archive-icon" data-org-action="remove-approval-route-row">
                        <span class="material-icons-round">delete</span>
                        حذف مسیر
                    </button>
                </div>
            </div>
        `;
    }

    function renderApprovalRouteRows(routes = []) {
        const list = document.getElementById('organizationApprovalRoutesList');
        if (!list) return;
        const rows = Array.isArray(routes) ? routes.filter(Boolean) : [];
        if (!rows.length) {
            list.innerHTML = `
                <div class="organization-approval-route-empty">
                    هنوز تاییدکننده‌ای برای این سازمان ثبت نشده است.
                </div>
            `;
            return;
        }
        list.innerHTML = rows.map((item) => approvalRouteRowHtml(item)).join('');
    }

    function refreshApprovalRouteContractOptions() {
        const rows = Array.from(document.querySelectorAll('#organizationApprovalRoutesList [data-org-approval-route-row]'));
        rows.forEach((row) => {
            const data = {
                id: row.querySelector('[data-route-field="id"]')?.value || '',
                approver_org_id: row.querySelector('[data-route-field="approver_org_id"]')?.value || '',
                project_code: row.querySelector('[data-route-field="project_code"]')?.value || '',
                organization_contract_id: row.querySelector('[data-route-field="organization_contract_id"]')?.value || '',
                applies_to_permit_qc: Boolean(row.querySelector('[data-route-field="applies_to_permit_qc"]')?.checked),
                applies_to_site_log: Boolean(row.querySelector('[data-route-field="applies_to_site_log"]')?.checked),
                applies_to_comm_items: Boolean(row.querySelector('[data-route-field="applies_to_comm_items"]')?.checked),
                is_default: Boolean(row.querySelector('[data-route-field="is_default"]')?.checked),
                is_active: Boolean(row.querySelector('[data-route-field="is_active"]')?.checked),
                sort_order: row.querySelector('[data-route-field="sort_order"]')?.value || 0,
            };
            row.outerHTML = approvalRouteRowHtml(data);
        });
    }

    function addApprovalRouteRow(route = {}) {
        const list = document.getElementById('organizationApprovalRoutesList');
        if (!list) return;
        if (list.querySelector('.organization-approval-route-empty')) {
            list.innerHTML = '';
        }
        const nextSort = list.querySelectorAll('[data-org-approval-route-row]').length * 10;
        list.insertAdjacentHTML('beforeend', approvalRouteRowHtml({
            applies_to_permit_qc: true,
            applies_to_site_log: true,
            applies_to_comm_items: true,
            is_active: true,
            sort_order: nextSort,
            ...route,
        }));
    }

    function removeApprovalRouteRow(buttonEl) {
        const row = buttonEl && buttonEl.closest ? buttonEl.closest('[data-org-approval-route-row]') : null;
        if (row && row.parentNode) {
            row.parentNode.removeChild(row);
        }
        const list = document.getElementById('organizationApprovalRoutesList');
        if (list && !list.querySelector('[data-org-approval-route-row]')) {
            renderApprovalRouteRows([]);
        }
    }

    function collectOrganizationApprovalRoutes() {
        const orgType = norm(document.getElementById('organizationType')?.value || '').toLowerCase();
        if (orgType !== 'contractor') return [];
        const rows = Array.from(document.querySelectorAll('#organizationApprovalRoutesList [data-org-approval-route-row]'));
        return rows.map((row, index) => {
            const id = normId(row.querySelector('[data-route-field="id"]')?.value || '');
            const approverOrgId = normId(row.querySelector('[data-route-field="approver_org_id"]')?.value || '');
            const projectCode = normUpper(row.querySelector('[data-route-field="project_code"]')?.value || '');
            const contractId = normId(row.querySelector('[data-route-field="organization_contract_id"]')?.value || '');
            const sortOrder = Number(row.querySelector('[data-route-field="sort_order"]')?.value || index * 10);

            if (!approverOrgId && !projectCode && !contractId) return null;
            if (!approverOrgId) {
                throw new Error('Approver organization is required for each approval route.');
            }

            return {
                id: id ? Number(id) : null,
                approver_org_id: Number(approverOrgId),
                project_code: projectCode || null,
                organization_contract_id: contractId ? Number(contractId) : null,
                applies_to_permit_qc: Boolean(row.querySelector('[data-route-field="applies_to_permit_qc"]')?.checked),
                applies_to_site_log: Boolean(row.querySelector('[data-route-field="applies_to_site_log"]')?.checked),
                applies_to_comm_items: Boolean(row.querySelector('[data-route-field="applies_to_comm_items"]')?.checked),
                is_default: Boolean(row.querySelector('[data-route-field="is_default"]')?.checked),
                is_active: Boolean(row.querySelector('[data-route-field="is_active"]')?.checked),
                sort_order: Number.isFinite(sortOrder) ? sortOrder : index * 10,
            };
        }).filter(Boolean);
    }

    function syncApprovalRoutesVisibility() {
        const section = document.querySelector('#organizationForm .organization-approval-routes-section');
        const orgType = norm(document.getElementById('organizationType')?.value || '').toLowerCase();
        if (section) {
            section.hidden = orgType !== 'contractor';
        }
    }

    function closeAllOrganizationActionMenus() {
        const root = document.getElementById('settingsOrganizationsTabRoot');
        if (!root || !root.querySelectorAll) return;
        root.querySelectorAll('.users-kebab-menu.show').forEach((menu) => menu.classList.remove('show'));
        root.querySelectorAll('.users-kebab-btn[aria-expanded="true"]').forEach((btn) => btn.setAttribute('aria-expanded', 'false'));
    }

    function toggleOrganizationActionMenu(event, organizationId) {
        if (event) {
            event.preventDefault();
            event.stopPropagation();
        }

        const id = normId(organizationId);
        if (!id) return;
        const menu = document.getElementById(`organizationsActionMenu-${id}`);
        if (!menu) return;

        const shouldOpen = !menu.classList.contains('show');
        closeAllOrganizationActionMenus();
        if (!shouldOpen) return;

        menu.classList.add('show');
        if (event && event.currentTarget) {
            event.currentTarget.setAttribute('aria-expanded', 'true');
        }
    }

    function renderParentOptions(selectedId = '', excludeId = '') {
        const parentSelect = document.getElementById('organizationParentId');
        if (!parentSelect) return;

        const selected = normId(selectedId);
        const excludedRoot = normId(excludeId);
        const excluded = new Set();
        if (excludedRoot) {
            excluded.add(excludedRoot);
            let changed = true;
            while (changed) {
                changed = false;
                for (const item of state.catalogItems) {
                    const itemId = normId(item && item.id);
                    const parentId = normId(item && item.parent_id);
                    if (!itemId || !parentId) continue;
                    if (excluded.has(parentId) && !excluded.has(itemId)) {
                        excluded.add(itemId);
                        changed = true;
                    }
                }
            }
        }

        const options = state.catalogItems
            .filter((item) => {
                const itemId = normId(item && item.id);
                return itemId && !excluded.has(itemId);
            })
            .map((item) => {
                const itemId = normId(item.id);
                const depth = Math.max(0, Number(item.depth || 0));
                const indent = depth > 0 ? `${'â€” '.repeat(depth)}` : '';
                const label = `${indent}${norm(item.name) || norm(item.code)}`;
                const selectedAttr = itemId === selected ? 'selected' : '';
                return `<option value="${esc(itemId)}" ${selectedAttr}>${esc(label)}</option>`;
            })
            .join('');

        parentSelect.innerHTML = `
            <option value="">- Ø¨Ø¯ÙˆÙ† ÙˆØ§Ù„Ø¯ -</option>
            ${options}
        `;
    }

    function filterItems() {
        state.filtered = Array.isArray(state.items) ? state.items.slice() : [];
    }

    function getPagination() {
        filterItems();
        const total = Number(state.total || state.filtered.length || 0);
        const pageSize = Math.max(1, Number(state.pageSize) || DEFAULT_PAGE_SIZE);
        const totalPages = Math.max(1, Number(state.totalPages || Math.ceil(total / pageSize) || 1));
        const page = Math.min(Math.max(1, Number(state.page) || 1), totalPages);
        state.page = page;
        state.pageSize = pageSize;

        const startIndex = total === 0 ? 0 : (page - 1) * pageSize;
        const rows = state.filtered;
        const endIndex = total === 0 ? 0 : Math.min(total, startIndex + rows.length);

        return {
            total,
            pageSize,
            totalPages,
            page,
            startIndex,
            endIndex,
            from: total === 0 ? 0 : startIndex + 1,
            to: endIndex,
            rows,
        };
    }

    function statusBadge(active) {
        return active
            ? '<span class="status-badge active">ÙØ¹Ø§Ù„</span>'
            : '<span class="status-badge inactive">ØºÛŒØ±ÙØ¹Ø§Ù„</span>';
    }

    function projectNameByCode(projectCode) {
        const code = normUpper(projectCode);
        if (!code) return '';
        const row = state.projectItems.find((item) => normUpper(item && (item.code || item.project_code)) === code);
        return row ? projectLabel(row) : code;
    }

    function buildOrganizationProjectsSummary(item) {
        const organizationId = Number(item && item.id ? item.id : 0);
        const codes = Array.isArray(item && item.project_codes)
            ? item.project_codes.map((code) => normUpper(code)).filter(Boolean)
            : [];
        if (!codes.length) {
            return `
                <button type="button" class="org-contract-trigger is-empty" data-org-action="open-organization-projects" data-org-id="${organizationId}">
                    <div class="org-contract-cell is-empty">بدون پروژه</div>
                </button>
            `;
        }
        const previewRows = codes.slice(0, 2).map((code) => `
            <div class="org-contract-preview-row">
                <span class="org-contract-preview-title">${esc(projectNameByCode(code))}</span>
            </div>
        `).join('');
        const moreCount = Math.max(0, codes.length - 2);
        const moreText = moreCount > 0
            ? `<span class="org-contract-preview-more">+${moreCount} پروژه دیگر</span>`
            : '';
        return `
            <button type="button" class="org-contract-trigger" data-org-action="open-organization-projects" data-org-id="${organizationId}">
                <div class="org-contract-cell">
                    <span class="org-contract-count">${codes.length} پروژه</span>
                    <div class="org-contract-preview-list">
                        ${previewRows}
                    </div>
                    ${moreText}
                </div>
            </button>
        `;
    }

    function buildOrganizationContractsSummary(item) {
        const contracts = Array.isArray(item && item.contracts) ? item.contracts.filter(Boolean) : [];
        const organizationId = Number(item && item.id ? item.id : 0);
        if (!contracts.length) {
            return `
                <button type="button" class="org-contract-trigger is-empty" data-org-action="open-organization-contracts" data-org-id="${organizationId}">
                    <div class="org-contract-cell is-empty">بدون قرارداد</div>
                </button>
            `;
        }

        const previewRows = contracts.slice(0, 2).map((contract) => {
            const parts = [norm(contract && contract.contract_number), norm(contract && contract.subject)].filter(Boolean);
            const blockText = norm(contract && (contract.block_label || contract.block_code));
            const title = parts.join(' - ') || 'قرارداد';
            return `
                <div class="org-contract-preview-row">
                    <span class="org-contract-preview-title">${esc(title)}</span>
                    ${blockText ? `<span class="org-contract-preview-meta">${esc(blockText)}</span>` : ''}
                </div>
            `;
        }).join('');

        const moreCount = Math.max(0, contracts.length - 2);
        const moreText = moreCount > 0
            ? `<span class="org-contract-preview-more">+${moreCount} قرارداد دیگر</span>`
            : '';

        return `
            <button type="button" class="org-contract-trigger" data-org-action="open-organization-contracts" data-org-id="${organizationId}">
                <div class="org-contract-cell">
                    <span class="org-contract-count">${contracts.length} قرارداد</span>
                    <div class="org-contract-preview-list">
                        ${previewRows}
                    </div>
                    ${moreText}
                </div>
            </button>
        `;
    }

    function buildOrganizationApprovalRoutesSummary(item) {
        const routes = Array.isArray(item && item.approval_routes) ? item.approval_routes.filter(Boolean) : [];
        const organizationId = Number(item && item.id ? item.id : 0);
        const activeRoutes = routes.filter((route) => route && route.is_active !== false);
        if (!routes.length) {
            return `
                <button type="button" class="org-contract-trigger is-empty" data-org-action="open-organization-approvers" data-org-id="${organizationId}">
                    <div class="org-contract-cell is-empty">بدون تاییدکننده</div>
                </button>
            `;
        }
        const previewRows = routes.slice(0, 2).map((route) => {
            const title = [norm(route && route.approver_org_name), norm(route && route.approver_org_code)].filter(Boolean).join(' - ') || 'سازمان تاییدکننده';
            const flags = [
                route.applies_to_permit_qc === false ? '' : 'Permit / درخواست مصالح',
                route.applies_to_site_log === false ? '' : 'گزارش',
                route.is_default ? 'پیش‌فرض' : '',
                route.applies_to_comm_items === false ? '' : 'RFI / NCR',
            ].filter(Boolean).join(' / ');
            return `
                <div class="org-contract-preview-row">
                    <span class="org-contract-preview-title">${esc(title)}</span>
                    ${flags ? `<span class="org-contract-preview-meta">${esc(flags)}</span>` : ''}
                </div>
            `;
        }).join('');
        const moreCount = Math.max(0, routes.length - 2);
        const moreText = moreCount > 0
            ? `<span class="org-contract-preview-more">+${moreCount} تاییدکننده دیگر</span>`
            : '';
        return `
            <button type="button" class="org-contract-trigger" data-org-action="open-organization-approvers" data-org-id="${organizationId}">
                <div class="org-contract-cell">
                    <span class="org-contract-count">${activeRoutes.length}/${routes.length} فعال</span>
                    <div class="org-contract-preview-list">
                        ${previewRows}
                    </div>
                    ${moreText}
                </div>
            </button>
        `;
    }

    function renderOrganizationsTable() {
        const body = document.getElementById('organizationsTableBody');
        const meta = document.getElementById('organizationsTableMeta');
        const prevBtn = document.getElementById('organizationsPrevPageBtn');
        const nextBtn = document.getElementById('organizationsNextPageBtn');
        const pageButtons = document.getElementById('organizationsPageButtons');
        if (!body) return;
        closeAllOrganizationActionMenus();

        const info = getPagination();

        if (!info.rows.length) {
            body.innerHTML = `<tr><td colspan="${TABLE_COLSPAN}" class="center-text muted" style="padding: 26px;">Ù…ÙˆØ±Ø¯ÛŒ ÛŒØ§ÙØª Ù†Ø´Ø¯</td></tr>`;
        } else {
            body.innerHTML = info.rows.map((item) => {
                const id = Number(item.id || 0);
                const depth = Math.max(0, Number(item.depth || 0));
                const padding = depth * 18;
                const protectedOrg = isProtectedOrganization(item);
                const toggleLabel = item.is_active ? 'ØºÛŒØ±ÙØ¹Ø§Ù„' : 'ÙØ¹Ø§Ù„â€ŒØ³Ø§Ø²ÛŒ';
                const toggleAction = item.is_active ? 'deactivate-organization' : 'restore-organization';
                const toggleDisabled = protectedOrg ? 'disabled' : '';
                const deleteDisabled = protectedOrg ? 'disabled' : '';
                const actionMenuId = `organizationsActionMenu-${id}`;

                return `
                    <tr data-bulk-key="${id}" data-org-id="${id}">
                        <td>${id}</td>
                        <td><code>${esc(item.code || '-')}</code></td>
                        <td>
                            <div class="org-row-name" style="padding-right:${padding}px;">
                                <span>${esc(item.name || '-')}</span>
                            </div>
                        </td>
                        <td>${buildOrganizationProjectsSummary(item)}</td>
                        <td>${buildOrganizationContractsSummary(item)}</td>
                        <td>${buildOrganizationApprovalRoutesSummary(item)}</td>
                        <td>${esc(typeLabel(item.org_type))}</td>
                        <td>${esc(item.parent_name || item.parent_code || '-')}</td>
                        <td>${Number(item.users_count || 0)}</td>
                        <td>${Number(item.children_count || 0)}</td>
                        <td>${statusBadge(Boolean(item.is_active))}</td>
                        <td>
                            <div class="users-kebab">
                                <button
                                    type="button"
                                    class="users-kebab-btn"
                                    data-org-action="toggle-organization-action-menu"
                                    data-org-id="${id}"
                                    aria-label="عملیات"
                                    aria-haspopup="true"
                                    aria-expanded="false"
                                    aria-controls="${actionMenuId}"
                                >
                                    <span class="material-icons-round">more_vert</span>
                                </button>
                                <div class="users-kebab-menu" id="${actionMenuId}" role="menu">
                                    <button type="button" class="users-kebab-item" data-org-action="open-edit-organization-modal" data-org-id="${id}">
                                        <span class="material-icons-round">edit</span>
                                        ویرایش
                                    </button>
                                    <button type="button" class="users-kebab-item" data-org-action="${toggleAction}" data-org-id="${id}" ${toggleDisabled}>
                                        <span class="material-icons-round">${item.is_active ? 'block' : 'check_circle'}</span>
                                        ${toggleLabel}
                                    </button>
                                    <button type="button" class="users-kebab-item danger" data-org-action="hard-delete-organization" data-org-id="${id}" ${deleteDisabled}>
                                        <span class="material-icons-round">delete</span>
                                        حذف دائم
                                    </button>
                                </div>
                            </div>
                        </td>
                    </tr>
                `;
            }).join('');
        }

        if (meta) {
            meta.textContent = `Ù†Ù…Ø§ÛŒØ´ ${info.from}-${info.to} Ø§Ø² ${info.total} Ø³Ø§Ø²Ù…Ø§Ù†`;
        }
        if (prevBtn) prevBtn.disabled = info.page <= 1;
        if (nextBtn) nextBtn.disabled = info.page >= info.totalPages;

        if (pageButtons) {
            const pages = [];
            const maxButtons = 7;
            let start = Math.max(1, info.page - 3);
            let end = Math.min(info.totalPages, start + maxButtons - 1);
            start = Math.max(1, end - maxButtons + 1);

            for (let p = start; p <= end; p += 1) {
                const activeClass = p === info.page ? ' active' : '';
                pages.push(
                    `<button type="button" class="users-page-btn${activeClass}" data-org-action="goto-organizations-page" data-page="${p}">${p}</button>`
                );
            }
            pageButtons.innerHTML = pages.join('');
        }
    }

    function setLoadingRow(message = 'Ø¯Ø± Ø­Ø§Ù„ Ø¨Ø§Ø±Ú¯Ø°Ø§Ø±ÛŒ...') {
        const body = document.getElementById('organizationsTableBody');
        if (!body) return;
        closeAllOrganizationActionMenus();
        body.innerHTML = `<tr><td colspan="${TABLE_COLSPAN}" class="center-text muted" style="padding: 26px;">${esc(message)}</td></tr>`;
    }

    async function loadOrganizationCatalog(force = false) {
        if (state.catalogItems.length && !force) return;
        const payload = await listOrganizations({ includeInactive: true, tree: true });
        state.catalogItems = Array.isArray(payload && payload.items) ? payload.items : [];
    }

    async function loadOrganizations(force = false) {
        if (state.loading && state.abortController && typeof state.abortController.abort === 'function') {
            state.abortController.abort();
        }
        if (state.initialized && !force) {
            renderOrganizationsTable();
            return;
        }
        if (state.abortController && typeof state.abortController.abort === 'function') {
            state.abortController.abort();
        }
        const canAbort = typeof window.AbortController === 'function';
        const controller = canAbort ? new window.AbortController() : null;
        state.abortController = controller;
        state.loading = true;
        setLoadingRow('Ø¯Ø± Ø­Ø§Ù„ Ø¨Ø§Ø±Ú¯Ø°Ø§Ø±ÛŒ Ø³Ø§Ø²Ù…Ø§Ù†â€ŒÙ‡Ø§...');
        try {
            setLoadingRow('در حال بارگذاری سازمان‌ها...');
            await loadOrganizationCatalog(force);
            const payload = await listOrganizations({
                includeInactive: true,
                page: Number(state.page || 1),
                pageSize: Number(state.pageSize || DEFAULT_PAGE_SIZE),
                search: norm(state.search),
                orgType: norm(state.orgType),
                status: norm(state.status),
            }, { signal: controller ? controller.signal : undefined });
            if (state.abortController !== controller) return;
            const pagination = (payload && payload.pagination) || {};
            state.items = Array.isArray(payload && payload.items) ? payload.items : [];
            state.filtered = state.items.slice();
            state.total = Number(pagination.total || payload.count || state.items.length || 0);
            state.page = Number(pagination.page || state.page || 1);
            state.pageSize = Number(pagination.page_size || state.pageSize || DEFAULT_PAGE_SIZE);
            state.totalPages = Math.max(1, Number(pagination.total_pages || 1));
            state.count = Number(pagination.count || state.items.length || 0);
            const bulk = bulkBridge();
            if (bulk && typeof bulk.clearSelection === 'function') {
                bulk.clearSelection('organizationsTable');
            }
            state.initialized = true;
            renderParentOptions();
            renderOrganizationsTable();
        } catch (error) {
            const aborted = !!(error && (error.name === 'AbortError' || String(error.message || '').toLowerCase().includes('aborted')));
            if (aborted && state.abortController !== controller) return;
            setLoadingRow(`Ø®Ø·Ø§ Ø¯Ø± Ø¨Ø§Ø±Ú¯Ø°Ø§Ø±ÛŒ: ${error.message}`);
            notify('error', error.message || 'Ø¨Ø§Ø±Ú¯Ø°Ø§Ø±ÛŒ Ø³Ø§Ø²Ù…Ø§Ù†â€ŒÙ‡Ø§ Ù†Ø§Ù…ÙˆÙÙ‚ Ø¨ÙˆØ¯');
        } finally {
            if (state.abortController === controller) {
                state.abortController = null;
            }
            state.loading = false;
        }
    }

    function resetOrganizationForm() {
        const idInput = document.getElementById('organizationId');
        const codeInput = document.getElementById('organizationCode');
        const nameInput = document.getElementById('organizationName');
        const typeInput = document.getElementById('organizationType');
        const parentInput = document.getElementById('organizationParentId');
        const activeInput = document.getElementById('organizationIsActive');
        const titleEl = document.getElementById('organizationModalTitle');

        if (idInput) idInput.value = '';
        if (codeInput) codeInput.value = '';
        if (nameInput) nameInput.value = '';
        if (typeInput) typeInput.value = 'contractor';
        if (parentInput) parentInput.value = '';
        if (activeInput) activeInput.checked = true;
        if (titleEl) titleEl.textContent = 'Ø§ÛŒØ¬Ø§Ø¯ Ø³Ø§Ø²Ù…Ø§Ù† Ø¬Ø¯ÛŒØ¯';
        renderParentOptions('', '');
        renderOrganizationProjects([]);
        renderContractRows([]);
        renderApprovalRouteRows([]);
        syncApprovalRoutesVisibility();
    }

    function openOrganizationModal() {
        const modal = document.getElementById('organizationModal');
        if (modal) modal.style.display = 'flex';
    }

    function focusOrganizationContractsSection() {
        window.setTimeout(() => {
            const section = document.querySelector('#organizationForm .organization-contracts-section:not(.organization-projects-section)');
            const firstInput = document.querySelector('#organizationContractsList [data-contract-field="contract_number"]');
            if (section && typeof section.scrollIntoView === 'function') {
                section.scrollIntoView({ behavior: 'smooth', block: 'start' });
            }
            if (firstInput && typeof firstInput.focus === 'function') {
                firstInput.focus();
            }
        }, 60);
    }

    function focusOrganizationProjectsSection() {
        window.setTimeout(() => {
            const section = document.querySelector('#organizationForm .organization-projects-section');
            const firstInput = document.querySelector('[data-org-picker-search="projects"]') || document.getElementById('organizationProjectCodes');
            if (section && typeof section.scrollIntoView === 'function') {
                section.scrollIntoView({ behavior: 'smooth', block: 'start' });
            }
            if (firstInput && typeof firstInput.focus === 'function') {
                firstInput.focus();
            }
        }, 60);
    }

    function focusOrganizationApprovalRoutesSection() {
        window.setTimeout(() => {
            const section = document.querySelector('#organizationForm .organization-approval-routes-section');
            const firstInput = document.querySelector('#organizationApprovalRoutesList [data-route-field="approver_org_id"]');
            if (section && typeof section.scrollIntoView === 'function') {
                section.scrollIntoView({ behavior: 'smooth', block: 'start' });
            }
            if (firstInput && typeof firstInput.focus === 'function') {
                firstInput.focus();
            }
        }, 60);
    }

    function closeOrganizationModal() {
        const modal = document.getElementById('organizationModal');
        if (modal) modal.style.display = 'none';
        closeAllOrganizationActionMenus();
    }

    function collectOrganizationPayload() {
        const id = normId(document.getElementById('organizationId')?.value || '');
        const code = normUpper(document.getElementById('organizationCode')?.value || '');
        const name = norm(document.getElementById('organizationName')?.value || '');
        const orgType = norm(document.getElementById('organizationType')?.value || '').toLowerCase();
        const parentId = normId(document.getElementById('organizationParentId')?.value || '');
        const isActive = Boolean(document.getElementById('organizationIsActive')?.checked);
        const projectCodes = collectOrganizationProjectCodes();
        const contracts = collectOrganizationContracts();
        const approvalRoutes = collectOrganizationApprovalRoutes();

        if (!code) throw new Error('Ú©Ø¯ Ø³Ø§Ø²Ù…Ø§Ù† Ø§Ù„Ø²Ø§Ù…ÛŒ Ø§Ø³Øª');
        if (!name) throw new Error('Ù†Ø§Ù… Ø³Ø§Ø²Ù…Ø§Ù† Ø§Ù„Ø²Ø§Ù…ÛŒ Ø§Ø³Øª');
        if (!orgType) throw new Error('Ù†ÙˆØ¹ Ø³Ø§Ø²Ù…Ø§Ù† Ø§Ù„Ø²Ø§Ù…ÛŒ Ø§Ø³Øª');

        return {
            id: id ? Number(id) : null,
            code,
            name,
            org_type: orgType,
            parent_id: parentId ? Number(parentId) : null,
            is_active: isActive,
            project_codes: projectCodes,
            contracts,
            approval_routes: approvalRoutes,
        };
    }

    async function saveOrganization() {
        try {
            const payload = collectOrganizationPayload();
            await postOrganizationAction('upsert', payload);
            notify('success', 'Ø³Ø§Ø²Ù…Ø§Ù† Ø°Ø®ÛŒØ±Ù‡ Ø´Ø¯');
            closeOrganizationModal();
            state.page = 1;
            await loadOrganizations(true);
        } catch (error) {
            notify('error', error.message || 'Ø°Ø®ÛŒØ±Ù‡ Ø³Ø§Ø²Ù…Ø§Ù† Ù†Ø§Ù…ÙˆÙÙ‚ Ø¨ÙˆØ¯');
        }
    }

    async function deactivateOrganization(id) {
        const row = getOrganizationById(id);
        if (!row) return;
        if (!confirm(`Ø³Ø§Ø²Ù…Ø§Ù† "${row.name || row.code}" ØºÛŒØ±ÙØ¹Ø§Ù„ Ø´ÙˆØ¯ØŸ`)) return;
        try {
            await postOrganizationAction('delete', { id: Number(row.id), hard_delete: false });
            notify('success', 'Ø³Ø§Ø²Ù…Ø§Ù† ØºÛŒØ±ÙØ¹Ø§Ù„ Ø´Ø¯');
            await loadOrganizations(true);
        } catch (error) {
            notify('error', error.message || 'ØºÛŒØ±ÙØ¹Ø§Ù„â€ŒØ³Ø§Ø²ÛŒ Ø³Ø§Ø²Ù…Ø§Ù† Ù†Ø§Ù…ÙˆÙÙ‚ Ø¨ÙˆØ¯');
        }
    }

    async function restoreOrganization(id) {
        const row = getOrganizationById(id);
        if (!row) return;
        try {
            await postOrganizationAction('upsert', {
                id: Number(row.id),
                code: normUpper(row.code),
                name: row.name,
                org_type: norm(row.org_type).toLowerCase(),
                parent_id: row.parent_id == null ? null : Number(row.parent_id),
                is_active: true,
                contracts: cloneContractsForRequest(row.contracts),
            });
            notify('success', 'Ø³Ø§Ø²Ù…Ø§Ù† ÙØ¹Ø§Ù„ Ø´Ø¯');
            await loadOrganizations(true);
        } catch (error) {
            notify('error', error.message || 'ÙØ¹Ø§Ù„â€ŒØ³Ø§Ø²ÛŒ Ø³Ø§Ø²Ù…Ø§Ù† Ù†Ø§Ù…ÙˆÙÙ‚ Ø¨ÙˆØ¯');
        }
    }

    async function hardDeleteOrganization(id) {
        const row = getOrganizationById(id);
        if (!row) return;
        if (!confirm(`Ø­Ø°Ù Ø¯Ø§Ø¦Ù… Ø³Ø§Ø²Ù…Ø§Ù† "${row.name || row.code}" Ø§Ù†Ø¬Ø§Ù… Ø´ÙˆØ¯ØŸ Ø§ÛŒÙ† Ø¹Ù…Ù„ÛŒØ§Øª ØºÛŒØ±Ù‚Ø§Ø¨Ù„ Ø¨Ø§Ø²Ú¯Ø´Øª Ø§Ø³Øª.`)) return;
        try {
            await postOrganizationAction('delete', { id: Number(row.id), hard_delete: true });
            notify('success', 'Ø³Ø§Ø²Ù…Ø§Ù† Ø­Ø°Ù Ø´Ø¯');
            await loadOrganizations(true);
        } catch (error) {
            notify('error', error.message || 'Ø­Ø°Ù Ø¯Ø§Ø¦Ù… Ø³Ø§Ø²Ù…Ø§Ù† Ù†Ø§Ù…ÙˆÙÙ‚ Ø¨ÙˆØ¯');
        }
    }

    async function openCreateOrganizationModal() {
        try {
            await Promise.all([ensureProjectsLoaded(false), ensureBlocksLoaded(false)]);
        } catch (error) {
            console.warn('Organization contract catalogs unavailable in create modal:', error);
        }
        resetOrganizationForm();
        openOrganizationModal();
    }

    async function openEditOrganizationModal(id, options = {}) {
        const row = getOrganizationById(id);
        if (!row) {
            notify('error', 'Ø³Ø§Ø²Ù…Ø§Ù† Ø§Ù†ØªØ®Ø§Ø¨ Ø´Ø¯Ù‡ ÛŒØ§ÙØª Ù†Ø´Ø¯');
            return;
        }
        try {
            await Promise.all([ensureProjectsLoaded(false), ensureBlocksLoaded(false)]);
        } catch (error) {
            console.warn('Organization contract catalogs unavailable in edit modal:', error);
        }
        const idInput = document.getElementById('organizationId');
        const codeInput = document.getElementById('organizationCode');
        const nameInput = document.getElementById('organizationName');
        const typeInput = document.getElementById('organizationType');
        const activeInput = document.getElementById('organizationIsActive');
        const titleEl = document.getElementById('organizationModalTitle');

        if (idInput) idInput.value = String(row.id || '');
        if (codeInput) codeInput.value = row.code || '';
        if (nameInput) nameInput.value = row.name || '';
        if (typeInput) typeInput.value = norm(row.org_type).toLowerCase() || 'contractor';
        if (activeInput) activeInput.checked = Boolean(row.is_active);
        if (titleEl) titleEl.textContent = `ÙˆÛŒØ±Ø§ÛŒØ´ Ø³Ø§Ø²Ù…Ø§Ù† ${row.code || ''}`;
        renderParentOptions(normId(row.parent_id), normId(row.id));
        renderOrganizationProjects(Array.isArray(row.project_codes) ? row.project_codes : []);
        renderContractRows(Array.isArray(row.contracts) ? row.contracts : []);
        renderApprovalRouteRows(Array.isArray(row.approval_routes) ? row.approval_routes : []);
        syncApprovalRoutesVisibility();
        openOrganizationModal();
        if (options && options.focusProjects) {
            focusOrganizationProjectsSection();
        }
        if (options && options.focusContracts) {
            focusOrganizationContractsSection();
        }
        if (options && options.focusApprovers) {
            focusOrganizationApprovalRoutesSection();
        }
    }

    function bindEvents() {
        if (state.bound) return;
        state.bound = true;
        registerOrganizationsBulkActions();

        const root = document.getElementById('settingsOrganizationsTabRoot');
        const searchInput = document.getElementById('organizationsSearchInput');
        const typeFilter = document.getElementById('organizationsTypeFilter');
        const statusFilter = document.getElementById('organizationsStatusFilter');
        const pageSize = document.getElementById('organizationsPageSize');
        const modal = document.getElementById('organizationModal');

        if (searchInput) {
            searchInput.addEventListener('input', (event) => {
                if (state.searchTimer) window.clearTimeout(state.searchTimer);
                const value = event && event.target ? event.target.value : '';
                state.searchTimer = window.setTimeout(() => {
                    state.search = value || '';
                    state.page = 1;
                    loadOrganizations(true);
                    state.searchTimer = null;
                }, SEARCH_DEBOUNCE_MS);
            });
        }

        if (typeFilter) {
            typeFilter.addEventListener('change', (event) => {
                state.orgType = event && event.target ? event.target.value : '';
                state.page = 1;
                loadOrganizations(true);
            });
        }

        if (statusFilter) {
            statusFilter.addEventListener('change', (event) => {
                state.status = event && event.target ? event.target.value : '';
                state.page = 1;
                loadOrganizations(true);
            });
        }

        if (pageSize) {
            pageSize.addEventListener('change', (event) => {
                const value = Number(event && event.target ? event.target.value : DEFAULT_PAGE_SIZE);
                state.pageSize = Number.isFinite(value) && value > 0 ? value : DEFAULT_PAGE_SIZE;
                state.page = 1;
                loadOrganizations(true);
            });
        }

        if (modal) {
            modal.addEventListener('click', (event) => {
                if (event.target === modal) {
                    closeOrganizationModal();
                }
            });
        }

        document.addEventListener('click', (event) => {
            const target = event && event.target;
            const insideKebab = Boolean(target && target.closest && target.closest('.users-kebab') && root && root.contains(target.closest('.users-kebab')));
            if (!insideKebab) {
                closeAllOrganizationActionMenus();
            }

            const actionEl = event && event.target && event.target.closest
                ? event.target.closest('[data-org-action]')
                : null;
            if (!actionEl) return;

            if (root && !root.contains(actionEl) && !(modal && modal.contains(actionEl))) return;

            const action = String(actionEl.dataset.orgAction || '').trim();
            if (!action) return;

            switch (action) {
                case 'refresh-organizations':
                    loadOrganizations(true);
                    break;
                case 'open-create-organization-modal':
                    void openCreateOrganizationModal();
                    break;
                case 'change-organizations-page':
                    changeOrganizationsPage(Number(actionEl.dataset.step || 0));
                    break;
                case 'goto-organizations-page':
                    gotoOrganizationsPage(Number(actionEl.dataset.page || 0));
                    break;
                case 'close-organization-modal':
                    closeOrganizationModal();
                    break;
                case 'save-organization':
                    saveOrganization();
                    break;
                case 'add-contract-row':
                    addContractRow();
                    refreshApprovalRouteContractOptions();
                    break;
                case 'remove-contract-row':
                    removeContractRow(actionEl);
                    refreshApprovalRouteContractOptions();
                    break;
                case 'toggle-organization-project': {
                    const code = normUpper(actionEl.dataset.projectCode || '');
                    const selected = selectedProjectCodesFromSelect().includes(code);
                    setOrganizationProjectSelected(code, !selected);
                    break;
                }
                case 'remove-organization-project':
                    setOrganizationProjectSelected(actionEl.dataset.projectCode || '', false);
                    break;
                case 'select-visible-organization-projects':
                    selectVisibleOrganizationProjects();
                    break;
                case 'clear-organization-projects':
                    clearOrganizationProjects();
                    break;
                case 'toggle-contract-block': {
                    const row = actionEl.closest('[data-org-contract-row]');
                    const id = normId(actionEl.dataset.blockId || '');
                    const select = row ? row.querySelector('[data-contract-field="block_ids"]') : null;
                    const selected = selectedValues(select).includes(id);
                    setContractBlockSelected(row, id, !selected);
                    refreshApprovalRouteContractOptions();
                    break;
                }
                case 'remove-contract-block':
                    setContractBlockSelected(actionEl.closest('[data-org-contract-row]'), actionEl.dataset.blockId || '', false);
                    refreshApprovalRouteContractOptions();
                    break;
                case 'select-visible-contract-blocks':
                    selectVisibleContractBlocks(actionEl.closest('[data-org-contract-row]'));
                    refreshApprovalRouteContractOptions();
                    break;
                case 'clear-contract-blocks':
                    clearContractBlocks(actionEl.closest('[data-org-contract-row]'));
                    refreshApprovalRouteContractOptions();
                    break;
                case 'add-approval-route-row':
                    addApprovalRouteRow();
                    break;
                case 'remove-approval-route-row':
                    removeApprovalRouteRow(actionEl);
                    break;
                case 'toggle-organization-action-menu':
                    toggleOrganizationActionMenu(event, actionEl.dataset.orgId || 0);
                    break;
                case 'open-edit-organization-modal':
                    closeAllOrganizationActionMenus();
                    void openEditOrganizationModal(Number(actionEl.dataset.orgId || 0));
                    break;
                case 'open-organization-contracts':
                    closeAllOrganizationActionMenus();
                    void openEditOrganizationModal(Number(actionEl.dataset.orgId || 0), { focusContracts: true });
                    break;
                case 'open-organization-projects':
                    closeAllOrganizationActionMenus();
                    void openEditOrganizationModal(Number(actionEl.dataset.orgId || 0), { focusProjects: true });
                    break;
                case 'open-organization-approvers':
                    closeAllOrganizationActionMenus();
                    void openEditOrganizationModal(Number(actionEl.dataset.orgId || 0), { focusApprovers: true });
                    break;
                case 'deactivate-organization':
                    closeAllOrganizationActionMenus();
                    deactivateOrganization(Number(actionEl.dataset.orgId || 0));
                    break;
                case 'restore-organization':
                    closeAllOrganizationActionMenus();
                    restoreOrganization(Number(actionEl.dataset.orgId || 0));
                    break;
                case 'hard-delete-organization':
                    closeAllOrganizationActionMenus();
                    hardDeleteOrganization(Number(actionEl.dataset.orgId || 0));
                    break;
                default:
                    break;
            }
        });

        document.addEventListener('change', (event) => {
            const target = event && event.target;
            if (!target || !target.closest) return;
            const form = document.getElementById('organizationForm');
            if (!form || !form.contains(target)) return;
            if (target.id === 'organizationType') {
                syncApprovalRoutesVisibility();
                return;
            }
            if (target.id === 'organizationProjectCodes') {
                renderOrganizationProjectPicker();
                return;
            }
            if (target.matches && target.matches('[data-contract-field="project_code"]')) {
                syncContractBlockOptions(target.closest('[data-org-contract-row]'), false);
                refreshApprovalRouteContractOptions();
                return;
            }
            if (target.closest('#organizationContractsList')) {
                if (target.matches && target.matches('[data-contract-field="block_ids"]')) {
                    renderContractBlockPicker(target.closest('[data-org-contract-row]'));
                }
                refreshApprovalRouteContractOptions();
            }
        });

        document.addEventListener('input', (event) => {
            const target = event && event.target;
            if (!target || !target.closest) return;
            const form = document.getElementById('organizationForm');
            if (!form || !form.contains(target)) return;
            if (target.matches && target.matches('[data-org-picker-search="projects"]')) {
                renderOrganizationProjectPicker();
                return;
            }
            if (target.matches && target.matches('[data-contract-block-search]')) {
                renderContractBlockPicker(target.closest('[data-org-contract-row]'));
            }
        });

        document.addEventListener('keydown', (event) => {
            if (event && event.key === 'Escape') {
                closeAllOrganizationActionMenus();
            }
        });
    }

    function gotoOrganizationsPage(page) {
        state.page = Math.max(1, Number(page) || 1);
        loadOrganizations(true);
    }

    function changeOrganizationsPage(delta) {
        state.page = Math.max(1, Number(state.page) + Number(delta || 0));
        loadOrganizations(true);
    }

    async function initOrganizationsSettings(force = false) {
        bindEvents();
        await Promise.all([
            loadOrganizations(force),
            ensureProjectsLoaded(false).catch((error) => {
                console.warn('Organization projects unavailable during init:', error);
            }),
            ensureBlocksLoaded(false).catch((error) => {
                console.warn('Organization blocks unavailable during init:', error);
            }),
        ]);
    }

    window.initOrganizationsSettings = initOrganizationsSettings;
    window.openCreateOrganizationModal = openCreateOrganizationModal;
    window.openEditOrganizationModal = openEditOrganizationModal;
    window.closeOrganizationModal = closeOrganizationModal;
    window.saveOrganization = saveOrganization;
    window.deactivateOrganization = deactivateOrganization;
    window.restoreOrganization = restoreOrganization;
    window.hardDeleteOrganization = hardDeleteOrganization;
    window.changeOrganizationsPage = changeOrganizationsPage;
    window.gotoOrganizationsPage = gotoOrganizationsPage;
})();
