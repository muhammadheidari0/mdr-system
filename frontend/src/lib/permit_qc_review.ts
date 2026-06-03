import { norm, toInt, toIsoDate, upper } from "./permit_qc_shared";

export function buildReviewPayload(payload: Record<string, unknown>): Record<string, unknown> {
  const action = upper(payload.action) || "APPROVE";
  const checks = Array.isArray(payload.checks) ? payload.checks : [];
  return {
    station_id: toInt(payload.station_id),
    action,
    note: norm(payload.note) || null,
    checks: checks
      .map((item) => {
        const row = item && typeof item === "object" ? (item as Record<string, unknown>) : {};
        return {
          check_id: toInt(row.check_id),
          value_text: norm(row.value_text) || null,
          value_bool: typeof row.value_bool === "boolean" ? row.value_bool : null,
          value_number: Number.isFinite(Number(row.value_number)) ? Number(row.value_number) : null,
          value_date: toIsoDate(row.value_date),
          note: norm(row.note) || null,
        };
      })
      .filter((item) => Number(item.check_id) > 0),
  };
}
