// @ts-nocheck
(() => {
    const ENDPOINT = "/api/v1/settings/payment-contract-items";
    const state = {
        bound: false,
        loading: false,
        items: [],
        projects: [],
        organizations: [],
        summary: {},
        pagination: { page: 1, page_size: 100, total: 0, pages: 1 },
        searchTimer: null,
        filters: {
            project_code: "",
            organization_id: "",
            organization_contract_id: "",
            status: "",
            search: "",
        },
        editing: null,
        pms: {
            openFor: null,
            loading: false,
            payload: null,
            selected: new Set(),
        },
    };

    function root() {
        return document.getElementById("contractsPaymentBoqRoot")
            || document.getElementById("consultantPaymentBoqRoot");
    }

    function esc(value) {
        return String(value == null ? "" : value)
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;")
            .replace(/'/g, "&#39;");
    }

    function norm(value) {
        return String(value == null ? "" : value).trim();
    }

    function upper(value) {
        return norm(value).toUpperCase();
    }

    function asArray(value) {
        return Array.isArray(value) ? value : [];
    }

    function formatNumber(value, digits = 2) {
        if (value === null || value === undefined || value === "") return "-";
        const number = Number(value);
        if (!Number.isFinite(number)) return norm(value) || "-";
        return number.toLocaleString("fa-IR", {
            maximumFractionDigits: digits,
            minimumFractionDigits: 0,
        });
    }

    function activeFilterCount() {
        return Object.values(state.filters || {}).filter((value) => norm(value)).length;
    }

    function selectedProjectLabel() {
        const selected = upper(state.filters.project_code || "");
        if (!selected) return "همه پروژه‌ها";
        const row = asArray(state.projects).find((item) => upper(item.code || "") === selected);
        return row?.name || selected;
    }

    function hasImportScope() {
        return Boolean(
            norm(state.filters.project_code)
            && Number(state.filters.organization_id || 0) > 0
            && Number(state.filters.organization_contract_id || 0) > 0
        );
    }

    function importScopeMessage() {
        return "برای ورود Excel ابتدا پروژه، سازمان و قرارداد را انتخاب کنید.";
    }

    function scheduleLoad(delay = 350) {
        if (state.searchTimer) window.clearTimeout(state.searchTimer);
        state.searchTimer = window.setTimeout(() => {
            state.searchTimer = null;
            state.pagination.page = 1;
            void load(true);
        }, delay);
    }

    function notify(type, message) {
        if (typeof window.showToast === "function") {
            window.showToast(message, type === "error" ? "error" : type === "warning" ? "warning" : "success");
            return;
        }
        if (type === "error") console.error(message);
        else console.log(message);
    }

    async function request(url, options = {}) {
        const requester = typeof window.fetchWithAuth === "function" ? window.fetchWithAuth : window.fetch.bind(window);
        const headers = new Headers(options.headers || {});
        if (options.body && !(options.body instanceof FormData) && !headers.has("Content-Type")) {
            headers.set("Content-Type", "application/json");
        }
        const response = await requester(url, { ...options, headers });
        if (!response.ok) {
            let message = `Request failed (${response.status})`;
            try {
                const payload = await response.clone().json();
                const detail = payload.detail;
                message = typeof detail === "string" ? detail : detail?.message || payload.message || message;
            } catch (_) {}
            throw new Error(message);
        }
        if (response.status === 204) return {};
        return response.json();
    }

    function filenameFromDisposition(headerValue, fallback) {
        const raw = String(headerValue || "");
        const utf8 = raw.match(/filename\*=UTF-8''([^;]+)/i);
        if (utf8) {
            try {
                return decodeURIComponent(utf8[1] || "") || fallback;
            } catch (_) {
                return utf8[1] || fallback;
            }
        }
        const normal = raw.match(/filename="?([^";]+)"?/i);
        return normal?.[1] || fallback;
    }

    async function downloadFile(url, fallbackName, successMessage) {
        const requester = typeof window.fetchWithAuth === "function" ? window.fetchWithAuth : window.fetch.bind(window);
        const response = await requester(url);
        if (!response.ok) {
            let message = `دانلود ناموفق بود (${response.status}).`;
            try {
                const payload = await response.clone().json();
                const detail = payload.detail;
                message = typeof detail === "string" ? detail : detail?.message || payload.message || message;
            } catch (_) {}
            throw new Error(message);
        }
        const blob = await response.blob();
        const objectUrl = URL.createObjectURL(blob);
        const link = document.createElement("a");
        link.href = objectUrl;
        link.download = filenameFromDisposition(response.headers.get("Content-Disposition"), fallbackName);
        document.body.appendChild(link);
        link.click();
        link.remove();
        window.setTimeout(() => URL.revokeObjectURL(objectUrl), 5000);
        if (successMessage) notify("success", successMessage);
    }

    function toQuery(params) {
        const search = new URLSearchParams();
        Object.entries(params || {}).forEach(([key, raw]) => {
            const value = norm(raw);
            if (value) search.set(key, value);
        });
        const text = search.toString();
        return text ? `?${text}` : "";
    }

    function canUpdate() {
        if (window.authManager?.user?.is_system_admin === true) return true;
        if (typeof window.hasCapability === "function") return Boolean(window.hasCapability("settings:update"));
        return true;
    }

    function organizations() {
        return asArray(state.organizations);
    }

    function contractsForOrganization(organizationId) {
        const id = Number(organizationId || 0);
        if (id <= 0) return organizations().flatMap((org) => asArray(org.contracts).map((contract) => ({ ...contract, organization_name: org.name })));
        const org = organizations().find((item) => Number(item.id || 0) === id);
        return asArray(org?.contracts).map((contract) => ({ ...contract, organization_name: org?.name }));
    }

    function renderProjectOptions(current = "") {
        const selected = upper(current);
        return [`<option value="">همه پروژه‌ها</option>`]
            .concat(asArray(state.projects).map((row) => {
                const code = upper(row.code || "");
                if (!code) return "";
                return `<option value="${esc(code)}"${selected === code ? " selected" : ""}>${esc(row.name || code)}</option>`;
            }))
            .join("");
    }

    function renderOrganizationOptions(current = "") {
        const selected = String(current || "");
        return [`<option value="">همه سازمان‌ها</option>`]
            .concat(organizations().map((row) => {
                const id = Number(row.id || 0);
                if (id <= 0) return "";
                return `<option value="${id}"${selected === String(id) ? " selected" : ""}>${esc(row.name || id)}</option>`;
            }))
            .join("");
    }

    function contractLabel(row) {
        return [row.contract_number, row.subject].map((value) => norm(value)).filter(Boolean).join(" - ");
    }

    function renderContractOptions(organizationId = "", current = "") {
        const selected = String(current || "");
        return [`<option value="">همه قراردادها</option>`]
            .concat(contractsForOrganization(organizationId).map((row) => {
                const id = Number(row.id || 0);
                if (id <= 0) return "";
                return `<option value="${id}"${selected === String(id) ? " selected" : ""}>${esc(contractLabel(row) || id)}</option>`;
            }))
            .join("");
    }

    function statusPill(isActive) {
        return `<span class="payment-boq-status is-${isActive ? "active" : "inactive"}">${isActive ? "فعال" : "غیرفعال"}</span>`;
    }

    function pmsRuleKey(templateId, stepCode) {
        return `${Number(templateId || 0)}::${upper(stepCode)}`;
    }

    function pmsSummary(row) {
        const count = Number(row.pms_rule_count || 0);
        const codes = asArray(row.pms_template_codes).filter(Boolean);
        if (count <= 0) return `<span class="payment-boq-pms-pill is-empty">بدون PMS</span>`;
        return `
            <span class="payment-boq-pms-pill">${esc(formatNumber(count, 0))} Rule</span>
            ${codes.length ? `<small class="payment-boq-pms-codes">${esc(codes.join("، "))}</small>` : ""}
        `;
    }

    function rowDataset(row) {
        return `
            data-id="${Number(row.id || 0)}"
            data-project-code="${esc(row.project_code || "")}"
            data-organization-id="${Number(row.organization_id || 0) || ""}"
            data-organization-contract-id="${Number(row.organization_contract_id || 0) || ""}"
            data-item-code="${esc(row.item_code || "")}"
            data-title="${esc(row.title || "")}"
            data-description="${esc(row.description || "")}"
            data-unit="${esc(row.unit || "")}"
            data-contract-quantity="${esc(row.contract_quantity ?? "")}"
            data-unit-rate="${esc(row.unit_rate ?? "")}"
            data-sort-order="${Number(row.sort_order || 0)}"
            data-is-active="${row.is_active === false ? "0" : "1"}"
        `;
    }

    function renderRows() {
        const rows = asArray(state.items);
        if (!rows.length) {
            return `
                <tr>
                    <td colspan="11" class="payment-boq-empty">
                        <span class="material-icons-round">request_quote</span>
                        <strong>آیتم BOQ ثبت نشده است.</strong>
                        <small>برای شروع، یک آیتم اضافه کنید یا فایل Excel را وارد کنید.</small>
                    </td>
                </tr>
            `;
        }
        return rows.map((row) => `
            <tr class="${row.is_active === false ? "is-inactive" : ""}">
                <td class="payment-boq-main-cell">
                    <span class="payment-boq-code">${esc(row.item_code || "-")}</span>
                    <strong>${esc(row.title || "-")}</strong>
                    ${row.description ? `<small>${esc(row.description)}</small>` : ""}
                </td>
                <td><strong>${esc(row.project_code || "-")}</strong></td>
                <td class="payment-boq-contract-cell">
                    <span>${esc(row.organization_name || "-")}</span>
                    <small>${esc([row.contract_number, row.contract_subject].map((value) => norm(value)).filter(Boolean).join(" - ") || "بدون قرارداد")}</small>
                </td>
                <td><span class="payment-boq-unit-pill">${esc(row.unit || "-")}</span></td>
                <td class="payment-boq-number">${esc(formatNumber(row.contract_quantity))}</td>
                <td class="payment-boq-number">${esc(formatNumber(row.unit_rate))}</td>
                <td><span class="payment-boq-count-pill">${esc(formatNumber(row.activity_count ?? 0, 0))}</span></td>
                <td class="payment-boq-pms-cell">${pmsSummary(row)}</td>
                <td>${statusPill(row.is_active !== false)}</td>
                <td class="payment-boq-number">${esc(formatNumber(row.sort_order ?? 0, 0))}</td>
                <td class="payment-boq-actions-cell">
                    ${canUpdate() ? `
                        <button type="button" class="btn-archive-icon" data-boq-action="pms" data-id="${Number(row.id || 0)}" data-title="${esc(row.title || row.item_code || "")}" title="PMS پرداخت">
                            <span class="material-icons-round">account_tree</span>
                        </button>
                        <button type="button" class="btn-archive-icon" data-boq-action="edit" ${rowDataset(row)} title="ویرایش">
                            <span class="material-icons-round">edit</span>
                        </button>
                        <button type="button" class="btn-archive-icon" data-boq-action="delete" data-id="${Number(row.id || 0)}" data-title="${esc(row.title || row.item_code || "")}" title="غیرفعال‌سازی">
                            <span class="material-icons-round">visibility_off</span>
                        </button>
                    ` : `<span class="muted">فقط مشاهده</span>`}
                </td>
            </tr>
        `).join("");
    }

    function renderPagination() {
        const pagination = state.pagination || {};
        const total = Number(pagination.total || 0);
        const page = Math.max(1, Number(pagination.page || 1));
        const pages = Math.max(1, Number(pagination.pages || 1));
        const pageSize = Math.max(1, Number(pagination.page_size || 100));
        if (total <= pageSize && pages <= 1) return "";
        const start = total ? ((page - 1) * pageSize) + 1 : 0;
        const end = Math.min(total, page * pageSize);
        return `
            <div class="payment-boq-pagination">
                <span>نمایش ${esc(formatNumber(start, 0))} تا ${esc(formatNumber(end, 0))} از ${esc(formatNumber(total, 0))}</span>
                <div>
                    <button type="button" class="btn btn-secondary" data-boq-action="prev-page" ${page <= 1 ? "disabled" : ""}>قبلی</button>
                    <span class="payment-boq-page-label">صفحه ${esc(formatNumber(page, 0))} / ${esc(formatNumber(pages, 0))}</span>
                    <button type="button" class="btn btn-secondary" data-boq-action="next-page" ${page >= pages ? "disabled" : ""}>بعدی</button>
                </div>
            </div>
        `;
    }

    function renderPmsDrawer() {
        const pms = state.pms || {};
        if (!pms.openFor) return "";
        const payload = pms.payload || {};
        const templates = asArray(payload.templates);
        const selected = pms.selected instanceof Set ? pms.selected : new Set();
        const disabled = canUpdate() ? "" : " disabled";
        const body = pms.loading
            ? `<div class="payment-boq-empty"><strong>در حال دریافت PMS...</strong></div>`
            : templates.length
              ? templates.map((template) => `
                    <section class="payment-boq-pms-template">
                        <div class="payment-boq-pms-template-head">
                            <strong>${esc(template.pms_template_code || "-")}</strong>
                            <span>${esc(template.pms_template_title || "")}</span>
                            <small>${esc(formatNumber(asArray(template.activities).length, 0))} فعالیت</small>
                        </div>
                        <div class="payment-boq-pms-step-grid">
                            ${asArray(template.steps).map((step) => {
                                const key = pmsRuleKey(template.pms_template_id, step.step_code);
                                const checked = selected.has(key) ? " checked" : "";
                                return `
                                    <label class="payment-boq-pms-step">
                                        <input type="checkbox" data-boq-pms-rule="${esc(key)}" data-template-id="${Number(template.pms_template_id || 0)}" data-step-code="${esc(step.step_code || "")}"${checked}${disabled}>
                                        <span>
                                            <b>${esc(step.step_code || "-")}</b>
                                            <small>${esc(step.step_title || "")}</small>
                                        </span>
                                    </label>
                                `;
                            }).join("")}
                        </div>
                    </section>
                `).join("")
              : `<div class="payment-boq-empty"><strong>برای این BOQ فعالیت PMSدار متصل نشده است.</strong><small>ابتدا فعالیت‌های کاتالوگ را به این BOQ و PMS متصل کنید.</small></div>`;
        return `
            <div class="contractor-settings-drawer payment-boq-pms-drawer" data-boq-pms-drawer>
                <div class="contractor-settings-drawer-backdrop" data-boq-action="close-pms"></div>
                <section class="contractor-settings-drawer-panel" role="dialog" aria-modal="true">
                    <div class="contractor-settings-drawer-header">
                        <div>
                            <h3>PMS پرداخت BOQ</h3>
                            <p>${esc(pms.title || "انتخاب مرحله‌های بازکننده پرداخت")}</p>
                        </div>
                        <button type="button" class="btn-archive-icon" data-boq-action="close-pms" title="بستن"><span class="material-icons-round">close</span></button>
                    </div>
                    <div class="contractor-settings-drawer-body">
                        <div class="payment-boq-pms-note">PMS فقط مرحله پرداخت را باز می‌کند و هیچ درصد یا وزنی در مبلغ اعمال نمی‌شود.</div>
                        ${body}
                    </div>
                    <div class="contractor-settings-drawer-footer">
                        <button type="button" class="btn btn-secondary" data-boq-action="close-pms">لغو</button>
                        ${canUpdate() ? `<button type="button" class="btn btn-primary" data-boq-action="save-pms" ${pms.loading ? "disabled" : ""}>ذخیره PMS</button>` : ""}
                    </div>
                </section>
            </div>
        `;
    }

    function renderEditor() {
        if (!state.editing) return "";
        const row = state.editing || {};
        const disabled = canUpdate() ? "" : " disabled";
        return `
            <div class="contractor-settings-drawer" data-boq-drawer>
                <div class="contractor-settings-drawer-backdrop" data-boq-action="close"></div>
                <section class="contractor-settings-drawer-panel" data-boq-form role="dialog" aria-modal="true">
                    <div class="contractor-settings-drawer-header">
                        <div>
                            <h3>${Number(row.id || 0) > 0 ? "ویرایش آیتم BOQ" : "افزودن آیتم BOQ"}</h3>
                            <p>آیتم‌های BOQ برای کارکرد و صورت‌وضعیت قرارداد استفاده می‌شوند.</p>
                        </div>
                        <button type="button" class="btn-archive-icon" data-boq-action="close" title="بستن"><span class="material-icons-round">close</span></button>
                    </div>
                    <div class="contractor-settings-drawer-body">
                        <input type="hidden" data-boq-field="id" value="${esc(row.id || "")}">
                        <div class="module-crud-form-grid">
                            <div class="module-crud-form-field"><label>پروژه</label><select class="module-crud-select" data-boq-field="project_code"${disabled}>${renderProjectOptions(row.project_code || state.filters.project_code || "")}</select></div>
                            <div class="module-crud-form-field"><label>سازمان</label><select class="module-crud-select" data-boq-field="organization_id"${disabled}>${renderOrganizationOptions(row.organization_id || state.filters.organization_id || "")}</select></div>
                            <div class="module-crud-form-field"><label>قرارداد</label><select class="module-crud-select" data-boq-field="organization_contract_id"${disabled}>${renderContractOptions(row.organization_id || state.filters.organization_id || "", row.organization_contract_id || state.filters.organization_contract_id || "")}</select></div>
                            <div class="module-crud-form-field"><label>کد آیتم</label><input class="module-crud-input" data-boq-field="item_code" value="${esc(row.item_code || "")}"${disabled}></div>
                            <div class="module-crud-form-field"><label>شرح آیتم</label><input class="module-crud-input" data-boq-field="title" value="${esc(row.title || "")}"${disabled}></div>
                            <div class="module-crud-form-field"><label>واحد</label><input class="module-crud-input" data-boq-field="unit" value="${esc(row.unit || "")}"${disabled}></div>
                            <div class="module-crud-form-field"><label>مقدار پیمان</label><input class="module-crud-input" type="number" min="0" step="0.01" data-boq-field="contract_quantity" value="${esc(row.contract_quantity ?? "")}"${disabled}></div>
                            <div class="module-crud-form-field"><label>نرخ واحد</label><input class="module-crud-input" type="number" min="0" step="0.01" data-boq-field="unit_rate" value="${esc(row.unit_rate ?? "")}"${disabled}></div>
                            <div class="module-crud-form-field"><label>ترتیب</label><input class="module-crud-input" type="number" min="0" step="1" data-boq-field="sort_order" value="${esc(row.sort_order ?? 0)}"${disabled}></div>
                            <div class="module-crud-form-field contractor-settings-checkbox-field"><label class="contractor-settings-checkbox-wrap"><input type="checkbox" data-boq-field="is_active" ${row.is_active === false ? "" : "checked"}${disabled}><span>فعال باشد</span></label></div>
                            <div class="module-crud-form-field module-crud-form-field-wide"><label>توضیحات</label><textarea class="module-crud-textarea" data-boq-field="description"${disabled}>${esc(row.description || "")}</textarea></div>
                        </div>
                    </div>
                    <div class="contractor-settings-drawer-footer">
                        <button type="button" class="btn btn-secondary" data-boq-action="close">لغو</button>
                        ${canUpdate() ? `<button type="button" class="btn btn-primary" data-boq-action="save">ذخیره</button>` : ""}
                    </div>
                </section>
            </div>
        `;
    }

    function render() {
        const el = root();
        if (!(el instanceof HTMLElement)) return;
        const summary = state.summary || {};
        const pagination = state.pagination || {};
        const canImport = hasImportScope();
        const filterCount = activeFilterCount();
        const hasSelectedProject = Boolean(upper(state.filters.project_code));
        el.innerHTML = `
            <section class="module-card module-card-flat payment-boq-shell" data-payment-boq-shell>
                <div class="payment-boq-header">
                    <div>
                        <h3 class="module-title"><span class="material-icons-round">request_quote</span> BOQ صورت‌وضعیت</h3>
                        <p class="module-subtitle">تعریف آیتم‌های قابل پرداخت و نرخ‌های قرارداد برای کارکرد و صورت‌وضعیت.</p>
                        <div class="payment-boq-header-meta">
                            <span>${esc(selectedProjectLabel())}</span>
                            <span>${esc(formatNumber(pagination.total ?? summary.total ?? 0, 0))} ردیف</span>
                            ${filterCount ? `<span>${esc(formatNumber(filterCount, 0))} فیلتر فعال</span>` : ""}
                        </div>
                    </div>
                    <div class="payment-boq-actions">
                        ${canUpdate() ? `<button type="button" class="btn btn-primary" data-boq-action="new"><span class="material-icons-round">add</span> افزودن آیتم</button>` : ""}
                        <button type="button" class="btn btn-secondary" data-boq-action="template"><span class="material-icons-round">download</span> قالب Excel</button>
                        <button type="button" class="btn btn-secondary" data-boq-action="export"><span class="material-icons-round">ios_share</span> خروجی Excel</button>
                        ${canUpdate() ? `
                            <button type="button" class="btn btn-secondary payment-boq-file-btn ${canImport ? "" : "is-disabled"}" data-boq-action="import-file" title="${canImport ? "ورود اطلاعات از Excel" : esc(importScopeMessage())}">
                                <span class="material-icons-round">upload_file</span> ورود Excel
                            </button>
                            <input type="file" accept=".xlsx" data-boq-import-file hidden>
                        ` : ""}
                    </div>
                </div>
                <div class="payment-boq-filter-panel">
                    <div class="payment-boq-search-row">
                        <label class="payment-boq-search">
                            <span class="material-icons-round">search</span>
                            <input class="form-control" data-boq-filter="search" value="${esc(state.filters.search)}" placeholder="جستجو در کد، شرح، قرارداد، سازمان یا واحد">
                        </label>
                        <button type="button" class="btn btn-primary" data-boq-action="reload"><span class="material-icons-round">manage_search</span> اجرا</button>
                        <button type="button" class="btn btn-secondary" data-boq-action="reset-filters"><span class="material-icons-round">filter_alt_off</span> پاک کردن</button>
                    </div>
                    <div class="payment-boq-filter-grid">
                        <label><span>پروژه</span><select class="form-control" data-boq-filter="project_code">${renderProjectOptions(state.filters.project_code)}</select></label>
                        <label><span>سازمان</span><select class="form-control" data-boq-filter="organization_id">${renderOrganizationOptions(state.filters.organization_id)}</select></label>
                        <label><span>قرارداد</span><select class="form-control" data-boq-filter="organization_contract_id">${renderContractOptions(state.filters.organization_id, state.filters.organization_contract_id)}</select></label>
                        <label><span>وضعیت</span><select class="form-control" data-boq-filter="status">
                            <option value=""${!state.filters.status ? " selected" : ""}>همه وضعیت‌ها</option>
                            <option value="active"${state.filters.status === "active" ? " selected" : ""}>فعال</option>
                            <option value="inactive"${state.filters.status === "inactive" ? " selected" : ""}>غیرفعال</option>
                        </select></label>
                        <label><span>تعداد نمایش</span><select class="form-control" data-boq-page-size>
                            ${[25, 50, 100, 200, 500].map((size) => `<option value="${size}"${Number(state.pagination.page_size || 100) === size ? " selected" : ""}>${esc(formatNumber(size, 0))}</option>`).join("")}
                        </select></label>
                    </div>
                </div>
                <div class="payment-boq-summary-grid">
                    <div class="payment-boq-summary-item"><span>کل آیتم‌ها</span><strong>${esc(formatNumber(summary.total ?? 0, 0))}</strong></div>
                    <div class="payment-boq-summary-item"><span>فعال</span><strong>${esc(formatNumber(summary.active ?? 0, 0))}</strong></div>
                    <div class="payment-boq-summary-item"><span>غیرفعال</span><strong>${esc(formatNumber(summary.inactive ?? 0, 0))}</strong></div>
                    <div class="payment-boq-summary-item"><span>نمایش فعلی</span><strong>${esc(formatNumber(asArray(state.items).length, 0))}</strong></div>
                    ${hasSelectedProject ? `<div class="payment-boq-summary-item is-money"><span>مبلغ کل پیمان</span><strong>${esc(formatNumber(summary.total_contract_amount ?? 0, 0))}</strong></div>` : ""}
                </div>
                <div class="payment-boq-table-toolbar">
                    <div>
                        <strong>فهرست آیتم‌های BOQ</strong>
                        <small>ردیف‌های تعریف‌شده برای اتصال به فعالیت‌های اجرایی</small>
                    </div>
                    ${!canImport ? `<span class="payment-boq-import-hint"><span class="material-icons-round">info</span> ${esc(importScopeMessage())}</span>` : ""}
                </div>
                <div class="table-responsive payment-boq-table-wrap">
                    <table class="edms-table compact payment-boq-table">
                        <thead>
                            <tr>
                                <th>کد / شرح</th><th>پروژه</th><th>سازمان / قرارداد</th><th>واحد</th><th>مقدار پیمان</th><th>نرخ واحد</th><th>فعالیت‌ها</th><th>PMS</th><th>وضعیت</th><th>ترتیب</th><th>عملیات</th>
                            </tr>
                        </thead>
                        <tbody>${renderRows()}</tbody>
                    </table>
                </div>
                ${renderPagination()}
                ${renderEditor()}
                ${renderPmsDrawer()}
            </section>
        `;
    }

    function readForm() {
        const form = root()?.querySelector?.("[data-boq-form]");
        const get = (field) => {
            const input = form?.querySelector?.(`[data-boq-field="${field}"]`);
            if (input instanceof HTMLInputElement && input.type === "checkbox") return input.checked;
            return input && "value" in input ? input.value : "";
        };
        return {
            id: Number(get("id") || 0) || null,
            project_code: upper(get("project_code")),
            organization_id: Number(get("organization_id") || 0) || null,
            organization_contract_id: Number(get("organization_contract_id") || 0) || null,
            item_code: upper(get("item_code")),
            title: norm(get("title")),
            description: norm(get("description")),
            unit: norm(get("unit")),
            contract_quantity: norm(get("contract_quantity")) ? Number(get("contract_quantity")) : null,
            unit_rate: norm(get("unit_rate")) ? Number(get("unit_rate")) : null,
            sort_order: Number(get("sort_order") || 0),
            is_active: Boolean(get("is_active")),
        };
    }

    async function load(force = false) {
        const el = root();
        if (!(el instanceof HTMLElement)) return false;
        if (state.loading && !force) return false;
        state.loading = true;
        el.classList.add("is-loading");
        try {
            const payload = await request(`${ENDPOINT}${toQuery({ ...state.filters, page: state.pagination.page || 1, page_size: state.pagination.page_size || 100 })}`);
            state.items = asArray(payload.items);
            state.projects = asArray(payload.projects);
            state.organizations = asArray(payload.organizations);
            state.summary = payload.summary || {};
            state.pagination = payload.pagination || state.pagination;
            render();
            return true;
        } catch (error) {
            notify("error", error.message || "بارگذاری BOQ ناموفق بود.");
            return false;
        } finally {
            state.loading = false;
            el.classList.remove("is-loading");
        }
    }

    async function save() {
        const payload = readForm();
        if (!payload.project_code || !payload.item_code || !payload.title) {
            notify("error", "پروژه، کد آیتم و شرح الزامی است.");
            return false;
        }
        try {
            await request(`${ENDPOINT}/upsert`, { method: "POST", body: JSON.stringify(payload) });
            notify("success", "آیتم BOQ ذخیره شد.");
            state.editing = null;
            await load(true);
            window.dispatchEvent(new CustomEvent("payment-boq:updated"));
            return true;
        } catch (error) {
            notify("error", error.message || "ذخیره BOQ ناموفق بود.");
            return false;
        }
    }

    async function deleteItem(button) {
        const id = Number(button?.dataset?.id || 0);
        const title = norm(button?.dataset?.title || "");
        if (id <= 0) return false;
        if (!window.confirm(`آیتم «${title || id}» غیرفعال شود؟`)) return false;
        try {
            await request(`${ENDPOINT}/delete`, { method: "POST", body: JSON.stringify({ id }) });
            notify("success", "آیتم BOQ غیرفعال شد.");
            await load(true);
            window.dispatchEvent(new CustomEvent("payment-boq:updated"));
            return true;
        } catch (error) {
            notify("error", error.message || "غیرفعال‌سازی BOQ ناموفق بود.");
            return false;
        }
    }

    async function openPms(button) {
        const id = Number(button?.dataset?.id || 0);
        if (id <= 0) return false;
        state.pms = {
            openFor: id,
            title: norm(button?.dataset?.title || ""),
            loading: true,
            payload: null,
            selected: new Set(),
        };
        render();
        try {
            const payload = await request(`${ENDPOINT}/${id}/pms-options`);
            const selected = new Set();
            asArray(payload.active_rules || payload.rules)
                .filter((rule) => rule?.is_active !== false)
                .forEach((rule) => selected.add(pmsRuleKey(rule.pms_template_id, rule.unlock_step_code)));
            state.pms = {
                ...state.pms,
                loading: false,
                payload,
                selected,
            };
            render();
            return true;
        } catch (error) {
            notify("error", error.message || "دریافت PMS BOQ ناموفق بود.");
            state.pms = { openFor: null, loading: false, payload: null, selected: new Set() };
            render();
            return false;
        }
    }

    async function savePms() {
        const id = Number(state.pms?.openFor || 0);
        if (id <= 0) return false;
        const selected = state.pms?.selected instanceof Set ? state.pms.selected : new Set();
        const rules = Array.from(selected).map((key) => {
            const [templateId, stepCode] = String(key || "").split("::");
            return {
                pms_template_id: Number(templateId || 0),
                unlock_step_code: upper(stepCode || ""),
            };
        }).filter((rule) => rule.pms_template_id > 0 && rule.unlock_step_code);
        try {
            await request(`${ENDPOINT}/${id}/pms-rules`, { method: "POST", body: JSON.stringify({ rules }) });
            notify("success", "Ruleهای PMS ذخیره شد.");
            state.pms = { openFor: null, loading: false, payload: null, selected: new Set() };
            await load(true);
            window.dispatchEvent(new CustomEvent("payment-boq:updated"));
            return true;
        } catch (error) {
            notify("error", error.message || "ذخیره PMS BOQ ناموفق بود.");
            return false;
        }
    }

    async function importFile(input) {
        const file = input?.files?.[0];
        if (!file) return;
        if (!hasImportScope()) {
            notify("error", importScopeMessage());
            input.value = "";
            return;
        }
        const form = new FormData();
        form.append("project_code", state.filters.project_code);
        if (state.filters.organization_id) form.append("organization_id", state.filters.organization_id);
        if (state.filters.organization_contract_id) form.append("organization_contract_id", state.filters.organization_contract_id);
        form.append("file", file);
        try {
            const result = await request(`${ENDPOINT}/import`, { method: "POST", body: form });
            const skipped = Number(result.skipped || 0);
            notify(skipped ? "warning" : "success", `Import انجام شد. جدید: ${result.created || 0}، ویرایش: ${result.updated || 0}${skipped ? `، رد شده: ${skipped}` : ""}`);
            state.items = asArray(result.items);
            state.summary = result.summary || state.summary;
            state.pagination = result.pagination || state.pagination;
            render();
            window.dispatchEvent(new CustomEvent("payment-boq:updated"));
        } catch (error) {
            notify("error", error.message || "Import BOQ ناموفق بود.");
        } finally {
            input.value = "";
        }
    }

    async function downloadTemplate() {
        try {
            await downloadFile(`${ENDPOINT}/template`, "payment_contract_items_template.xlsx", "قالب Excel آماده دانلود شد.");
        } catch (error) {
            notify("error", error.message || "دانلود قالب Excel ناموفق بود.");
        }
    }

    async function downloadExport() {
        try {
            await downloadFile(`${ENDPOINT}/export${toQuery(state.filters)}`, "payment_contract_items.xlsx", "خروجی Excel آماده دانلود شد.");
        } catch (error) {
            notify("error", error.message || "دانلود خروجی Excel ناموفق بود.");
        }
    }

    function bind() {
        if (state.bound) return;
        document.addEventListener("click", (event) => {
            const actionEl = event.target?.closest?.("[data-boq-action]");
            if (!actionEl) return;
            const el = root();
            if (!(el instanceof HTMLElement) || !el.contains(actionEl)) return;
            const action = actionEl.dataset.boqAction || "";
            if (action === "new") {
                state.editing = {
                    project_code: state.filters.project_code,
                    organization_id: state.filters.organization_id,
                    organization_contract_id: state.filters.organization_contract_id,
                    is_active: true,
                    sort_order: 0,
                };
                render();
            }
            if (action === "edit") {
                state.editing = {
                    id: Number(actionEl.dataset.id || 0),
                    project_code: actionEl.dataset.projectCode || "",
                    organization_id: actionEl.dataset.organizationId || "",
                    organization_contract_id: actionEl.dataset.organizationContractId || "",
                    item_code: actionEl.dataset.itemCode || "",
                    title: actionEl.dataset.title || "",
                    description: actionEl.dataset.description || "",
                    unit: actionEl.dataset.unit || "",
                    contract_quantity: actionEl.dataset.contractQuantity || "",
                    unit_rate: actionEl.dataset.unitRate || "",
                    sort_order: Number(actionEl.dataset.sortOrder || 0),
                    is_active: String(actionEl.dataset.isActive || "1") === "1",
                };
                render();
            }
            if (action === "close") {
                state.editing = null;
                render();
            }
            if (action === "pms") void openPms(actionEl);
            if (action === "close-pms") {
                state.pms = { openFor: null, loading: false, payload: null, selected: new Set() };
                render();
            }
            if (action === "save") void save();
            if (action === "save-pms") void savePms();
            if (action === "delete") void deleteItem(actionEl);
            if (action === "reload") {
                state.pagination.page = 1;
                void load(true);
            }
            if (action === "reset-filters") {
                state.filters = { project_code: "", organization_id: "", organization_contract_id: "", status: "", search: "" };
                state.pagination.page = 1;
                void load(true);
            }
            if (action === "prev-page") {
                state.pagination.page = Math.max(1, Number(state.pagination.page || 1) - 1);
                void load(true);
            }
            if (action === "next-page") {
                state.pagination.page = Math.min(Number(state.pagination.pages || 1), Number(state.pagination.page || 1) + 1);
                void load(true);
            }
            if (action === "template") void downloadTemplate();
            if (action === "export") void downloadExport();
            if (action === "import-file") {
                if (!hasImportScope()) {
                    notify("error", importScopeMessage());
                    return;
                }
                const input = el.querySelector("[data-boq-import-file]");
                if (input instanceof HTMLInputElement) {
                    input.value = "";
                    input.click();
                }
            }
        });
        document.addEventListener("change", (event) => {
            const target = event.target;
            const el = root();
            if (!(el instanceof HTMLElement) || !(target instanceof HTMLElement) || !el.contains(target)) return;
            if (target.matches("[data-boq-import-file]")) {
                void importFile(target);
                return;
            }
            if (target.matches("[data-boq-filter]")) {
                const key = target.dataset.boqFilter;
                state.filters[key] = target.value || "";
                if (key === "project_code") {
                    state.filters.organization_id = "";
                    state.filters.organization_contract_id = "";
                }
                if (key === "organization_id") state.filters.organization_contract_id = "";
                state.pagination.page = 1;
                render();
                void load(true);
                return;
            }
            if (target.matches("[data-boq-page-size]")) {
                state.pagination.page_size = Number(target.value || 100) || 100;
                state.pagination.page = 1;
                void load(true);
                return;
            }
            if (target.matches("[data-boq-pms-rule]")) {
                const selected = state.pms?.selected instanceof Set ? state.pms.selected : new Set();
                const key = target.dataset.boqPmsRule || "";
                if (key) {
                    if (target.checked) selected.add(key);
                    else selected.delete(key);
                }
                state.pms.selected = selected;
                render();
                return;
            }
            if (target.matches('[data-boq-field="organization_id"]')) {
                const contractSelect = el.querySelector('[data-boq-field="organization_contract_id"]');
                if (contractSelect instanceof HTMLSelectElement) {
                    contractSelect.innerHTML = renderContractOptions(target.value || "", "");
                }
            }
        });
        document.addEventListener("input", (event) => {
            const target = event.target;
            const el = root();
            if (!(el instanceof HTMLElement) || !(target instanceof HTMLElement) || !el.contains(target)) return;
            if (target.matches("[data-boq-filter='search']")) {
                state.filters.search = target.value || "";
                scheduleLoad();
            }
        });
        state.bound = true;
    }

    async function initPaymentBoqSettings(force = false) {
        bind();
        return load(force);
    }

    window.initPaymentBoqSettings = initPaymentBoqSettings;
    window.initContractsPaymentBoqSettings = initPaymentBoqSettings;
    window.initConsultantPaymentBoqSettings = initPaymentBoqSettings;

    if (window.AppEvents?.on) {
        window.AppEvents.on("view:activated", ({ viewId }) => {
            if (String(viewId || "").trim() === "view-contracts-settings") {
                void initPaymentBoqSettings(false);
            }
        });
    }

    if (document.getElementById("view-contracts-settings")?.classList.contains("active")) {
        void initPaymentBoqSettings(false);
    }
})();
