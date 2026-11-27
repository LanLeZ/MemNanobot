import { fetchWithTimeout } from "./http";

export interface DreamPiece {
  uid: string; raw_hash: string; message_index: number; field: string; role: string;
  start: number; end: number; text: string;
}
export interface DreamReview {
  source: string; target: string; status: "related" | "not_linked" | "evidence_limited";
  reason: string; evidence: DreamPiece[]; window_limited: boolean;
}
export interface DreamBatch {
  id: string; status: string; upper: number; cursor_before: number; cursor_after: number | null;
  candidate_pairs: number; attempts: number; error: string | null; started_at: number;
  finished_at: number | null; model_calls: number | null;
  targets?: number; available_targets?: number; reviewed?: number; related?: number;
  not_linked?: number; evidence_limited?: number;
  unavailable_reviews?: number;
}
export interface DreamReport {
  schema_version: number; enabled: boolean; scheduled?: boolean; store_id?: string; cursor?: number;
  pending?: number; total_batches?: number; history_limit?: number; batches: DreamBatch[];
  batch?: DreamBatch | null; nodes?: { uid: string; short: string; session: string; time: string; is_target: boolean }[];
  edges?: { source: string; target: string; origin: "dream" | "knn"; review_index: number | null }[];
  reviews?: DreamReview[]; truncated?: boolean;
}
export interface DreamNote {
  uid: string; available: boolean; short?: string; span?: string; time?: string;
  source?: { session: string; generation: string; unit_key: string }; pieces?: DreamPiece[];
}

export async function readDream<T extends DreamReport | DreamNote>(token: string, query: Record<string, string>, signal?: AbortSignal): Promise<T> {
  const response = await fetchWithTimeout(`/api/webui/dream?${new URLSearchParams(query)}`, {
    headers: { Authorization: `Bearer ${token}` }, credentials: "same-origin", cache: "no-store", signal,
  });
  if (!response.ok) throw new Error(`Dream HTTP ${response.status}`);
  const value: unknown = await response.json();
  if (!value || typeof value !== "object" || (!("schema_version" in value) && !("available" in value))) {
    throw new Error("Invalid Dream response");
  }
  return value as T;
}
