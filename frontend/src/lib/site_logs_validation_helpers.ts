import { activityOptionLabel } from "./site_logs_activity_helpers";
import { catalogPairMatches } from "./site_logs_catalog_helpers";
import { formatFaCount, searchNeedle, upper } from "./site_logs_display";
import { SECTION_MEANINGFUL_KEYS, type SectionKind } from "./site_logs_sections";

type SiteLogRow = Record<string, unknown>;
type CatalogRowsResolver = (catalogKey: string) => SiteLogRow[];

function asRows(value: unknown): SiteLogRow[] {
  return Array.isArray(value) ? (value as SiteLogRow[]) : [];
}

export function meaningfulKeysForSection(section: SectionKind): string[] {
  return SECTION_MEANINGFUL_KEYS[section] || [];
}

export function isMeaningfulSectionRow(section: SectionKind, row: SiteLogRow): boolean {
  return meaningfulKeysForSection(section).some((key) => {
    const value = row[key];
    if (value === null || value === undefined) return false;
    return String(value).trim() !== "";
  });
}

export function activityCatalogRowMatches(activityRows: SiteLogRow[], row: SiteLogRow): boolean {
  const code = upper(row.activity_code);
  const title = searchNeedle(row.activity_title);
  const externalRef = String(row.external_ref || "").trim();
  const catalogId = Number((externalRef.match(/site_log_activity_catalog:(\d+)/) || [])[1] || 0);
  if (!isMeaningfulSectionRow("activity", row)) return true;
  if (!code && !title && catalogId <= 0) return false;
  if (!activityRows.length) return false;
  return activityRows.some((item) => {
    const itemId = Number(item.id || 0);
    const itemCode = upper(item.activity_code);
    const itemTitle = searchNeedle(item.activity_title);
    const itemLabel = searchNeedle(activityOptionLabel(item));
    if (catalogId > 0 && itemId === catalogId) return true;
    if (code && itemCode !== code) return false;
    if (title && itemTitle !== title && itemLabel !== title) return false;
    return Boolean(code || title);
  });
}

export function validateRestrictedCatalogRows(
  input: SiteLogRow,
  resolveCatalogRows: CatalogRowsResolver,
  activityRows: SiteLogRow[]
): string[] {
  const errors: string[] = [];
  const add = (message: string) => {
    if (!errors.length) errors.push(message);
  };
  const pairMatches = (catalogKey: string, codeValue: unknown, labelValue: unknown): boolean =>
    catalogPairMatches(resolveCatalogRows(catalogKey), codeValue, labelValue);

  asRows(input.manpower_rows).forEach((row, index) => {
    const isNewMeaningfulRow = Number(row.id || 0) <= 0 && isMeaningfulSectionRow("manpower", row);
    const hasRole = Boolean(upper(row.role_code) || searchNeedle(row.role_label));
    const hasWorkSection = Boolean(searchNeedle(row.work_section_label));
    if (isNewMeaningfulRow && (!hasRole || !pairMatches("role_catalog", row.role_code, row.role_label))) {
      add(`نفرات، ردیف ${formatFaCount(index + 1)}: نقش باید از کاتالوگ انتخاب شود.`);
    }
    if (isNewMeaningfulRow && (!hasWorkSection || !pairMatches("work_section_catalog", null, row.work_section_label))) {
      add(`نفرات، ردیف ${formatFaCount(index + 1)}: واحد / بخش کاری باید از کاتالوگ انتخاب شود.`);
    }
  });
  asRows(input.equipment_rows).forEach((row, index) => {
    if (Number(row.id || 0) <= 0 && !pairMatches("equipment_catalog", row.equipment_code, row.equipment_label)) {
      add(`تجهیزات، ردیف ${formatFaCount(index + 1)}: عنوان تجهیز باید از کاتالوگ انتخاب شود.`);
    }
    if (!pairMatches("equipment_status_catalog", row.claimed_status, null)) {
      add(`تجهیزات، ردیف ${formatFaCount(index + 1)}: وضعیت اعلامی باید از کاتالوگ انتخاب شود.`);
    }
    if (!pairMatches("equipment_status_catalog", row.verified_status, null)) {
      add(`تجهیزات، ردیف ${formatFaCount(index + 1)}: وضعیت تاییدی باید از کاتالوگ انتخاب شود.`);
    }
  });
  asRows(input.activity_rows).forEach((row, index) => {
    if (Number(row.id || 0) <= 0 && !activityCatalogRowMatches(activityRows, row)) {
      add(`فعالیت‌ها، ردیف ${formatFaCount(index + 1)}: عنوان فعالیت باید از کاتالوگ انتخاب شود.`);
    }
  });
  asRows(input.material_rows).forEach((row, index) => {
    if (Number(row.id || 0) <= 0 && !pairMatches("material_catalog", row.material_code, row.title)) {
      add(`مصالح، ردیف ${formatFaCount(index + 1)}: عنوان مصالح باید از کاتالوگ انتخاب شود.`);
    }
  });
  asRows(input.issue_rows).forEach((row, index) => {
    if (!pairMatches("issue_type_catalog", row.issue_type, null)) {
      add(`موانع / ریسک‌ها، ردیف ${formatFaCount(index + 1)}: نوع باید از کاتالوگ انتخاب شود.`);
    }
  });
  asRows(input.attachment_rows).forEach((row, index) => {
    if (!pairMatches("attachment_type_catalog", row.attachment_type, null)) {
      add(`پیوست‌ها، ردیف ${formatFaCount(index + 1)}: نوع پیوست باید از کاتالوگ انتخاب شود.`);
    }
  });
  return errors;
}
