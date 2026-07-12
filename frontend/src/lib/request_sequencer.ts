export interface SequencedRequest {
  readonly id: number;
  readonly signal: AbortSignal;
  isCurrent(): boolean;
  finish(): void;
}

export interface RequestSequencer {
  next(): SequencedRequest;
  abort(): void;
}

export function createRequestSequencer(): RequestSequencer {
  let currentId = 0;
  let controller: AbortController | null = null;

  return {
    next(): SequencedRequest {
      if (controller) {
        controller.abort();
      }
      controller = new AbortController();
      currentId += 1;
      const requestId = currentId;
      const requestController = controller;
      return {
        id: requestId,
        signal: requestController.signal,
        isCurrent(): boolean {
          return currentId === requestId && !requestController.signal.aborted;
        },
        finish(): void {
          if (currentId === requestId) {
            controller = null;
          }
        },
      };
    },
    abort(): void {
      if (controller) {
        controller.abort();
        controller = null;
      }
      currentId += 1;
    },
  };
}

export function isAbortError(error: unknown): boolean {
  if (!error || typeof error !== "object") return false;
  const record = error as { name?: unknown; message?: unknown };
  return (
    String(record.name || "").toLowerCase() === "aborterror" ||
    String(record.message || "").toLowerCase().includes("aborted")
  );
}
