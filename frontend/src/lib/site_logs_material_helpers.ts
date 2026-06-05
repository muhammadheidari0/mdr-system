import { searchNeedle, upper } from "./site_logs_display";
import { catalogDatalistOptions, uniqueSortedValues } from "./site_logs_catalog_helpers";

type MaterialRow = Record<string, unknown>;
type Escaper = (value: unknown) => string;
type MaterialFilterKey = "category" | "main_group";

type MaterialFilterField = {
  key: string;
  materialFilter?: MaterialFilterKey;
};

export function materialCatalogMatchForRow(rows: MaterialRow[], row: MaterialRow): MaterialRow | null {
  const code = upper(row.material_code);
  const title = searchNeedle(row.title);
  if (!code && !title) return null;
  return (
    rows.find((item) => {
      const itemCode = upper(item.code);
      const itemTitle = searchNeedle(item.label);
      if (code && itemCode === code) return true;
      if (title && itemTitle === title) return true;
      return false;
    }) || null
  );
}

export function materialFilterValueForRow(rows: MaterialRow[], row: MaterialRow, filterKey: MaterialFilterKey): string {
  const uiKey = filterKey === "category" ? "__material_category" : "__material_main_group";
  const explicit = String(row[uiKey] ?? "").trim();
  if (explicit) return explicit;
  const match = materialCatalogMatchForRow(rows, row);
  return String(match?.[filterKey] ?? "").trim();
}

export function materialRowsForFilters(rows: MaterialRow[], category: unknown, mainGroup: unknown): MaterialRow[] {
  const categoryNeedle = searchNeedle(category);
  const groupNeedle = searchNeedle(mainGroup);
  return rows.filter((row) => {
    if (categoryNeedle && searchNeedle(row.category) !== categoryNeedle) return false;
    if (groupNeedle && searchNeedle(row.main_group) !== groupNeedle) return false;
    return true;
  });
}

export function materialRowsForRow(rows: MaterialRow[], row: MaterialRow): MaterialRow[] {
  return materialRowsForFilters(
    rows,
    materialFilterValueForRow(rows, row, "category"),
    materialFilterValueForRow(rows, row, "main_group")
  );
}

export function materialFilterOptionHtml(values: string[], placeholder: string, current = "", esc: Escaper): string {
  const normalizedCurrent = searchNeedle(current);
  const hasCurrent = normalizedCurrent && values.some((value) => searchNeedle(value) === normalizedCurrent);
  const legacyCurrent =
    normalizedCurrent && !hasCurrent
      ? `<option value="${esc(current)}" selected>${esc(current)} (مقدار قبلی)</option>`
      : "";
  return (
    `<option value="">${esc(placeholder)}</option>` +
    legacyCurrent +
    values
      .map((value) => {
        const selected = searchNeedle(value) === normalizedCurrent ? " selected" : "";
        return `<option value="${esc(value)}"${selected}>${esc(value)}</option>`;
      })
      .join("")
  );
}

export function materialFilterSelectHtml(
  field: MaterialFilterField,
  rows: MaterialRow[],
  row: MaterialRow,
  disabled: string,
  esc: Escaper
): string {
  const filterKey = field.materialFilter || "category";
  const category = materialFilterValueForRow(rows, row, "category");
  const current = materialFilterValueForRow(rows, row, filterKey);
  const filterRows = filterKey === "main_group" ? materialRowsForFilters(rows, category, "") : rows;
  const values = uniqueSortedValues(filterRows, filterKey);
  const placeholder = filterKey === "category" ? "رشته" : "گروه اصلی";
  return `
    <select class="module-crud-select sl-row-input" data-sl-field="${esc(field.key)}" data-sl-material-filter="${esc(filterKey)}"${disabled}>
      ${materialFilterOptionHtml(values, placeholder, current, esc)}
    </select>
  `;
}

export function materialTitleDatalistOptions(rows: MaterialRow[], esc: Escaper): string {
  return catalogDatalistOptions(rows, "label", "label", esc);
}

export function materialTitleTypeaheadHtml(
  rows: MaterialRow[],
  key: string,
  fieldKey: string,
  row: MaterialRow,
  disabled: string,
  listScope: string,
  esc: Escaper
): string {
  const titleRows = materialRowsForRow(rows, row);
  const rawValue = String(row[fieldKey] ?? "");
  const listId = `sl-material-title-list-${key}-${listScope}`;
  const options = materialTitleDatalistOptions(titleRows, esc);
  const placeholder = rows.length
    ? "بعد از انتخاب رشته/گروه، عنوان مصالح را جستجو کنید"
    : "برای مصالح کاتالوگی تعریف نشده است";
  return `
    <div class="sl-typeahead-control">
      <input class="module-crud-input sl-row-input sl-typeahead-input" data-sl-field="title" type="text" list="${esc(
        listId
      )}" value="${esc(rawValue)}" data-sl-typeahead="catalog" data-sl-catalog="material_catalog" data-sl-value-key="label" data-sl-label-key="label" data-sl-target-field="title"${disabled} placeholder="${esc(
        placeholder
      )}">
      <datalist id="${esc(listId)}">${options}</datalist>
    </div>
  `;
}
