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
  const floor = String(row.floor ?? "").trim();
  const location = String(row.default_location ?? "").trim();
  const unit = String(row.default_unit ?? "").trim();
  const scopeLabel = String(row.scope_label ?? "").trim();
  return [code, title, activityType, workPackage, wbsCode, floor, location, unit, scopeLabel].filter(Boolean).join(" | ");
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
        row.wbs_code,
        row.default_quantity,
        row.default_location,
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
  esc: Escaper
): string {
  const steps = pmsStepsForActivityRow(activityOptions, row);
  const current = String(row.pms_step_code ?? "").trim();
  if (!steps.length && !current) {
    return `<input class="module-crud-input sl-typeahead-input" type="text" value="بدون PMS" disabled>`;
  }
  const optionRows = steps.slice();
  if (current && !optionRows.some((step) => String(step.step_code ?? "").trim() === current)) {
    optionRows.push({
      step_code: current,
      step_title: row.pms_step_title || current,
      weight_pct: row.pms_step_weight_pct || 0,
    });
  }
  const currentStep = optionRows.find((step) => String(step.step_code ?? "").trim() === current);
  const display = currentStep
    ? pmsStepDisplayValue(currentStep)
    : [current, row.pms_step_title, row.pms_step_weight_pct ? formatNumber(Number(row.pms_step_weight_pct || 0), 0, "%") : ""]
        .filter(Boolean)
        .join(" | ");
  const listId = `sl-pms-step-list-${key}-${listScope}`;
  const options = optionRows.map((step) => `<option value="${esc(pmsStepDisplayValue(step))}"></option>`).join("");
  return `
    <div class="sl-typeahead-control">
      <input type="hidden" class="sl-row-input" data-sl-field="pms_step_code" value="${esc(current)}">
      <input class="module-crud-input sl-typeahead-input" type="text" list="${esc(listId)}" value="${esc(display)}" data-sl-typeahead="pms-step" data-sl-target-field="pms_step_code"${disabled} placeholder="کد یا عنوان PMS...">
      <datalist id="${esc(listId)}">${options}</datalist>
    </div>
  `;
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
  const placeholder = activityOptions.length ? "کد، عنوان، طبقه، محل یا واحد را بنویسید..." : "عنوان فعالیت را بنویسید...";
  return `
    <div class="sl-typeahead-control">
      <input class="module-crud-input sl-row-input sl-typeahead-input" data-sl-field="activity_title" type="text" list="${esc(listId)}" value="${esc(current)}" data-sl-typeahead="activity-title"${disabled} placeholder="${esc(placeholder)}">
      <datalist id="${esc(listId)}" data-sl-activity-title-list="${esc(key)}">${activityTitleDatalistOptions(activityOptions, esc)}</datalist>
    </div>
  `;
}

export function activityPickerHtml(activityOptions: ActivityRow[], key: string, esc: Escaper): string {
  const placeholder = activityOptions.length
    ? "کد، عنوان، محل یا واحد فعالیت را بنویسید..."
    : "برای این قرارداد کاتالوگ فعالیتی تعریف نشده است";
  return `
    <div class="sl-section-toolbar">
      <div class="sl-typeahead-control">
        <input id="sl-activity-picker-${key}" class="module-crud-input sl-typeahead-input" type="text" list="sl-activity-picker-list-${key}" data-sl-typeahead="activity-picker" placeholder="${esc(placeholder)}">
        <datalist id="sl-activity-picker-list-${key}">${activityOptionDatalistOptions(activityOptions, esc)}</datalist>
      </div>
      <button type="button" class="btn-archive-icon" data-sl-action="add-activity-option">افزودن از فهرست</button>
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
    location: String(item.default_location ?? "").trim(),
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
    pms_steps: asRows(item.pms_steps),
    today_quantity: item.default_quantity ?? "",
    cumulative_quantity: "",
    activity_status: "",
    stop_reason: "",
    note: "",
    sort_order: index,
  };
}
