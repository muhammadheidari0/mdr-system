export function norm(value: unknown): string {
  return String(value ?? "").trim();
}

export function upper(value: unknown): string {
  return norm(value).toUpperCase();
}

export function toInt(value: unknown): number | null {
  const raw = norm(value);
  if (!raw) return null;
  const parsed = Number(raw);
  if (!Number.isFinite(parsed)) return null;
  const integer = Math.trunc(parsed);
  return integer > 0 ? integer : null;
}

export function toIsoDate(value: unknown): string | null {
  const raw = norm(value);
  if (!raw) return null;
  if (raw.includes("T")) return raw;
  return `${raw}T00:00:00`;
}

export function pickString(payload: Record<string, unknown>, key: string): string | undefined {
  if (!(key in payload)) return undefined;
  const value = norm(payload[key]);
  return value || "";
}
