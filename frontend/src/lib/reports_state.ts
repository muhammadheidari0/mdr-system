export type ReportSection = "general" | "manpower" | "equipment" | "material" | "activity" | "issue";
export type SortDir = "asc" | "desc";

export interface ReportColumn {
  key: string;
  label?: string;
  type?: "text" | "number" | "percent" | "date" | string;
}

export type ReportRow = Record<string, unknown>;

export interface ReportPagination {
  page: number;
  page_size: number;
  total: number;
  pages: number;
  has_prev?: boolean;
  has_next?: boolean;
}

export interface SiteLogCatalog {
  projects?: ReportRow[];
  disciplines?: ReportRow[];
  organizations?: Array<ReportRow & { contracts?: ReportRow[] }>;
}

export interface SiteLogReportState {
  catalog: SiteLogCatalog | null;
  columns: ReportColumn[];
  data: ReportRow[];
  summary: ReportRow;
  pagination: ReportPagination;
  sortBy: string;
  sortDir: SortDir;
  section: ReportSection;
  visibleColumns: Set<string>;
  loaded: boolean;
  dirty: boolean;
  requestSeq: number;
  abortController: AbortController | null;
  searchTimer: number | null;
}

export const SITE_LOG_REPORT_SECTION_LABELS: Record<ReportSection, string> = {
  general: "عمومی",
  manpower: "نفرات",
  equipment: "تجهیزات",
  material: "مصالح",
  activity: "فعالیت",
  issue: "موانع / ریسک‌ها",
};

export const SITE_LOG_DEFAULT_COLUMNS_BY_SECTION: Record<ReportSection, string[]> = {
  general: [
    "log_no",
    "log_date",
    "project_code",
    "organization_name",
    "contract_number",
    "log_type_label",
    "status_label",
    "claimed_manpower_count",
    "verified_manpower_count",
    "manpower_count_delta",
    "claimed_equipment_count",
    "verified_equipment_count",
    "activity_count",
    "claimed_avg_progress_pct",
    "verified_avg_progress_pct",
    "progress_delta_pct",
    "issue_count",
    "attachment_count",
  ],
  manpower: [
    "log_no",
    "log_date",
    "project_code",
    "organization_name",
    "work_section_label",
    "role_label",
    "claimed_count",
    "verified_count",
    "count_delta",
    "claimed_hours",
    "verified_hours",
    "hours_delta",
    "row_attachment_count",
  ],
  equipment: [
    "log_no",
    "log_date",
    "project_code",
    "organization_name",
    "equipment_label",
    "work_location",
    "claimed_count",
    "verified_count",
    "count_delta",
    "claimed_status",
    "verified_status",
    "claimed_hours",
    "verified_hours",
    "hours_delta",
    "row_attachment_count",
  ],
  material: [
    "log_no",
    "log_date",
    "project_code",
    "organization_name",
    "material_title",
    "category",
    "main_group",
    "technical_specs",
    "consumption_location",
    "unit",
    "consumed_quantity",
    "cumulative_quantity",
    "row_attachment_count",
  ],
  activity: [
    "log_no",
    "log_date",
    "project_code",
    "organization_name",
    "block",
    "floor",
    "activity_title",
    "unit",
    "today_quantity",
    "cumulative_quantity",
    "personnel_count",
    "claimed_progress_pct",
    "verified_progress_pct",
    "progress_delta_pct",
    "activity_status",
    "row_attachment_count",
  ],
  issue: [
    "log_no",
    "log_date",
    "project_code",
    "organization_name",
    "issue_type_label",
    "description",
    "responsible_party",
    "due_date",
    "status",
    "note",
    "review_note",
    "row_attachment_count",
  ],
};

export const siteLogReportState: SiteLogReportState = {
  catalog: null,
  columns: [],
  data: [],
  summary: {},
  pagination: { page: 1, page_size: 50, total: 0, pages: 1 },
  sortBy: "log_date",
  sortDir: "desc",
  section: "general",
  visibleColumns: new Set<string>(),
  loaded: false,
  dirty: false,
  requestSeq: 0,
  abortController: null,
  searchTimer: null,
};

export function normalizeReportSection(value: unknown): ReportSection {
  const section = String(value || "general").trim().toLowerCase();
  return Object.prototype.hasOwnProperty.call(SITE_LOG_REPORT_SECTION_LABELS, section)
    ? (section as ReportSection)
    : "general";
}

export function resetSiteLogSection(section: unknown): void {
  siteLogReportState.section = normalizeReportSection(section);
  siteLogReportState.pagination.page = 1;
  siteLogReportState.sortBy = "log_date";
  siteLogReportState.sortDir = "desc";
  siteLogReportState.visibleColumns = new Set<string>();
}
