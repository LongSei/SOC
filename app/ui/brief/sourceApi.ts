import { useCallback, useRef, useState } from "react";

/** Đoạn nguồn do backend chiếu từ snapshot đang chạy (`/api/v1/source-references`). */
export interface Source {
  source_id: string;
  text: string;
  title: string;
  publisher: string | null;
  revision: string | null;
  section: string | null;
  page: number | null;
  url: string | null;
  usage_limits: string;
  attribution: string | null;
  license_url: string | null;
}

export type SourceState =
  | { status: "loading" }
  | { status: "ready"; source: Source }
  | { status: "error"; message: string };

export const MISSING_CORPUS_MESSAGE = "Brief thiếu phiên bản corpus; chưa thể đối chiếu nguồn.";

export async function fetchSource(sourceId: string, corpusVersion?: string, indexVersion?: string): Promise<Source> {
  if (!corpusVersion) throw new Error(MISSING_CORPUS_MESSAGE);
  const params = new URLSearchParams({ source_id: sourceId, corpus_version: corpusVersion });
  if (indexVersion) params.set("index_version", indexVersion);
  const response = await fetch(`/api/v1/source-references?${params}`, { credentials: "same-origin" });
  if (!response.ok) {
    throw new Error(response.status === 409 ? "Nguồn hiện tại khác phiên bản của brief; cần đúng snapshot."
      : response.status === 401 || response.status === 403 ? "Bạn chưa có quyền đọc nguồn."
      : response.status === 404 ? "Không tìm thấy nguồn trong snapshot này."
      : "Chưa tải được corpus nguồn. Vui lòng thử lại.");
  }
  return await response.json() as Source;
}

/** Bộ nhớ đệm theo brief: mỗi source_id chỉ tải một lần cho cùng corpus/index version. */
export function useSourceCache(corpusVersion?: string, indexVersion?: string) {
  const [states, setStates] = useState<Record<string, SourceState>>({});
  const requested = useRef(new Set<string>());
  const keyOf = useCallback((sourceId: string) => JSON.stringify([corpusVersion ?? null, indexVersion ?? null, sourceId]),
    [corpusVersion, indexVersion]);

  const load = useCallback((sourceId: string) => {
    const key = keyOf(sourceId);
    if (requested.current.has(key)) return;
    requested.current.add(key);
    setStates(prev => ({ ...prev, [key]: { status: "loading" } }));
    fetchSource(sourceId, corpusVersion, indexVersion)
      .then(source => setStates(prev => ({ ...prev, [key]: { status: "ready", source } })))
      .catch(cause => {
        requested.current.delete(key); // lỗi tạm thời được thử lại ở lần mở sau
        setStates(prev => ({ ...prev, [key]: {
          status: "error", message: cause instanceof Error ? cause.message : "Không tải được nguồn." } }));
      });
  }, [keyOf, corpusVersion, indexVersion]);

  const get = useCallback((sourceId: string): SourceState | undefined => states[keyOf(sourceId)], [states, keyOf]);
  return { get, load };
}
