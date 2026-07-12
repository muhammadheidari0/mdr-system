export type PermissionsRequestTicket = {
  readonly id: number;
  readonly signal: AbortSignal;
  isCurrent: () => boolean;
};

export type PermissionsRequestSequencer = {
  next: () => PermissionsRequestTicket;
  cancel: () => void;
  isCurrent: (id: number) => boolean;
};

export function createPermissionsRequestSequencer(): PermissionsRequestSequencer {
  let sequence = 0;
  let currentId = 0;
  let currentController: AbortController | null = null;

  return {
    next() {
      if (currentController) currentController.abort();
      const controller = new AbortController();
      const id = ++sequence;
      currentId = id;
      currentController = controller;
      return {
        id,
        signal: controller.signal,
        isCurrent: () => currentId === id && currentController === controller && !controller.signal.aborted,
      };
    },
    cancel() {
      if (currentController) currentController.abort();
      currentController = null;
      currentId = 0;
    },
    isCurrent(id: number) {
      return currentId === id;
    },
  };
}

export function isPermissionsAbortError(error: unknown): boolean {
  if (!error || typeof error !== "object") return false;
  const maybeError = error as { name?: unknown; code?: unknown };
  return maybeError.name === "AbortError" || maybeError.code === 20;
}

export function debouncePermissionsAction<Args extends unknown[]>(
  handler: (...args: Args) => void | Promise<void>,
  waitMs: number,
): (...args: Args) => void {
  let timer: number | undefined;
  return (...args: Args) => {
    if (timer) window.clearTimeout(timer);
    timer = window.setTimeout(() => {
      void handler(...args);
    }, Math.max(0, waitMs));
  };
}
