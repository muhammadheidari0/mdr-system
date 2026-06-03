import { upper } from "./permit_qc_shared";

export type PermitQcRuntimeDeps = {
  showToast?: (message: string, type?: string) => void;
  [key: string]: unknown;
};

export type PermitQcDataBridge = {
  update: (id: number, payload: Record<string, unknown>, deps: PermitQcRuntimeDeps) => Promise<unknown>;
  create: (payload: Record<string, unknown>, deps: PermitQcRuntimeDeps) => Promise<unknown>;
  submit: (id: number, deps: PermitQcRuntimeDeps) => Promise<unknown>;
  resubmit: (id: number, deps: PermitQcRuntimeDeps) => Promise<unknown>;
};

export type PermitQcFormBridge = {
  buildUpdatePayload: (payload: Record<string, unknown>) => Record<string, unknown>;
  buildCreatePayload: (moduleKey: string, payload: Record<string, unknown>) => Record<string, unknown>;
};

export type SavePermitFormActionInput = {
  moduleKey: string;
  deps: PermitQcRuntimeDeps;
  isContractor: boolean;
  state: Record<string, unknown>;
  formPayload: Record<string, unknown>;
  hasScopeOptions: boolean;
  currentId: number;
  submitAfter?: boolean;
  formBridge: PermitQcFormBridge;
  dataBridge: PermitQcDataBridge;
  loadList: (moduleKey: string, deps: PermitQcRuntimeDeps) => Promise<void>;
  openDetail: (moduleKey: string, permitId: number, deps: PermitQcRuntimeDeps) => Promise<void>;
};

function asRecord(value: unknown): Record<string, unknown> {
  return value && typeof value === "object" ? (value as Record<string, unknown>) : {};
}

function validateCreateForm(input: SavePermitFormActionInput): boolean {
  if (!input.isContractor) {
    input.deps.showToast?.("در هاب نظارت، مشخصات پرمیت فقط خواندنی است.", "warning");
    return false;
  }
  const selectedApprover = String(input.formPayload.approver_org_id || input.formPayload.consultant_org_id || "").trim();
  if (!selectedApprover) {
    const catalog = asRecord(input.state.catalog);
    const message = catalog.approval_routes_missing
      ? "برای این پیمانکار/قرارداد هنوز سازمان تاییدکننده تعریف نشده است. ابتدا در تنظیمات سازمان، تاییدکننده Permit/QC را اضافه کنید."
      : "سازمان تاییدکننده را انتخاب کنید.";
    input.deps.showToast?.(message, "error");
    return false;
  }
  const hasTemplate = String(input.formPayload.template_id || "").trim();
  const hasAssignment = String(input.formPayload.template_assignment_id || "").trim();
  if (!hasTemplate || (input.hasScopeOptions && !hasAssignment)) {
    input.deps.showToast?.("Template مجاز برای این پرمیت را انتخاب کنید.", "error");
    return false;
  }
  return true;
}

export async function savePermitFormAction(input: SavePermitFormActionInput): Promise<number> {
  if (!validateCreateForm(input)) return 0;

  let savedId = input.currentId;
  let savedStatus = "";

  if (input.currentId > 0) {
    const payload = input.formBridge.buildUpdatePayload(input.formPayload);
    const result = asRecord(await input.dataBridge.update(input.currentId, payload, input.deps));
    const data = asRecord(result.data);
    savedId = Number(data.id || input.currentId);
    savedStatus = upper(data.status_code);
  } else {
    const payload = input.formBridge.buildCreatePayload(input.moduleKey, input.formPayload);
    const result = asRecord(await input.dataBridge.create(payload, input.deps));
    const data = asRecord(result.data);
    savedId = Number(data.id || 0);
    savedStatus = upper(data.status_code);
  }

  input.state.selectedPermitId = savedId;

  if (input.submitAfter && savedId > 0) {
    if (savedStatus === "RETURNED") {
      await input.dataBridge.resubmit(savedId, input.deps);
    } else {
      await input.dataBridge.submit(savedId, input.deps);
    }
  }

  await input.loadList(input.moduleKey, input.deps);
  if (savedId > 0) {
    await input.openDetail(input.moduleKey, savedId, input.deps);
  }
  return savedId;
}
