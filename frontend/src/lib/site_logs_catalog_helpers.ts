import {
  catalogFieldLabel,
  logTypeLabelFa,
  searchNeedle,
  statusLabelFa,
  upper,
  workStatusLabelFa,
} from "./site_logs_display";

type CatalogRow = Record<string, unknown>;
type Escaper = (value: unknown) => string;

export function optionHtml(
  rows: CatalogRow[],
  valueKey: string,
  labelKey: string,
  placeholder: string,
  current = "",
  fallbackLabel = "",
  esc: Escaper
): string {
  const normalizedCurrent = String(current ?? "").trim();
  let hasCurrent = false;
  const first = `<option value="">${esc(placeholder)}</option>`;
  const extraRows = rows
    .map((row) => {
      const value = String(row[valueKey] ?? "").trim();
      if (!value) return "";
      if (normalizedCurrent && value === normalizedCurrent) hasCurrent = true;
      const selected = value === normalizedCurrent ? " selected" : "";
      const label = String(row[labelKey] ?? value);
      return `<option value="${esc(value)}"${selected}>${esc(label)}</option>`;
    })
    .filter(Boolean)
    .join("");
  const legacyCurrent =
    normalizedCurrent && !hasCurrent
      ? `<option value="${esc(normalizedCurrent)}" selected data-legacy-option="1">${esc(
          fallbackLabel || normalizedCurrent
        )} (مقدار قبلی)</option>`
      : "";
  return first + legacyCurrent + extraRows;
}

export function workStatusOptions(rows: CatalogRow[], current = "ACTIVE", esc: Escaper): string {
  if (!rows.length) {
    const fallback = ["ACTIVE", "HOLIDAY", "INACTIVE"];
    return fallback
      .map((code) => `<option value="${code}"${upper(current) === code ? " selected" : ""}>${esc(workStatusLabelFa(code))}</option>`)
      .join("");
  }
  const normalizedCurrent = upper(current) || "ACTIVE";
  const hasCurrent = rows.some((row) => upper(row.code || "") === normalizedCurrent);
  const rendered = rows
    .map((row) => {
      const code = upper(row.code || "");
      if (!code) return "";
      const selected = code === normalizedCurrent ? " selected" : "";
      return `<option value="${esc(code)}"${selected}>${esc(String(row.label || workStatusLabelFa(code)))}</option>`;
    })
    .join("");
  if (normalizedCurrent && !hasCurrent) {
    return `${rendered}<option value="${esc(normalizedCurrent)}" selected>${esc(workStatusLabelFa(normalizedCurrent))}</option>`;
  }
  return rendered;
}

export function workStatusFilterOptions(rows: CatalogRow[], current = "", esc: Escaper): string {
  const fallbackRows = [
    { code: "ACTIVE", label: workStatusLabelFa("ACTIVE") },
    { code: "HOLIDAY", label: workStatusLabelFa("HOLIDAY") },
    { code: "INACTIVE", label: workStatusLabelFa("INACTIVE") },
  ];
  const options = rows.length ? rows : fallbackRows;
  const normalizedCurrent = upper(current);
  return options
    .map((row) => {
      const code = upper(row.code || "");
      if (!code) return "";
      const selected = normalizedCurrent === code ? " selected" : "";
      return `<option value="${esc(code)}"${selected}>${esc(String(row.label || workStatusLabelFa(code)))}</option>`;
    })
    .join("");
}

export function workflowStatusOptions(rows: CatalogRow[], current = "DRAFT", esc: Escaper): string {
  if (!rows.length) {
    const fallback = ["DRAFT", "RETURNED", "SUBMITTED", "VERIFIED"];
    return fallback
      .map((code) => `<option value="${code}"${upper(current) === code ? " selected" : ""}>${esc(statusLabelFa(code))}</option>`)
      .join("");
  }
  const normalizedCurrent = upper(current);
  const hasCurrent = rows.some((row) => upper(row.code || "") === normalizedCurrent);
  const rendered = rows
    .map((row) => {
      const code = upper(row.code || "");
      if (!code) return "";
      const selected = code === upper(current) ? " selected" : "";
      return `<option value="${esc(code)}"${selected}>${esc(statusLabelFa(code))}</option>`;
    })
    .join("");
  if (normalizedCurrent && !hasCurrent) {
    return `${rendered}<option value="${esc(normalizedCurrent)}" selected>${esc(statusLabelFa(normalizedCurrent))}</option>`;
  }
  return rendered;
}

export function logTypeOptions(rows: CatalogRow[], current = "DAILY", esc: Escaper): string {
  if (!rows.length) {
    return `<option value="DAILY"${upper(current) === "DAILY" ? " selected" : ""}>روزانه</option>`;
  }
  return rows
    .map((row) => {
      const code = upper(row.code || "");
      if (!code) return "";
      const selected = code === upper(current) ? " selected" : "";
      return `<option value="${esc(code)}"${selected}>${esc(logTypeLabelFa(code))}</option>`;
    })
    .join("");
}

export function catalogCodeOptions(rows: CatalogRow[], current = "", placeholder = "انتخاب...", esc: Escaper): string {
  return optionHtml(rows, "code", "label", placeholder, upper(current), current, esc);
}

export function catalogDatalistOptions(rows: CatalogRow[], valueKey: string, labelKey: string, esc: Escaper): string {
  return rows
    .map((row) => {
      const value = String(row[valueKey] ?? "").trim();
      if (!value) return "";
      const label = catalogFieldLabel(row, valueKey, labelKey);
      const hint = label && label !== value ? ` label="${esc(value)}"` : "";
      return `<option value="${esc(label || value)}"${hint}></option>`;
    })
    .filter(Boolean)
    .join("");
}

export function uniqueSortedValues(rows: CatalogRow[], field: string): string[] {
  const seen = new Map<string, string>();
  rows.forEach((row) => {
    const value = String(row[field] ?? "").trim();
    if (!value) return;
    const key = searchNeedle(value);
    if (!seen.has(key)) seen.set(key, value);
  });
  return Array.from(seen.values()).sort((a, b) => a.localeCompare(b, "fa"));
}

export function matchCatalogTypeaheadRow(
  rows: CatalogRow[],
  query: unknown,
  valueKey: string,
  labelKey: string,
  exactOnly = false
): CatalogRow | null {
  const q = searchNeedle(query);
  if (!q) return null;
  const ranked = rows
    .map((row) => {
      const value = String(row[valueKey] ?? "").trim();
      const label = catalogFieldLabel(row, valueKey, labelKey);
      const values = [value, label, `${value} ${label}`, `${label} ${value}`].filter(Boolean);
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

export function catalogDisplayValue(
  rawValue: unknown,
  rows: CatalogRow[],
  valueKey: string,
  labelKey: string,
  useDisplayLabel: boolean
): string {
  const current = String(rawValue ?? "").trim();
  if (!current) return "";
  const row = rows.find((item) => String(item[valueKey] ?? "").trim() === current);
  return useDisplayLabel && row ? catalogFieldLabel(row, valueKey, labelKey) : current;
}

export function catalogLabel(rows: CatalogRow[], matchKey: string, value: unknown, labelKey: string): string {
  const target = String(value ?? "").trim();
  if (!target) return "—";
  const row = rows.find((item) => String(item[matchKey] ?? "").trim() === target);
  return String(row?.[labelKey] ?? target).trim() || target;
}

export function catalogPairMatches(rows: CatalogRow[], codeValue: unknown, labelValue: unknown): boolean {
  const code = upper(codeValue);
  const label = searchNeedle(labelValue);
  if (!code && !label) return true;
  if (!rows.length) return false;
  return rows.some((row) => {
    const rowCode = upper(row.code);
    const rowLabel = searchNeedle(catalogFieldLabel(row, "code", "label"));
    const codeMatches = !code || rowCode === code;
    const labelMatches = !label || rowLabel === label;
    return codeMatches && labelMatches;
  });
}
