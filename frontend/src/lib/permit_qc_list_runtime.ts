export type PermitListPagination = {
  page: number;
  pageSize: number;
  total: number;
};

export function permitListPaginationState(
  state: Record<string, unknown>,
  defaultPageSize: number
): PermitListPagination {
  const current =
    state.listPagination && typeof state.listPagination === "object"
      ? (state.listPagination as Partial<PermitListPagination>)
      : {};
  const pageSize = Math.max(5, Math.min(100, Number(current.pageSize || defaultPageSize) || defaultPageSize));
  const page = Math.max(1, Number(current.page || 1) || 1);
  const pagination = {
    page,
    pageSize,
    total: Number(current.total || 0) || 0,
  };
  state.listPagination = pagination;
  return pagination;
}

export function resetPermitListPageState(state: Record<string, unknown>, defaultPageSize: number): void {
  permitListPaginationState(state, defaultPageSize).page = 1;
}

export function permitListPageCount(total: number, pageSize: number, defaultPageSize: number): number {
  const normalizedPageSize = Math.max(1, Number(pageSize || defaultPageSize) || defaultPageSize);
  return Math.max(1, Math.ceil((Number(total || 0) || 0) / normalizedPageSize));
}

export function beginPermitListRequest(state: Record<string, unknown>): number {
  const requestSeq = Number(state.listRequestSeq || 0) + 1;
  state.listRequestSeq = requestSeq;
  return requestSeq;
}

export function isCurrentPermitListRequest(state: Record<string, unknown>, requestSeq: number): boolean {
  return Number(state.listRequestSeq || 0) === requestSeq;
}

export function permitListRenderSignature(
  rows: Record<string, unknown>[],
  options: {
    page: number;
    pageSize: number;
    total: number;
  }
): string {
  return JSON.stringify([
    options.page,
    options.pageSize,
    options.total,
    rows.map((row) => [
      row.id,
      row.status_code,
      row.updated_at,
      row.required_station_approved,
      row.required_station_returned,
      row.required_station_requested,
    ]),
  ]);
}
