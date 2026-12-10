import React, { useState } from "react";
import { fetchSource, type Source } from "./sourceApi";

const sourceHosts = new Set(["www.cisa.gov", "cisa.gov", "doi.org", "nvlpubs.nist.gov", "docs.zeek.org"]);

function safeSourceUrl(value: string | null): string | null {
  if (!value || /[\s\\]/.test(value)) return null;
  try {
    const url = new URL(value);
    return url.protocol === "https:" && sourceHosts.has(url.hostname) && !url.username && !url.password && !url.port
      ? url.href : null;
  } catch {
    return null;
  }
}

export const SourceReference: React.FC<{
  sourceId: string;
  corpusVersion?: string;
  indexVersion?: string;
}> = ({ sourceId, corpusVersion, indexVersion }) => {
  const [source, setSource] = useState<Source | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const [open, setOpen] = useState(false);

  async function showSource() {
    if (open) { setOpen(false); return; }
    setOpen(true);
    if (source) return;
    setLoading(true);
    setError("");
    try {
      setSource(await fetchSource(sourceId, corpusVersion, indexVersion));
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Không tải được nguồn.");
    } finally { setLoading(false); }
  }

  const external = source && safeSourceUrl(source.url);
  return (
    <div>
      <button type="button" onClick={showSource} aria-expanded={open}
        className="text-left text-accent underline break-all">{sourceId}</button>
      {open && <div className="mt-2 space-y-2 text-ink font-sans" aria-live="polite">
        {loading && <p>Đang tải đoạn nguồn…</p>}
        {error && <p role="alert">{error}</p>}
        {source && <>
          <p className="font-semibold">{source.title}</p>
          <p>{[source.publisher, source.revision, source.section, source.page && `PDF trang ${source.page}`].filter(Boolean).join(" · ")}</p>
          <blockquote className="whitespace-pre-wrap border-l-2 border-accent pl-3">{source.text}</blockquote>
          <p className="text-muted">{source.usage_limits}</p>
          {source.attribution && <p className="text-muted">{source.attribution}</p>}
          {source.license_url === "https://creativecommons.org/licenses/by/4.0/" &&
            <p><a href={source.license_url} target="_blank" rel="noopener noreferrer" className="text-accent underline">Giấy phép CC BY 4.0</a></p>}
          {external && <a href={external} target="_blank" rel="noopener noreferrer" className="text-accent underline">Mở tài liệu gốc</a>}
        </>}
      </div>}
    </div>
  );
};
