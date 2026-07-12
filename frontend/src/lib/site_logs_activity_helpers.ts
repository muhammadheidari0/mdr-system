import { formatNumber, searchNeedle, upper } from "./site_logs_display";

type ActivityRow = Record<string, unknown>;
type Escaper = (value: unknown) => string;

function asRows(value: unknown): ActivityRow[] {
  return Array.isArray(value) ? (value as ActivityRow[]) : [];
}

export function activityOptionLabel(row: ActivityRow): string {
  const code = String(row.activity_code ?? "").trim();
  const title = String(row.activity_title ?? "").trim();
  const activityType = String(row.activity_type ?? "").trim();
  const workPackage = String(row.work_package ?? "").trim();
  const wbsCode = String(row.wbs_code ?? "").trim();
  const directionLocation = String(row.direction_location ?? "").trim();
  const floor = String(row.floor ?? "").trim();
  const unit = String(row.default_unit ?? "").trim();
  const scopeLabel = String(row.scope_label ?? "").trim();
  return [code, title, activityType, workPackage, wbsCode, floor, directionLocation, unit, scopeLabel].filter(Boolean).join(" | ");
}

export function activityOptionDatalistOptions(rows: ActivityRow[], esc: Escaper): string {
  return rows
    .map((row) => {
      const id = Number(row.id || 0);
      if (id <= 0) return "";
      return `<option value="${esc(activityOptionLabel(row))}"></option>`;
    })
    .filter(Boolean)
    .join("");
}

export function activityTitleDatalistOptions(rows: ActivityRow[], esc: Escaper): string {
  return rows
    .map((row) => {
      const label = activityOptionLabel(row);
      if (!label) return "";
      return `<option value="${esc(label)}"></option>`;
    })
    .filter(Boolean)
    .join("");
}

export function activityCodeDatalistOptions(rows: ActivityRow[], esc: Escaper): string {
  return rows
    .map((row) => {
      const label = activityOptionLabel(row);
      if (!label) return "";
      return `<option value="${esc(label)}"></option>`;
    })
    .filter(Boolean)
    .join("");
}

export function activityCatalogBlock(row: ActivityRow): string {
  return String(row.block ?? row.default_location ?? "").trim();
}

export function matchActivityOption(rows: ActivityRow[], query: unknown, exactOnly = false): ActivityRow | null {
  const q = searchNeedle(query);
  if (!q) return null;
  const ranked = rows
    .map((row) => {
      const values = [
        activityOptionLabel(row),
        row.activity_code,
        row.activity_title,
        row.activity_type,
        row.activity_type_code,
        row.work_package,
        row.floor,
        activityCatalogBlock(row),
        row.direction_location,
        row.wbs_code,
        row.default_quantity,
        row.default_unit,
        row.scope_label,
      ];
      let rank = 999;
      values.forEach((item) => {
        const candidate = searchNeedle(item);
        if (!candidate) return;
        if (candidate === q) rank = Math.min(rank, 0);
        else if (!exactOnly && candidate.startsWith(q)) rank = Math.min(rank, 1);
        else if (!exactOnly && candidate.includes(q)) rank = Math.min(rank, 2);
      });
      return { row, rank };
    })
    .filter((item) => item.rank < 999)
    .sort((a, b) => a.rank - b.rank);
  return ranked[0]?.row || null;
}

export function pmsStepsForActivityRow(activityOptions: ActivityRow[], row: ActivityRow): ActivityRow[] {
  const direct = asRows(row.pms_steps);
  if (direct.length) return direct;
  const mappingId = Number(row.pms_mapping_id || 0);
  const externalRef = String(row.external_ref || "");
  const catalogId = Number((externalRef.match(/site_log_activity_catalog:(\d+)/) || [])[1] || 0);
  const option = activityOptions.find((item) => {
    if (mappingId > 0 && Number(item.pms_mapping_id || 0) === mappingId) return true;
    if (catalogId > 0 && Number(item.id || 0) === catalogId) return true;
    return false;
  });
  return asRows(option?.pms_steps);
}

export function pmsStepDisplayValue(step: ActivityRow): string {
  const code = String(step.step_code ?? "").trim();
  const title = String(step.step_title ?? code).trim();
  const weight = Number(step.weight_pct || 0);
  return [code, title, weight ? formatNumber(weight, 0, "%") : ""].filter(Boolean).join(" | ");
}

export function pmsStepTypeaheadHtml(
  activityOptions: ActivityRow[],
  key: string,
  row: ActivityRow,
  disabled: string,
  listScope: string,
  esc: Escaper,
  fieldKey = "pms_step_code"
): string {
  const steps = pmsStepsForActivityRow(activityOptions, row);
  const titleKey = fieldKey === "supervisor_pms_step_code" ? "supervisor_pms_step_title" : "pms_step_title";
  const weightKey = fieldKey === "supervisor_pms_step_code" ? "supervisor_pms_step_weight_pct" : "pms_step_weight_pct";
  const current = String(row[fieldKey] ?? "").trim();
  if (!steps.length && !current) {
    return `<select class="module-crud-select sl-row-input" data-sl-field="${esc(fieldKey)}" data-sl-pms-step-select="${esc(fieldKey)}" disabled><option value="">بدون PMS</option></select>`;
  }
  const optionRows = steps.slice();
  if (current && !optionRows.some((step) => String(step.step_code ?? "").trim() === current)) {
    optionRows.push({
      step_code: current,
      step_title: row[titleKey] || current,
      weight_pct: row[weightKey] || 0,
    });
  }
  const options = optionRows
    .map((step) => {
      const code = String(step.step_code ?? "").trim();
      const selected = code === current ? " selected" : "";
      return `<option value="${esc(code)}"${selected}>${esc(pmsStepDisplayValue(step))}</option>`;
    })
    .join("");
  return `<select class="module-crud-select sl-row-input" data-sl-field="${esc(fieldKey)}" data-sl-pms-step-select="${esc(fieldKey)}"${disabled}><option value="">انتخاب PMS</option>${options}</select>`;
}

export function activityTitleTypeaheadHtml(
  activityOptions: ActivityRow[],
  key: string,
  row: ActivityRow,
  disabled: string,
  listScope: string,
  esc: Escaper
): string {
  const current = String(row.activity_title ?? "").trim();
  const listId = `sl-activity-title-list-${key}-${listScope}`;
  const missingScope = !String(row.block ?? "").trim() || !String(row.floor ?? "").trim();
  const placeholder = missingScope
    ? "ابتدا بلوک و طبقه را انتخاب کنید"
    : activityOptions.length
      ? "کد یا عنوان فعالیت را بنویسید..."
      : "برای این بلوک/طبقه فعالیتی پیدا نشد";
  return `
    <div class="sl-typeahead-control">
      <input class="module-crud-input sl-row-input sl-typeahead-input" data-sl-field="activity_title" type="text" list="${esc(listId)}" value="${esc(current)}" data-sl-typeahead="activity-title"${disabled} placeholder="${esc(placeholder)}">
      <datalist id="${esc(listId)}" data-sl-activity-title-list="${esc(key)}">${activityTitleDatalistOptions(activityOptions, esc)}</datalist>
    </div>
  `;
}

export function activityCodeTypeaheadHtml(
  activityOptions: ActivityRow[],
  key: string,
  row: ActivityRow,
  disabled: string,
  listScope: string,
  esc: Escaper
): string {
  const current = String(row.activity_code ?? "").trim();
  const listId = `sl-activity-code-list-${key}-${listScope}`;
  const missingScope = !String(row.block ?? "").trim() || !String(row.floor ?? "").trim();
  const placeholder = missingScope
    ? "ابتدا بلوک و طبقه را انتخاب کنید"
    : activityOptions.length
      ? "کد یا عنوان فعالیت را بنویسید..."
      : "برای این بلوک/طبقه فعالیتی پیدا نشد";
  return `
    <div class="sl-typeahead-control">
      <input class="module-crud-input sl-row-input sl-typeahead-input sl-code-input" data-sl-field="activity_code" type="text" list="${esc(listId)}" value="${esc(current)}" data-sl-typeahead="activity-code"${disabled} placeholder="${esc(placeholder)}" dir="ltr"${current ? ` title="${esc(current)}"` : ""}>
      <datalist id="${esc(listId)}" data-sl-activity-code-list="${esc(key)}">${activityCodeDatalistOptions(activityOptions, esc)}</datalist>
    </div>
  `;
}

export function activityPickerHtml(activityOptions: ActivityRow[], key: string, esc: Escaper): string {
  const placeholder = activityOptions.length
    ? "برای انتخاب فعالیت، داخل ردیف اول بلوک و طبقه را انتخاب کنید"
    : "برای این قرارداد کاتالوگ فعالیتی تعریف نشده است";
  return `
    <div class="sl-section-toolbar">
      <div class="sl-typeahead-control">
        <input id="sl-activity-picker-${key}" class="module-crud-input sl-typeahead-input" type="text" list="sl-activity-picker-list-${key}" data-sl-typeahead="activity-picker" placeholder="${esc(placeholder)}" disabled>
        <datalist id="sl-activity-picker-list-${key}">${activityOptionDatalistOptions(activityOptions, esc)}</datalist>
      </div>
      <button type="button" class="btn-archive-icon" data-sl-action="add-activity-option" disabled title="برای انتخاب فعالیت، اول در ردیف بلوک و طبقه را انتخاب کنید">افزودن از فهرست</button>
    </div>
  `;
}

export function matchPmsStep(activityOptions: ActivityRow[], row: ActivityRow, query: unknown, exactOnly = false): ActivityRow | null {
  const q = searchNeedle(query);
  if (!q) return null;
  const ranked = pmsStepsForActivityRow(activityOptions, row)
    .map((step) => {
      const values = [pmsStepDisplayValue(step), step.step_code, step.step_title, step.weight_pct];
      let rank = 999;
      values.forEach((item) => {
        const candidate = searchNeedle(item);
        if (!candidate) return;
        if (candidate === q) rank = Math.min(rank, 0);
        else if (!exactOnly && candidate.startsWith(q)) rank = Math.min(rank, 1);
        else if (!exactOnly && candidate.includes(q)) rank = Math.min(rank, 2);
      });
      return { step, rank };
    })
    .filter((item) => item.rank < 999)
    .sort((a, b) => a.rank - b.rank);
  return ranked[0]?.step || null;
}

export function activityRowFromCatalogItem(item: ActivityRow, index: number): ActivityRow {
  return {
    activity_code: String(item.activity_code ?? "").trim(),
    activity_title: String(item.activity_title ?? "").trim(),
    source_system: "CATALOG",
    external_ref: `site_log_activity_catalog:${Number(item.id || 0)}`,
    claimed_progress_pct: "",
    verified_progress_pct: "",
    block: activityCatalogBlock(item),
    location: String(item.direction_location ?? "").trim(),
    floor: String(item.floor ?? "").trim(),
    unit: String(item.default_unit ?? "").trim(),
    personnel_count: "",
    pms_mapping_id: Number(item.pms_mapping_id || 0) || "",
    pms_template_code: String(item.pms_template_code ?? "").trim(),
    pms_template_title: String(item.pms_template_title ?? "").trim(),
    pms_template_version: Number(item.pms_snapshot_version || item.pms_template_version || 0) || "",
    pms_step_code: "",
    pms_step_title: "",
    pms_step_weight_pct: "",
    supervisor_pms_step_code: "",
    supervisor_pms_step_title: "",
    supervisor_pms_step_weight_pct: "",
    pms_steps: asRows(item.pms_steps),
    today_quantity: item.default_quantity ?? "",
    cumulative_quantity: "",
    activity_status: "",
    stop_reason: "",
    note: "",
    sort_order: index,
  };
}
