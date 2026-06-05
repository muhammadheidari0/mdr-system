// @ts-nocheck

import { csvUrl, getSourceReport, listMeasurements, patchActivityQcFeedback, patchMeasurement, transitionMeasurement } from "./project_control_data";

export interface ProjectControlUiDeps {
  fetch: (url: string, init?: RequestInit) => Promise<Response>;
  canEdit: () => boolean;
  showToast: (message: string, type?: string) => void;
  cache: Record<string, unknown>;
}

export interface ProjectControlUiBridge {
  onTabOpened(moduleKey: string, tabKey: string, deps: ProjectControlUiDeps): Promise<boolean>;
  initModule(moduleKey: string, deps: ProjectControlUiDeps): Promise<boolean>;
}

const sections = [
  { key: "activity", label: "فعالیت / اندازه‌گیری" },
  { key: "material", label: "مصالح / بالانس" },
];
const DEFAULT_SECTION = "activity";
const MEASUREMENT_FIELD_SELECTOR = "[data-pcm-field]";
const ACTIVITY_QC_FEEDBACK_SELECTOR = "[data-pcm-qc-feedback-station], [data-pcm-qc-feedback-status]";
const PC_INTERACTIVE_SELECTOR = `${MEASUREMENT_FIELD_SELECTOR}, ${ACTIVITY_QC_FEEDBACK_SELECTOR}`;
const state: Record<string, any> = {};

function normalize(v: unknown): string { return String(v ?? "").trim().toLowerCase(); }
function upper(v: unknown): string { return String(v ?? "").trim().toUpperCase(); }
function keyOf(m: unknown, t: unknown): string { return `${normalize(m)}-${normalize(t)}`; }
function esc(v: unknown): string {
  return String(v ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}
function asArray(v: unknown): any[] { return Array.isArray(v) ? v : []; }
function q(root: HTMLElement, selector: string): HTMLElement | null { return root.querySelector(selector); }
function value(root: HTMLElement, selector: string): string {
  const el = q(root, selector);
  if (el instanceof HTMLInputElement || el instanceof HTMLSelectElement) return String(el.value || "").trim();
  return "";
}
function rootFor(moduleKey: string, tabKey: string): HTMLElement | null {
  return document.querySelector(`.project-control-root[data-module="${normalize(moduleKey)}"][data-tab="${normalize(tabKey)}"]`);
}
function currentSection(key: string): string {
  return state[key]?.section === "material" ? "material" : DEFAULT_SECTION;
}
function setSection(key: string, raw: unknown): string {
  const section = String(raw || "").trim() === "material" ? "material" : DEFAULT_SECTION;
  state[key] ||= {};
  state[key].section = section;
  return section;
}
async function fetchJson(deps: ProjectControlUiDeps, url: string): Promise<any> {
  const resp = await deps.fetch(url);
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok || data?.ok === false) throw new Error(data?.detail || "گزارش کنترل پروژه دریافت نشد.");
  return data;
}
function reportParams(root: HTMLElement, key: string): URLSearchParams {
  const params = new URLSearchParams();
  params.set("report_section", "material");
  params.set("page_size", value(root, "[data-pc-filter='page_size']") || "50");
  params.set("page", String(currentPage(key)));
  const filters = [
    ["project_code", "project"],
    ["discipline_code", "discipline"],
    ["status_code", "status"],
    ["log_date_from", "date_from"],
    ["log_date_to", "date_to"],
    ["search", "search"],
  ];
  for (const [apiKey, uiKey] of filters) {
    const raw = value(root, `[data-pc-filter='${uiKey}']`);
    if (raw) params.set(apiKey, raw);
  }
  return params;
}
function currentPage(key: string): number {
  return Math.max(1, Number(state[key]?.page || 1) || 1);
}
function setCurrentPage(key: string, page: number): void {
  state[key] ||= {};
  state[key].page = Math.max(1, Number(page || 1) || 1);
}
function measurementParams(root: HTMLElement, key?: string): Record<string, unknown> {
  const params: Record<string, unknown> = {
    page_size: value(root, "[data-pc-filter='page_size']") || "50",
    page: key ? currentPage(key) : 1,
  };
  const filters = [
    ["project_code", "project"],
    ["discipline_code", "discipline"],
    ["date_from", "date_from"],
    ["date_to", "date_to"],
    ["search", "search"],
    ["activity_code", "activity_code"],
    ["qc_status", "qc_status"],
    ["measurement_status", "measurement_status"],
    ["pms_template_code", "pms_template_code"],
  ];
  for (const [apiKey, uiKey] of filters) {
    const raw = value(root, `[data-pc-filter='${uiKey}']`);
    if (raw) params[apiKey] = raw;
  }
  return params;
}
function renderKpis(root: HTMLElement, summary: any, section: string): void {
  const items = section === "activity"
    ? [
        ["کل ردیف‌ها", summary?.total ?? 0],
        ["در انتظار", summary?.draft ?? 0],
        ["اندازه‌گیری‌شده", summary?.measured ?? 0],
        ["نهایی‌شده", summary?.verified ?? 0],
        ["QC مانده", summary?.qc_pending ?? 0],
        ["QC تایید", summary?.qc_passed ?? 0],
        ["پیشرفت تاییدی", summary?.verified_avg_progress_pct ?? "-"],
        ["اختلاف", summary?.progress_delta_pct ?? "-"],
      ]
    : [
        ["کل ردیف‌های مصالح", summary?.total ?? 0],
        ["ورودی", summary?.incoming_quantity ?? 0],
        ["مصرف", summary?.consumed_quantity ?? 0],
        ["تجمعی", summary?.cumulative_quantity ?? 0],
        ["پیوست‌ها", summary?.row_attachment_count ?? 0],
        ["گزارش‌های پیش‌نویس", summary?.draft ?? 0],
        ["گزارش‌های ارسال‌شده", summary?.submitted ?? 0],
        ["گزارش‌های تاییدشده", summary?.verified ?? 0],
      ];
  q(root, "[data-pc-kpis]")!.innerHTML = items.map(([label, val]) => `
    <div class="edms-info-card">
      <div class="edms-info-card-value">${esc(val)}</div>
      <div class="edms-info-card-label">${esc(label)}</div>
    </div>
  `).join("");
}
function statusClass(value: unknown): string {
  const v = upper(value);
  if (["APPROVED", "PASSED", "VERIFIED", "CLOSED"].includes(v)) return "success";
  if (["FAILED", "REJECTED"].includes(v)) return "danger";
  if (["MEASURED", "SUBMITTED", "PENDING"].includes(v)) return "warning";
  return "neutral";
}
function qcLabel(value: unknown): string {
  const map: Record<string, string> = {
    PENDING: "در انتظار QC",
    PASSED: "تایید QC",
    FAILED: "رد QC",
    NA: "نیاز ندارد",
  };
  return map[upper(value)] || String(value || "-");
}
function stationStatusLabel(value: unknown): string {
  const map: Record<string, string> = {
    PENDING: "در انتظار",
    APPROVED: "تایید",
    REJECTED: "رد",
    RETURNED: "برگشتی",
  };
  return map[upper(value)] || String(value || "-");
}
function measurementLabel(value: unknown): string {
  const map: Record<string, string> = {
    DRAFT: "در انتظار",
    MEASURED: "اندازه‌گیری‌شده",
    VERIFIED: "نهایی‌شده",
  };
  return map[upper(value)] || String(value || "-");
}
function inputValue(value: unknown): string {
  return value === null || value === undefined ? "" : String(value);
}
function activeMeasurementField(root: HTMLElement): HTMLElement | null {
  const active = document.activeElement as HTMLElement | null;
  if (!active || !root.contains(active)) return null;
  return active.matches(MEASUREMENT_FIELD_SELECTOR) ? active : null;
}
function pmsBadges(row: any): string {
  const steps = asArray(row?.pms_steps);
  if (!steps.length) return `<span class="muted">-</span>`;
  return steps.map((step) => `
    <span class="module-crud-status is-${step?.is_current_step ? "success" : "neutral"}" title="${esc(step?.step_weight_pct ?? "")}">
      ${esc(step?.step_title || step?.step_code || "-")}
    </span>
  `).join(" ");
}
function supervisorPmsSelect(row: any, lockedAttr: string): string {
  const steps = asArray(row?.pms_steps);
  const current = upper(row?.supervisor_pms_step_code);
  const disabledAttr = lockedAttr || (!steps.length ? " disabled" : "");
  return `
    <select class="form-control compact-input" data-pcm-field="supervisor_pms_step_code" data-row-id="${esc(row.row_id)}"${disabledAttr}>
      <option value="">انتخاب PMS</option>
      ${steps.map((step) => {
        const code = upper(step?.step_code);
        const label = step?.step_title || step?.step_code || "-";
        return `<option value="${esc(code)}" ${current === code ? "selected" : ""}>${esc(label)}</option>`;
      }).join("")}
    </select>
  `;
}
function permitQcStationSummary(row: any): string {
  const links = asArray(row?.permit_qc_links);
  const stations = links.flatMap((link) =>
    asArray(link?.stations).map((station) => ({
      ...station,
      permit_no: link?.permit_no,
    }))
  );
  if (!stations.length) {
    const linkedCount = Number(row?.linked_count ?? row?.permit_qc_summary?.linked_count ?? 0);
    const emptyText = linkedCount > 0 ? "بدون ایستگاه" : "در انتظار Permit";
    return `<span class="muted" data-pcm-qc-stations data-pcm-qc-station-count="0">${esc(emptyText)}</span>`;
  }

  const labelFor = (station: any) => `${station?.station_label || station?.station_key || "ایستگاه"}: ${stationStatusLabel(station?.status_code)}`;
  const visible = stations.slice(0, 3).map(labelFor);
  const more = stations.length > visible.length ? ` +${stations.length - visible.length}` : "";
  const full = stations.map((station) => {
    const permitNo = station?.permit_no ? `${station.permit_no} | ` : "";
    const required = station?.is_required ? "required" : "optional";
    return `${permitNo}${labelFor(station)} (${required})`;
  }).join(" | ");
  return `
    <span class="muted" data-pcm-qc-stations data-pcm-qc-station-count="${esc(stations.length)}" title="${esc(full)}">
      ${esc(visible.join("، "))}${esc(more)}
    </span>
  `;
}
function activityQcFeedbackLabel(value: unknown): string {
  const map: Record<string, string> = {
    APPROVED: "تایید فعالیت",
    RETURNED: "عودت فعالیت",
    REJECTED: "رد فعالیت",
  };
  return map[upper(value)] || String(value || "");
}
function activityQcFeedbackValue(station: any, feedback: any): string {
  const official = upper(station?.status_code);
  if (official === "APPROVED" || official === "REJECTED") return official;
  return upper(feedback?.status_code);
}
function activityQcFeedbackCell(row: any, lockedAttr: string): string {
  if (upper(row?.qc_source || "MANUAL") !== "PERMIT_QC") return `<span class="muted">-</span>`;
  const links = asArray(row?.permit_qc_links);
  const stations = links.flatMap((link) =>
    asArray(link?.stations).map((station) => ({
      ...station,
      permit_id: link?.id,
      permit_no: link?.permit_no,
    }))
  );
  if (!stations.length) {
    const emptyText = Number(row?.linked_count ?? row?.permit_qc_summary?.linked_count ?? 0) > 0 ? "بدون ایستگاه" : "در انتظار Permit";
    return `<span class="muted" data-pcm-qc-feedback-empty>${esc(emptyText)}</span>`;
  }
  const feedbackMap: Record<string, any> = {};
  asArray(row?.activity_qc_feedback).forEach((feedback) => {
    const stationId = String(feedback?.permit_station_id || feedback?.station_id || "");
    if (stationId) feedbackMap[stationId] = feedback;
  });
  const selectedStation = stations.find((station) => feedbackMap[String(station?.id || "")]) || stations[0];
  const selectedStationId = String(selectedStation?.id || "");
  const selectedFeedback = feedbackMap[selectedStationId] || null;
  const selectedValue = activityQcFeedbackValue(selectedStation, selectedFeedback);
  const officialStatus = upper(selectedStation?.status_code);
  const statusLocked = Boolean(lockedAttr) || officialStatus === "APPROVED" || officialStatus === "REJECTED";
  const stationDisabled = (Boolean(lockedAttr) || stations.length <= 1) ? " disabled" : "";
  const statusDisabled = statusLocked ? " disabled" : "";
  const title = officialStatus === "APPROVED"
    ? "این ایستگاه از سمت Permit تایید شده است."
    : officialStatus === "REJECTED"
      ? "این ایستگاه از سمت Permit رد شده است."
      : "بازخورد فعالیت در Timeline پرمیت ثبت می‌شود و وضعیت رسمی ایستگاه را تغییر نمی‌دهد.";
  return `
    <div class="pc-qc-feedback" title="${esc(title)}">
      <select class="form-control compact-input" data-pcm-qc-feedback-station data-row-id="${esc(row.row_id)}"${stationDisabled}>
        ${stations.map((station) => {
          const stationId = String(station?.id || "");
          const feedback = feedbackMap[stationId] || {};
          const label = station?.station_label || station?.station_key || `Station ${stationId}`;
          const permitNo = station?.permit_no ? `${station.permit_no} / ` : "";
          return `<option value="${esc(stationId)}"
            data-official-status="${esc(upper(station?.status_code))}"
            data-feedback-status="${esc(upper(feedback?.status_code))}"
            ${stationId === selectedStationId ? "selected" : ""}>${esc(permitNo + label)}</option>`;
        }).join("")}
      </select>
      <select class="form-control compact-input" data-pcm-qc-feedback-status data-row-id="${esc(row.row_id)}" data-row-locked="${lockedAttr ? "1" : "0"}"${statusDisabled}>
        <option value="" ${!selectedValue ? "selected" : ""}>بازخورد</option>
        ${["APPROVED", "RETURNED", "REJECTED"].map((value) => (
          `<option value="${value}" ${selectedValue === value ? "selected" : ""}>${esc(activityQcFeedbackLabel(value))}</option>`
        )).join("")}
      </select>
    </div>
  `;
}
function renderActivityQcDetailSection(row: any, lockedAttr: string): string {
  const source = upper(row?.qc_source || "MANUAL");
  const feedback = activityQcFeedbackCell(row, lockedAttr);
  return `
    <section class="pc-source-section pc-source-qc-section" data-pcm-qc-feedback-row>
      <div class="pc-source-section-head">
        <h4>QC فعالیت</h4>
        <span>${esc(source === "PERMIT_QC" ? "Permit/QC" : "Manual")}</span>
      </div>
      <div class="pc-qc-detail-grid">
        <div>
          <div class="pc-qc-detail-label">وضعیت QC</div>
          <div class="pc-qc-detail-value">${qcCell(row, lockedAttr)}</div>
        </div>
        <div>
          <div class="pc-qc-detail-label">ایستگاه‌ها</div>
          <div class="pc-qc-detail-value">${source === "PERMIT_QC" ? permitQcStationSummary(row) : `<span class="muted">-</span>`}</div>
        </div>
        <div class="pc-qc-detail-wide">
          <div class="pc-qc-detail-label">بازخورد فعالیت</div>
          <div class="pc-qc-detail-value">${feedback}</div>
        </div>
      </div>
    </section>
  `;
}
function qcCell(row: any, lockedAttr: string): string {
  const source = upper(row?.qc_source || "MANUAL");
  const effectiveStatus = upper(row?.effective_qc_status || row?.qc_status || "PENDING");
  if (source === "PERMIT_QC") {
    const summary = row?.permit_qc_summary || {};
    const linkedCount = summary?.linked_count ?? row?.linked_count ?? 0;
    const title = [
      "source: Permit/QC",
      `linked: ${linkedCount}`,
      `approved: ${summary?.approved_count ?? 0}`,
      `pending: ${summary?.pending_count ?? 0}`,
      `failed: ${summary?.failed_count ?? 0}`,
    ].join(" | ");
    return `
      <span class="module-crud-status is-${statusClass(effectiveStatus)}"
        data-pcm-qc-source="PERMIT_QC"
        data-pcm-qc-status="${esc(effectiveStatus)}"
        data-pcm-qc-linked-count="${esc(linkedCount)}"
        title="${esc(title)}">${esc(qcLabel(effectiveStatus))}</span>
    `;
  }
  return `
    <select class="form-control compact-input" data-pcm-field="qc_status" data-row-id="${esc(row.row_id)}" data-pcm-qc-source="MANUAL"${lockedAttr}>
      ${["PENDING", "PASSED", "FAILED", "NA"].map((v) => `<option value="${v}" ${upper(row.qc_status) === v ? "selected" : ""}>${esc(qcLabel(v))}</option>`).join("")}
    </select>
  `;
}
function renderReadOnlyTable(root: HTMLElement, data: any): void {
  const columns = asArray(data.columns);
  const rows = asArray(data.data);
  q(root, "[data-pc-table]")!.innerHTML = `
    <table class="edms-table compact">
      <thead><tr>${columns.map((col) => `<th>${esc(col.label || col.key)}</th>`).join("")}</tr></thead>
      <tbody>${rows.map((row) => `<tr>${columns.map((col) => `<td>${esc(row[col.key] ?? "-")}</td>`).join("")}</tr>`).join("") || `<tr><td colspan="${Math.max(columns.length, 1)}" class="muted">داده‌ای برای گزارش وجود ندارد.</td></tr>`}</tbody>
    </table>
  `;
  q(root, "[data-pc-count]")!.textContent = `${esc(data.pagination?.total ?? rows.length)} ردیف`;
}
function renderPagination(root: HTMLElement, key: string, data: any, deps: ProjectControlUiDeps): void {
  const pagination = data?.pagination || {};
  const page = Math.max(1, Number(pagination.page || currentPage(key)) || 1);
  const pages = Math.max(1, Number(pagination.pages || 1) || 1);
  const total = Math.max(0, Number(pagination.total || 0) || 0);
  const pageSize = Math.max(1, Number(pagination.page_size || value(root, "[data-pc-filter='page_size']") || 50) || 50);
  setCurrentPage(key, page);
  const paginationEl = q(root, "[data-pc-pagination]");
  if (!paginationEl) return;
  paginationEl.dataset.pcPage = String(page);
  paginationEl.dataset.pcPages = String(pages);
  paginationEl.innerHTML = `
    <div class="pc-pagination-info">
      <span>صفحه ${esc(page)} از ${esc(pages)}</span>
      <span>${esc(total)} ردیف</span>
      <span>${esc(pageSize)} ردیف در صفحه</span>
    </div>
    <div class="pc-pagination-actions">
      <button type="button" class="btn btn-sm" data-pc-action="page-prev"${page <= 1 ? " disabled" : ""}>
        <span class="material-icons-round" aria-hidden="true">chevron_right</span>
        قبلی
      </button>
      <button type="button" class="btn btn-sm" data-pc-action="page-next"${page >= pages ? " disabled" : ""}>
        بعدی
        <span class="material-icons-round" aria-hidden="true">chevron_left</span>
      </button>
    </div>
  `;
  paginationEl.querySelectorAll<HTMLElement>("[data-pc-action='page-prev'], [data-pc-action='page-next']").forEach((button) => {
    button.addEventListener("click", (ev) => {
      ev.preventDefault();
      ev.stopPropagation();
      if ((button as HTMLButtonElement).disabled) return;
      const direction = button.dataset.pcAction === "page-next" ? 1 : -1;
      setCurrentPage(key, currentPage(key) + direction);
      void load(root, key, deps, { force: true });
    });
  });
}
function renderActivityTable(root: HTMLElement, data: any): void {
  const rows = asArray(data.data);
  q(root, "[data-pc-table]")!.innerHTML = `
    <table class="edms-table compact pc-measurement-table">
      <thead>
        <tr>
          <th>فعالیت</th><th>محل</th><th>واحد پیمانکار</th>
          <th>تجمعی پیمانکار</th>
          <th>اندازه تاییدی مشاور</th><th>PMS</th><th>PMS مشاور</th><th>QC</th><th>وضعیت</th><th>اقدامات</th>
        </tr>
      </thead>
      <tbody>
        ${rows.map((row) => {
          const sourceCount = Number(row.source_log_count ?? row.source_row_count ?? 0) || asArray(row.source_reports).length || 1;
          const locked = upper(row.measurement_status) === "VERIFIED";
          const lockedAttr = locked ? " disabled" : "";
          return `
          <tr data-pcm-row="${esc(row.row_id)}" class="${locked ? "pc-locked-row" : ""}">
            <td><b>${esc(row.activity_code || "-")}</b><div class="muted">${esc(row.activity_title || "-")}</div></td>
            <td>${esc(row.location || "-")}</td>
            <td>${esc(row.contractor_unit || "-")}</td>
            <td>${esc(row.contractor_cumulative_quantity ?? "-")}</td>
            <td><input class="form-control compact-input" type="number" min="0" step="0.01" data-pcm-field="supervisor_approved_quantity" data-row-id="${esc(row.row_id)}" value="${esc(inputValue(row.supervisor_approved_quantity ?? row.supervisor_cumulative_quantity))}"${lockedAttr}></td>
            <td>${pmsBadges(row)}</td>
            <td>${supervisorPmsSelect(row, lockedAttr)}</td>
            <td>${qcCell(row, lockedAttr)}</td>
            <td><span class="module-crud-status is-${statusClass(row.measurement_status)}" data-pcm-status-for="${esc(row.row_id)}">${esc(measurementLabel(row.measurement_status || "DRAFT"))}</span></td>
            <td class="pc-actions-cell">
              <div class="archive-row-menu pc-row-menu" data-pc-row-menu>
                <button type="button" class="btn-archive-icon archive-row-menu-trigger" data-pc-action="toggle-row-menu" aria-expanded="false" title="عملیات">
                  <span class="material-icons-round" aria-hidden="true">more_vert</span>
                </button>
                <div class="archive-row-menu-dropdown pc-row-menu-dropdown">
                  <button type="button" class="archive-row-menu-item" data-pc-action="source" data-row-id="${esc(row.row_id)}" title="جزئیات فعالیت و گزارش‌های منبع">
                    <span class="material-icons-round" aria-hidden="true">visibility</span>
                    <span>جزئیات منابع</span>
                    <small class="pc-source-count">${esc(sourceCount)} منبع</small>
                  </button>
                  <button type="button" class="archive-row-menu-item" data-pc-action="finalize" data-row-id="${esc(row.row_id)}"${locked ? " disabled title=\"این ردیف نهایی شده است.\"" : ""}>
                    <span class="material-icons-round" aria-hidden="true">task_alt</span>
                    <span>نهایی‌سازی</span>
                  </button>
                </div>
              </div>
            </td>
          </tr>
        `;
        }).join("") || `<tr><td colspan="10" class="muted">ردیف فعالیتی برای اندازه‌گیری وجود ندارد.</td></tr>`}
      </tbody>
    </table>
  `;
  q(root, "[data-pc-count]")!.textContent = `${esc(data.pagination?.total ?? rows.length)} ردیف`;
}
function bindActivityTableActions(root: HTMLElement, key: string, deps: ProjectControlUiDeps): void {
  root.querySelectorAll("[data-pc-action='toggle-row-menu']").forEach((button) => {
    if ((button as HTMLElement).dataset.pcBound === "1") return;
    (button as HTMLElement).dataset.pcBound = "1";
    button.addEventListener("click", (ev) => {
      ev.preventDefault();
      ev.stopPropagation();
      toggleRowMenu(root, button as HTMLElement);
    });
  });
  root.querySelectorAll("[data-pc-action='source']").forEach((button) => {
    if ((button as HTMLElement).dataset.pcBound === "1") return;
    (button as HTMLElement).dataset.pcBound = "1";
    button.addEventListener("click", async (ev) => {
      ev.preventDefault();
      ev.stopPropagation();
      closeRowMenus(root);
      try {
        renderSourceDrawer(root, await getSourceReport(Number((button as HTMLElement).dataset.rowId || 0), deps));
      } catch (err) {
        deps.showToast(err instanceof Error ? err.message : "گزارش مبدا دریافت نشد.", "error");
      }
    });
  });
  root.querySelectorAll("[data-pc-action='finalize']").forEach((button) => {
    if ((button as HTMLElement).dataset.pcBound === "1") return;
    (button as HTMLElement).dataset.pcBound = "1";
    button.addEventListener("click", async (ev) => {
      ev.preventDefault();
      ev.stopPropagation();
      if ((button as HTMLButtonElement).disabled) return;
      closeRowMenus(root);
      try {
        await transitionMeasurement(Number((button as HTMLElement).dataset.rowId || 0), "VERIFIED", deps);
        deps.showToast("ردیف فعالیت نهایی شد.", "success");
        void load(root, key, deps, { force: true });
      } catch (err) {
        deps.showToast(err instanceof Error ? err.message : "نهایی‌سازی انجام نشد.", "error");
      }
    });
  });
}
async function load(root: HTMLElement, key: string, deps: ProjectControlUiDeps, options: { force?: boolean } = {}): Promise<void> {
  state[key] ||= {};
  const section = currentSection(key);
  syncSectionChrome(root, key);
  if (!options.force && section === "activity" && activeMeasurementField(root)) {
    state[key].deferredLoad = true;
    return;
  }
  const loadSeq = Number(state[key].loadSeq || 0) + 1;
  state[key].loadSeq = loadSeq;
  state[key].loading = true;
  if (section === "activity") {
    const data = await listMeasurements(measurementParams(root, key), deps);
    if (loadSeq !== Number(state[key].loadSeq || 0)) return;
    state[key].data = data;
    if (!options.force && activeMeasurementField(root)) {
      state[key].deferredLoad = true;
      state[key].loading = false;
      state[key].hasLoaded = true;
      return;
    }
    renderKpis(root, data.summary || {}, section);
    renderActivityTable(root, data);
    renderPagination(root, key, data, deps);
    bindActivityTableActions(root, key, deps);
    state[key].loading = false;
    state[key].hasLoaded = true;
    state[key].deferredLoad = false;
    return;
  }
  const data = await fetchJson(deps, `/api/v1/site-logs/reports/table?${reportParams(root, key)}`);
  if (loadSeq !== Number(state[key].loadSeq || 0)) return;
  state[key].data = data;
  renderKpis(root, data.summary || {}, section);
  renderReadOnlyTable(root, data);
  renderPagination(root, key, data, deps);
  state[key].loading = false;
  state[key].hasLoaded = true;
  state[key].deferredLoad = false;
}
function fieldPayload(field: string, raw: string): Record<string, unknown> {
  if (["supervisor_today_quantity", "supervisor_cumulative_quantity", "supervisor_approved_quantity", "verified_progress_pct"].includes(field)) {
    return { [field]: raw.trim() ? Number(raw) : null };
  }
  return { [field]: raw.trim() || null };
}
async function saveField(root: HTMLElement, key: string, deps: ProjectControlUiDeps, fieldEl: HTMLInputElement | HTMLSelectElement): Promise<void> {
  const rowId = Number(fieldEl.dataset.rowId || 0);
  const field = String(fieldEl.dataset.pcmField || "");
  if (!rowId || !field) return;
  try {
    const result = await patchMeasurement(rowId, fieldPayload(field, String(fieldEl.value || "")), deps);
    const row = result?.data || {};
    const statusEl = root.querySelector(`[data-pcm-status-for="${rowId}"]`);
    if (statusEl) {
      statusEl.textContent = measurementLabel(row?.measurement_status || "DRAFT");
      statusEl.className = `module-crud-status is-${statusClass(row?.measurement_status)}`;
    }
  } catch (err) {
    deps.showToast(err instanceof Error ? err.message : "ذخیره اندازه‌گیری انجام نشد.", "error");
  }
}
function syncActivityQcFeedbackStatus(stationSelect: HTMLSelectElement): void {
  const rowEl = stationSelect.closest("[data-pcm-qc-feedback-row]") || stationSelect.closest("tr");
  const statusSelect = rowEl?.querySelector("[data-pcm-qc-feedback-status]") as HTMLSelectElement | null;
  const selectedOption = stationSelect.selectedOptions?.[0] as HTMLOptionElement | undefined;
  if (!statusSelect || !selectedOption) return;
  const official = upper(selectedOption.dataset.officialStatus);
  const feedback = upper(selectedOption.dataset.feedbackStatus);
  const officialFinal = official === "APPROVED" || official === "REJECTED";
  statusSelect.disabled = statusSelect.dataset.rowLocked === "1" || officialFinal;
  statusSelect.value = officialFinal ? official : feedback;
}
async function saveActivityQcFeedback(
  root: HTMLElement,
  key: string,
  deps: ProjectControlUiDeps,
  statusSelect: HTMLSelectElement
): Promise<void> {
  if (statusSelect.disabled) return;
  const rowEl = statusSelect.closest("[data-pcm-qc-feedback-row]") || statusSelect.closest("tr");
  const stationSelect = rowEl?.querySelector("[data-pcm-qc-feedback-station]") as HTMLSelectElement | null;
  const rowId = Number(statusSelect.dataset.rowId || 0);
  const permitStationId = Number(stationSelect?.value || 0);
  const statusCode = upper(statusSelect.value);
  if (!rowId || !permitStationId || !statusCode) return;

  let note = "";
  if (statusCode === "RETURNED" || statusCode === "REJECTED") {
    const promptText = statusCode === "RETURNED" ? "دلیل عودت فعالیت را وارد کنید:" : "دلیل رد فعالیت را وارد کنید:";
    const entered = window.prompt(promptText, "");
    if (entered === null) {
      if (stationSelect) syncActivityQcFeedbackStatus(stationSelect);
      return;
    }
    note = String(entered || "").trim();
  }

  try {
    const result = await patchActivityQcFeedback(
      rowId,
      { permit_station_id: permitStationId, status_code: statusCode, note },
      deps
    );
    const message = String((result?.data as any)?.message || "بازخورد QC فعالیت ثبت شد.");
    deps.showToast(message, "success");
    void load(root, key, deps, { force: true });
  } catch (err) {
    deps.showToast(err instanceof Error ? err.message : "ثبت بازخورد QC فعالیت انجام نشد.", "error");
    if (stationSelect) syncActivityQcFeedbackStatus(stationSelect);
  }
}
function renderSourceDrawer(root: HTMLElement, payload: any): void {
  const data = payload?.data || {};
  const log = data?.site_log || {};
  const row = data?.row || {};
  const sourceLogs = asArray(data?.source_logs || row?.source_reports);
  const lockedAttr = upper(row.measurement_status) === "VERIFIED" ? " disabled" : "";
  document.body.classList.add("pc-source-drawer-open");
  q(root, "[data-pc-drawer]")!.innerHTML = `
    <div class="pc-source-drawer-shell" role="dialog" aria-modal="true" aria-label="جزئیات فعالیت">
      <button type="button" class="pc-source-drawer-backdrop" data-pc-action="close-drawer" aria-label="بستن"></button>
      <aside class="pc-source-drawer-panel" tabindex="-1">
        <div class="pc-source-drawer-header">
          <div>
            <h3>جزئیات فعالیت</h3>
            <p>${esc(row.activity_code || "-")} | ${esc(row.source_log_count || sourceLogs.length || 1)} گزارش منبع</p>
          </div>
          <button type="button" class="btn" data-pc-action="close-drawer">بستن</button>
        </div>
        <div class="pc-source-drawer-body">
          <div class="pc-source-info-grid">
            <div class="edms-info-card"><div class="edms-info-card-label">پروژه</div><div class="edms-info-card-value">${esc(log.project_code || "-")}</div></div>
            <div class="edms-info-card"><div class="edms-info-card-label">سازمان</div><div class="edms-info-card-value">${esc(log.organization_name || "-")}</div></div>
            <div class="edms-info-card"><div class="edms-info-card-label">آخرین تاریخ</div><div class="edms-info-card-value">${esc(log.log_date || "-")}</div></div>
            <div class="edms-info-card"><div class="edms-info-card-label">پکیج کاری</div><div class="edms-info-card-value">${esc(row.work_package || "-")}</div></div>
          </div>
          <section class="pc-source-section">
            <h4>${esc(row.activity_title || "-")}</h4>
            <p>${esc(log.current_work_summary || log.summary || "-")}</p>
          </section>
          ${renderActivityQcDetailSection(row, lockedAttr)}
          <section class="pc-source-section">
            <div class="pc-source-section-head">
              <h4>گزارش‌های منبع</h4>
              <span>${esc(sourceLogs.length || 1)} ردیف</span>
            </div>
            <div class="table-responsive">
              <table class="edms-table compact pc-source-log-table">
                <thead><tr><th>گزارش</th><th>تاریخ</th><th>امروز پیمانکار</th><th>تجمعی پیمانکار</th></tr></thead>
                <tbody>
                  ${(sourceLogs.length ? sourceLogs : [log]).map((item) => `
                    <tr>
                      <td>${esc(item?.log_no || "-")}</td>
                      <td>${esc(item?.log_date || "-")}</td>
                      <td>${esc(item?.contractor_today_quantity ?? "-")}</td>
                      <td>${esc(item?.contractor_cumulative_quantity ?? "-")}</td>
                    </tr>
                  `).join("")}
                </tbody>
              </table>
            </div>
          </section>
        </div>
      </aside>
    </div>
  `;
  const drawer = q(root, ".pc-source-drawer-shell");
  drawer?.querySelectorAll("[data-pc-action='close-drawer']").forEach((button) => {
    button.addEventListener("click", (ev) => {
      ev.preventDefault();
      ev.stopPropagation();
      closeSourceDrawer(root);
    });
  });
  drawer?.addEventListener("keydown", (ev) => {
    if (ev.key !== "Escape") return;
    ev.preventDefault();
    ev.stopPropagation();
    closeSourceDrawer(root);
  });
  window.setTimeout(() => q(root, ".pc-source-drawer-panel")?.focus(), 0);
}
function closeSourceDrawer(root: HTMLElement): void {
  q(root, "[data-pc-drawer]")!.innerHTML = "";
  document.body.classList.remove("pc-source-drawer-open");
}
function closeRowMenus(root: HTMLElement): void {
  root.querySelectorAll<HTMLElement>("[data-pc-row-menu].is-open").forEach((menuEl) => {
    menuEl.classList.remove("is-open");
    menuEl.querySelector<HTMLElement>("[data-pc-action='toggle-row-menu']")?.setAttribute("aria-expanded", "false");
  });
}
function toggleRowMenu(root: HTMLElement, triggerEl: HTMLElement | null): void {
  const menuEl = triggerEl?.closest?.("[data-pc-row-menu]");
  if (!(menuEl instanceof HTMLElement)) return;
  const shouldOpen = !menuEl.classList.contains("is-open");
  closeRowMenus(root);
  if (!shouldOpen) return;
  menuEl.classList.add("is-open");
  triggerEl?.setAttribute("aria-expanded", "true");
}
function syncSectionChrome(root: HTMLElement, key: string): void {
  const section = currentSection(key);
  root.dataset.pcSection = section;
  root.querySelectorAll("[data-pc-section]").forEach((btn) => {
    btn.classList.toggle("active", (btn as HTMLElement).dataset.pcSection === section);
  });
  root.querySelectorAll("[data-pc-activity-only]").forEach((el) => {
    (el as HTMLElement).hidden = section !== "activity";
  });
  root.querySelectorAll("[data-pc-material-only]").forEach((el) => {
    (el as HTMLElement).hidden = section !== "material";
  });
  root.querySelectorAll("[data-pc-activity-filter]").forEach((el) => {
    (el as HTMLElement).hidden = section !== "activity";
  });
  root.querySelectorAll("[data-pc-material-filter]").forEach((el) => {
    (el as HTMLElement).hidden = section !== "material";
  });
  const title = q(root, "[data-pc-section-title]");
  if (title) title.textContent = section === "activity" ? "جدول اندازه‌گیری فعالیت‌ها" : "جدول بالانس مصالح";
  const hint = q(root, "[data-pc-section-hint]");
  if (hint) {
    hint.textContent = section === "activity"
      ? "ردیف‌های فعالیت گزارش‌های کارگاهی برای ثبت مقدار مشاور، QC و نهایی‌سازی اندازه‌گیری."
      : "ردیف‌های مصالح گزارش‌های کارگاهی برای کنترل ورودی، مصرف و مانده/تجمعی متریال.";
  }
}
function renderShell(root: HTMLElement, key: string, deps: ProjectControlUiDeps): void {
  if (root.dataset.pcReady === "1") return;
  root.dataset.pcReady = "1";
  setSection(key, state[key]?.section || DEFAULT_SECTION);
  root.innerHTML = `
    <div class="module-card module-card-flat">
      <div class="module-toolbar">
        <div>
          <h3 class="module-title"><span class="material-icons-round">monitoring</span> کنترل پروژه</h3>
          <p class="module-subtitle">دو میز عملیاتی: فعالیت برای اندازه‌گیری و QC، مصالح برای بالانس متریال.</p>
        </div>
        <div class="module-actions">
          <button class="btn btn-primary" data-pc-action="run"><span class="material-icons-round">manage_search</span> اجرای گزارش</button>
          <button class="btn" data-pc-action="csv" data-pc-material-only><span class="material-icons-round">download</span> CSV مصالح</button>
          <button class="btn" data-pc-action="csv-wide" data-pc-activity-only><span class="material-icons-round">download</span> CSV wide</button>
          <button class="btn" data-pc-action="csv-long" data-pc-activity-only><span class="material-icons-round">download</span> CSV long</button>
          <button class="btn" data-pc-action="copy"><span class="material-icons-round">content_copy</span> لینک PowerBI</button>
        </div>
      </div>
      <div class="segmented-control pc-sections">
        ${sections.map((s) => `<button type="button" class="${s.key === currentSection(key) ? "active" : ""}" data-pc-section="${esc(s.key)}">${esc(s.label)}</button>`).join("")}
      </div>
      <div class="module-filter-bar compact pc-filter-grid">
        <input class="form-control pc-filter-wide" data-pc-filter="search" placeholder="جستجو در شماره، سازمان، قرارداد، فعالیت یا مصالح...">
        <input class="form-control" data-pc-filter="project" placeholder="کد پروژه">
        <input class="form-control" data-pc-filter="discipline" placeholder="دیسیپلین">
        <select class="form-control" data-pc-filter="status" data-pc-material-filter>
          <option value="">همه وضعیت‌های گزارش</option>
          <option value="DRAFT">پیش‌نویس</option>
          <option value="SUBMITTED">ارسال‌شده</option>
          <option value="VERIFIED">تاییدشده</option>
          <option value="CLOSED">بسته‌شده</option>
        </select>
        <input class="form-control" type="date" data-pc-filter="date_from">
        <input class="form-control" type="date" data-pc-filter="date_to">
        <input class="form-control" data-pc-filter="activity_code" data-pc-activity-filter placeholder="کد فعالیت">
        <input class="form-control" data-pc-filter="pms_template_code" data-pc-activity-filter placeholder="PMS">
        <select class="form-control" data-pc-filter="qc_status" data-pc-activity-filter><option value="">همه QC</option><option>PENDING</option><option>PASSED</option><option>FAILED</option><option>NA</option></select>
        <select class="form-control" data-pc-filter="measurement_status" data-pc-activity-filter><option value="">همه اندازه‌گیری‌ها</option><option>DRAFT</option><option>MEASURED</option><option>VERIFIED</option></select>
        <select class="form-control" data-pc-filter="page_size"><option>50</option><option>100</option><option>200</option></select>
      </div>
      <div class="edms-info-grid" data-pc-kpis></div>
      <div class="module-table-title pc-table-title">
        <div>
          <b data-pc-section-title>جدول اندازه‌گیری فعالیت‌ها</b>
          <p data-pc-section-hint class="module-subtitle">ردیف‌های فعالیت گزارش‌های کارگاهی برای ثبت مقدار مشاور، QC و نهایی‌سازی اندازه‌گیری.</p>
        </div>
        <b data-pc-count>0 ردیف</b>
      </div>
      <div class="table-responsive" data-pc-table></div>
      <div class="pc-pagination" data-pc-pagination></div>
      <div data-pc-drawer></div>
    </div>
  `;
  syncSectionChrome(root, key);
  root.addEventListener("pointerdown", (ev) => {
    const target = ev.target as HTMLElement;
    if (!target.closest(PC_INTERACTIVE_SELECTOR)) return;
    ev.stopPropagation();
  });
  root.addEventListener("click", async (ev) => {
    const target = ev.target as HTMLElement;
    const actionEl = target.closest("[data-pc-action]") as HTMLElement | null;
    if (!actionEl && target.closest(PC_INTERACTIVE_SELECTOR)) {
      ev.stopPropagation();
      return;
    }
    const sectionEl = target.closest("[data-pc-section]") as HTMLElement | null;
    if (sectionEl) {
      setSection(key, sectionEl.dataset.pcSection);
      setCurrentPage(key, 1);
      syncSectionChrome(root, key);
      void load(root, key, deps, { force: true });
      return;
    }
    if (!actionEl) {
      if (!target.closest("[data-pc-row-menu]")) closeRowMenus(root);
      return;
    }
    const action = actionEl.dataset.pcAction || "";
    if (action === "toggle-row-menu") {
      ev.preventDefault();
      ev.stopPropagation();
      toggleRowMenu(root, actionEl);
      return;
    }
    closeRowMenus(root);
    if (action === "run") {
      setCurrentPage(key, 1);
      void load(root, key, deps, { force: true });
    }
    if (action === "page-prev") {
      setCurrentPage(key, currentPage(key) - 1);
      void load(root, key, deps, { force: true });
    }
    if (action === "page-next") {
      setCurrentPage(key, currentPage(key) + 1);
      void load(root, key, deps, { force: true });
    }
    if (action === "csv") {
      if (currentSection(key) === "activity") window.open(csvUrl("wide", measurementParams(root)), "_blank");
      else window.open(`/api/v1/site-logs/reports/table.csv?${reportParams(root, key)}`, "_blank");
    }
    if (action === "csv-wide") window.open(csvUrl("wide", measurementParams(root)), "_blank");
    if (action === "csv-long") window.open(csvUrl("long", measurementParams(root)), "_blank");
    if (action === "copy") {
      const url = currentSection(key) === "activity"
        ? `${window.location.origin}${csvUrl("long", measurementParams(root))}`
        : `${window.location.origin}/api/v1/site-logs/reports/table.csv?${reportParams(root, key)}`;
      navigator.clipboard?.writeText(url);
      deps.showToast("لینک فیلترشده برای PowerBI کپی شد.", "success");
    }
    if (action === "finalize") {
      try {
        await transitionMeasurement(Number(actionEl.dataset.rowId || 0), "VERIFIED", deps);
        deps.showToast("ردیف فعالیت نهایی شد.", "success");
        void load(root, key, deps, { force: true });
      } catch (err) {
        deps.showToast(err instanceof Error ? err.message : "نهایی‌سازی انجام نشد.", "error");
      }
    }
    if (action === "source") {
      try {
        renderSourceDrawer(root, await getSourceReport(Number(actionEl.dataset.rowId || 0), deps));
      } catch (err) {
        deps.showToast(err instanceof Error ? err.message : "گزارش مبدا دریافت نشد.", "error");
      }
    }
    if (action === "close-drawer") closeSourceDrawer(root);
  });
  root.addEventListener("change", (ev) => {
    const target = ev.target as HTMLElement;
    if (target.matches("[data-pcm-qc-feedback-station]")) {
      ev.stopPropagation();
      syncActivityQcFeedbackStatus(target as HTMLSelectElement);
      return;
    }
    if (target.matches("[data-pcm-qc-feedback-status]")) {
      ev.stopPropagation();
      void saveActivityQcFeedback(root, key, deps, target as HTMLSelectElement);
      return;
    }
    if (target.matches(MEASUREMENT_FIELD_SELECTOR)) {
      ev.stopPropagation();
      void saveField(root, key, deps, target as HTMLInputElement | HTMLSelectElement);
      return;
    }
    if (target.matches("[data-pc-filter]")) {
      setCurrentPage(key, 1);
      void load(root, key, deps, { force: true });
    }
  });
  root.addEventListener("input", (ev) => {
    const target = ev.target as HTMLElement;
    if (!target.matches(MEASUREMENT_FIELD_SELECTOR)) return;
    ev.stopPropagation();
  });
  root.addEventListener("keydown", (ev) => {
    const target = ev.target as HTMLElement;
    if (ev.key === "Escape") {
      closeRowMenus(root);
      closeSourceDrawer(root);
      return;
    }
    if (ev.key !== "Enter" || !target.matches(MEASUREMENT_FIELD_SELECTOR)) return;
    ev.preventDefault();
    ev.stopPropagation();
    void saveField(root, key, deps, target as HTMLInputElement | HTMLSelectElement);
    (target as HTMLInputElement | HTMLSelectElement).blur();
  });
  root.addEventListener("focusout", (ev) => {
    const target = ev.target as HTMLElement;
    if (!target.matches(MEASUREMENT_FIELD_SELECTOR)) return;
    window.setTimeout(() => {
      if (activeMeasurementField(root)) return;
      if (!state[key]?.deferredLoad) return;
      void load(root, key, deps, { force: true });
    }, 0);
  });
}
async function open(moduleKey: string, tabKey: string, deps: ProjectControlUiDeps): Promise<boolean> {
  const root = rootFor(moduleKey, tabKey);
  if (!root) return false;
  const key = keyOf(moduleKey, tabKey);
  state[key] ||= {};
  setSection(key, state[key]?.section || DEFAULT_SECTION);
  renderShell(root, key, deps);
  if (!state[key].hasLoaded && !state[key].loading) {
    await load(root, key, deps);
  } else {
    syncSectionChrome(root, key);
  }
  return true;
}
export function createProjectControlUiBridge(): ProjectControlUiBridge {
  return {
    async onTabOpened(moduleKey, tabKey, deps) {
      return open(moduleKey, tabKey, deps);
    },
    async initModule(moduleKey, deps) {
      const roots = document.querySelectorAll(`.project-control-root[data-module="${normalize(moduleKey)}"][data-tab]`);
      for (const root of Array.from(roots)) {
        await open(moduleKey, (root as HTMLElement).dataset.tab || "control", deps);
      }
      return roots.length > 0;
    },
  };
}
