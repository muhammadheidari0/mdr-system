// @ts-nocheck

export interface ContractStatementsUiDeps {
  fetch: (url: string, init?: RequestInit) => Promise<Response>;
  canEdit: () => boolean;
  showToast: (message: string, type?: string) => void;
  cache: Record<string, unknown>;
}

export interface ContractStatementsUiBridge {
  onViewOpened(deps: ContractStatementsUiDeps): Promise<boolean>;
}

const FILTER_KEYS = ["search", "project", "contract", "organization", "date_from", "date_to"];

const state: {
  tab: string;
  hub: any;
  eligible: any;
  statements: any;
  detail: any;
  loading: boolean;
  hasLoaded: boolean;
  userSelectedTab: boolean;
  selectedSources: Set<string>;
  sourceStatus: string;
  options: {
    projects: any[];
    organizations: any[];
    contracts: any[];
    loaded: boolean;
    loading: boolean;
  };
} = {
  tab: "contracts",
  hub: null,
  eligible: null,
  statements: null,
  detail: null,
  loading: false,
  hasLoaded: false,
  userSelectedTab: false,
  selectedSources: new Set(),
  sourceStatus: "READY",
  options: {
    projects: [],
    organizations: [],
    contracts: [],
    loaded: false,
    loading: false,
  },
};

function esc(value: unknown): string {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function q(root: HTMLElement, selector: string): HTMLElement | null {
  return root.querySelector(selector);
}

function asArray(value: any): any[] {
  return Array.isArray(value) ? value : [];
}

function rowsFromPayload(payload: any): any[] {
  if (Array.isArray(payload?.items)) return payload.items;
  if (Array.isArray(payload?.data)) return payload.data;
  if (Array.isArray(payload?.projects)) return payload.projects;
  if (Array.isArray(payload?.organizations)) return payload.organizations;
  return [];
}

function value(root: HTMLElement, name: string): string {
  const el = root.querySelector<HTMLInputElement | HTMLSelectElement>(`[data-cs-filter="${name}"]`);
  return String(el?.value || "").trim();
}

function toNumber(value: unknown): number {
  const num = Number(value);
  return Number.isFinite(num) ? num : 0;
}

function formatNumber(value: unknown): string {
  if (value === null || value === undefined || value === "") return "-";
  const num = Number(value);
  if (!Number.isFinite(num)) return String(value);
  return num.toLocaleString("fa-IR", { maximumFractionDigits: 2 });
}

function dateText(value: unknown): string {
  const raw = String(value || "").trim();
  return raw ? raw.slice(0, 10) : "-";
}

function params(root: HTMLElement): URLSearchParams {
  const out = new URLSearchParams();
  [
    ["project_code", "project"],
    ["organization_contract_id", "contract"],
    ["organization_id", "organization"],
    ["date_from", "date_from"],
    ["date_to", "date_to"],
    ["search", "search"],
  ].forEach(([apiKey, filterKey]) => {
    const raw = value(root, filterKey);
    if (raw) out.set(apiKey, raw);
  });
  return out;
}

async function readJson(response: Response): Promise<any> {
  const text = await response.text();
  let data: any = {};
  try {
    data = text ? JSON.parse(text) : {};
  } catch {
    data = {};
  }
  if (!response.ok || data?.ok === false) {
    throw new Error(data?.detail || data?.message || `HTTP ${response.status}`);
  }
  return data;
}

async function getJson(url: string, deps: ContractStatementsUiDeps): Promise<any> {
  return readJson(await deps.fetch(url));
}

async function postJson(url: string, body: any, deps: ContractStatementsUiDeps): Promise<any> {
  return readJson(
    await deps.fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body || {}),
    })
  );
}

function rootEl(): HTMLElement | null {
  return document.querySelector(".contract-statements-root");
}

function setTab(tab: string): void {
  state.tab = ["contracts", "eligible", "statements"].includes(tab) ? tab : "contracts";
}

function filterSnapshot(root: HTMLElement): Record<string, string> {
  const out: Record<string, string> = {};
  FILTER_KEYS.forEach((key) => {
    out[key] = value(root, key);
  });
  return out;
}

function emptyFilterSnapshot(): Record<string, string> {
  const out: Record<string, string> = {};
  FILTER_KEYS.forEach((key) => {
    out[key] = "";
  });
  return out;
}

function activeFilterCount(root: HTMLElement): number {
  return FILTER_KEYS.filter((key) => Boolean(value(root, key))).length;
}

function updateFilterSummary(root: HTMLElement): void {
  const summary = q(root, "[data-cs-filter-summary]");
  if (!summary) return;
  const count = activeFilterCount(root);
  summary.textContent = count > 0 ? `${formatNumber(count)} فیلتر فعال` : "بدون فیلتر";
}

function sumRows(rows: any[], key: string): number {
  return rows.reduce((total, row) => total + toNumber(row?.[key]), 0);
}

function normalizeCode(value: unknown): string {
  return String(value || "").trim().toUpperCase();
}

function uniqueRows(rows: any[], valueOf: (row: any) => string): any[] {
  const seen = new Set<string>();
  const unique: any[] = [];
  rows.forEach((row) => {
    const value = valueOf(row);
    if (!value || seen.has(value)) return;
    seen.add(value);
    unique.push(row);
  });
  return unique;
}

function projectOptionLabel(row: any): string {
  const code = String(row?.code || row?.project_code || "").trim();
  const name = String(row?.project_name || row?.name || row?.name_p || row?.name_e || "").trim();
  if (code && name && normalizeCode(code) !== normalizeCode(name)) return `${code} - ${name}`;
  return code || name || String(row?.id || "");
}

function organizationOptionLabel(row: any): string {
  const name = String(row?.name || row?.name_p || row?.name_e || "").trim();
  const code = String(row?.code || "").trim();
  const type = String(row?.org_type || "").trim();
  return [name || code || row?.id, code && name ? code : "", type].filter(Boolean).join(" | ");
}

function contractOptionLabel(row: any): string {
  const number = String(row?.contract_number || row?.number || row?.code || "").trim();
  const subject = String(row?.subject || row?.title || "").trim();
  const organization = String(row?.organization_label || "").trim();
  const block = String(row?.block_label || row?.block_code || "").trim();
  const main = [number, subject].filter(Boolean).join(" - ") || String(row?.id || "");
  return [main, organization, block].filter(Boolean).join(" | ");
}

function organizationProjectCodes(row: any): string[] {
  const codes = [
    ...asArray(row?.project_codes),
    ...asArray(row?.projects).map((item) => item?.project_code || item?.code),
  ]
    .map(normalizeCode)
    .filter(Boolean);
  return Array.from(new Set(codes));
}

function flattenOrganizationContracts(rows: any[]): any[] {
  const contracts: any[] = [];
  for (const row of asArray(rows)) {
    const orgId = Number(row?.id || 0);
    if (!orgId) continue;
    const organization_label = organizationOptionLabel(row);
    const organization_project_codes = organizationProjectCodes(row);
    for (const contract of asArray(row?.contracts)) {
      if (!Number(contract?.id || 0)) continue;
      contracts.push({
        ...contract,
        organization_id: orgId,
        organization_label,
        organization_project_codes,
      });
    }
  }
  return contracts.sort((a, b) => {
    const orgA = String(a.organization_label || "");
    const orgB = String(b.organization_label || "");
    if (orgA !== orgB) return orgA.localeCompare(orgB);
    return Number(a.sort_order || 0) - Number(b.sort_order || 0) || Number(a.id || 0) - Number(b.id || 0);
  });
}

function rowAppliesToProject(row: any, project: string): boolean {
  const selected = normalizeCode(project);
  if (!selected) return true;
  const codes = organizationProjectCodes(row);
  return codes.length ? codes.includes(selected) : true;
}

function contractAppliesToProject(row: any, project: string): boolean {
  const selected = normalizeCode(project);
  if (!selected) return true;
  const codes = [
    row?.project_code,
    row?.block_project_code,
    ...asArray(row?.organization_project_codes),
  ]
    .map(normalizeCode)
    .filter(Boolean);
  return codes.length ? codes.includes(selected) : true;
}

function filteredOrganizations(project: string): any[] {
  return asArray(state.options.organizations).filter((row) => rowAppliesToProject(row, project));
}

function filteredContracts(project: string, organizationId: string): any[] {
  const selectedOrg = String(organizationId || "").trim();
  return asArray(state.options.contracts).filter((row) => {
    if (selectedOrg && String(row?.organization_id || "") !== selectedOrg) return false;
    return contractAppliesToProject(row, project);
  });
}

function selectOptionsHtml(
  rows: any[],
  selected: string,
  emptyLabel: string,
  valueOf: (row: any) => string,
  labelOf: (row: any) => string
): string {
  const selectedValue = String(selected || "").trim();
  const values = new Set<string>();
  const options = rows
    .map((row) => {
      const value = String(valueOf(row) || "").trim();
      if (!value) return "";
      values.add(value);
      return `<option value="${esc(value)}" ${selectedValue === value ? "selected" : ""}>${esc(labelOf(row))}</option>`;
    })
    .filter(Boolean);
  if (selectedValue && !values.has(selectedValue)) {
    options.unshift(`<option value="${esc(selectedValue)}" selected>انتخاب فعلی: ${esc(selectedValue)}</option>`);
  }
  return [`<option value="">${esc(emptyLabel)}</option>`, ...options].join("");
}

function projectOptionsHtml(selected: string): string {
  if (state.options.loading && !state.options.loaded) return `<option value="">در حال دریافت پروژه‌ها...</option>`;
  if (!state.options.projects.length) return `<option value="">همه پروژه‌ها</option>`;
  return selectOptionsHtml(
    state.options.projects,
    selected,
    "همه پروژه‌ها",
    (row) => String(row?.code || row?.project_code || "").trim(),
    projectOptionLabel
  );
}

function organizationOptionsHtml(selected: string, project: string): string {
  if (state.options.loading && !state.options.loaded) return `<option value="">در حال دریافت سازمان‌ها...</option>`;
  return selectOptionsHtml(
    filteredOrganizations(project),
    selected,
    "همه سازمان‌ها",
    (row) => String(row?.id || "").trim(),
    organizationOptionLabel
  );
}

function contractOptionsHtml(selected: string, project: string, organizationId: string): string {
  if (state.options.loading && !state.options.loaded) return `<option value="">در حال دریافت قراردادها...</option>`;
  return selectOptionsHtml(
    filteredContracts(project, organizationId),
    selected,
    "همه قراردادها",
    (row) => String(row?.id || "").trim(),
    contractOptionLabel
  );
}

async function loadFilterOptions(deps: ContractStatementsUiDeps): Promise<void> {
  if (state.options.loaded || state.options.loading) return;
  state.options.loading = true;
  try {
    const [projectsResult, organizationsResult] = await Promise.allSettled([
      getJson("/api/v1/settings/projects", deps),
      getJson("/api/v1/settings/organizations?include_inactive=false", deps),
    ]);
    if (projectsResult.status === "fulfilled") {
      state.options.projects = uniqueRows(
        rowsFromPayload(projectsResult.value).filter((row) => {
          const code = String(row?.code || row?.project_code || "").trim();
          return Boolean(code) && row?.is_active !== false;
        }),
        (row) => normalizeCode(row?.code || row?.project_code)
      ).sort((a, b) => projectOptionLabel(a).localeCompare(projectOptionLabel(b)));
    }
    if (organizationsResult.status === "fulfilled") {
      state.options.organizations = rowsFromPayload(organizationsResult.value)
        .filter((row) => Number(row?.id || 0) > 0 && row?.is_active !== false)
        .sort((a, b) => organizationOptionLabel(a).localeCompare(organizationOptionLabel(b)));
      state.options.contracts = flattenOrganizationContracts(state.options.organizations);
    }
    state.options.loaded = true;
    if (projectsResult.status === "rejected" || organizationsResult.status === "rejected") {
      const message =
        projectsResult.status === "rejected"
          ? projectsResult.reason?.message
          : organizationsResult.status === "rejected"
            ? organizationsResult.reason?.message
            : "";
      deps.showToast(message || "بخشی از لیست فیلترها دریافت نشد.", "warning");
    }
  } finally {
    state.options.loading = false;
  }
}

function normalizeDependentFilters(snapshot: Record<string, string>): Record<string, string> {
  const next = { ...emptyFilterSnapshot(), ...snapshot };
  if (next.organization && !filteredOrganizations(next.project).some((row) => String(row?.id || "") === next.organization)) {
    next.organization = "";
  }
  if (next.contract && !filteredContracts(next.project, next.organization).some((row) => String(row?.id || "") === next.contract)) {
    next.contract = "";
  }
  return next;
}

function dashboardKpis(): Array<[string, unknown, string]> {
  const hubSummary = state.hub?.summary || {};
  const eligibleSummary = state.eligible?.summary || {};
  const statementSummary = state.statements?.summary || {};
  const hubRows = asArray(state.hub?.data);
  const reservedCount = sumRows(hubRows, "reserved_source_count");
  return [
    ["کل BOQهای قرارداد", hubSummary.boq_item_count ?? hubSummary.total ?? 0, "request_quote"],
    ["منبع آماده", eligibleSummary.source_count ?? hubSummary.available_source_count ?? 0, "verified"],
    ["منبع رزرو شده", reservedCount, "lock"],
    ["مبلغ آماده", eligibleSummary.gross_amount ?? 0, "payments"],
    ["Draft", statementSummary.draft ?? 0, "draft"],
    ["Submitted", statementSummary.submitted ?? 0, "outbox"],
    ["Approved", statementSummary.approved ?? 0, "task_alt"],
    ["هشدار", (eligibleSummary.warning_count ?? 0) + (hubSummary.warning_count ?? 0), "warning"],
  ];
}

function renderKpis(root: HTMLElement): void {
  const host = q(root, "[data-cs-kpis]");
  if (!host) return;
  host.innerHTML = dashboardKpis()
    .map(
      ([label, val, icon]) => `
        <div class="cs-kpi">
          <span class="material-icons-round" aria-hidden="true">${esc(icon)}</span>
          <strong>${esc(formatNumber(val))}</strong>
          <span>${esc(label)}</span>
        </div>
      `
    )
    .join("");
}

function statusLabel(value: unknown): string {
  const status = String(value || "").toUpperCase();
  return {
    DRAFT: "پیش‌نویس",
    SUBMITTED: "ارسال شده",
    APPROVED: "تایید شده",
    CANCELLED: "لغو شده",
  }[status] || status || "-";
}

function statusClass(value: unknown): string {
  const status = String(value || "").toUpperCase();
  if (status === "APPROVED") return "success";
  if (status === "SUBMITTED") return "info";
  if (status === "CANCELLED") return "danger";
  return "neutral";
}

function statusBadge(value: unknown): string {
  return `<span class="module-crud-status is-${statusClass(value)}">${esc(statusLabel(value))}</span>`;
}

function sourceStatusLabel(value: unknown): string {
  const status = String(value || "").toUpperCase();
  return {
    READY: "آماده Draft",
    MEASURED: "اندازه‌گیری‌شده",
    RESERVED: "رزرو/مصرف‌شده",
    MISSING_QUANTITY: "کسری مقدار",
    REVIEW: "نیازمند بررسی",
    DRAFT: "در انتظار",
    ALL: "همه وضعیت‌ها",
  }[status] || status || "-";
}

function sourceStatusClass(value: unknown): string {
  const status = String(value || "").toUpperCase();
  if (status === "READY") return "success";
  if (status === "RESERVED") return "info";
  if (status === "MISSING_QUANTITY") return "danger";
  if (status === "REVIEW") return "warning";
  return "warning";
}

function isDraftSelectable(row: any): boolean {
  return row?.is_draft_ready === true && !row?.reserved_statement_id;
}

function pmsGateLabel(value: unknown): string {
  const status = String(value || "").toUpperCase();
  return {
    NO_RULE: "بدون Rule",
    UNLOCKED: "PMS آزاد",
    MISSING_PMS: "PMS ناقص",
    NOT_UNLOCKED: "آزاد نشده",
    CONSUMED: "مصرف‌شده",
  }[status] || status || "-";
}

function pmsGateClass(value: unknown): string {
  const status = String(value || "").toUpperCase();
  if (status === "UNLOCKED") return "success";
  if (status === "CONSUMED") return "info";
  if (status === "MISSING_PMS" || status === "NOT_UNLOCKED") return "warning";
  return "neutral";
}

function pmsGateBadge(row: any): string {
  const status = row?.pms_gate_status || "NO_RULE";
  const template = [row?.pms_template_code, row?.pms_step_code].filter(Boolean).join(" / ");
  return `
    <span class="module-crud-status is-${pmsGateClass(status)}">${esc(pmsGateLabel(status))}</span>
    ${template ? `<br><span class="muted">${esc(template)}</span>` : ""}
  `;
}

function sourceStatusFiltersHtml(): string {
  const items: Array<[string, string]> = [
    ["READY", "آماده Draft"],
    ["MEASURED", "اندازه‌گیری‌شده"],
    ["RESERVED", "رزرو/مصرف‌شده"],
    ["REVIEW", "نیازمند بررسی"],
    ["ALL", "همه وضعیت‌ها"],
  ];
  return `
    <div class="cs-source-status-tabs" role="tablist" aria-label="فیلتر وضعیت منابع">
      ${items
        .map(([value, label]) => {
          const active = state.sourceStatus === value;
          return `<button type="button" class="btn btn-sm ${active ? "btn-primary active" : ""}" data-cs-source-status="${esc(value)}" aria-selected="${active ? "true" : "false"}">${esc(label)}</button>`;
        })
        .join("")}
    </div>
  `;
}

function warningBadges(raw: unknown): string {
  const codes = String(raw || "")
    .split(",")
    .map((item) => item.trim())
    .filter(Boolean);
  if (!codes.length) return "-";
  return codes.map((code) => `<span class="module-crud-status is-warning">${esc(code)}</span>`).join(" ");
}

function renderEmpty(title: string, note = ""): string {
  return `
    <div class="cs-empty-state">
      <strong>${esc(title)}</strong>
      ${note ? `<p>${esc(note)}</p>` : ""}
    </div>
  `;
}

function renderContracts(root: HTMLElement): void {
  const rows = asArray(state.hub?.data);
  const table = q(root, "[data-cs-table]");
  if (!table) return;
  const body =
    rows
      .map(
        (row) => `
          <tr>
            <td><b>${esc(row.payment_item_code || "-")}</b></td>
            <td class="cs-title-cell">${esc(row.payment_item_title || "-")}</td>
            <td>${esc(row.project_code || "-")}</td>
            <td>${esc(row.contract_number || "-")}<br><span class="muted">${esc(row.organization_name || "-")}</span></td>
            <td>${esc(row.payment_unit || "-")}</td>
            <td class="num">${esc(formatNumber(row.contract_quantity))}</td>
            <td class="num"><b>${esc(formatNumber(row.verified_quantity))}</b></td>
            <td class="num"><b>${esc(formatNumber(row.available_quantity))}</b></td>
            <td class="num">${esc(formatNumber(row.reserved_quantity))}</td>
            <td class="num">${esc(formatNumber(row.remaining_quantity))}</td>
            <td class="num">${esc(formatNumber(row.unit_rate))}</td>
            <td class="num"><b>${esc(formatNumber(row.gross_amount))}</b></td>
            <td>${esc(formatNumber(row.available_source_count || 0))} / ${esc(formatNumber(row.source_count || 0))}</td>
            <td>${Number(row.pms_rule_count || 0) > 0 ? `<span class="module-crud-status is-info">${esc(formatNumber(row.pms_rule_count))} Rule</span><br><span class="muted">${esc(asArray(row.pms_template_codes).join("، "))}</span>` : `<span class="module-crud-status is-neutral">بدون Rule</span>`}</td>
          </tr>
        `
      )
      .join("") || `<tr><td colspan="14">${renderEmpty("برای فیلتر فعلی BOQ فعالی پیدا نشد.")}</td></tr>`;

  table.innerHTML = `
    <div class="cs-table-title">
      <div>
        <strong>خلاصه قرارداد / BOQ</strong>
        <span>${esc(formatNumber(rows.length))} ردیف</span>
      </div>
    </div>
    <div class="table-responsive cs-table-wrap">
      <table class="edms-table compact cs-table">
        <thead>
          <tr>
            <th>کد BOQ</th><th>شرح</th><th>پروژه</th><th>قرارداد / سازمان</th><th>واحد</th>
            <th>مقدار پیمان</th><th>تاییدشده</th><th>آماده</th><th>رزرو</th><th>مانده</th><th>نرخ</th><th>مبلغ</th><th>منابع</th>
            <th>PMS</th>
          </tr>
        </thead>
        <tbody>${body}</tbody>
      </table>
    </div>
  `;
}

function currentEligibleRows(): any[] {
  const rows = asArray(state.eligible?.data);
  const visibleKeys = new Set(
    rows
      .filter(isDraftSelectable)
      .map((row) => String(row?.source_key || "").trim())
      .filter(Boolean)
  );
  Array.from(state.selectedSources).forEach((key) => {
    if (!visibleKeys.has(key)) state.selectedSources.delete(key);
  });
  return rows;
}

function selectedEligibleRows(rows = currentEligibleRows()): any[] {
  return rows.filter((row) => isDraftSelectable(row) && state.selectedSources.has(String(row?.source_key || "").trim()));
}

function renderSelectionBar(rows: any[], deps: ContractStatementsUiDeps): string {
  const selectable = rows.filter(isDraftSelectable);
  const selected = selectedEligibleRows(rows);
  const quantity = selected.reduce((total, row) => total + toNumber(row?.quantity), 0);
  const amount = selected.reduce((total, row) => total + toNumber(row?.gross_amount), 0);
  const disabled = selected.length <= 0 || !deps.canEdit() ? "disabled" : "";
  if (!selectable.length && state.sourceStatus !== "READY") {
    return `
      <div class="cs-selection-bar is-readonly">
        <div>
          <span>${esc(sourceStatusLabel(state.sourceStatus))}</span>
          <strong>${esc(formatNumber(rows.length))}</strong>
          <span>منبع برای بررسی</span>
        </div>
        <span class="module-crud-status is-warning">برای این وضعیت منبع قابل Draft وجود ندارد.</span>
      </div>
    `;
  }
  return `
    <div class="cs-selection-bar">
      <div>
        <span>${esc(formatNumber(selected.length))} منبع انتخاب شده</span>
        <strong>${esc(formatNumber(quantity))}</strong>
        <span>مقدار</span>
        <strong>${esc(formatNumber(amount))}</strong>
        <span>مبلغ</span>
        ${state.sourceStatus === "MEASURED" ? `<span class="module-crud-status is-warning">نیازمند تایید نهایی</span>` : ""}
      </div>
      ${
        deps.canEdit()
          ? `<button type="button" class="btn btn-primary" data-cs-action="create-draft" ${disabled}>
              <span class="material-icons-round">add</span>
              ساخت Draft
            </button>`
          : ""
      }
    </div>
  `;
}

function renderEligible(root: HTMLElement, deps: ContractStatementsUiDeps): void {
  const rows = currentEligibleRows();
  const table = q(root, "[data-cs-table]");
  if (!table) return;
  const selectableRows = rows.filter(isDraftSelectable);
  const allSelected = selectableRows.length > 0 && selectableRows.every((row) => state.selectedSources.has(String(row?.source_key || "").trim()));
  const toggleDisabled = selectableRows.length > 0 ? "" : "disabled";
  const body =
    rows
      .map((row) => {
        const key = String(row?.source_key || "").trim();
        const selectable = isDraftSelectable(row);
        const checked = selectable && state.selectedSources.has(key) ? "checked" : "";
        const disabled = selectable ? "" : "disabled";
        return `
          <tr class="${checked ? "is-selected" : ""} ${selectable ? "" : "is-readonly"}">
            <td class="cs-check-cell">
              <input type="checkbox" data-cs-source-key="${esc(key)}" ${checked} ${disabled} aria-label="انتخاب منبع">
            </td>
            <td><code>${esc(row.measurement_key || "-")}</code></td>
            <td><b>${esc(row.payment_item_code || "-")}</b><br><span class="muted">${esc(row.payment_item_title || "-")}</span></td>
            <td>${esc(row.activity_code || "-")}<br><span class="muted">${esc(row.activity_title || "-")}</span></td>
            <td>${esc(row.contract_number || "-")}<br><span class="muted">${esc(row.organization_name || "-")}</span></td>
            <td>${esc(dateText(row.verified_at))}</td>
            <td><span class="module-crud-status is-${sourceStatusClass(row.source_status)}">${esc(sourceStatusLabel(row.source_status))}</span></td>
            <td>${pmsGateBadge(row)}</td>
            <td class="num"><b>${esc(formatNumber(row.quantity))}</b></td>
            <td class="num">${esc(formatNumber(row.unit_rate))}</td>
            <td class="num"><b>${esc(formatNumber(row.gross_amount))}</b></td>
            <td>${warningBadges(row.warnings)}</td>
          </tr>
        `;
      })
      .join("") || `<tr><td colspan="12">${renderEmpty(state.sourceStatus === "READY" ? "منبع تاییدشده و مصرف‌نشده‌ای وجود ندارد." : "منبعی برای این وضعیت وجود ندارد.")}</td></tr>`;

  table.innerHTML = `
    <div class="cs-table-title">
      <div>
        <strong>${esc(state.sourceStatus === "READY" ? "منابع آماده صورت‌وضعیت" : `منابع صورت‌وضعیت - ${sourceStatusLabel(state.sourceStatus)}`)}</strong>
        <span>${esc(formatNumber(rows.length))} منبع</span>
      </div>
    </div>
    ${sourceStatusFiltersHtml()}
    ${renderSelectionBar(rows, deps)}
    <div class="table-responsive cs-table-wrap">
      <table class="edms-table compact cs-table">
        <thead>
          <tr>
            <th class="cs-check-cell"><input type="checkbox" data-cs-action="toggle-all-sources" ${allSelected ? "checked" : ""} ${toggleDisabled} aria-label="انتخاب همه"></th>
            <th>منبع</th><th>BOQ</th><th>فعالیت</th><th>قرارداد / سازمان</th><th>تاریخ</th><th>وضعیت</th>
            <th>PMS</th><th>مقدار</th><th>نرخ</th><th>مبلغ</th><th>هشدار</th>
          </tr>
        </thead>
        <tbody>${body}</tbody>
      </table>
    </div>
  `;
}

function statementActions(row: any, deps: ContractStatementsUiDeps, compact = false): string {
  const id = Number(row?.id || 0);
  const status = String(row?.status_code || "").toUpperCase();
  if (!id) return "";
  const buttons: string[] = [];
  const labelClass = compact ? "btn btn-sm cs-icon-btn" : "btn btn-sm";
  if (deps.canEdit() && status === "DRAFT") {
    buttons.push(`<button type="button" class="${labelClass} btn-primary" data-cs-action="transition" data-id="${id}" data-target="SUBMITTED"><span class="material-icons-round">outbox</span> ارسال</button>`);
    buttons.push(`<button type="button" class="${labelClass}" data-cs-action="transition" data-id="${id}" data-target="CANCELLED"><span class="material-icons-round">cancel</span> لغو</button>`);
  }
  if (deps.canEdit() && status === "SUBMITTED") {
    buttons.push(`<button type="button" class="${labelClass} btn-primary" data-cs-action="transition" data-id="${id}" data-target="APPROVED"><span class="material-icons-round">task_alt</span> تایید</button>`);
    buttons.push(`<button type="button" class="${labelClass}" data-cs-action="transition" data-id="${id}" data-target="REOPEN_DRAFT"><span class="material-icons-round">undo</span> بازگشت به Draft</button>`);
    buttons.push(`<button type="button" class="${labelClass}" data-cs-action="transition" data-id="${id}" data-target="CANCELLED"><span class="material-icons-round">cancel</span> لغو</button>`);
  }
  buttons.push(`<button type="button" class="${labelClass}" data-cs-action="download-csv" data-id="${id}"><span class="material-icons-round">download</span> CSV</button>`);
  return buttons.join("");
}

function renderStatements(root: HTMLElement, deps: ContractStatementsUiDeps): void {
  const rows = asArray(state.statements?.data);
  const table = q(root, "[data-cs-table]");
  if (!table) return;
  const body =
    rows
      .map(
        (row) => `
          <tr data-cs-row-detail data-id="${esc(row.id)}">
            <td><button type="button" class="btn btn-link cs-statement-link" data-cs-action="detail" data-id="${esc(row.id)}">${esc(row.statement_no || row.id)}</button></td>
            <td>${esc(row.project_code || "-")}</td>
            <td>${esc(row.contract_number || "-")}<br><span class="muted">${esc(row.organization_name || "-")}</span></td>
            <td>${statusBadge(row.status_code)}</td>
            <td>${esc(dateText(row.period_from))} تا ${esc(dateText(row.period_to))}</td>
            <td class="num">${esc(formatNumber(row.line_count || 0))}</td>
            <td class="num"><b>${esc(formatNumber(row.gross_amount))}</b></td>
            <td class="module-actions cs-row-actions">${statementActions(row, deps, true)}</td>
          </tr>
        `
      )
      .join("") || `<tr><td colspan="8">${renderEmpty("صورت‌وضعیتی ثبت نشده است.")}</td></tr>`;
  table.innerHTML = `
    <div class="cs-table-title">
      <div>
        <strong>صورت‌وضعیت‌ها</strong>
        <span>${esc(formatNumber(rows.length))} ردیف</span>
      </div>
    </div>
    <div class="table-responsive cs-table-wrap">
      <table class="edms-table compact cs-table">
        <thead>
          <tr><th>شماره</th><th>پروژه</th><th>قرارداد / سازمان</th><th>وضعیت</th><th>دوره</th><th>ردیف</th><th>مبلغ</th><th>اقدامات</th></tr>
        </thead>
        <tbody>${body}</tbody>
      </table>
    </div>
  `;
}

function renderCurrent(root: HTMLElement, deps: ContractStatementsUiDeps): void {
  renderKpis(root);
  if (!state.hasLoaded) {
    const table = q(root, "[data-cs-table]");
    if (table) {
      table.innerHTML = renderEmpty("برای شروع پروژه و قرارداد را انتخاب کنید.", "سپس اجرای گزارش را بزنید.");
    }
    return;
  }
  if (state.tab === "eligible") renderEligible(root, deps);
  else if (state.tab === "statements") renderStatements(root, deps);
  else renderContracts(root);
}

function lineSourcesTable(line: any): string {
  const sources = asArray(line?.sources);
  if (!sources.length) return "";
  return `
    <tr class="cs-source-row">
      <td colspan="8">
        <div class="cs-source-snapshot">
          <strong>منابع snapshot شده</strong>
          <table class="edms-table compact cs-nested-table">
            <thead><tr><th>منبع</th><th>فعالیت</th><th>پکیج</th><th>تاریخ تایید</th><th>PMS</th><th>Rule / Mapping</th><th>مقدار</th><th>مبلغ</th></tr></thead>
            <tbody>
              ${sources
                .map(
                  (source) => `
                    <tr>
                      <td><code>${esc(source.measurement_key || "-")}</code></td>
                      <td>${esc(source.activity_code || "-")}<br><span class="muted">${esc(source.activity_title || "-")}</span></td>
                      <td>${esc(source.work_package || "-")}</td>
                      <td>${esc(dateText(source.verified_at))}</td>
                      <td>${pmsGateBadge(source)}</td>
                      <td><code>${esc(source.pms_rule_id || "-")}</code><br><span class="muted">Mapping: ${esc(source.pms_mapping_id || "-")}</span></td>
                      <td class="num"><b>${esc(formatNumber(source.supervisor_approved_quantity))}</b></td>
                      <td class="num">${esc(formatNumber(source.gross_amount))}</td>
                    </tr>
                  `
                )
                .join("")}
            </tbody>
          </table>
        </div>
      </td>
    </tr>
  `;
}

function historyItems(data: any): string {
  const rows = [
    ["ایجاد", data?.created_at],
    ["ارسال", data?.submitted_at],
    ["تایید", data?.consultant_reviewed_at],
    ["آخرین تغییر", data?.updated_at],
  ].filter(([, date]) => Boolean(date));
  if (!rows.length) return `<span class="muted">تاریخچه‌ای ثبت نشده است.</span>`;
  return rows.map(([label, date]) => `<span><b>${esc(label)}</b>${esc(dateText(date))}</span>`).join("");
}

function renderDrawer(root: HTMLElement, deps: ContractStatementsUiDeps): void {
  const host = q(root, "[data-cs-drawer]");
  if (!host) return;
  const data = state.detail?.data || null;
  if (!data) {
    host.innerHTML = "";
    document.body.classList.remove("cs-drawer-open");
    return;
  }
  const lines = asArray(data.lines);
  document.body.classList.add("cs-drawer-open");
  host.innerHTML = `
    <div class="cs-drawer-shell" role="dialog" aria-modal="true" aria-label="جزئیات صورت‌وضعیت">
      <button type="button" class="cs-drawer-backdrop" data-cs-action="close-drawer" aria-label="بستن"></button>
      <aside class="cs-drawer-panel" tabindex="-1">
        <div class="cs-drawer-header">
          <div>
            <h3>${esc(data.statement_no || "-")}</h3>
            <p>${esc(data.project_code || "-")} / ${esc(data.contract_number || "-")}</p>
          </div>
          <button type="button" class="btn" data-cs-action="close-drawer">بستن</button>
        </div>
        <div class="cs-drawer-body">
          <section class="cs-drawer-section">
            <div class="cs-statement-summary">
              <div><span>وضعیت</span><strong>${statusBadge(data.status_code)}</strong></div>
              <div><span>سازمان</span><strong>${esc(data.organization_name || "-")}</strong></div>
              <div><span>دوره</span><strong>${esc(dateText(data.period_from))} تا ${esc(dateText(data.period_to))}</strong></div>
              <div><span>مبلغ</span><strong>${esc(formatNumber(data.gross_amount))}</strong></div>
            </div>
            <div class="cs-drawer-actions">${statementActions(data, deps, false)}</div>
          </section>
          <section class="cs-drawer-section">
            <h4>تاریخچه</h4>
            <div class="cs-history">${historyItems(data)}</div>
          </section>
          <section class="cs-drawer-section">
            <h4>ردیف‌های BOQ</h4>
            <div class="table-responsive cs-table-wrap">
              <table class="edms-table compact cs-table">
                <thead><tr><th>BOQ</th><th>شرح</th><th>قبلی</th><th>این دوره</th><th>تجمعی</th><th>نرخ</th><th>مبلغ دوره</th><th>منبع</th></tr></thead>
                <tbody>
                  ${
                    lines
                      .map(
                        (line) => `
                          <tr>
                            <td><b>${esc(line.item_code || "-")}</b></td>
                            <td class="cs-title-cell">${esc(line.item_title || "-")}</td>
                            <td class="num">${esc(formatNumber(line.previous_cumulative_quantity))}</td>
                            <td class="num"><b>${esc(formatNumber(line.period_quantity))}</b></td>
                            <td class="num">${esc(formatNumber(line.cumulative_quantity))}</td>
                            <td class="num">${esc(formatNumber(line.unit_rate))}</td>
                            <td class="num"><b>${esc(formatNumber(line.period_gross_amount))}</b></td>
                            <td>${esc(formatNumber(line.source_count || 0))}</td>
                          </tr>
                          ${lineSourcesTable(line)}
                        `
                      )
                      .join("") || `<tr><td colspan="8">${renderEmpty("ردیفی برای این صورت‌وضعیت ثبت نشده است.")}</td></tr>`
                  }
                </tbody>
              </table>
            </div>
          </section>
        </div>
      </aside>
    </div>
  `;
  window.setTimeout(() => q(root, ".cs-drawer-panel")?.focus(), 0);
}

function closeDrawer(root: HTMLElement): void {
  state.detail = null;
  renderDrawer(root, (root as any).__csDeps);
}

function renderShell(root: HTMLElement, deps: ContractStatementsUiDeps, snapshot: Record<string, string> = filterSnapshot(root)): void {
  const active = state.tab;
  const filters = normalizeDependentFilters(snapshot);
  root.innerHTML = `
    <div class="cs-workbench">
      <div class="cs-kpi-grid" data-cs-kpis></div>
      <div class="edms-tabs module-tabs cs-tabs" role="tablist" aria-label="Contract statement tabs">
        <button type="button" class="edms-tab-btn ${active === "contracts" ? "active" : ""}" data-cs-tab="contracts">
          <span class="material-icons-round">request_quote</span>
          خلاصه قرارداد / BOQ
        </button>
        <button type="button" class="edms-tab-btn ${active === "eligible" ? "active" : ""}" data-cs-tab="eligible">
          <span class="material-icons-round">verified</span>
          منابع آماده صورت‌وضعیت
        </button>
        <button type="button" class="edms-tab-btn ${active === "statements" ? "active" : ""}" data-cs-tab="statements">
          <span class="material-icons-round">receipt_long</span>
          صورت‌وضعیت‌ها
        </button>
      </div>
      <div class="module-filter-bar compact cs-filter-panel" data-cs-filter-panel>
        <div class="cs-filter-head">
          <div>
            <strong>فیلترهای جدول</strong>
            <span data-cs-filter-summary>بدون فیلتر</span>
          </div>
        </div>
        <div class="cs-filter-grid">
          <label class="cs-filter-field cs-filter-wide">
            <span>جستجو</span>
            <input class="form-control" data-cs-filter="search" value="${esc(filters.search)}" placeholder="شماره، سازمان، قرارداد، BOQ، فعالیت...">
          </label>
          <label class="cs-filter-field">
            <span>پروژه</span>
            <select class="form-control" data-cs-filter="project">
              ${projectOptionsHtml(filters.project)}
            </select>
          </label>
          <label class="cs-filter-field">
            <span>سازمان</span>
            <select class="form-control" data-cs-filter="organization">
              ${organizationOptionsHtml(filters.organization, filters.project)}
            </select>
          </label>
          <label class="cs-filter-field">
            <span>قرارداد</span>
            <select class="form-control" data-cs-filter="contract">
              ${contractOptionsHtml(filters.contract, filters.project, filters.organization)}
            </select>
          </label>
          <label class="cs-filter-field">
            <span>از تاریخ</span>
            <input class="form-control" data-cs-filter="date_from" type="date" value="${esc(filters.date_from)}">
          </label>
          <label class="cs-filter-field">
            <span>تا تاریخ</span>
            <input class="form-control" data-cs-filter="date_to" type="date" value="${esc(filters.date_to)}">
          </label>
        </div>
        <div class="cs-filter-actions">
          <button type="button" class="btn" data-cs-action="clear-filters"><span class="material-icons-round">filter_alt_off</span> پاک کردن</button>
          <button type="button" class="btn btn-primary" data-cs-action="run"><span class="material-icons-round">manage_search</span> اجرای گزارش</button>
        </div>
      </div>
      <div data-cs-table></div>
      <div data-cs-drawer></div>
    </div>
  `;
  renderKpis(root);
  updateFilterSummary(root);
  renderCurrent(root, deps);
}

async function loadAll(root: HTMLElement, deps: ContractStatementsUiDeps): Promise<void> {
  const snapshot = filterSnapshot(root);
  const baseParams = params(root);
  const query = baseParams.toString();
  const suffix = query ? `?${query}` : "";
  const eligibleParams = params(root);
  eligibleParams.set("source_status", state.sourceStatus || "READY");
  const eligibleQuery = eligibleParams.toString();
  const eligibleSuffix = eligibleQuery ? `?${eligibleQuery}` : "";
  state.loading = true;
  try {
    const [hub, eligible, statements] = await Promise.all([
      getJson(`/api/v1/payment-statements/hub${suffix}`, deps),
      getJson(`/api/v1/payment-statements/eligible-lines${eligibleSuffix}`, deps),
      getJson(`/api/v1/payment-statements${suffix}`, deps),
    ]);
    const firstLoad = !state.hasLoaded;
    state.hub = hub;
    state.eligible = eligible;
    state.statements = statements;
    state.hasLoaded = true;
    if (firstLoad && !state.userSelectedTab) {
      setTab(asArray(eligible?.data).length > 0 ? "eligible" : "contracts");
    }
    state.selectedSources.clear();
    state.detail = null;
    renderShell(root, deps, snapshot);
    renderDrawer(root, deps);
  } finally {
    state.loading = false;
  }
}

async function createDraft(root: HTMLElement, deps: ContractStatementsUiDeps): Promise<void> {
  const selected = Array.from(state.selectedSources).filter(Boolean);
  if (!selected.length) {
    deps.showToast("برای ساخت Draft حداقل یک منبع را انتخاب کنید.", "warning");
    return;
  }
  const filters: Record<string, string> = {};
  const query = params(root);
  query.forEach((val, key) => {
    filters[key] = val;
  });
  filters.source_status = state.sourceStatus || "READY";
  const body = {
    project_code: filters.project_code || null,
    organization_id: filters.organization_id ? Number(filters.organization_id) : null,
    organization_contract_id: filters.organization_contract_id ? Number(filters.organization_contract_id) : null,
    period_from: filters.date_from || null,
    period_to: filters.date_to || null,
    source_keys: selected,
    filters,
  };
  const result = await postJson("/api/v1/payment-statements", body, deps);
  state.detail = result;
  state.selectedSources.clear();
  setTab("statements");
  await loadAll(root, deps);
  deps.showToast("Draft صورت‌وضعیت ساخته شد.", "success");
  if (result?.data?.id) {
    state.detail = await getJson(`/api/v1/payment-statements/${Number(result.data.id)}`, deps);
    renderDrawer(root, deps);
  }
}

async function transition(id: number, target: string, root: HTMLElement, deps: ContractStatementsUiDeps): Promise<void> {
  const reopenDetail = Boolean(state.detail?.data?.id && Number(state.detail.data.id) === id);
  await postJson(`/api/v1/payment-statements/${id}/transition`, { target }, deps);
  await loadAll(root, deps);
  if (reopenDetail) {
    state.detail = await getJson(`/api/v1/payment-statements/${id}`, deps);
    renderDrawer(root, deps);
  }
  deps.showToast("وضعیت صورت‌وضعیت به‌روزرسانی شد.", "success");
}

async function detail(id: number, root: HTMLElement, deps: ContractStatementsUiDeps): Promise<void> {
  state.detail = await getJson(`/api/v1/payment-statements/${id}`, deps);
  renderDrawer(root, deps);
}

async function downloadCsv(id: number, deps: ContractStatementsUiDeps): Promise<void> {
  const response = await deps.fetch(`/api/v1/payment-statements/${id}.csv`);
  if (!response.ok) throw new Error("CSV دریافت نشد.");
  const blob = await response.blob();
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = `payment-statement-${id}.csv`;
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
}

async function open(root: HTMLElement, deps: ContractStatementsUiDeps): Promise<void> {
  const snapshot = filterSnapshot(root);
  await loadFilterOptions(deps);
  renderShell(root, deps, snapshot);
  renderDrawer(root, deps);
}

function clearFilters(root: HTMLElement, deps: ContractStatementsUiDeps): void {
  state.hub = null;
  state.eligible = null;
  state.statements = null;
  state.detail = null;
  state.hasLoaded = false;
  state.selectedSources.clear();
  document.body.classList.remove("cs-drawer-open");
  renderShell(root, deps, emptyFilterSnapshot());
}

function bind(): void {
  if ((window as any).__contractStatementsBound) return;
  (window as any).__contractStatementsBound = true;
  document.addEventListener("click", (event) => {
    const target = event.target as HTMLElement | null;
    const root = rootEl();
    const deps = (root as any)?.__csDeps as ContractStatementsUiDeps | undefined;
    if (!root || !deps) return;

    const tab = target?.closest<HTMLElement>("[data-cs-tab]");
    if (tab) {
      state.userSelectedTab = true;
      setTab(tab.dataset.csTab || "contracts");
      state.detail = null;
      document.body.classList.remove("cs-drawer-open");
      void open(root, deps);
      return;
    }

    const sourceStatusTab = target?.closest<HTMLElement>("[data-cs-source-status]");
    if (sourceStatusTab) {
      state.sourceStatus = String(sourceStatusTab.dataset.csSourceStatus || "READY").toUpperCase();
      state.selectedSources.clear();
      void loadAll(root, deps).catch((err) => deps.showToast(err instanceof Error ? err.message : "بارگذاری منابع انجام نشد.", "error"));
      return;
    }

    const sourceCheckbox = target?.closest<HTMLInputElement>("input[data-cs-source-key]");
    if (sourceCheckbox) {
      if (sourceCheckbox.disabled) return;
      const key = String(sourceCheckbox.dataset.csSourceKey || "").trim();
      if (key) {
        if (sourceCheckbox.checked) state.selectedSources.add(key);
        else state.selectedSources.delete(key);
      }
      renderEligible(root, deps);
      return;
    }

    const rowDetail = target?.closest<HTMLElement>("[data-cs-row-detail]");
    const actionEl = target?.closest<HTMLElement>("[data-cs-action]");
    if (rowDetail && !actionEl) {
      void detail(Number(rowDetail.dataset.id || 0), root, deps).catch((err) =>
        deps.showToast(err instanceof Error ? err.message : "جزئیات دریافت نشد.", "error")
      );
      return;
    }

    if (!actionEl) return;
    const action = actionEl.dataset.csAction || "";
    if (action === "run") {
      void loadAll(root, deps).catch((err) => deps.showToast(err instanceof Error ? err.message : "بارگذاری انجام نشد.", "error"));
    } else if (action === "clear-filters") {
      clearFilters(root, deps);
    } else if (action === "toggle-all-sources") {
      const rows = currentEligibleRows().filter(isDraftSelectable);
      const allSelected = rows.length > 0 && rows.every((row) => state.selectedSources.has(String(row?.source_key || "").trim()));
      rows.forEach((row) => {
        const key = String(row?.source_key || "").trim();
        if (!key) return;
        if (allSelected) state.selectedSources.delete(key);
        else state.selectedSources.add(key);
      });
      renderEligible(root, deps);
    } else if (action === "create-draft") {
      void createDraft(root, deps).catch((err) => deps.showToast(err instanceof Error ? err.message : "ساخت Draft انجام نشد.", "error"));
    } else if (action === "transition") {
      void transition(Number(actionEl.dataset.id || 0), String(actionEl.dataset.target || ""), root, deps).catch((err) =>
        deps.showToast(err instanceof Error ? err.message : "تغییر وضعیت انجام نشد.", "error")
      );
    } else if (action === "detail") {
      void detail(Number(actionEl.dataset.id || 0), root, deps).catch((err) => deps.showToast(err instanceof Error ? err.message : "جزئیات دریافت نشد.", "error"));
    } else if (action === "download-csv") {
      void downloadCsv(Number(actionEl.dataset.id || 0), deps).catch((err) => deps.showToast(err instanceof Error ? err.message : "CSV دریافت نشد.", "error"));
    } else if (action === "close-drawer") {
      closeDrawer(root);
    }
  });

  document.addEventListener("input", (event) => {
    const target = event.target as HTMLElement | null;
    const root = rootEl();
    if (!root || !target?.matches("[data-cs-filter]")) return;
    updateFilterSummary(root);
  });

  document.addEventListener("change", (event) => {
    const target = event.target as HTMLElement | null;
    const root = rootEl();
    const deps = (root as any)?.__csDeps as ContractStatementsUiDeps | undefined;
    if (!root || !target?.matches("[data-cs-filter]")) return;
    const filterName = target.getAttribute("data-cs-filter") || "";
    if (deps && (filterName === "project" || filterName === "organization")) {
      renderShell(root, deps, filterSnapshot(root));
      renderDrawer(root, deps);
      return;
    }
    updateFilterSummary(root);
  });

  document.addEventListener("keydown", (event) => {
    const target = event.target as HTMLElement | null;
    const root = rootEl();
    const deps = (root as any)?.__csDeps as ContractStatementsUiDeps | undefined;
    if (!root || !deps) return;
    if (event.key === "Enter" && target?.matches("[data-cs-filter]")) {
      event.preventDefault();
      void loadAll(root, deps).catch((err) => deps.showToast(err instanceof Error ? err.message : "بارگذاری انجام نشد.", "error"));
    }
    if (event.key === "Escape" && state.detail) closeDrawer(root);
  });
}

async function onViewOpened(deps: ContractStatementsUiDeps): Promise<boolean> {
  const root = rootEl();
  if (!root) return false;
  (root as any).__csDeps = deps;
  bind();
  await open(root, deps);
  return true;
}

export function createContractStatementsUiBridge(): ContractStatementsUiBridge {
  return { onViewOpened };
}
