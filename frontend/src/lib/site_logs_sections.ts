export type SectionKind = "manpower" | "equipment" | "activity" | "material" | "issue" | "report_attachment";
export type CumulativeSectionKind = Extract<SectionKind, "activity" | "material">;
export type FormMode = "create" | "edit" | "verify" | "detail";
export type SectionFieldGroup = "base" | "claimed" | "verified" | "pms" | "note";

export type SectionFieldDef = {
  key: string;
  label: string;
  type?: string;
  step?: string;
  group: SectionFieldGroup;
  readonly?: boolean;
  catalog?: string;
  catalogControl?: "typeahead" | "select";
  catalogValueKey?: string;
  catalogLabelKey?: string;
  materialFilter?: "category" | "main_group";
  options?: { value: string; label: string }[];
  placeholder?: string;
  activityCode?: boolean;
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
  manpower: ["role_code", "role_label", "work_section_label", "work_block", "work_floor", "work_location", "claimed_count", "claimed_hours", "verified_count", "verified_hours"],
  equipment: ["equipment_code", "equipment_label", "work_block", "work_floor", "work_location", "claimed_count", "claimed_status", "claimed_hours", "verified_count", "verified_status", "verified_hours"],
  activity: [
    "block",
    "floor",
    "location",
    "activity_code",
    "activity_title",
    "unit",
    "personnel_count",
    "pms_step_code",
    "supervisor_pms_step_code",
    "today_quantity",
    "cumulative_quantity",
    "activity_status",
    "stop_reason",
  ],
  material: ["material_code", "title", "consumption_block", "consumption_floor", "consumption_location", "unit", "consumed_quantity", "cumulative_quantity"],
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
  manpower: ["role_code", "role_label", "work_section_label", "work_block", "work_floor", "work_location", "note"],
  equipment: ["equipment_code", "equipment_label", "work_block", "work_floor", "work_location", "note"],
  activity: ["block", "floor", "location", "activity_code", "activity_title", "note"],
  material: ["material_code", "title", "consumption_block", "consumption_floor", "consumption_location", "unit", "note"],
  issue: ["issue_type", "description", "responsible_party", "note"],
  report_attachment: ["title", "reference_no", "note"],
};

const ISSUE_STATUS_OPTIONS: { value: string; label: string }[] = [
  { value: "", label: "وضعیت" },
  { value: "OPEN", label: "باز" },
  { value: "IN_PROGRESS", label: "در حال پیگیری" },
  { value: "RESOLVED", label: "رفع شده" },
  { value: "CLOSED", label: "بسته شده" },
];

export const SECTION_DEFS: Record<SectionKind, SectionDef> = {
  manpower: {
    title: "نفرات",
    hiddenKeys: ["role_code"],
    fields: [
      { key: "role_label", label: "عنوان نقش", group: "base", catalog: "role_catalog", catalogValueKey: "label" },
      { key: "work_section_label", label: "واحد / بخش کاری", group: "base", catalog: "work_section_catalog", catalogValueKey: "label" },
      { key: "work_block", label: "بلوک", group: "base", catalog: "blocks", catalogControl: "select", catalogValueKey: "name", catalogLabelKey: "name" },
      { key: "work_floor", label: "طبقه", group: "base", catalog: "floor_catalog", catalogControl: "select", catalogValueKey: "value", catalogLabelKey: "label" },
      { key: "work_location", label: "محل", group: "base", catalog: "location_catalog", catalogControl: "select", catalogValueKey: "label" },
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
    hiddenKeys: ["equipment_code"],
    fields: [
      { key: "equipment_label", label: "عنوان تجهیز", group: "base", catalog: "equipment_catalog", catalogValueKey: "label" },
      { key: "work_block", label: "بلوک کارکرد", group: "base", catalog: "blocks", catalogControl: "select", catalogValueKey: "name", catalogLabelKey: "name" },
      { key: "work_floor", label: "طبقه کارکرد", group: "base", catalog: "floor_catalog", catalogControl: "select", catalogValueKey: "value", catalogLabelKey: "label" },
      { key: "work_location", label: "محل کارکرد", group: "base", catalog: "location_catalog", catalogControl: "select", catalogValueKey: "label" },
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
    hiddenKeys: [
      "source_system",
      "external_ref",
      "claimed_progress_pct",
      "verified_progress_pct",
      "pms_mapping_id",
      "pms_template_code",
      "pms_template_title",
      "pms_template_version",
      "pms_step_title",
      "pms_step_weight_pct",
      "supervisor_pms_step_title",
      "supervisor_pms_step_weight_pct",
    ],
    fields: [
      { key: "block", label: "بلوک", group: "base", catalog: "activity_blocks", catalogControl: "select", catalogValueKey: "value", catalogLabelKey: "label" },
      { key: "floor", label: "طبقه", group: "base", catalog: "activity_floors", catalogControl: "select", catalogValueKey: "value", catalogLabelKey: "label" },
      { key: "location", label: "جهت / محل", group: "base", catalog: "location_catalog", catalogControl: "select", catalogValueKey: "label" },
      { key: "activity_code", label: "کد", group: "base", activityCode: true },
      { key: "activity_title", label: "عنوان فعالیت", group: "base", readonly: true, placeholder: "با انتخاب کد پر می‌شود" },
      { key: "pms_step_code", label: "مرحله PMS", group: "base" },
      { key: "supervisor_pms_step_code", label: "PMS تاییدی", group: "verified" },
      { key: "unit", label: "واحد", group: "base", readonly: true, placeholder: "با انتخاب فعالیت پر می‌شود" },
      { key: "personnel_count", label: "نفرات", type: "number", step: "1", group: "base" },
      { key: "today_quantity", label: "مقدار این گزارش", type: "number", step: "0.01", group: "base", readonly: true },
      { key: "cumulative_quantity", label: "تجمعی تا امروز", type: "number", step: "0.01", group: "base" },
      { key: "activity_status", label: "وضعیت", group: "base" },
      { key: "stop_reason", label: "علت توقف", group: "base", detail: true },
      { key: "__files", label: "فایل‌ها", group: "base" },
      { key: "note", label: "توضیح", group: "note", detail: true },
    ],
  },
  material: {
    title: "مصالح",
    hiddenKeys: ["material_code"],
    fields: [
      { key: "__material_category", label: "رشته", group: "base", materialFilter: "category" },
      { key: "__material_main_group", label: "گروه اصلی", group: "base", materialFilter: "main_group" },
      { key: "title", label: "عنوان", group: "base", catalog: "material_catalog", catalogValueKey: "label" },
      { key: "consumption_block", label: "بلوک مصرف", group: "base", catalog: "blocks", catalogControl: "select", catalogValueKey: "name", catalogLabelKey: "name" },
      { key: "consumption_floor", label: "طبقه مصرف", group: "base", catalog: "floor_catalog", catalogControl: "select", catalogValueKey: "value", catalogLabelKey: "label" },
      { key: "consumption_location", label: "محل مصرف", group: "base", catalog: "location_catalog", catalogControl: "select", catalogValueKey: "label" },
      { key: "unit", label: "واحد", group: "base", readonly: true, placeholder: "با انتخاب مصالح پر می‌شود" },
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
      { key: "status", label: "وضعیت", group: "base", options: ISSUE_STATUS_OPTIONS },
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
