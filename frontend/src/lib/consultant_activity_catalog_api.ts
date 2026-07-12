export type ActivityCatalogFilters = Record<string, string | number | boolean | null | undefined>;

export interface ActivityCatalogQueryInput {
  filters: ActivityCatalogFilters;
  searchText: string;
  statusFilter: string;
  page: number;
  pageSize: number;
}

export interface ActivityPagination {
  page: number;
  pageSize: number;
  total: number;
  totalPages: number;
  from: number;
  to: number;
}

export interface ActivityCatalogRequestToken {
  id: number;
  signal: AbortSignal;
}

const ACTIVITY_PAGE_SIZES = new Set([25, 50, 100, 200]);

function cleanString(value: unknown): string {
  return String(value ?? "").trim();
}

function cleanPositiveInt(value: unknown, fallback: number): number {
  const numeric = Number(value);
  return Number.isFinite(numeric) && numeric > 0 ? Math.floor(numeric) : fallback;
}

export function activityPageSizeValue(value: unknown): number {
  const pageSize = cleanPositiveInt(value, 50);
  return ACTIVITY_PAGE_SIZES.has(pageSize) ? pageSize : 50;
}

export function buildActivityCatalogQuery(input: ActivityCatalogQueryInput): ActivityCatalogFilters {
  const filters: ActivityCatalogFilters = { ...input.filters };
  const search = cleanString(input.searchText);
  const status = cleanString(input.statusFilter).toLowerCase();
  filters.page = cleanPositiveInt(input.page, 1);
  filters.page_size = activityPageSizeValue(input.pageSize);
  if (search) {
    filters.search = search;
  }
  if (status && status !== "all") {
    filters.status = status;
  }
  return filters;
}

export function normalizeActivityPagination(
  rawPagination: unknown,
  rowCount: number,
  fallbackPage: number,
  fallbackPageSize: number,
): ActivityPagination {
  const source = rawPagination && typeof rawPagination === "object" ? rawPagination as Record<string, unknown> : {};
  const pageSize = activityPageSizeValue(source.page_size ?? source.pageSize ?? fallbackPageSize);
  const total = Math.max(0, cleanPositiveInt(source.total, rowCount));
  const totalPages = Math.max(1, cleanPositiveInt(source.total_pages ?? source.totalPages, Math.ceil(total / pageSize) || 1));
  const page = Math.min(Math.max(1, cleanPositiveInt(source.page, fallbackPage)), totalPages);
  const from = total === 0 ? 0 : cleanPositiveInt(source.from, (page - 1) * pageSize + 1);
  const to = total === 0 ? 0 : Math.min(total, cleanPositiveInt(source.to, from + rowCount - 1));
  return { page, pageSize, total, totalPages, from, to };
}

export function createActivityCatalogRequestSequencer(): {
  start: () => ActivityCatalogRequestToken;
  isCurrent: (token: ActivityCatalogRequestToken) => boolean;
  isAbortError: (error: unknown) => boolean;
} {
  let latestId = 0;
  let controller: AbortController | null = null;
  return {
    start() {
      if (controller) {
        controller.abort();
      }
      controller = new AbortController();
      latestId += 1;
      return { id: latestId, signal: controller.signal };
    },
    isCurrent(token) {
      return token.id === latestId;
    },
    isAbortError(error) {
      return (
        (error instanceof DOMException && error.name === "AbortError")
        || (typeof error === "object" && error !== null && "name" in error && (error as { name?: unknown }).name === "AbortError")
      );
    },
  };
}

export function debounceActivityCatalogLoad(callback: () => void, delayMs = 300): () => void {
  let timeoutId: ReturnType<typeof setTimeout> | null = null;
  return () => {
    if (timeoutId) {
      clearTimeout(timeoutId);
    }
    timeoutId = setTimeout(() => {
      timeoutId = null;
      callback();
    }, delayMs);
  };
}
