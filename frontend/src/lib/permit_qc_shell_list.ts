export type PermitQcElementGetter = (id: string) => HTMLElement | null;

export type PermitQcOptionRenderer = (
  value: unknown,
  label: unknown,
  selectedValue?: unknown
) => string;

export type PermitQcListStatsInput = {
  moduleKey: string;
  rows: Record<string, unknown>[];
  total?: number;
  statusCounts?: Record<string, unknown>;
  getElement: PermitQcElementGetter;
  normalize: (value: unknown) => string;
  upper: (value: unknown) => string;
};

export type PermitQcListMetaInput = {
  key: string;
  rows: Record<string, unknown>[];
  total: number;
  page: number;
  pageSize: number;
  getElement: PermitQcElementGetter;
  inputValue: (id: string) => string;
};

export type PermitQcListQueryInput = {
  key: string;
  inputValue: (id: string) => string;
  page?: number;
  pageSize?: number;
};

export type PermitQcListPaginationInput = {
  key: string;
  rows: Record<string, unknown>[];
  total: number;
  page: number;
  pageSize: number;
  getElement: PermitQcElementGetter;
};

export type PermitQcCatalogFilterInput = {
  key: string;
  catalog: Record<string, unknown>;
  getElement: PermitQcElementGetter;
  asRows: (value: unknown) => Record<string, unknown>[];
  optionHtml: PermitQcOptionRenderer;
  categoryForTopic: (rows: Record<string, unknown>[], topicCode: unknown) => string;
  categoryOptionsHtml: (rows: Record<string, unknown>[], selectedValue?: unknown, emptyLabel?: string) => string;
  topicOptionsHtml: (
    rows: Record<string, unknown>[],
    selectedValue?: unknown,
    categoryCode?: unknown,
    emptyLabel?: string
  ) => string;
  projectLabel: (row: Record<string, unknown>) => string;
  disciplineLabel: (row: Record<string, unknown>) => string;
};

function rowStatus(row: Record<string, unknown>, upper: (value: unknown) => string): string {
  return upper(row.status_code);
}

function permitStatusFilterLabel(value: unknown): string {
  const status = String(value ?? "").trim().toUpperCase();
  const labels: Record<string, string> = {
    DRAFT: "پیش‌نویس",
    SUBMITTED: "صادر شده",
    UNDER_REVIEW: "در حال بازبینی مشاور",
    RETURNED: "عودت‌شده",
    APPROVED: "تاییدشده",
    REJECTED: "ردشده",
    CANCELLED: "لغوشده",
  };
  return labels[status] || status || "-";
}

export function updatePermitQuickStats(input: PermitQcListStatsInput): void {
  const isConsultant = input.normalize(input.moduleKey) === "consultant";
  const ids = isConsultant
    ? {
        total: "consultant-stat-total",
        open: "consultant-stat-open",
        waiting: "consultant-stat-waiting",
        overdue: "consultant-stat-overdue",
      }
    : {
        total: "contractor-stat-total",
        open: "contractor-stat-open",
        waiting: "contractor-stat-waiting",
        overdue: "contractor-stat-overdue",
      };
  const openStatuses = new Set(["DRAFT", "SUBMITTED", "UNDER_REVIEW", "RETURNED"]);
  const waitingStatuses = new Set(["SUBMITTED", "UNDER_REVIEW", "RETURNED"]);
  const statusCounts = input.statusCounts || {};
  const countFor = (statuses: Set<string>): number =>
    Object.entries(statusCounts).reduce((sum, [status, count]) => {
      return statuses.has(input.upper(status)) ? sum + (Number(count) || 0) : sum;
    }, 0);
  const hasStatusCounts = Object.keys(statusCounts).length > 0;
  const values: Record<string, number> = {
    total: Number(input.total ?? input.rows.length) || 0,
    open: hasStatusCounts
      ? countFor(openStatuses)
      : input.rows.filter((row) => openStatuses.has(rowStatus(row, input.upper))).length,
    waiting: hasStatusCounts
      ? countFor(waitingStatuses)
      : input.rows.filter((row) => waitingStatuses.has(rowStatus(row, input.upper))).length,
    overdue: 0,
  };
  Object.entries(ids).forEach(([name, id]) => {
    const el = input.getElement(id);
    if (el) el.textContent = String(values[name] ?? 0);
  });
}

export function updatePermitListMeta(input: PermitQcListMetaInput): void {
  const countEl = input.getElement(`pqc-list-count-${input.key}`);
  if (countEl) {
    const shown = input.rows.length;
    const page = Math.max(1, Number(input.page || 1) || 1);
    const pageSize = Math.max(1, Number(input.pageSize || 25) || 25);
    const start = input.total > 0 ? (page - 1) * pageSize + 1 : 0;
    const end = input.total > 0 ? Math.min(input.total, start + shown - 1) : 0;
    countEl.textContent = input.total > 0 ? `نمایش ${start} تا ${end} از ${input.total} پرمیت` : "0 پرمیت";
  }

  const filterIds = [
    `pqc-filter-search-${input.key}`,
    `pqc-filter-status-${input.key}`,
    `pqc-filter-project-${input.key}`,
    `pqc-filter-topic-category-${input.key}`,
    `pqc-filter-topic-${input.key}`,
    `pqc-filter-work-package-${input.key}`,
  ];
  const activeCount = filterIds.filter((id) => input.inputValue(id)).length;
  const filterEl = input.getElement(`pqc-filter-count-${input.key}`);
  if (filterEl) {
    filterEl.textContent = activeCount ? `${activeCount} فیلتر فعال` : "";
  }
}

export function buildPermitListQuery(input: PermitQcListQueryInput): Record<string, unknown> {
  const { key, inputValue } = input;
  const pageSize = Math.max(5, Math.min(100, Number(input.pageSize ?? 25) || 25));
  const page = Math.max(1, Number(input.page ?? 1) || 1);
  return {
    module_key: key,
    status_code: inputValue(`pqc-filter-status-${key}`),
    project_code: inputValue(`pqc-filter-project-${key}`),
    topic_code: inputValue(`pqc-filter-topic-${key}`),
    work_package: inputValue(`pqc-filter-work-package-${key}`),
    q: inputValue(`pqc-filter-search-${key}`),
    skip: (page - 1) * pageSize,
    limit: pageSize,
  };
}

export function updatePermitListPagination(input: PermitQcListPaginationInput): void {
  const pageSize = Math.max(5, Math.min(100, Number(input.pageSize || 25) || 25));
  const pageCount = Math.max(1, Math.ceil((Number(input.total || 0) || 0) / pageSize));
  const page = Math.max(1, Math.min(pageCount, Number(input.page || 1) || 1));
  const start = input.total > 0 ? (page - 1) * pageSize + 1 : 0;
  const end = input.total > 0 ? Math.min(input.total, (page - 1) * pageSize + input.rows.length) : 0;

  const info = input.getElement(`pqc-pagination-info-${input.key}`);
  if (info) {
    info.textContent = input.total > 0
      ? `صفحه ${page} از ${pageCount}، نمایش ${start} تا ${end}`
      : "صفحه‌ای برای نمایش وجود ندارد";
  }

  const prev = input.getElement(`pqc-page-prev-${input.key}`);
  if (prev instanceof HTMLButtonElement) {
    prev.disabled = page <= 1;
  }
  const next = input.getElement(`pqc-page-next-${input.key}`);
  if (next instanceof HTMLButtonElement) {
    next.disabled = page >= pageCount || input.total <= 0;
  }
  const size = input.getElement(`pqc-page-size-${input.key}`);
  if (size instanceof HTMLSelectElement) {
    size.value = String(pageSize);
  }
}

export function populatePermitCatalogFilters(input: PermitQcCatalogFilterInput): void {
  const statuses = Array.isArray(input.catalog.statuses) ? input.catalog.statuses : [];
  const statusSelect = input.getElement(`pqc-filter-status-${input.key}`);
  if (statusSelect instanceof HTMLSelectElement) {
    const current = statusSelect.value;
    statusSelect.innerHTML = [
      `<option value="">همه وضعیت‌ها</option>`,
      ...statuses.map((status) => input.optionHtml(status, permitStatusFilterLabel(status), current)),
    ].join("");
  }

  const workPackageSelect = input.getElement(`pqc-filter-work-package-${input.key}`);
  if (workPackageSelect instanceof HTMLSelectElement) {
    const current = workPackageSelect.value;
    workPackageSelect.innerHTML = [
      `<option value="">پکیج کاری</option>`,
      ...input.asRows(input.catalog.work_packages).map((row) =>
        input.optionHtml(row.value || row.package_code, row.label || row.value, current)
      ),
    ].join("");
  }

  const topics = input.asRows(input.catalog.topics);
  const topicSelect = input.getElement(`pqc-filter-topic-${input.key}`);
  const categorySelect = input.getElement(`pqc-filter-topic-category-${input.key}`);
  const selectedTopic = topicSelect instanceof HTMLSelectElement ? topicSelect.value : "";
  const selectedCategory =
    (categorySelect instanceof HTMLSelectElement ? categorySelect.value : "") || input.categoryForTopic(topics, selectedTopic);
  if (categorySelect instanceof HTMLSelectElement) {
    categorySelect.innerHTML = input.categoryOptionsHtml(topics, selectedCategory, "رسته");
    categorySelect.value = selectedCategory || "";
  }
  if (topicSelect instanceof HTMLSelectElement) {
    topicSelect.innerHTML = input.topicOptionsHtml(topics, selectedTopic, selectedCategory, "موضوع");
  }

  const projectFilter = input.getElement(`pqc-filter-project-${input.key}`);
  if (projectFilter instanceof HTMLSelectElement) {
    const current = projectFilter.value;
    projectFilter.innerHTML = [
      `<option value="">پروژه</option>`,
      ...input.asRows(input.catalog.projects).map((row) => input.optionHtml(row.code, input.projectLabel(row), current)),
    ].join("");
  }

  const disciplineFilter = input.getElement(`pqc-filter-discipline-${input.key}`);
  if (disciplineFilter instanceof HTMLSelectElement) {
    const current = disciplineFilter.value;
    disciplineFilter.innerHTML = [
      `<option value="">دیسیپلین</option>`,
      ...input.asRows(input.catalog.disciplines).map((row) => input.optionHtml(row.code, input.disciplineLabel(row), current)),
    ].join("");
  }
}
