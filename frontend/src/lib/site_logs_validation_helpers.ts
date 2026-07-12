import { activityCatalogBlock, activityOptionLabel } from "./site_logs_activity_helpers";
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

function catalogBlockMatches(blockRows: SiteLogRow[], selectedBlock: unknown, catalogBlock: unknown): boolean {
  const selected = upper(selectedBlock);
  const catalog = upper(catalogBlock);
  if (!catalog) return true;
  if (!selected) return false;
  if (selected === catalog) return true;
  return blockRows.some((block) => {
    const aliases = [block.code, block.name, block.name_p, block.name_e].map((value) => upper(value)).filter(Boolean);
    return aliases.includes(selected) && aliases.includes(catalog);
  });
}

function findActivityCatalogRow(activityRows: SiteLogRow[], row: SiteLogRow): SiteLogRow | null {
  const code = upper(row.activity_code);
  const title = searchNeedle(row.activity_title);
  const externalRef = String(row.external_ref || "").trim();
  const catalogId = Number((externalRef.match(/site_log_activity_catalog:(\d+)/) || [])[1] || 0);
  if (!code && !title && catalogId <= 0) return null;
  return (
    activityRows.find((item) => {
      const itemId = Number(item.id || 0);
      const itemCode = upper(item.activity_code);
      const itemTitle = searchNeedle(item.activity_title);
      const itemLabel = searchNeedle(activityOptionLabel(item));
      if (catalogId > 0 && itemId === catalogId) return true;
      if (code && itemCode !== code) return false;
      if (title && itemTitle !== title && itemLabel !== title) return false;
      return Boolean(code || title);
    }) || null
  );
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
    if (isNewMeaningfulRow && row.work_block && !pairMatches("blocks", null, row.work_block)) {
      add(`نفرات، ردیف ${formatFaCount(index + 1)}: بلوک باید از فهرست بلوک‌های پروژه انتخاب شود.`);
    }
    if (isNewMeaningfulRow && row.work_location && !pairMatches("location_catalog", null, row.work_location)) {
      add(`نفرات، ردیف ${formatFaCount(index + 1)}: محل باید از کاتالوگ پروژه انتخاب شود.`);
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
    if (Number(row.id || 0) <= 0 && row.work_block && !pairMatches("blocks", null, row.work_block)) {
      add(`تجهیزات، ردیف ${formatFaCount(index + 1)}: بلوک کارکرد باید از فهرست بلوک‌های پروژه انتخاب شود.`);
    }
    if (Number(row.id || 0) <= 0 && row.work_location && !pairMatches("location_catalog", null, row.work_location)) {
      add(`تجهیزات، ردیف ${formatFaCount(index + 1)}: محل کارکرد باید از کاتالوگ پروژه انتخاب شود.`);
    }
  });
  const seenActivityCodes = new Map<string, number>();
  const blockRows = resolveCatalogRows("blocks");
  asRows(input.activity_rows).forEach((row, index) => {
    const activityCode = upper(row.activity_code);
    const isMeaningfulActivityRow = isMeaningfulSectionRow("activity", row);
    if (activityCode && isMeaningfulSectionRow("activity", row)) {
      const firstIndex = seenActivityCodes.get(activityCode);
      if (firstIndex !== undefined) {
        add(
          `فعالیت‌ها، ردیف ${formatFaCount(index + 1)} تکراری است: کد فعالیت ${activityCode} قبلاً در ردیف ${formatFaCount(
            firstIndex + 1
          )} همین گزارش وارد شده است. برای هر گزارش فقط یک ردیف از هر کد فعالیت مجاز است؛ مقدار همان ردیف قبلی را ویرایش کنید.`
        );
      } else {
        seenActivityCodes.set(activityCode, index);
      }
    }
    if (isMeaningfulActivityRow && !String(row.block ?? "").trim()) {
      add(`فعالیت‌ها، ردیف ${formatFaCount(index + 1)}: قبل از انتخاب کد فعالیت، بلوک را انتخاب کنید.`);
    }
    if (isMeaningfulActivityRow && !String(row.floor ?? "").trim()) {
      add(`فعالیت‌ها، ردیف ${formatFaCount(index + 1)}: قبل از انتخاب کد فعالیت، طبقه را انتخاب کنید.`);
    }
    if (Number(row.id || 0) <= 0 && !activityCatalogRowMatches(activityRows, row)) {
      add(`فعالیت‌ها، ردیف ${formatFaCount(index + 1)}: عنوان فعالیت باید از کاتالوگ انتخاب شود.`);
    }
    if (Number(row.id || 0) <= 0 && row.location && !pairMatches("location_catalog", null, row.location)) {
      add(`فعالیت‌ها، ردیف ${formatFaCount(index + 1)}: جهت / محل باید از کاتالوگ پروژه انتخاب شود.`);
    }
    const catalogRow = findActivityCatalogRow(activityRows, row);
    if (catalogRow && String(catalogRow.floor ?? "").trim() && upper(catalogRow.floor) !== upper(row.floor)) {
      add(
        `فعالیت‌ها، ردیف ${formatFaCount(index + 1)}: طبقه انتخاب‌شده با طبقه کاتالوگ فعالیت ${upper(
          row.activity_code
        )} همخوانی ندارد.`
      );
    }
    if (catalogRow && !catalogBlockMatches(blockRows, row.block, activityCatalogBlock(catalogRow))) {
      add(
        `فعالیت‌ها، ردیف ${formatFaCount(index + 1)}: بلوک انتخاب‌شده با محل/بلوک کاتالوگ فعالیت ${upper(
          row.activity_code
        )} همخوانی ندارد.`
      );
    }
  });
  asRows(input.material_rows).forEach((row, index) => {
    if (Number(row.id || 0) <= 0 && !pairMatches("material_catalog", row.material_code, row.title)) {
      add(`مصالح، ردیف ${formatFaCount(index + 1)}: عنوان مصالح باید از کاتالوگ انتخاب شود.`);
    }
    if (Number(row.id || 0) <= 0 && row.consumption_block && !pairMatches("blocks", null, row.consumption_block)) {
      add(`مصالح، ردیف ${formatFaCount(index + 1)}: بلوک مصرف باید از فهرست بلوک‌های پروژه انتخاب شود.`);
    }
    if (Number(row.id || 0) <= 0 && row.consumption_location && !pairMatches("location_catalog", null, row.consumption_location)) {
      add(`مصالح، ردیف ${formatFaCount(index + 1)}: محل مصرف باید از کاتالوگ پروژه انتخاب شود.`);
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
