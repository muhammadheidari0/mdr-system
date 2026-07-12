export type SettingsStorageRequestTicket = {
  readonly id: number;
  readonly signal: AbortSignal;
  isCurrent: () => boolean;
};

export type SettingsStorageRequestSequencer = {
  next: () => SettingsStorageRequestTicket;
  cancel: () => void;
  isCurrent: (id: number) => boolean;
};

export function createSettingsStorageRequestSequencer(): SettingsStorageRequestSequencer {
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

export function isSettingsStorageAbortError(error: unknown): boolean {
  if (!error || typeof error !== "object") return false;
  const maybeError = error as { name?: unknown; code?: unknown };
  return maybeError.name === "AbortError" || maybeError.code === 20;
}
