import { formatShamsiDate, formatShamsiDateTime } from "./persian_datetime";

export interface PermitQcStateBridge {
  esc(value: unknown): string;
  statusClass(value: unknown): string;
  renderRows(body: HTMLElement | null, rows: Record<string, unknown>[], canEdit: boolean): boolean;
  renderStations(host: HTMLElement | null, stations: Record<string, unknown>[], canReview: boolean): boolean;
  renderTimeline(host: HTMLElement | null, rows: Record<string, unknown>[]): boolean;
  renderTemplates(host: HTMLElement | null, rows: Record<string, unknown>[], selectedTemplateId?: number, advanced?: boolean): boolean;
}

function esc(value: unknown): string {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/\"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function statusClass(value: unknown): string {
  return String(value ?? "").trim().toLowerCase().replace(/_/g, "-");
}

function asRows(value: unknown): Record<string, unknown>[] {
  return Array.isArray(value) ? (value as Record<string, unknown>[]) : [];
}

function renderRows(body: HTMLElement | null, rows: Record<string, unknown>[], canEdit: boolean): boolean {
  if (!(body instanceof HTMLElement)) return false;
  if (!Array.isArray(rows) || !rows.length) {
    body.innerHTML = `<tr><td colspan="8" class="center-text" style="padding:28px;color:#64748b;">پرمیتی یافت نشد.</td></tr>`;
    return true;
  }
  body.innerHTML = rows
    .map((row, index) => {
      const permitId = Number(row.id || 0);
      const actions =
        row.allowed_actions && typeof row.allowed_actions === "object"
          ? (row.allowed_actions as Record<string, unknown>)
          : {};
      const allowSubmit = Boolean(actions.submit);
      const allowResubmit = Boolean(actions.resubmit);
      const allowCancel = Boolean(actions.cancel);
      const allowUpdate = Boolean(actions.update);
      const requiredTotal = Number(row.required_station_total || 0);
      const requiredApproved = Number(row.required_station_approved || 0);
      const progressPercent = requiredTotal > 0 ? Math.max(0, Math.min(100, Math.round((requiredApproved / requiredTotal) * 100))) : 0;
      const scopeItems = [
        row.project_code ? `<span>${esc(row.project_code)}</span>` : "",
        row.discipline_code ? `<span>${esc(row.discipline_code)}</span>` : "",
        row.topic_code ? `<span>${esc(row.topic_code)}</span>` : "",
      ].filter(Boolean).join("");
      const contractTitle = row.contract_number || row.organization_contract_number || "-";
      const updatedBy = row.updated_by_name || row.created_by_name || "";
      return `
        <tr class="permit-qc-table-row">
          <td><span class="permit-qc-row-index">${index + 1}</span></td>
          <td>
            <button type="button" class="permit-qc-row-title" data-pqc-action="open-detail" data-pqc-id="${permitId}">
              <span class="permit-qc-row-no">${esc(row.permit_no || "-")}</span>
              <strong title="${esc(row.title || "-")}">${esc(row.title || "-")}</strong>
              <small>${esc(row.wall_name || row.floor_label || row.template_assignment_template_name || "-")}</small>
            </button>
          </td>
          <td>
            <div class="permit-qc-scope-tags">${scopeItems || `<span>-</span>`}</div>
            <div class="permit-qc-muted-line">${esc(row.contract_block || "-")}</div>
          </td>
          <td>
            <div class="permit-qc-contract-cell">
              <strong>${esc(contractTitle)}</strong>
              <span>${esc(row.contract_subject || "-")}</span>
              <small>${esc(row.work_package || "-")}</small>
            </div>
          </td>
          <td><span class="module-crud-status is-${statusClass(row.status_code)}">${esc(row.status_code || "-")}</span></td>
          <td>
            <div class="permit-qc-date-cell">
              <span>${esc(formatShamsiDate(row.permit_date))}</span>
              <small>${esc(formatShamsiDateTime(row.updated_at))}</small>
              ${updatedBy ? `<small>${esc(updatedBy)}</small>` : ""}
            </div>
          </td>
          <td>
            <div class="permit-qc-progress-cell">
              <div class="permit-qc-progress-bar"><span style="width:${progressPercent}%"></span></div>
              <span>${requiredApproved}/${requiredTotal}</span>
            </div>
          </td>
          <td>
            <div class="archive-row-menu" data-pqc-row-menu>
              <button class="btn-archive-icon archive-row-menu-trigger" type="button" title="عملیات" data-pqc-action="toggle-row-menu" aria-expanded="false">
                <span class="material-icons-round">more_vert</span>
              </button>
              <div class="archive-row-menu-dropdown">
                <button class="archive-row-menu-item" type="button" data-pqc-action="open-detail" data-pqc-id="${permitId}">
                  <span class="material-icons-round">visibility</span>
                  <span>جزئیات</span>
                </button>
                <button class="archive-row-menu-item" type="button" data-pqc-action="open-print" data-pqc-id="${permitId}">
                  <span class="material-icons-round">print</span>
                  <span>چاپ</span>
                </button>
                ${
                  canEdit && allowUpdate
                    ? `<button class="archive-row-menu-item" type="button" data-pqc-action="open-edit" data-pqc-id="${permitId}"><span class="material-icons-round">edit</span><span>ویرایش</span></button>`
                    : ""
                }
                ${
                  allowSubmit
                    ? `<button class="archive-row-menu-item" type="button" data-pqc-action="submit" data-pqc-id="${permitId}"><span class="material-icons-round">send</span><span>ارسال</span></button>`
                    : ""
                }
                ${
                  allowResubmit
                    ? `<button class="archive-row-menu-item" type="button" data-pqc-action="resubmit" data-pqc-id="${permitId}"><span class="material-icons-round">published_with_changes</span><span>ارسال مجدد</span></button>`
                    : ""
                }
                ${
                  allowCancel
                    ? `<button class="archive-row-menu-item" type="button" data-pqc-action="cancel" data-pqc-id="${permitId}"><span class="material-icons-round">cancel</span><span>لغو</span></button>`
                    : ""
                }
              </div>
            </div>
          </td>
        </tr>
      `;
    })
    .join("");
  return true;
}

function renderCheckValue(row: Record<string, unknown>): string {
  const checkType = String(row.check_type || "").trim().toUpperCase();
  if (checkType === "BOOLEAN") return String(row.value_bool ?? "-");
  if (checkType === "NUMBER") return String(row.value_number ?? "-");
  if (checkType === "DATE") return String(formatShamsiDate(row.value_date) || "-");
  return String(row.value_text || "-");
}

function renderCheckInput(row: Record<string, unknown>): string {
  const checkId = Number(row.id || 0);
  const checkType = String(row.check_type || "").trim().toUpperCase();
  const base = `data-pqc-check-input data-pqc-check-id="${checkId}" data-pqc-check-type="${esc(checkType || "TEXT")}"`;
  if (checkType === "BOOLEAN") {
    const raw = row.value_bool;
    return `
      <select class="module-crud-select" ${base}>
        <option value="">-</option>
        <option value="true"${raw === true ? " selected" : ""}>OK</option>
        <option value="false"${raw === false ? " selected" : ""}>Not OK</option>
      </select>
    `;
  }
  if (checkType === "NUMBER") {
    return `<input class="module-crud-input" type="number" step="any" ${base} value="${esc(row.value_number ?? "")}">`;
  }
  if (checkType === "DATE") {
    const value = String(row.value_date || "").slice(0, 10);
    return `<input class="module-crud-input" type="date" ${base} value="${esc(value)}">`;
  }
  return `<input class="module-crud-input" type="text" ${base} value="${esc(row.value_text || "")}">`;
}

function renderStations(host: HTMLElement | null, stations: Record<string, unknown>[], canReview: boolean): boolean {
  if (!(host instanceof HTMLElement)) return false;
  if (!stations.length) {
    host.innerHTML = `<div class="permit-qc-empty">ایستگاه کنترلی ثبت نشده است.</div>`;
    return true;
  }
  host.innerHTML = stations
    .map((station) => {
      const stationId = Number(station.id || 0);
      const checks = asRows(station.checks);
      const checkRows = checks
        .map(
          (check) => `
            <tr>
              <td>${esc(check.check_code || "-")}</td>
              <td>${esc(check.check_label || "-")}</td>
              <td>${esc(check.check_type || "-")}</td>
              <td>${canReview ? renderCheckInput(check) : esc(renderCheckValue(check))}</td>
              <td>${esc(check.note || "-")}</td>
            </tr>
          `
        )
        .join("");
      return `
        <div class="permit-qc-station-card">
          <div class="permit-qc-station-head">
            <strong>${esc(station.station_label || station.station_key || "-")}</strong>
            <span class="module-crud-status is-${statusClass(station.status_code)}">${esc(station.status_code || "-")}</span>
          </div>
          <div class="permit-qc-station-meta">
            <span>سازمان: ${esc(station.organization_name || station.organization_id || "-")}</span>
            <span>تاریخ بررسی: ${esc(formatShamsiDateTime(station.reviewed_at))}</span>
          </div>
          ${
            canReview
              ? `
            <div class="permit-qc-station-actions">
              <button type="button" class="btn-archive-icon" data-pqc-action="review-station" data-pqc-station-id="${stationId}" data-pqc-review-action="approve">تایید</button>
              <button type="button" class="btn-archive-icon" data-pqc-action="review-station" data-pqc-station-id="${stationId}" data-pqc-review-action="return">عودت</button>
              <button type="button" class="btn-archive-icon" data-pqc-action="review-station" data-pqc-station-id="${stationId}" data-pqc-review-action="reject">رد</button>
            </div>
            `
              : ""
          }
          <div class="table-wrap">
            <table class="archive-table">
              <thead>
                <tr>
                  <th>کد</th>
                  <th>شرح کنترل</th>
                  <th>نوع</th>
                  <th>مقدار</th>
                  <th>یادداشت</th>
                </tr>
              </thead>
              <tbody>${checkRows || `<tr><td colspan="5" class="text-center muted">کنترلی ثبت نشده است.</td></tr>`}</tbody>
            </table>
          </div>
        </div>
      `;
    })
    .join("");
  return true;
}

function renderTimeline(host: HTMLElement | null, rows: Record<string, unknown>[]): boolean {
  if (!(host instanceof HTMLElement)) return false;
  if (!rows.length) {
    host.innerHTML = `<div class="permit-qc-empty">گردش وضعیتی ثبت نشده است.</div>`;
    return true;
  }
  host.innerHTML = rows
    .map(
      (row) => `
      <div class="permit-qc-event">
        <div class="permit-qc-event-head">
          <strong>${esc(row.event_type || "-")}</strong>
          <span>${esc(formatShamsiDateTime(row.created_at))}</span>
        </div>
        <div class="permit-qc-event-meta">${esc(row.created_by_name || row.created_by_id || "-")} | ${esc(row.from_status_code || "-")} -> ${esc(row.to_status_code || "-")}</div>
        <div class="permit-qc-event-note">${esc(row.note || "-")}</div>
      </div>
    `
    )
    .join("");
  return true;
}

function renderTemplates(
  host: HTMLElement | null,
  rows: Record<string, unknown>[],
  selectedTemplateId = 0,
  advanced = false
): boolean {
  if (!(host instanceof HTMLElement)) return false;
  if (!rows.length) {
    host.innerHTML = `<div class="permit-qc-empty">الگویی یافت نشد.</div>`;
    return true;
  }
  host.innerHTML = rows
    .map((row) => {
      const rowId = Number(row.id || 0);
      const stations = Number(row.station_count || 0);
      const checks = Number(row.check_count || 0);
      const selected = rowId > 0 && rowId === Number(selectedTemplateId || 0);
      return `
        <div class="permit-qc-template-card permit-qc-template-master-card${selected ? " is-selected" : ""}" data-pqc-template-id="${rowId}">
          <div class="permit-qc-template-head">
            <strong>${esc(row.name || "-")}</strong>
            <div class="permit-qc-template-head-actions">
              <button type="button" class="btn-archive-icon${selected ? " is-selected" : ""}" data-pqc-template-select="${rowId}">${selected ? "انتخاب‌شده" : "انتخاب"}</button>
              <span class="module-crud-status is-${statusClass(row.is_active ? "active" : "inactive")}">${row.is_active ? "فعال" : "غیرفعال"}</span>
            </div>
          </div>
          <div class="permit-qc-template-meta">
            ${advanced ? `<span>کد: ${esc(row.code || "-")}</span>` : ""}
            ${advanced ? `<span>پروژه: ${esc(row.project_code || "همه")}</span>` : ""}
            ${advanced ? `<span>دیسیپلین: ${esc(row.discipline_code || "همه")}</span>` : ""}
            <span>رسته: ${esc(row.topic_category_label || row.topic_category_code || "همه")}</span>
            <span>موضوع: ${esc(row.topic_label || row.topic_code || "-")}</span>
            <span>ایستگاه‌ها: ${stations}</span>
            <span>کنترل‌ها: ${checks}</span>
          </div>
        </div>
      `;
    })
    .join("");
  return true;
}

export function createPermitQcStateBridge(): PermitQcStateBridge {
  return {
    esc,
    statusClass,
    renderRows,
    renderStations,
    renderTimeline,
    renderTemplates,
  };
}
