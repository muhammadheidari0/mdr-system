let currentArchiveListRequest = 0;

export function nextArchiveListRequestToken(): number {
  currentArchiveListRequest += 1;
  return currentArchiveListRequest;
}

export function isCurrentArchiveListRequest(token: number): boolean {
  return Number(token || 0) === currentArchiveListRequest;
}

export function resetArchiveListRequests(): void {
  currentArchiveListRequest = 0;
}
