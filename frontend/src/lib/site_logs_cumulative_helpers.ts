import { formatInputNumber, toNumber, upper } from "./site_logs_display";
import type { CumulativeSectionKind } from "./site_logs_sections";

type CumulativeRow = Record<string, unknown>;
type CumulativeSnapshot = Record<string, Record<string, unknown>>;

function asRecord(value: unknown): Record<string, unknown> {
  return value && typeof value === "object" ? (value as Record<string, unknown>) : {};
}

export function cumulativeRowKey(section: CumulativeSectionKind, row: CumulativeRow): string {
  const values =
    section === "activity"
      ? [row.activity_code, row.block, row.floor]
      : [row.material_code, row.consumption_block, row.consumption_location, row.consumption_floor, row.unit];
  return values.map((item) => upper(item)).join("|");
}

export function previousCumulativeForRow(
  snapshot: CumulativeSnapshot | undefined,
  section: CumulativeSectionKind,
  row: CumulativeRow
): number {
  const lookupKey = cumulativeRowKey(section, row);
  if (!lookupKey.replace(/\|/g, "")) return 0;
  const sectionRows = asRecord(snapshot?.[section]);
  const matched = asRecord(sectionRows[lookupKey]);
  return toNumber(matched.previous_cumulative_quantity) ?? 0;
}

export function cumulativeDailyField(section: CumulativeSectionKind): "today_quantity" | "consumed_quantity" {
  return section === "activity" ? "today_quantity" : "consumed_quantity";
}

export function autoCumulativeValueForRow(
  snapshot: CumulativeSnapshot | undefined,
  section: CumulativeSectionKind,
  row: CumulativeRow
): string {
  const dailyValue = toNumber(row[cumulativeDailyField(section)]) ?? 0;
  const previousValue = previousCumulativeForRow(snapshot, section, row);
  const total = previousValue + dailyValue;
  return total > 0 ? formatInputNumber(total) : "";
}

export function autoActivityTodayValueForRow(
  snapshot: CumulativeSnapshot | undefined,
  row: CumulativeRow
): string {
  const cumulativeValue = toNumber(row.cumulative_quantity);
  if (cumulativeValue === null) return "";
  const previousValue = previousCumulativeForRow(snapshot, "activity", row);
  const todayValue = cumulativeValue - previousValue;
  if (todayValue < 0) return "";
  return formatInputNumber(todayValue);
}

export function initialActivityCumulativeValueForRow(
  snapshot: CumulativeSnapshot | undefined,
  row: CumulativeRow
): string {
  const previousValue = previousCumulativeForRow(snapshot, "activity", row);
  const todayValue = toNumber(row.today_quantity) ?? 0;
  return previousValue || todayValue ? formatInputNumber(previousValue + todayValue) : "";
}

export function cumulativeTriggerFields(section: CumulativeSectionKind): string[] {
  return section === "activity"
    ? ["activity_code", "activity_title", "block", "floor", "today_quantity", "cumulative_quantity"]
    : ["material_code", "title", "consumption_block", "consumption_location", "consumption_floor", "unit", "consumed_quantity"];
}
