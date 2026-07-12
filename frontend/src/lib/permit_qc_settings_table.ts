export type PermitTemplateTableInput = {
  rows: Record<string, unknown>[];
  topics: Record<string, unknown>[];
  selectedTemplateId: number;
  advanced: boolean;
  esc: (value: unknown) => string;
  asRows: (value: unknown) => Record<string, unknown>[];
  topicRowByCode: (rows: Record<string, unknown>[], topicCode: unknown) => Record<string, unknown> | null;
  topicCategoryLabel: (row: Record<string, unknown> | null | undefined) => string;
  topicLabel: (row: Record<string, unknown>) => string;
  templateScopeSummary: (templateId: number) => string;
  templateTopPriority: (templateId: number) => number | null;
  priorityBadge: (priority: number | null) => string;
  assignmentCount: (templateId: number) => number;
  rowStatusBadge: (isActive: unknown) => string;
};

function metricChip(label: string, value: unknown, icon: string): string {
  return `
    <span class="permit-qc-metric-chip">
      <span class="material-icons-round">${icon}</span>
      <span>${label}</span>
      <strong>${value}</strong>
    </span>
  `;
}

function actionMenu(label: string, items: Array<string | false | null | undefined>): string {
  const visibleItems = items.filter((item): item is string => Boolean(item));
  if (!visibleItems.length) return "";
  const labelText = String(label || "").trim();
  return `
    <details class="permit-qc-action-menu${labelText ? "" : " is-icon-only"}">
      <summary class="permit-qc-action-menu-trigger" title="${labelText || "عملیات"}" aria-label="${labelText || "عملیات"}">
        <span class="material-icons-round">more_vert</span>
        ${labelText ? `<span>${labelText}</span>` : ""}
      </summary>
      <div class="permit-qc-action-menu-panel">
        ${visibleItems.join("")}
      </div>
    </details>
  `;
}

function templateActionButton(action: string, templateId: number, icon: string, label: string, extraClass = ""): string {
  return `
    <button type="button" class="permit-qc-action-menu-item ${extraClass}" data-pqc-template-action="${action}" data-pqc-template-id="${templateId}">
      <span class="material-icons-round">${icon}</span>
      <span>${label}</span>
    </button>
  `;
}

function stationActionButton(action: string, templateId: number, stationId: number, icon: string, label: string, extraClass = ""): string {
  return `
    <button type="button" class="permit-qc-action-menu-item ${extraClass}" data-pqc-template-action="${action}" data-pqc-template-id="${templateId}" data-pqc-template-station-id="${stationId}">
      <span class="material-icons-round">${icon}</span>
      <span>${label}</span>
    </button>
  `;
}

function controlActionButton(attributes: string, icon: string, label: string, extraClass = ""): string {
  return `
    <button type="button" class="permit-qc-action-menu-item ${extraClass}" ${attributes}>
      <span class="material-icons-round">${icon}</span>
      <span>${label}</span>
    </button>
  `;
}

export function renderPermitTemplateTable(input: PermitTemplateTableInput): string {
  if (!input.rows.length) {
    return `<div class="permit-qc-empty">Template با این فیلترها یافت نشد.</div>`;
  }

  return `
    <div class="module-crud-table-wrap permit-qc-settings-table-wrap">
      <table class="module-crud-table permit-qc-settings-table">
        <thead>
          <tr>
            <th>نام Template</th>
            <th>دسته‌بندی</th>
            <th>محدوده کاربرد</th>
            <th>ساختار</th>
            <th>وضعیت</th>
            <th>عملیات</th>
          </tr>
        </thead>
        <tbody>
          ${input.rows
            .map((row) => {
              const id = Number(row.id || 0);
              const selected = id > 0 && id === Number(input.selectedTemplateId || 0);
              const topic = input.topicRowByCode(input.topics, row.topic_code);
              const categoryLabel = input.topicCategoryLabel(topic);
              const topicLabel = (topic ? input.topicLabel(topic) : "") || row.topic_label || row.topic_code || "-";
              const assignmentTotal = input.assignmentCount(id);
              const stationTotal = Number(row.station_count || input.asRows(row.stations).length || 0);
              const checkTotal = Number(row.check_count || 0);
              const activeToggleLabel = row.is_active === false ? "فعال کردن" : "غیرفعال کردن";
              const activeToggleClass = row.is_active === false ? "" : "is-danger";
              return `
                <tr class="${selected ? "is-selected" : ""}">
                  <td>
                    <button type="button" class="permit-qc-table-title" data-pqc-template-action="view-template" data-pqc-template-id="${id}">
                      <strong>${input.esc(row.name || row.code || "-")}</strong>
                      ${input.advanced ? `<small>${input.esc(row.code || "-")}</small>` : ""}
                    </button>
                  </td>
                  <td>
                    <div class="permit-qc-category-stack">
                      <strong>${input.esc(categoryLabel || "-")}</strong>
                      <span>${input.esc(topicLabel)}</span>
                    </div>
                  </td>
                  <td>
                    <div class="permit-qc-scope-stack">
                      <span class="permit-qc-scope-summary">${input.esc(input.templateScopeSummary(id))}</span>
                      ${input.priorityBadge(input.templateTopPriority(id))}
                    </div>
                  </td>
                  <td>
                    <div class="permit-qc-metric-stack">
                      ${metricChip("قانون", assignmentTotal, "rule")}
                      ${metricChip("ایستگاه", stationTotal, "account_tree")}
                      ${metricChip("کنترل", checkTotal, "fact_check")}
                    </div>
                  </td>
                  <td>${input.rowStatusBadge(row.is_active)}</td>
                  <td>
                    <div class="permit-qc-table-actions">
                      ${actionMenu("", [
                        templateActionButton("edit-template-row", id, "edit", "ویرایش", "is-primary"),
                        templateActionButton("view-template", id, "visibility", "مشاهده"),
                        templateActionButton("open-template-stations", id, "account_tree", "ایستگاه‌ها"),
                        templateActionButton("open-template-assignment-row", id, "assignment_ind", "انتساب"),
                        templateActionButton("copy-template", id, "content_copy", "کپی"),
                        templateActionButton("toggle-template-active-row", id, row.is_active === false ? "check_circle" : "block", activeToggleLabel, activeToggleClass),
                      ])}
                    </div>
                  </td>
                </tr>
              `;
            })
            .join("")}
        </tbody>
      </table>
    </div>
  `;
}

export type PermitStationTableInput = {
  rows: Record<string, unknown>[];
  advanced: boolean;
  esc: (value: unknown) => string;
  asRows: (value: unknown) => Record<string, unknown>[];
  rowStatusBadge: (isActive: unknown) => string;
};

export function renderPermitStationTable(input: PermitStationTableInput): string {
  if (!input.rows.length) {
    return `
      <div class="permit-qc-empty">
        ایستگاهی با این فیلترها یافت نشد.
        <div class="module-crud-form-actions"><button type="button" class="btn btn-primary" data-pqc-template-action="new-station">+ ایستگاه جدید</button></div>
      </div>
    `;
  }

  return `
    <div class="module-crud-table-wrap permit-qc-settings-table-wrap">
      <table class="module-crud-table permit-qc-settings-table">
        <thead>
          <tr>
            <th>ردیف</th>
            ${input.advanced ? "<th>کد ایستگاه</th>" : ""}
            <th>نام ایستگاه</th>
            <th>Template</th>
            <th>آیتم‌ها</th>
            <th>ترتیب</th>
            <th>اجباری</th>
            <th>Hold Point</th>
            <th>وضعیت</th>
            <th>عملیات</th>
          </tr>
        </thead>
        <tbody>
          ${input.rows
            .map((station, index) => {
              const templateId = Number(station.template_id || 0);
              const stationId = Number(station.id || 0);
              const activeChecks = input.asRows(station.checks).filter((check) => check.is_active !== false).length;
              return `
                <tr>
                  <td>${index + 1}</td>
                  ${input.advanced ? `<td><span class="permit-qc-code-chip">${input.esc(station.station_key || "-")}</span></td>` : ""}
                  <td><strong>${input.esc(station.station_label || station.station_key || "-")}</strong></td>
                  <td>${input.esc(station.template_name || station.template_code || "-")}</td>
                  <td>${activeChecks}</td>
                  <td>${Number(station.sort_order || 0)}</td>
                  <td>${station.is_required ? "اجباری" : "اختیاری"}</td>
                  <td>${station.is_hold_point ? '<span class="permit-qc-hold-badge">Hold Point</span>' : "-"}</td>
                  <td>${input.rowStatusBadge(station.is_active)}</td>
                  <td>
                    <div class="permit-qc-table-actions">
                      ${stationActionButton("edit-station", templateId, stationId, "edit", "ویرایش", "is-primary")}
                      ${actionMenu("عملیات", [
                        stationActionButton("open-check-drawer", templateId, stationId, "fact_check", "آیتم‌های کنترلی"),
                        station.is_active !== false
                          ? stationActionButton("deactivate-station", templateId, stationId, "block", "غیرفعال", "is-danger")
                          : "",
                      ].filter(Boolean))}
                    </div>
                  </td>
                </tr>
              `;
            })
            .join("")}
        </tbody>
      </table>
    </div>
  `;
}

export type PermitControlItemTableInput = {
  rows: Record<string, unknown>[];
  topics: Record<string, unknown>[];
  advanced: boolean;
  esc: (value: unknown) => string;
  topicRowByCode: (rows: Record<string, unknown>[], topicCode: unknown) => Record<string, unknown> | null;
  topicCategoryLabel: (row: Record<string, unknown> | null | undefined) => string;
  topicLabel: (row: Record<string, unknown>) => string;
  checkTypeLabel: (value: unknown) => string;
  rowStatusBadge: (isActive: unknown) => string;
};

export function renderPermitControlItemTable(input: PermitControlItemTableInput): string {
  if (!input.rows.length) {
    return `<div class="permit-qc-empty">آیتم کنترلی با این فیلترها یافت نشد.</div>`;
  }

  return `
    <div class="module-crud-table-wrap permit-qc-settings-table-wrap">
      <table class="module-crud-table permit-qc-settings-table">
        <thead>
          <tr>
            ${input.advanced ? "<th>کد</th>" : ""}
            <th>عنوان</th>
            <th>رسته</th>
            <th>موضوع</th>
            <th>نوع پاسخ</th>
            <th>اجباری</th>
            <th>ترتیب</th>
            <th>وضعیت</th>
            <th>عملیات</th>
          </tr>
        </thead>
        <tbody>
          ${input.rows
            .map((row) => {
              const id = Number(row.id || 0);
              const topic = input.topicRowByCode(input.topics, row.topic_code);
              return `
                <tr>
                  ${input.advanced ? `<td><span class="permit-qc-code-chip">${input.esc(row.code || "-")}</span></td>` : ""}
                  <td><strong>${input.esc(row.label || "-")}</strong><small>${input.esc(row.description || "")}</small></td>
                  <td>${input.esc(input.topicCategoryLabel(topic))}</td>
                  <td>${input.esc((topic ? input.topicLabel(topic) : "") || row.topic_code || "-")}</td>
                  <td>${input.esc(input.checkTypeLabel(row.check_type))}</td>
                  <td>${row.is_required ? "اجباری" : "اختیاری"}</td>
                  <td>${Number(row.sort_order || 0)}</td>
                  <td>${input.rowStatusBadge(row.is_active)}</td>
                  <td>
                    <div class="permit-qc-table-actions">
                      ${controlActionButton(`data-pqc-control-item-select="${id}"`, "edit", "ویرایش", "is-primary")}
                      ${actionMenu("عملیات", [
                        row.is_active !== false
                          ? controlActionButton(`data-pqc-template-action="deactivate-control-item" data-pqc-control-item-id="${id}"`, "block", "غیرفعال", "is-danger")
                          : "",
                      ].filter(Boolean))}
                    </div>
                  </td>
                </tr>
              `;
            })
            .join("")}
        </tbody>
      </table>
    </div>
  `;
}
