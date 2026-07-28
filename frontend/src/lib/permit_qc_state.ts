import { formatShamsiDate, formatShamsiDateTime } from "./persian_datetime";

export interface PermitQcStateBridge {
  esc(value: unknown): string;
  statusClass(value: unknown): string;
  renderRows(body: HTMLElement | null, rows: Record<string, unknown>[], canEdit: boolean, offset?: number): boolean;
  renderStations(host: HTMLElement | null, stations: Record<string, unknown>[], canReview: boolean, moduleKey?: string): boolean;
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

function permitStatusLabel(value: unknown): string {
  const status = String(value ?? "").trim().toUpperCase();
  const labels: Record<string, string> = {
    DRAFT: "پیش‌نویس",
    SUBMITTED: "ارسال‌شده",
    UNDER_REVIEW: "در حال بررسی",
    RETURNED: "عودت‌شده",
    APPROVED: "تاییدشده",
    REJECTED: "ردشده",
    CANCELLED: "لغوشده",
    CONTRACTOR_DRAFT: "در اختیار پیمانکار",
    INSPECTION_REQUESTED: "درخواست بازرسی شده",
    RETURNED_TO_CONTRACTOR: "عودت‌شده به پیمانکار",
    APPROVED_LOCKED: "تایید و قفل‌شده",
  };
  return labels[status] || status || "-";
}

export type PermitDisplayStatus = {
  code: string;
  label: string;
};

function countField(row: Record<string, unknown> | null, field: string): number {
  return Math.max(0, Number(row?.[field] || 0) || 0);
}

function boolField(row: Record<string, unknown> | null, field: string): boolean {
  return row?.[field] === true || row?.[field] === "true" || row?.[field] === 1 || row?.[field] === "1";
}

export function permitDisplayStatus(value: Record<string, unknown> | unknown): PermitDisplayStatus {
  const row = value && typeof value === "object" && !Array.isArray(value) ? (value as Record<string, unknown>) : null;
  const status = String(row ? row.status_code : value ?? "").trim().toUpperCase();
  if (status === "DRAFT") return { code: "DRAFT", label: "پیش‌نویس" };
  if (status === "APPROVED") return { code: "APPROVED", label: "تاییدشده" };
  if (status === "REJECTED") return { code: "REJECTED", label: "ردشده" };
  if (status === "CANCELLED") return { code: "CANCELLED", label: "لغوشده" };

  const hasReturned =
    status === "RETURNED" ||
    countField(row, "required_station_returned") > 0 ||
    boolField(row, "has_contractor_action_required");

  const hasRequested =
    status === "UNDER_REVIEW" ||
    countField(row, "required_station_requested") > 0 ||
    boolField(row, "has_consultant_action_required");
  const contractorOpen =
    countField(row, "station_contractor_open") ||
    countField(row, "required_station_contractor") ||
    countField(row, "required_station_returned");
  const consultantOpen =
    countField(row, "station_consultant_open") ||
    countField(row, "required_station_requested");
  const activeWorkflow = ["SUBMITTED", "UNDER_REVIEW", "RETURNED"].includes(status) || hasReturned || hasRequested;
  if (activeWorkflow && row && (contractorOpen > 0 || consultantOpen > 0)) {
    const code = consultantOpen > 0 ? "UNDER_REVIEW" : hasReturned ? "RETURNED" : "ISSUED";
    return { code, label: `پیمانکار ${contractorOpen} / مشاور ${consultantOpen}` };
  }
  if (hasReturned) return { code: "RETURNED", label: "عودت‌شده" };
  if (hasRequested) return { code: "UNDER_REVIEW", label: "در حال بازبینی مشاور" };

  if (status === "SUBMITTED") return { code: "ISSUED", label: "صادر شده" };
  return { code: status || "NEUTRAL", label: permitStatusLabel(status) };
}

function stationStatusCode(value: unknown): string {
  return String(value ?? "").trim().toUpperCase();
}

function asRows(value: unknown): Record<string, unknown>[] {
  return Array.isArray(value) ? (value as Record<string, unknown>[]) : [];
}

function renderRows(body: HTMLElement | null, rows: Record<string, unknown>[], canEdit: boolean, offset = 0): boolean {
  if (!(body instanceof HTMLElement)) return false;
  if (!Array.isArray(rows) || !rows.length) {
    body.innerHTML = `<tr><td colspan="9" class="center-text" style="padding:28px;color:#64748b;">پرمیتی یافت نشد.</td></tr>`;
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
      const creatorName = row.created_by_name || row.creator_name || row.created_by_id || "-";
      const creatorOrg = row.creator_org_label || row.creator_org_name || row.contractor_org_label || row.contractor_org_name || "";
      const displayStatus = permitDisplayStatus(row);
      return `
        <tr class="permit-qc-table-row">
          <td><span class="permit-qc-row-index">${offset + index + 1}</span></td>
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
          <td><span class="module-crud-status is-${statusClass(displayStatus.code)}">${esc(displayStatus.label)}</span></td>
          <td>
            <div class="permit-qc-date-cell">
              <strong>${esc(creatorName)}</strong>
              ${creatorOrg ? `<small>${esc(creatorOrg)}</small>` : ""}
            </div>
          </td>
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
                    ? `<button class="archive-row-menu-item" type="button" data-pqc-action="submit" data-pqc-id="${permitId}"><span class="material-icons-round">send</span><span>صدور پرمیت</span></button>`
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
  if (checkType === "BOOLEAN") {
    if (row.value_bool === true) return "قبول";
    if (row.value_bool === false) return "مردود";
    return "-";
  }
  if (checkType === "NUMBER") return String(row.value_number ?? "-");
  if (checkType === "DATE") return String(formatShamsiDate(row.value_date) || "-");
  return String(row.value_text || "-");
}

function renderCheckInput(row: Record<string, unknown>): string {
  const checkId = Number(row.id || 0);
  const checkType = String(row.check_type || "").trim().toUpperCase();
  const required = row.is_required !== false;
  const label = String(row.check_label || row.check_code || "").trim() || "آیتم اجباری";
  const base = `data-pqc-check-input data-pqc-check-id="${checkId}" data-pqc-check-type="${esc(checkType || "TEXT")}" data-pqc-check-required="${required ? "1" : "0"}" data-pqc-check-label="${esc(label)}"`;
  if (checkType === "BOOLEAN") {
    const raw = row.value_bool;
    return `
      <select class="module-crud-select" ${base}>
        <option value="">-</option>
        <option value="true"${raw === true ? " selected" : ""}>قبول</option>
        <option value="false"${raw === false ? " selected" : ""}>مردود</option>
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

type CheckResultRole = "contractor" | "consultant";

function qcRoleValue(row: Record<string, unknown>, role: CheckResultRole, suffix: string): unknown {
  if (role === "contractor") return row[`contractor_${suffix}`];
  const consultantValue = row[`consultant_${suffix}`];
  return consultantValue !== undefined ? consultantValue : row[suffix];
}

function qcRoleNote(row: Record<string, unknown>, role: CheckResultRole): string {
  if (role === "contractor") return String(row.contractor_note || "");
  return String(row.consultant_note ?? row.note ?? "");
}

function renderQcCheckValue(row: Record<string, unknown>, role: CheckResultRole): string {
  const checkType = String(row.check_type || "").trim().toUpperCase();
  if (checkType === "BOOLEAN") {
    const value = qcRoleValue(row, role, "value_bool");
    if (value === true) return "قبول";
    if (value === false) return "مردود";
    return "-";
  }
  if (checkType === "NUMBER") return String(qcRoleValue(row, role, "value_number") ?? "-");
  if (checkType === "DATE") return String(formatShamsiDate(qcRoleValue(row, role, "value_date")) || "-");
  return String(qcRoleValue(row, role, "value_text") || "-");
}

function renderQcCheckInput(row: Record<string, unknown>, role: CheckResultRole): string {
  const checkId = Number(row.id || 0);
  const checkType = String(row.check_type || "").trim().toUpperCase();
  const required = row.is_required !== false;
  const label = String(row.check_label || row.check_code || "").trim() || "آیتم اجباری";
  const inputAttr = role === "contractor" ? "data-pqc-contractor-check-input" : "data-pqc-check-input";
  const base = `${inputAttr} data-pqc-check-id="${checkId}" data-pqc-check-type="${esc(checkType || "TEXT")}" data-pqc-check-required="${required ? "1" : "0"}" data-pqc-check-label="${esc(label)}"`;
  if (checkType === "BOOLEAN") {
    const raw = qcRoleValue(row, role, "value_bool");
    return `
      <select class="module-crud-select" ${base}>
        <option value="">-</option>
        <option value="true"${raw === true ? " selected" : ""}>قبول</option>
        <option value="false"${raw === false ? " selected" : ""}>مردود</option>
      </select>
    `;
  }
  if (checkType === "NUMBER") {
    return `<input class="module-crud-input" type="number" step="any" ${base} value="${esc(qcRoleValue(row, role, "value_number") ?? "")}">`;
  }
  if (checkType === "DATE") {
    const value = String(qcRoleValue(row, role, "value_date") || "").slice(0, 10);
    return `<input class="module-crud-input" type="date" ${base} value="${esc(value)}">`;
  }
  return `<input class="module-crud-input" type="text" ${base} value="${esc(qcRoleValue(row, role, "value_text") || "")}">`;
}

function renderQcCheckNote(row: Record<string, unknown>, role: CheckResultRole): string {
  return qcRoleNote(row, role) || "-";
}

function renderQcCheckNoteInput(row: Record<string, unknown>, role: CheckResultRole): string {
  const checkId = Number(row.id || 0);
  const noteAttr = role === "contractor" ? "data-pqc-contractor-check-note" : "data-pqc-check-note";
  return `<textarea class="module-crud-input permit-qc-check-note" rows="1" ${noteAttr} data-pqc-check-note-id="${checkId}" placeholder="یادداشت">${esc(qcRoleNote(row, role))}</textarea>`;
}

function renderStationDocuments(
  station: Record<string, unknown>,
  options: { canUpload: boolean; module: string },
): string {
  const { canUpload, module } = options;
  const stationId = Number(station.id || 0);
  const documents = asRows(station.required_documents || station.documents);
  if (!documents.length) return "";
  const missingRequired = documents.filter((doc) => doc.is_required !== false && Number(doc.attachment_count || 0) <= 0);
  return `
    <div class="permit-qc-station-documents">
      <div class="permit-qc-station-documents-head">
        <strong>مدارک الزامی / مدارک QC</strong>
        <span>${missingRequired.length ? `${missingRequired.length} مدرک الزامی ناقص` : "مدارک الزامی تکمیل است"}</span>
      </div>
      <div class="permit-qc-station-document-list">
        ${documents
          .map((doc) => {
            const docId = Number(doc.id || 0);
            const attachmentCount = Number(doc.attachment_count || 0);
            const isRequired = doc.is_required !== false;
            const isMissing = isRequired && attachmentCount <= 0;
            const attachments = asRows(doc.attachments);
            return `
              <div class="permit-qc-station-document${isMissing ? " is-missing" : ""}" data-pqc-station-document-id="${docId}" data-pqc-required-document-missing="${isMissing ? "1" : "0"}">
                <div class="permit-qc-station-document-main">
                  <strong>${esc(doc.document_label || doc.document_code || "مدرک QC")}</strong>
                  <span>${esc(doc.document_code || "-")} | ${isRequired ? "اجباری" : "اختیاری"} | ${attachmentCount} فایل</span>
                </div>
                <div class="permit-qc-station-document-files">
                  ${
                    attachments.length
                      ? attachments
                          .map((attachment) => {
                            const attachmentId = Number(attachment.id || 0);
                            return `<button type="button" class="permit-qc-attachment-download" data-pqc-action="download-attachment" data-pqc-module="${esc(module)}" data-pqc-attachment-id="${attachmentId}">${esc(attachment.file_name || "فایل")}</button>`;
                          })
                          .join("")
                      : `<span class="permit-qc-muted-text">${isMissing ? "مدرک الزامی پیوست نشده است." : "فایلی پیوست نشده است."}</span>`
                  }
                </div>
                ${
                  canUpload
                    ? `
                  <div class="permit-qc-station-document-upload">
                    <input type="file" data-pqc-station-document-file="${docId}" aria-label="پیوست مدرک QC">
                    <button type="button" class="btn-archive-icon" data-pqc-action="upload-station-document" data-pqc-station-id="${stationId}" data-pqc-station-document-id="${docId}">پیوست مدرک</button>
                    <span class="permit-qc-station-document-upload-status" data-pqc-station-document-upload-status hidden></span>
                  </div>
                `
                    : ""
                }
              </div>
            `;
          })
          .join("")}
      </div>
    </div>
  `;
}

function renderStations(host: HTMLElement | null, stations: Record<string, unknown>[], canReview: boolean, moduleKey = ""): boolean {
  if (!(host instanceof HTMLElement)) return false;
  const module = String(moduleKey || "").trim().toLowerCase();
  if (!stations.length) {
    host.innerHTML = `<div class="permit-qc-empty">ایستگاه کنترلی ثبت نشده است.</div>`;
    return true;
  }
  let blockingHoldPoint: Record<string, unknown> | null = null;
  host.innerHTML = stations
    .map((station) => {
      const activeBlockingHoldPoint = blockingHoldPoint;
      const stationId = Number(station.id || 0);
      const stationStatus = stationStatusCode(station.status_code);
      const stationCanReview = canReview && stationStatus === "INSPECTION_REQUESTED";
      const isHoldPoint = Boolean(station.is_hold_point);
      const holdPointStatus = String(station.hold_point_status || "");
      const holdPointNote = String(station.hold_point_note || "");
      const holdPointReleased = holdPointStatus === "RELEASED" || stationStatus === "APPROVED_LOCKED";
      const blockedByHoldPoint =
        module === "contractor" &&
        !canReview &&
        Boolean(activeBlockingHoldPoint) &&
        ["CONTRACTOR_DRAFT", "RETURNED_TO_CONTRACTOR"].includes(stationStatus);
      const blockingHoldLabel = activeBlockingHoldPoint
        ? String(activeBlockingHoldPoint.station_label || activeBlockingHoldPoint.station_key || "Hold Point")
        : "";
      const stationCanContractorQc =
        module === "contractor" &&
        !canReview &&
        !blockedByHoldPoint &&
        ["CONTRACTOR_DRAFT", "RETURNED_TO_CONTRACTOR"].includes(stationStatus);
      const checks = asRows(station.checks);
      const stationDocuments = renderStationDocuments(station, {
        canUpload: stationCanContractorQc,
        module,
      });
      const checkRows = checks
        .map(
          (check) => `
            <tr>
              <td>${esc(check.check_code || "-")}</td>
              <td>${esc(check.check_label || "-")}</td>
              <td>${esc(check.check_type || "-")}</td>
              <td>${stationCanContractorQc ? renderQcCheckInput(check, "contractor") : esc(renderQcCheckValue(check, "contractor"))}</td>
              <td>${stationCanContractorQc ? renderQcCheckNoteInput(check, "contractor") : esc(renderQcCheckNote(check, "contractor"))}</td>
              <td>${stationCanReview ? renderQcCheckInput(check, "consultant") : esc(renderQcCheckValue(check, "consultant"))}</td>
              <td>${stationCanReview ? renderQcCheckNoteInput(check, "consultant") : esc(renderQcCheckNote(check, "consultant"))}</td>
            </tr>
          `
        )
        .join("");
      const html = `
        <div class="permit-qc-station-card${isHoldPoint ? " is-hold-point" : ""}" data-pqc-station-id="${stationId}" data-pqc-station-hold-point="${isHoldPoint ? "1" : "0"}" data-pqc-station-hold-status="${esc(holdPointStatus)}" data-pqc-station-hold-note="${esc(holdPointNote)}" data-pqc-blocked-by-hold="${blockedByHoldPoint ? "1" : "0"}">
          <div class="permit-qc-station-head">
            <strong>${esc(station.station_label || station.station_key || "-")}</strong>
            <span class="module-crud-status is-${statusClass(stationStatus)}">${esc(permitStatusLabel(stationStatus))}</span>
            ${isHoldPoint ? `<span class="permit-qc-hold-badge">${holdPointStatus === "RELEASED" ? "Hold آزاد شده" : "Hold Point"}</span>` : ""}
          </div>
          <div class="permit-qc-station-meta">
            <span>سازمان: ${esc(station.organization_name || station.organization_id || "-")}</span>
            <span>تاریخ بررسی: ${esc(formatShamsiDateTime(station.reviewed_at))}</span>
            ${isHoldPoint && holdPointNote ? `<span>${esc(holdPointNote)}</span>` : ""}
          </div>
          ${isHoldPoint ? `<div class="permit-qc-hold-warning">ادامه کار بعد از این نقطه نیازمند تایید مشاور است.</div>` : ""}
          ${
            blockedByHoldPoint
              ? `<div class="permit-qc-review-guidance is-locked">ادامه کار در این ایستگاه تا آزادسازی Hold Point قبلی «${esc(blockingHoldLabel)}» توسط مشاور مجاز نیست.</div>`
              : ""
          }
          ${stationDocuments}
          ${
            stationCanReview
              ? `
            <div class="permit-qc-review-guidance">${isHoldPoint ? "این ایستگاه Hold Point است؛ تایید آن یعنی آزادسازی ادامه کار. عودت فقط برای ایراد قابل اصلاح استفاده می‌شود." : "تایید ایستگاه: همه آیتم‌های اجباری باید تکمیل و قبول شده باشند. عودت: برای موارد قابل اصلاح و با توضیح انجام می‌شود."}</div>
            <div class="permit-qc-review-note-row">
              <label>
                <span>یادداشت بررسی</span>
                <textarea class="module-crud-input permit-qc-review-note" rows="2" data-pqc-review-note placeholder="برای عودت، علت را اینجا بنویسید. برای تایید اختیاری است."></textarea>
              </label>
              <div class="permit-qc-review-error" data-pqc-review-error hidden></div>
            </div>
            <div class="permit-qc-station-actions">
              <button type="button" class="btn-archive-icon permit-qc-review-btn is-approve" title="${isHoldPoint ? "آزادسازی Hold Point پس از تایید آیتم‌های اجباری" : "تایید ایستگاه پس از تکمیل همه آیتم‌های اجباری"}" data-pqc-action="review-station" data-pqc-station-id="${stationId}" data-pqc-review-action="approve">${isHoldPoint ? "آزادسازی / تایید ایستگاه" : "تایید ایستگاه"}</button>
              <button type="button" class="btn-archive-icon permit-qc-review-btn is-return" title="عودت پرمیت به پیمانکار؛ وارد کردن علت عودت الزامی است" data-pqc-action="review-station" data-pqc-station-id="${stationId}" data-pqc-review-action="return">عودت با توضیح</button>
            </div>
            `
              : ""
          }
          ${
            stationCanContractorQc
              ? `
            <div class="permit-qc-review-guidance">قبل از ارسال ایستگاه برای مشاور، نتیجه QC پیمانکار را برای آیتم‌های اجباری تکمیل و ذخیره کنید.</div>
            <div class="permit-qc-station-actions">
              <button type="button" class="btn-archive-icon permit-qc-review-btn is-approve" data-pqc-action="save-contractor-qc" data-pqc-station-id="${stationId}">ذخیره QC پیمانکار</button>
              <button type="button" class="btn-archive-icon permit-qc-review-btn" data-pqc-action="request-inspection" data-pqc-station-id="${stationId}">ارسال برای بازرسی</button>
            </div>
            `
              : ""
          }
          ${
            stationStatus === "INSPECTION_REQUESTED" && module === "contractor"
              ? `<div class="permit-qc-review-guidance is-locked">این ایستگاه برای بررسی مشاور ارسال شده و تا ثبت نظر مشاور فقط خواندنی است.</div>`
              : ""
          }
          ${
            stationStatus === "APPROVED_LOCKED"
              ? `<div class="permit-qc-review-guidance is-locked">این ایستگاه تایید و قفل شده است؛ مقادیر کنترل فقط خواندنی هستند.</div>`
              : ""
          }
          <div class="table-wrap">
            <table class="archive-table">
              <thead>
                <tr>
                  <th>کد</th>
                  <th>شرح کنترل</th>
                  <th>نوع</th>
                  <th>QC پیمانکار</th>
                  <th>یادداشت پیمانکار</th>
                  <th>QC مشاور</th>
                  <th>یادداشت مشاور</th>
                </tr>
              </thead>
              <tbody>${checkRows || `<tr><td colspan="7" class="text-center muted">کنترلی ثبت نشده است.</td></tr>`}</tbody>
            </table>
          </div>
        </div>
      `;
      if (isHoldPoint && !holdPointReleased) {
        blockingHoldPoint = station;
      }
      return html;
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
