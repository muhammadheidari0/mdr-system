import { exportCommReportCsv, exportCommReportToExcel, generateCommReport } from "./reports_comm";
import {
  exportMaterialRequestReportCsv,
  exportMaterialRequestReportXlsx,
  fillMaterialRequestReportCatalogs,
  isMaterialRequestReportLoaded,
  loadMaterialRequestReport,
  markMaterialRequestReportPending,
  moveMaterialRequestReportPage,
  openMaterialRequestPrintPreview,
  resetMaterialRequestReportPage,
  setMaterialRequestReportMode,
} from "./reports_material_requests";
import {
  exportPaymentWorkReportCsv,
  exportPaymentWorkReportXlsx,
  fillPaymentWorkReportCatalogs,
  isPaymentWorkReportLoaded,
  loadPaymentWorkReport,
  markPaymentWorkReportPending,
  movePaymentWorkReportPage,
  refreshPaymentWorkContractOptions,
  resetPaymentWorkReportPage,
  togglePaymentWorkColumn,
} from "./reports_payment_work";
import {
  closeSiteLogDetail,
  downloadSiteLogPdf,
  exportSiteLogReportCsv,
  exportSiteLogReportXlsx,
  exportSiteLogRowCsv,
  fillCatalogSelects,
  loadSiteLogCatalog,
  loadSiteLogReport,
  markSiteLogReportPending,
  moveSiteLogPage,
  onSiteLogFilterChanged,
  openSiteLogDetail,
  refreshSiteLogContractOptions,
  selectSiteLogSection,
  setSiteLogSort,
  toggleSiteLogColumn,
} from "./reports_site_log";
import { siteLogReportState } from "./reports_state";
import { toast } from "./reports_dom";

function eventTargetElement(event: Event): Element | null {
  return event.target instanceof Element ? event.target : null;
}

export function activateReportsTab(tabKey: string): void {
  const root = document.getElementById("view-reports");
  if (!root) return;
  root.querySelectorAll("[data-report-tab-target]").forEach((button) => {
    button.classList.toggle("active", button.getAttribute("data-report-tab-target") === tabKey);
  });
  root.querySelectorAll("[data-report-tab-panel]").forEach((panel) => {
    const active = panel.getAttribute("data-report-tab-panel") === tabKey;
    if (panel instanceof HTMLElement) panel.hidden = !active;
    panel.classList.toggle("active", active);
  });
}

export function bindReportsActions(): void {
  const root = document.getElementById("view-reports");
  if (!(root instanceof HTMLElement) || root.dataset.reportsActionsBound === "1") return;

  root.addEventListener("click", (event) => {
    const target = eventTargetElement(event);
    const tab = target?.closest("[data-report-tab-target]");
    if (tab && root.contains(tab)) {
      event.preventDefault();
      activateReportsTab(String(tab.getAttribute("data-report-tab-target") || "site-log"));
      return;
    }

    const trigger = target?.closest("[data-report-action]");
    if (!trigger || !root.contains(trigger)) return;
    const action = String(trigger.getAttribute("data-report-action") || "").trim().toLowerCase();
    const logId = Number(trigger.getAttribute("data-log-id") || 0);
    const rowIndex = Number(trigger.getAttribute("data-row-index") ?? -1);

    void (async () => {
      try {
        if (action === "site-log-section") {
          event.preventDefault();
          selectSiteLogSection(root, trigger.getAttribute("data-report-section") || "general");
          return;
        }
        if (action === "site-log-generate") {
          event.preventDefault();
          siteLogReportState.pagination.page = 1;
          await loadSiteLogReport();
          return;
        }
        if (action === "site-log-export-csv") {
          event.preventDefault();
          await exportSiteLogReportCsv();
          return;
        }
        if (action === "site-log-export-xlsx") {
          event.preventDefault();
          await exportSiteLogReportXlsx();
          return;
        }
        if (action === "site-log-sort") {
          event.preventDefault();
          setSiteLogSort(String(trigger.getAttribute("data-sort-key") || ""));
          if (siteLogReportState.loaded && !siteLogReportState.dirty) {
            await loadSiteLogReport();
          } else {
            markSiteLogReportPending("مرتب‌سازی انتخاب شد؛ برای نمایش جدول، اجرای گزارش را بزنید.");
          }
          return;
        }
        if (action === "site-log-page-prev") {
          event.preventDefault();
          if (siteLogReportState.loaded && !siteLogReportState.dirty && moveSiteLogPage("prev")) await loadSiteLogReport();
          return;
        }
        if (action === "site-log-page-next") {
          event.preventDefault();
          if (siteLogReportState.loaded && !siteLogReportState.dirty && moveSiteLogPage("next")) await loadSiteLogReport();
          return;
        }
        if (action === "site-log-open" && logId > 0) {
          event.preventDefault();
          await openSiteLogDetail(logId);
          return;
        }
        if (action === "site-log-close-detail") {
          event.preventDefault();
          closeSiteLogDetail();
          return;
        }
        if (action === "site-log-pdf" && logId > 0) {
          event.preventDefault();
          await downloadSiteLogPdf(logId);
          return;
        }
        if (action === "site-log-row-csv" && logId > 0) {
          event.preventDefault();
          exportSiteLogRowCsv(logId, rowIndex);
          return;
        }
        if (action === "comm-generate" || action === "generate") {
          event.preventDefault();
          await generateCommReport();
          return;
        }
        if (action === "comm-export" || action === "export") {
          event.preventDefault();
          await exportCommReportToExcel();
          return;
        }
        if (action === "comm-export-csv") {
          event.preventDefault();
          await exportCommReportCsv();
          return;
        }
        if (action === "mr-generate") {
          event.preventDefault();
          resetMaterialRequestReportPage();
          await loadMaterialRequestReport();
          return;
        }
        if (action === "mr-mode") {
          event.preventDefault();
          setMaterialRequestReportMode(String(trigger.getAttribute("data-report-mr-mode") || "requests"));
          return;
        }
        if (action === "mr-export-xlsx") {
          event.preventDefault();
          await exportMaterialRequestReportXlsx();
          return;
        }
        if (action === "mr-export-csv") {
          event.preventDefault();
          await exportMaterialRequestReportCsv();
          return;
        }
        if (action === "mr-page-prev") {
          event.preventDefault();
          if (isMaterialRequestReportLoaded() && moveMaterialRequestReportPage("prev")) await loadMaterialRequestReport();
          return;
        }
        if (action === "mr-page-next") {
          event.preventDefault();
          if (isMaterialRequestReportLoaded() && moveMaterialRequestReportPage("next")) await loadMaterialRequestReport();
          return;
        }
        if (action === "mr-open") {
          event.preventDefault();
          openMaterialRequestPrintPreview(Number(trigger.getAttribute("data-request-id") || 0));
          return;
        }
        if (action === "payment-generate") {
          event.preventDefault();
          resetPaymentWorkReportPage();
          await loadPaymentWorkReport();
          return;
        }
        if (action === "payment-export-xlsx") {
          event.preventDefault();
          await exportPaymentWorkReportXlsx();
          return;
        }
        if (action === "payment-export-csv") {
          event.preventDefault();
          await exportPaymentWorkReportCsv();
          return;
        }
        if (action === "payment-page-prev") {
          event.preventDefault();
          if (isPaymentWorkReportLoaded() && movePaymentWorkReportPage("prev")) await loadPaymentWorkReport();
          return;
        }
        if (action === "payment-page-next") {
          event.preventDefault();
          if (isPaymentWorkReportLoaded() && movePaymentWorkReportPage("next")) await loadPaymentWorkReport();
          return;
        }
      } catch (error) {
        console.error(error);
        toast(error instanceof Error ? error.message : "عملیات گزارش ناموفق بود.", "error");
      }
    })();
  });

  root.addEventListener("change", (event) => {
    const target = eventTargetElement(event);
    if (!target) return;
    if (target.matches('[data-report-action="site-log-toggle-column"]')) {
      toggleSiteLogColumn(
        String(target.getAttribute("data-column-key") || "").trim(),
        target instanceof HTMLInputElement ? target.checked : false,
      );
      return;
    }
    if (target.matches('[data-report-action="payment-toggle-column"]')) {
      togglePaymentWorkColumn(
        String(target.getAttribute("data-column-key") || "").trim(),
        target instanceof HTMLInputElement ? target.checked : false,
      );
      return;
    }
    if (target.id === "rpt-site-organization") refreshSiteLogContractOptions();
    onSiteLogFilterChanged(target);
    if (target.id === "rpt-payment-organization") refreshPaymentWorkContractOptions();
    if (target instanceof HTMLElement && target.id.startsWith("rpt-payment-")) {
      resetPaymentWorkReportPage();
      markPaymentWorkReportPending("فیلترهای گزارش کارکرد تغییر کرده‌اند؛ برای نمایش جدول، اجرای گزارش را بزنید.");
    }
    if (target instanceof HTMLElement && target.id.startsWith("rpt-mr-")) {
      resetMaterialRequestReportPage();
      markMaterialRequestReportPending("فیلترهای گزارش مصالح تغییر کرده‌اند؛ برای نمایش جدول، اجرای گزارش را بزنید.");
    }
  });

  root.addEventListener("input", (event) => {
    const target = eventTargetElement(event);
    if (target?.id === "rpt-site-search") {
      siteLogReportState.pagination.page = 1;
      markSiteLogReportPending("جستجو تغییر کرده است؛ برای نمایش جدول، اجرای گزارش را بزنید.");
    }
    if (target?.id === "rpt-mr-search") {
      resetMaterialRequestReportPage();
      markMaterialRequestReportPending("جستجوی گزارش مصالح تغییر کرده است؛ برای نمایش جدول، اجرای گزارش را بزنید.");
    }
    if (target?.id === "rpt-payment-search") {
      resetPaymentWorkReportPage();
      markPaymentWorkReportPending("جستجوی گزارش کارکرد تغییر کرده است؛ برای نمایش جدول، اجرای گزارش را بزنید.");
    }
  });

  root.addEventListener("keydown", (event) => {
    const target = eventTargetElement(event);
    if (event instanceof KeyboardEvent && event.key === "Enter" && target?.id === "rpt-site-search") {
      event.preventDefault();
      siteLogReportState.pagination.page = 1;
      void loadSiteLogReport();
    }
    if (event instanceof KeyboardEvent && event.key === "Enter" && target?.id === "rpt-mr-search") {
      event.preventDefault();
      resetMaterialRequestReportPage();
      void loadMaterialRequestReport();
    }
    if (event instanceof KeyboardEvent && event.key === "Enter" && target?.id === "rpt-payment-search") {
      event.preventDefault();
      resetPaymentWorkReportPage();
      void loadPaymentWorkReport();
    }
  });

  root.dataset.reportsActionsBound = "1";
}

export function initReportsView(): void {
  fillCatalogSelects();
  fillMaterialRequestReportCatalogs();
  void fillPaymentWorkReportCatalogs().catch((error: unknown) => console.warn(error));
  bindReportsActions();
  void loadSiteLogCatalog().catch((error: unknown) => console.warn(error));
  activateReportsTab("site-log");
}

export { exportCommReportCsv, exportCommReportToExcel, generateCommReport };
