export type PermitQcCheckValueInput = {
  actionEl: HTMLElement;
  upper: (value: unknown) => string;
};

function stationControls(input: PermitQcCheckValueInput, selector: string): HTMLElement[] {
  const card = input.actionEl.closest<HTMLElement>(".permit-qc-station-card");
  return Array.from(card?.querySelectorAll<HTMLElement>(selector) || []);
}

function controlValue(control: HTMLElement): string {
  if (control instanceof HTMLInputElement || control instanceof HTMLSelectElement || control instanceof HTMLTextAreaElement) {
    return String(control.value || "").trim();
  }
  return "";
}

function controlLabel(control: HTMLElement, fallback: string): string {
  return String(control.getAttribute("data-pqc-check-label") || "").trim() || fallback;
}

function noteValue(input: PermitQcCheckValueInput, selector: string, checkId: number): string {
  const card = input.actionEl.closest<HTMLElement>(".permit-qc-station-card");
  const notes = Array.from(card?.querySelectorAll<HTMLElement>(selector) || []);
  const note = notes.find((item) => Number(item.getAttribute("data-pqc-check-note-id") || 0) === checkId);
  return note ? controlValue(note) : "";
}

function collectStationChecks(
  input: PermitQcCheckValueInput,
  controlSelector: string,
  noteSelector: string
): Record<string, unknown>[] {
  return stationControls(input, controlSelector)
    .map((control) => {
      const checkId = Number(control.getAttribute("data-pqc-check-id") || 0);
      const checkType = input.upper(control.getAttribute("data-pqc-check-type") || "TEXT");
      const rawValue = controlValue(control);

      const row: Record<string, unknown> = { check_id: checkId };
      if (checkType === "BOOLEAN") {
        row.value_bool = rawValue === "" ? null : rawValue === "true";
      } else if (checkType === "NUMBER") {
        row.value_number = rawValue === "" ? null : Number(rawValue);
      } else if (checkType === "DATE") {
        row.value_date = rawValue || null;
      } else {
        row.value_text = rawValue;
      }
      row.note = noteValue(input, noteSelector, checkId);

      return row;
    })
    .filter((row) => Number(row.check_id || 0) > 0);
}

export function collectStationReviewChecks(input: PermitQcCheckValueInput): Record<string, unknown>[] {
  return collectStationChecks(input, "[data-pqc-check-input]", "[data-pqc-check-note]");
}

export function collectStationContractorChecks(input: PermitQcCheckValueInput): Record<string, unknown>[] {
  return collectStationChecks(input, "[data-pqc-contractor-check-input]", "[data-pqc-contractor-check-note]");
}

export function findMissingRequiredReviewChecks(input: PermitQcCheckValueInput): string[] {
  return stationControls(input, "[data-pqc-check-input][data-pqc-check-required='1']")
    .filter((control) => controlValue(control) === "")
    .map((control) => controlLabel(control, "آیتم اجباری"));
}

export function findMissingRequiredContractorChecks(input: PermitQcCheckValueInput): string[] {
  return stationControls(input, "[data-pqc-contractor-check-input][data-pqc-check-required='1']")
    .filter((control) => controlValue(control) === "")
    .map((control) => controlLabel(control, "آیتم اجباری"));
}

export function findRejectedBooleanReviewChecks(input: PermitQcCheckValueInput): string[] {
  return stationControls(input, "[data-pqc-check-input][data-pqc-check-type='BOOLEAN'][data-pqc-check-required='1']")
    .filter((control) => controlValue(control) === "false")
    .map((control) => controlLabel(control, "آیتم مردود"));
}
