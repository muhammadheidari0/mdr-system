export type SectionKind = "manpower" | "equipment" | "activity" | "material" | "issue" | "report_attachment";
export type CumulativeSectionKind = Extract<SectionKind, "activity" | "material">;
export type FormMode = "create" | "edit" | "verify" | "detail";
export type SectionFieldGroup = "base" | "claimed" | "verified" | "note";

export type SectionFieldDef = {
  key: string;
  label: string;
  type?: string;
  step?: string;
  group: SectionFieldGroup;
  readonly?: boolean;
  catalog?: string;
  catalogValueKey?: string;
  catalogLabelKey?: string;
  materialFilter?: "category" | "main_group";
  options?: { value: string; label: string }[];
  placeholder?: string;
  activityTitle?: boolean;
  detail?: boolean;
};

export type SectionDef = {
  title: string;
  addButtonLabel?: string;
  hiddenKeys?: string[];
  toolbar?: "activity-picker";
  fields: SectionFieldDef[];
};

export const SECTION_KINDS: SectionKind[] = ["manpower", "equipment", "activity", "material", "issue", "report_attachment"];
export const AUTO_CUMULATIVE_SECTION_KINDS: CumulativeSectionKind[] = ["activity", "material"];

export const SECTION_MEANINGFUL_KEYS: Record<SectionKind, string[]> = {
  manpower: ["role_code", "role_label", "work_section_label", "work_location", "work_floor", "claimed_count", "claimed_hours", "verified_count", "verified_hours"],
  equipment: ["equipment_code", "equipment_label", "work_location", "work_floor", "claimed_count", "claimed_status", "claimed_hours", "verified_count", "verified_status", "verified_hours"],
  activity: [
    "activity_code",
    "activity_title",
    "location",
    "floor",
    "unit",
    "personnel_count",
    "today_quantity",
    "cumulative_quantity",
    "activity_status",
    "stop_reason",
  ],
  material: ["material_code", "title", "consumption_location", "consumption_floor", "unit", "incoming_quantity", "consumed_quantity", "cumulative_quantity"],
  issue: ["issue_type", "description", "responsible_party", "due_date", "status"],
  report_attachment: ["attachment_type", "title", "reference_no", "linked_attachment_id"],
};

export const SECTION_ATTACHMENT_CODES: Record<SectionKind, string> = {
  manpower: "MANPOWER",
  equipment: "EQUIPMENT",
  activity: "ACTIVITY",
  material: "MATERIAL",
  issue: "ISSUE",
  report_attachment: "REPORT_ATTACHMENT",
};

export const SECTION_ATTACHMENT_NOTE_KEYS: Record<SectionKind, string[]> = {
  manpower: ["role_code", "role_label", "work_section_label", "work_location", "work_floor", "note"],
  equipment: ["equipment_code", "equipment_label", "work_location", "work_floor", "note"],
  activity: ["activity_code", "activity_title", "location", "floor", "note"],
  material: ["material_code", "title", "consumption_location", "consumption_floor", "unit", "note"],
  issue: ["issue_type", "description", "responsible_party", "note"],
  report_attachment: ["title", "reference_no", "note"],
};

export const SECTION_DEFS: Record<SectionKind, SectionDef> = {
  manpower: {
    title: "نفرات",
    fields: [
      { key: "role_code", label: "کد نقش", group: "base" },
      { key: "role_label", label: "عنوان نقش", group: "base", catalog: "role_catalog", catalogValueKey: "label" },
      { key: "work_section_label", label: "واحد / بخش کاری", group: "base", catalog: "work_section_catalog", catalogValueKey: "label" },
      { key: "work_location", label: "محل", group: "base" },
      { key: "work_floor", label: "طبقه", group: "base" },
      { key: "claimed_count", label: "تعداد اعلامی", type: "number", step: "1", group: "claimed" },
      { key: "claimed_hours", label: "ساعت اعلامی", type: "number", step: "0.1", group: "claimed" },
      { key: "verified_count", label: "تعداد تاییدی", type: "number", step: "1", group: "verified" },
      { key: "verified_hours", label: "ساعت تاییدی", type: "number", step: "0.1", group: "verified" },
      { key: "__files", label: "فایل‌ها", group: "base" },
      { key: "note", label: "توضیحات", group: "note", detail: true },
    ],
  },
  equipment: {
    title: "تجهیزات",
    fields: [
      { key: "equipment_code", label: "کد تجهیز", group: "base" },
      { key: "equipment_label", label: "عنوان تجهیز", group: "base", catalog: "equipment_catalog", catalogValueKey: "label" },
      { key: "work_location", label: "محل کارکرد", group: "base" },
      { key: "work_floor", label: "طبقه کارکرد", group: "base" },
      { key: "claimed_count", label: "تعداد اعلامی", type: "number", step: "1", group: "claimed" },
      { key: "claimed_status", label: "وضعیت اعلامی", group: "claimed", catalog: "equipment_status_catalog", catalogValueKey: "code" },
      { key: "claimed_hours", label: "ساعت اعلامی", type: "number", step: "0.1", group: "claimed" },
      { key: "verified_count", label: "تعداد تاییدی", type: "number", step: "1", group: "verified" },
      { key: "verified_status", label: "وضعیت تاییدی", group: "verified", catalog: "equipment_status_catalog", catalogValueKey: "code" },
      { key: "verified_hours", label: "ساعت تاییدی", type: "number", step: "0.1", group: "verified" },
      { key: "__files", label: "فایل‌ها", group: "base" },
      { key: "note", label: "توضیحات", group: "note", detail: true },
    ],
  },
  activity: {
    title: "فعالیت‌های اجرایی",
    addButtonLabel: "افزودن ردیف",
    hiddenKeys: ["source_system", "external_ref", "claimed_progress_pct", "verified_progress_pct", "pms_mapping_id", "pms_template_code", "pms_template_title", "pms_template_version", "pms_step_title", "pms_step_weight_pct"],
    toolbar: "activity-picker",
    fields: [
      { key: "activity_code", label: "کد", group: "base" },
      { key: "activity_title", label: "عنوان فعالیت", group: "base", activityTitle: true },
      { key: "pms_step_code", label: "مرحله PMS", group: "base" },
      { key: "location", label: "محل", group: "base" },
      { key: "floor", label: "طبقه", group: "base" },
      { key: "unit", label: "واحد", group: "base" },
      { key: "personnel_count", label: "نفرات", type: "number", step: "1", group: "base" },
      { key: "today_quantity", label: "امروز", type: "number", step: "0.01", group: "base" },
      { key: "cumulative_quantity", label: "تجمیعی", type: "number", step: "0.01", group: "base", readonly: true },
      { key: "activity_status", label: "وضعیت", group: "base" },
      { key: "stop_reason", label: "علت توقف", group: "base", detail: true },
      { key: "__files", label: "فایل‌ها", group: "base" },
      { key: "note", label: "توضیح", group: "note", detail: true },
    ],
  },
  material: {
    title: "مصالح",
    fields: [
      { key: "__material_category", label: "رشته", group: "base", materialFilter: "category" },
      { key: "__material_main_group", label: "گروه اصلی", group: "base", materialFilter: "main_group" },
      { key: "title", label: "عنوان", group: "base", catalog: "material_catalog", catalogValueKey: "label" },
      { key: "material_code", label: "کد", group: "base" },
      { key: "consumption_location", label: "محل مصرف", group: "base" },
      { key: "consumption_floor", label: "طبقه مصرف", group: "base" },
      { key: "unit", label: "واحد", group: "base" },
      { key: "incoming_quantity", label: "ورودی", type: "number", step: "0.01", group: "base" },
      { key: "consumed_quantity", label: "مصرف", type: "number", step: "0.01", group: "base" },
      { key: "cumulative_quantity", label: "تجمیعی", type: "number", step: "0.01", group: "base", readonly: true },
      { key: "__files", label: "فایل‌ها", group: "base" },
      { key: "note", label: "توضیح", group: "note", detail: true },
    ],
  },
  issue: {
    title: "موانع / ریسک‌ها",
    fields: [
      { key: "issue_type", label: "نوع", group: "base", catalog: "issue_type_catalog", catalogValueKey: "code", catalogLabelKey: "label" },
      { key: "description", label: "شرح", group: "base" },
      { key: "responsible_party", label: "مسئول", group: "base" },
      { key: "due_date", label: "موعد", type: "date", group: "base" },
      { key: "status", label: "وضعیت", group: "base" },
      { key: "__files", label: "فایل‌ها", group: "base" },
      { key: "note", label: "توضیح", group: "note", detail: true },
      { key: "review_note", label: "نظر مشاور", group: "verified", detail: true },
    ],
  },
  report_attachment: {
    title: "پیوست‌ها",
    hiddenKeys: ["linked_attachment_id", "linked_attachment_file_name", "linked_attachment_file_kind", "linked_attachment_download_url"],
    fields: [
      { key: "attachment_type", label: "نوع", group: "base", catalog: "attachment_type_catalog", catalogValueKey: "code", catalogLabelKey: "label" },
      { key: "title", label: "عنوان", group: "base" },
      { key: "reference_no", label: "مرجع", group: "base" },
      { key: "__files", label: "فایل‌ها", group: "base" },
      { key: "note", label: "توضیح", group: "note", detail: true },
    ],
  },
};
