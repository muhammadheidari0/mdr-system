export type PermitQcElementGetter = (id: string) => HTMLElement | null;

export type PermitQcOptionRenderer = (
  value: unknown,
  label: unknown,
  selectedValue?: unknown
) => string;

export type PermitQcListStatsInput = {
  moduleKey: string;
  rows: Record<string, unknown>[];
  getElement: PermitQcElementGetter;
  normalize: (value: unknown) => string;
  upper: (value: unknown) => string;
};

export type PermitQcListMetaInput = {
  key: string;
  rows: Record<string, unknown>[];
  total: number;
  getElement: PermitQcElementGetter;
  inputValue: (id: string) => string;
};

export type PermitQcListQueryInput = {
  key: string;
  inputValue: (id: string) => string;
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
  const values: Record<string, number> = {
    total: input.rows.length,
    open: input.rows.filter((row) => openStatuses.has(rowStatus(row, input.upper))).length,
    waiting: input.rows.filter((row) => waitingStatuses.has(rowStatus(row, input.upper))).length,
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
    countEl.textContent = input.total > shown ? `${shown} از ${input.total} پرمیت` : `${shown} پرمیت`;
  }

  const filterIds = [
    `pqc-filter-search-${input.key}`,
    `pqc-filter-status-${input.key}`,
    `pqc-filter-project-${input.key}`,
    `pqc-filter-discipline-${input.key}`,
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
  return {
    module_key: key,
    status_code: inputValue(`pqc-filter-status-${key}`),
    project_code: inputValue(`pqc-filter-project-${key}`),
    discipline_code: inputValue(`pqc-filter-discipline-${key}`),
    topic_code: inputValue(`pqc-filter-topic-${key}`),
    work_package: inputValue(`pqc-filter-work-package-${key}`),
    q: inputValue(`pqc-filter-search-${key}`),
    skip: 0,
    limit: 200,
  };
}

export function populatePermitCatalogFilters(input: PermitQcCatalogFilterInput): void {
  const statuses = Array.isArray(input.catalog.statuses) ? input.catalog.statuses : [];
  const statusSelect = input.getElement(`pqc-filter-status-${input.key}`);
  if (statusSelect instanceof HTMLSelectElement) {
    const current = statusSelect.value;
    statusSelect.innerHTML = [
      `<option value="">All Statuses</option>`,
      ...statuses.map((status) => input.optionHtml(status, status, current)),
    ].join("");
  }

  const workPackageSelect = input.getElement(`pqc-filter-work-package-${input.key}`);
  if (workPackageSelect instanceof HTMLSelectElement) {
    const current = workPackageSelect.value;
    workPackageSelect.innerHTML = [
      `<option value="">Work package</option>`,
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
    topicSelect.innerHTML = input.topicOptionsHtml(topics, selectedTopic, selectedCategory, "Topic");
  }

  const projectFilter = input.getElement(`pqc-filter-project-${input.key}`);
  if (projectFilter instanceof HTMLSelectElement) {
    const current = projectFilter.value;
    projectFilter.innerHTML = [
      `<option value="">Project</option>`,
      ...input.asRows(input.catalog.projects).map((row) => input.optionHtml(row.code, input.projectLabel(row), current)),
    ].join("");
  }

  const disciplineFilter = input.getElement(`pqc-filter-discipline-${input.key}`);
  if (disciplineFilter instanceof HTMLSelectElement) {
    const current = disciplineFilter.value;
    disciplineFilter.innerHTML = [
      `<option value="">Discipline</option>`,
      ...input.asRows(input.catalog.disciplines).map((row) => input.optionHtml(row.code, input.disciplineLabel(row), current)),
    ].join("");
  }
}
