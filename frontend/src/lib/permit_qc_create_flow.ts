import { buildCatalogScope } from "./permit_qc_create";
import { norm } from "./permit_qc_shared";

export type ApplyPermitScopeOptions = {
  preserveProject?: boolean;
  preserveWorkPackage?: boolean;
};

export type PermitQcCreateFlowDeps = {
  inputValue: (id: string) => string;
  setInputValue?: (id: string, value: unknown) => void;
  getCatalogRows?: (moduleKey: string, key: string) => Record<string, unknown>[];
  allContractRows?: (moduleKey: string) => Record<string, unknown>[];
  selectedPermitScopeOption?: (moduleKey: string) => Record<string, unknown> | null;
  updateContractSummary?: (moduleKey: string) => void;
};

function keyOf(moduleKey: string): string {
  return norm(moduleKey).toLowerCase();
}

export function selectedPermitScopeOption(
  moduleKey: string,
  deps: Pick<PermitQcCreateFlowDeps, "inputValue" | "getCatalogRows">
): Record<string, unknown> | null {
  const key = keyOf(moduleKey);
  const assignmentId = Number(
    deps.inputValue(`pqc-form-template-id-${key}`) || deps.inputValue(`pqc-form-template-assignment-${key}`) || 0
  );
  if (assignmentId <= 0) return null;
  const scopeOptions = deps.getCatalogRows?.(moduleKey, "permit_scope_options") || [];
  return (
    scopeOptions.find((row) => Number(row.template_assignment_id || row.id || 0) === assignmentId) || null
  );
}

export function applyPermitScopeOption(
  moduleKey: string,
  option: Record<string, unknown> | null,
  options: ApplyPermitScopeOptions,
  deps: Pick<PermitQcCreateFlowDeps, "inputValue" | "setInputValue" | "updateContractSummary">
): void {
  const setInputValue = deps.setInputValue;
  if (!setInputValue) return;
  const key = keyOf(moduleKey);
  const currentProject = deps.inputValue(`pqc-form-project-${key}`);
  const currentWorkPackage = deps.inputValue(`pqc-form-work-package-${key}`);
  if (!option) {
    setInputValue(`pqc-form-template-assignment-${key}`, "");
    setInputValue(`pqc-form-template-real-id-${key}`, "");
    setInputValue(`pqc-form-template-id-${key}`, "");
    if (!options.preserveProject) setInputValue(`pqc-form-project-${key}`, "");
    setInputValue(`pqc-form-discipline-${key}`, "");
    setInputValue(`pqc-form-contract-${key}`, "");
    if (!options.preserveWorkPackage) setInputValue(`pqc-form-work-package-${key}`, "");
    setInputValue(`pqc-form-contract-number-${key}`, "");
    setInputValue(`pqc-form-contract-subject-${key}`, "");
    setInputValue(`pqc-form-contract-block-${key}`, "");
    return;
  }
  setInputValue(`pqc-form-template-assignment-${key}`, option.template_assignment_id || option.id || "");
  setInputValue(`pqc-form-template-real-id-${key}`, option.template_id || "");
  setInputValue(`pqc-form-template-id-${key}`, option.template_assignment_id || option.id || "");
  const lockedProject = String(option.project_code || "").trim();
  if (lockedProject) setInputValue(`pqc-form-project-${key}`, lockedProject);
  else setInputValue(`pqc-form-project-${key}`, options.preserveProject ? currentProject : "");
  setInputValue(`pqc-form-discipline-${key}`, option.discipline_code || "");
  setInputValue(`pqc-form-topic-${key}`, option.topic_code || "");
  setInputValue(`pqc-form-contract-${key}`, option.organization_contract_id || "");
  setInputValue(`pqc-form-contract-number-${key}`, option.contract_number || "");
  setInputValue(`pqc-form-contract-subject-${key}`, option.contract_subject || "");
  setInputValue(`pqc-form-contract-block-${key}`, option.contract_block || "");
  const lockedWorkPackage = String(option.work_package || "").trim();
  if (lockedWorkPackage) setInputValue(`pqc-form-work-package-${key}`, lockedWorkPackage);
  else setInputValue(`pqc-form-work-package-${key}`, options.preserveWorkPackage ? currentWorkPackage : "");
  deps.updateContractSummary?.(moduleKey);
}

export function moduleCatalogScope(
  moduleKey: string,
  source: "form" | "filter",
  deps: Pick<PermitQcCreateFlowDeps, "inputValue" | "allContractRows" | "selectedPermitScopeOption">
): Record<string, unknown> {
  const key = keyOf(moduleKey);
  const projectId = source === "filter" ? `pqc-filter-project-${key}` : `pqc-form-project-${key}`;
  const disciplineId = source === "filter" ? `pqc-filter-discipline-${key}` : `pqc-form-discipline-${key}`;
  const topicId = source === "filter" ? `pqc-filter-topic-${key}` : `pqc-form-topic-${key}`;
  const workPackageId = source === "filter" ? `pqc-filter-work-package-${key}` : `pqc-form-work-package-${key}`;
  const contractId = source === "form" ? Number(deps.inputValue(`pqc-form-contract-${key}`) || 0) : 0;
  const contract =
    contractId > 0
      ? (deps.allContractRows?.(moduleKey) || []).find((row) => Number(row.id || 0) === contractId)
      : null;
  const selectedScope = source === "form" ? deps.selectedPermitScopeOption?.(moduleKey) || null : null;
  return buildCatalogScope({
    source,
    project_code: deps.inputValue(projectId),
    discipline_code: deps.inputValue(disciplineId),
    topic_code: deps.inputValue(topicId),
    work_package: deps.inputValue(workPackageId),
    organization_contract_id: contractId || null,
    contractor_org_id: contract ? contract.organization_id : null,
    selected_scope: selectedScope,
  });
}
