import { norm } from "./permit_qc_shared";

export type PermitQcOptionRow = Record<string, unknown>;

export type WorkPackageOption = {
  value: string;
  label: string;
};

function firstValue(row: PermitQcOptionRow | undefined, keys: string[]): string {
  if (!row) return "";
  for (const key of keys) {
    const value = norm(row[key]);
    if (value) return value;
  }
  return "";
}

export function resolveProjectSelection(input: {
  selectedProject: unknown;
  lockedProject: unknown;
  projects: PermitQcOptionRow[];
}): { value: string; locked: boolean } {
  const lockedProject = norm(input.lockedProject);
  const selectedProject = norm(input.selectedProject);
  const singleProject = input.projects.length === 1 ? firstValue(input.projects[0], ["code", "project_code"]) : "";
  return { value: lockedProject || selectedProject || singleProject, locked: Boolean(lockedProject) };
}

export function resolveScopeAssignmentSelection(input: {
  selectedAssignment: unknown;
  scopeOptions: PermitQcOptionRow[];
}): { value: string; selectedStillAllowed: boolean; autoSelected: boolean } {
  const selectedAssignment = norm(input.selectedAssignment);
  const selectedStillAllowed =
    !selectedAssignment ||
    input.scopeOptions.some((row) => firstValue(row, ["template_assignment_id", "id"]) === selectedAssignment);
  let value = selectedStillAllowed ? selectedAssignment : "";
  let autoSelected = false;
  if (!value && input.scopeOptions.length === 1) {
    value = firstValue(input.scopeOptions[0], ["template_assignment_id", "id"]);
    autoSelected = Boolean(value);
  }
  return { value, selectedStillAllowed, autoSelected };
}

export function resolveTemplateSelection(input: {
  selectedTemplate: unknown;
  templates: PermitQcOptionRow[];
}): { value: string; selectedStillAllowed: boolean; autoSelected: boolean } {
  const selectedTemplate = norm(input.selectedTemplate);
  const selectedStillAllowed =
    !selectedTemplate || input.templates.some((row) => firstValue(row, ["id"]) === selectedTemplate);
  let value = selectedStillAllowed ? selectedTemplate : "";
  let autoSelected = false;
  if (!value && input.templates.length === 1) {
    value = firstValue(input.templates[0], ["id"]);
    autoSelected = Boolean(value);
  }
  return { value, selectedStillAllowed, autoSelected };
}

export function workPackageOptions(rows: PermitQcOptionRow[]): WorkPackageOption[] {
  return rows.map((row) => ({
    value: firstValue(row, ["value", "package_code"]),
    label: firstValue(row, ["label", "value", "package_code"]),
  }));
}

export function resolveWorkPackageSelection(input: {
  selectedWorkPackage: unknown;
  lockedWorkPackage: unknown;
  workPackages: PermitQcOptionRow[];
}): { value: string; locked: boolean; selectedStillAvailable: boolean; packageRows: WorkPackageOption[] } {
  const lockedWorkPackage = norm(input.lockedWorkPackage);
  const selectedWorkPackage = norm(input.selectedWorkPackage);
  const packageRows = workPackageOptions(input.workPackages);
  if (lockedWorkPackage) {
    return {
      value: lockedWorkPackage,
      locked: true,
      selectedStillAvailable: true,
      packageRows: [{ value: lockedWorkPackage, label: lockedWorkPackage }],
    };
  }
  const selectedStillAvailable =
    !selectedWorkPackage || packageRows.some((row) => row.value && row.value === selectedWorkPackage);
  let value = selectedStillAvailable ? selectedWorkPackage : "";
  if (!value && packageRows.length === 1) value = packageRows[0].value;
  return { value, locked: false, selectedStillAvailable, packageRows };
}
