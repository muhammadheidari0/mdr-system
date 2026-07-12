import { exportCommReportToExcel, generateCommReport, initReportsView } from "../../lib/reports_runtime";

const reportsWindow = window as unknown as {
  initReportsView?: () => void;
  generateReport?: () => Promise<void>;
  exportReportToExcel?: () => Promise<void>;
};

reportsWindow.initReportsView = initReportsView;
reportsWindow.generateReport = generateCommReport;
reportsWindow.exportReportToExcel = exportCommReportToExcel;
