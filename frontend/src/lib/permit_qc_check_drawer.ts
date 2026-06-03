export type CheckDrawerCatalogEntry = {
  item: Record<string, unknown>;
  duplicate: boolean;
  selected: boolean;
};

export type RenderCheckDrawerCatalogInput = {
  stationAvailable: boolean;
  rows: CheckDrawerCatalogEntry[];
  topics: Record<string, unknown>[];
  esc: (value: unknown) => string;
  topicRowByCode: (rows: Record<string, unknown>[], topicCode: unknown) => Record<string, unknown> | null;
  topicCategoryLabel: (row: Record<string, unknown> | null | undefined) => string;
  checkTypeLabel: (value: unknown) => string;
};

export type RenderCheckDrawerSelectionInput = {
  selectedItem: Record<string, unknown> | null;
  isDuplicate: boolean;
  esc: (value: unknown) => string;
};

export function renderCheckDrawerCatalogList(input: RenderCheckDrawerCatalogInput): string {
  if (!input.stationAvailable) {
    return `<div class="permit-qc-empty">ابتدا یک ایستگاه را انتخاب کنید.</div>`;
  }

  if (!input.rows.length) {
    return `<div class="permit-qc-empty">آیتمی با این فیلترها پیدا نشد.</div>`;
  }

  return input.rows
    .map(({ item, duplicate, selected }) => {
      const itemId = Number(item.id || 0);
      return `
        <button type="button" class="permit-qc-control-picker-row${selected ? " is-selected" : ""}" data-pqc-template-action="select-drawer-control-item" data-pqc-control-item-id="${itemId}"${duplicate ? " disabled" : ""}>
          <span class="permit-qc-control-picker-title">${input.esc(item.code || "-")} | ${input.esc(item.label || "-")}</span>
          <span class="permit-qc-control-picker-meta">
            <span>${input.esc(input.topicCategoryLabel(input.topicRowByCode(input.topics, item.topic_code)))}</span>
            <span>${input.esc(item.topic_code || "همه موضوع‌ها")}</span>
            <span>${input.esc(input.checkTypeLabel(item.check_type))}</span>
            <span>${item.is_required ? "اجباری" : "اختیاری"}</span>
            ${duplicate ? "<span>قبلا اضافه شده</span>" : ""}
          </span>
        </button>
      `;
    })
    .join("");
}

export function renderCheckDrawerSelection(input: RenderCheckDrawerSelectionInput): string {
  if (!input.selectedItem) {
    return `<span>یک آیتم از کاتالوگ انتخاب کنید یا از ساخت سریع استفاده کنید.</span>`;
  }

  return `
    <strong>${input.esc(input.selectedItem.label || input.selectedItem.code || "-")}</strong>
    <span>${input.isDuplicate ? "این آیتم قبلا به ایستگاه اضافه شده است." : "آماده افزودن به ایستگاه است."}</span>
  `;
}

export function renderCheckDrawerTitle(station: Record<string, unknown> | null): string {
  if (!station) return "افزودن آیتم کنترلی";
  return `افزودن آیتم به ${station.station_key || "-"} - ${station.station_label || "-"}`;
}

export function renderCheckDrawerSubtitle(input: {
  template: Record<string, unknown> | null;
  activeCheckCount: number;
}): string {
  if (!input.template) return "";
  return `${input.template.name || input.template.code || "Template"} | آیتم‌های فعال این ایستگاه: ${input.activeCheckCount}`;
}
