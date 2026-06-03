export type PermitQcCheckValueInput = {
  actionEl: HTMLElement;
  upper: (value: unknown) => string;
};

export function collectStationReviewChecks(input: PermitQcCheckValueInput): Record<string, unknown>[] {
  const card = input.actionEl.closest<HTMLElement>(".permit-qc-station-card");
  const controls = Array.from(card?.querySelectorAll<HTMLElement>("[data-pqc-check-input]") || []);

  return controls
    .map((control) => {
      const checkId = Number(control.getAttribute("data-pqc-check-id") || 0);
      const checkType = input.upper(control.getAttribute("data-pqc-check-type") || "TEXT");
      let rawValue = "";
      if (control instanceof HTMLInputElement || control instanceof HTMLSelectElement || control instanceof HTMLTextAreaElement) {
        rawValue = String(control.value || "").trim();
      }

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

      return row;
    })
    .filter((row) => Number(row.check_id || 0) > 0);
}
