const reportsRuntimeWindow = window as unknown as {
  initReportsView?: () => void;
  AppEvents?: {
    on?: (eventName: string, handler: (payload: { viewId?: unknown }) => void) => void;
  };
};

function initReports(): void {
  reportsRuntimeWindow.initReportsView?.();
}

reportsRuntimeWindow.AppEvents?.on?.("view:activated", ({ viewId }) => {
  if (String(viewId || "").trim() === "view-reports") initReports();
});

if (document.getElementById("view-reports")?.classList.contains("active")) {
  initReports();
}
