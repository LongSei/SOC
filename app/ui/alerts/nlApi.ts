// Gọi API tìm alert bằng câu hỏi tự nhiên (issue #195). Chỉ đọc; cookie phiên như api.ts.
import { AuthRequiredError } from "../api";
import type { Alert } from "../types";
import type { AlertFilter } from "./nlFilter";

export interface NlTranslation {
  schema_version: string;
  filter: AlertFilter;
  explanation: string;
  needs_clarification: boolean;
  clarification: string | null;
  unsupported_terms: string[];
  translator: { mode: "llm" | "rules"; fallback_reason: string | null; model_version: string | null };
}

export interface FilterResult {
  filter: AlertFilter;
  explanation: string;
  items: Alert[];
  total: number;
}

async function postJson(url: string, body: unknown): Promise<Response> {
  const res = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (res.status === 401) throw new AuthRequiredError();
  if (res.status === 403) throw new Error("Tài khoản không có quyền đọc cảnh báo");
  if (res.status === 429) throw new Error("Gửi quá nhanh, thử lại sau một giây");
  return res;
}

// Chỉ dịch (execute=false): analyst xem/sửa bộ lọc trước khi áp dụng, không chạy ngầm.
export async function translateQuestion(question: string): Promise<NlTranslation> {
  const res = await postJson("/api/v1/alerts/nl-query", { question, execute: false });
  if (res.status === 422) throw new Error("Câu hỏi rỗng hoặc quá dài (tối đa 300 ký tự)");
  if (!res.ok) throw new Error("Không dịch được câu hỏi");
  return res.json();
}

export async function runAlertFilter(filter: AlertFilter, offset = 0): Promise<FilterResult> {
  const res = await postJson("/api/v1/alerts/query", { filter, offset });
  if (res.status === 422) {
    const body = await res.json().catch(() => null);
    const errors: string[] = Array.isArray(body?.errors) ? body.errors : [];
    throw new Error(`Bộ lọc không hợp lệ${errors.length ? ": " + errors.join("; ") : ""}`);
  }
  if (!res.ok) throw new Error("Không chạy được bộ lọc");
  return res.json();
}
