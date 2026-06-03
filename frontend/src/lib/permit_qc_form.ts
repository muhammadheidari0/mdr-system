import {
  buildCatalogScope,
  buildCreatePayload,
  buildUpdatePayload,
  type PermitQcCatalogScopeInput,
} from "./permit_qc_create";
import { buildReviewPayload } from "./permit_qc_review";
import { norm, toInt, toIsoDate, upper } from "./permit_qc_shared";

export type { PermitQcCatalogScopeInput } from "./permit_qc_create";

export interface PermitQcFormBridge {
  norm(value: unknown): string;
  upper(value: unknown): string;
  toInt(value: unknown): number | null;
  toIsoDate(value: unknown): string | null;
  buildCatalogScope(input: PermitQcCatalogScopeInput): Record<string, unknown>;
  buildCreatePayload(moduleKey: string, payload: Record<string, unknown>): Record<string, unknown>;
  buildUpdatePayload(payload: Record<string, unknown>): Record<string, unknown>;
  buildReviewPayload(payload: Record<string, unknown>): Record<string, unknown>;
}

export function createPermitQcFormBridge(): PermitQcFormBridge {
  return {
    norm,
    upper,
    toInt,
    toIsoDate,
    buildCatalogScope,
    buildCreatePayload,
    buildUpdatePayload,
    buildReviewPayload,
  };
}
