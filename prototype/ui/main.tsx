import React, { useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import {
  ShieldAlert,
  Play,
  ArrowRight,
  ArrowLeft,
  CheckCircle2,
  Circle,
  Loader2,
  XCircle,
  MinusCircle,
  FileJson,
  Activity,
  Download,
  History,
  X,
  Upload,
  BookOpen,
  Send,
  ExternalLink,
} from "lucide-react";
import { Layout } from "../../app/ui/shell/Layout";
import { IncidentBrief } from "../../app/ui/brief/IncidentBrief";
import { FlowDetailsModal } from "../../app/ui/alerts/FlowDetailsModal";
import { PriorityBadge } from "../../app/ui/alerts/PriorityBadge";
import type { Alert, BriefResult } from "../../app/ui/types";
import "./demo.css";
import { AutomatedEvaluation } from "./AutomatedEvaluation";

type Event = {
  run_id: string;
  event_id: string;
  features: Record<string, unknown>;
  [key: string]: unknown;
};
type Stage = {
  id: string;
  owner: string;
  title: string;
  status: string;
  mode: string;
  input: unknown;
  output: unknown;
  duration_ms: number | null;
  error_code?: string;
  started_at?: string;
  ended_at?: string;
};
type Trace = {
  run_id: string;
  event_id: string;
  state: string;
  outcome?: string;
  input: Event;
  stages: Stage[];
  prediction?: { score: number | null; model_version: string };
  alert_id?: string;
  updated_at: string;
};
type Row = {
  run_id: string;
  event_id: string;
  state: string;
  outcome?: string;
  score: number | null;
  updated_at: string;
};
type Health = {
  llm: string;
  llm_configured?: boolean;
  ml: string;
  retrieval: string;
  model_version: string;
};
const terminal = new Set([
  "not_flagged",
  "brief_ready",
  "brief_failed",
  "unscored",
  "rejected",
  "callback_failed",
  "interrupted",
  "internal_error",
]);
const titles: Record<string, string> = {
  replay: "Tiếp nhận event",
  ingest: "Kiểm tra dữ liệu",
  ml: "ML phân tích",
  policy: "Đánh giá cảnh báo",
  store: "Lưu event & cảnh báo",
  retrieval: "Tìm tài liệu",
  brief: "Tạo incident brief",
  callback: "Lưu kết quả brief",
};
const statusNames: Record<string, string> = {
  not_started: "Chưa chạy",
  running: "Đang chạy",
  success: "Hoàn tất",
  failure: "Thất bại",
  skipped: "Bỏ qua",
};
const outcomes: Record<string, string> = {
  processing: "Đang phân tích",
  brief_pending: "Đang tạo brief",
  not_flagged: "Không bị gắn cờ",
  brief_ready: "Cần xem xét",
  brief_failed: "Cần xem xét · Brief lỗi",
  unscored: "Chưa chấm được điểm",
  rejected: "Dữ liệu bị từ chối",
  callback_failed: "Lỗi lưu brief",
  interrupted: "Lần chạy bị gián đoạn",
  internal_error: "Lỗi xử lý",
};
const json = (value: unknown) =>
  value == null
    ? "Chưa có dữ liệu cho bước này."
    : JSON.stringify(value, null, 2);
const traceURL = (run: string, event: string) =>
  `/prototype/runs/${encodeURIComponent(run)}/events/${encodeURIComponent(event)}`;
class ApiError extends Error {
  constructor(
    public status: number,
    public body: unknown,
  ) {
    super(`HTTP ${status}: ${json(body)}`);
  }
}
async function api<T>(url: string, options?: RequestInit): Promise<T> {
  const res = await fetch(url, options);
  const body = await res.json();
  if (!res.ok) throw new ApiError(res.status, body);
  return body;
}
function Panel({
  title,
  tag,
  children,
}: {
  title: string;
  tag?: React.ReactNode;
  children: React.ReactNode;
}) {
  return (
    <section className="panel">
      <div className="panel-inner">
        <div className="panel-title">
          <h3>{title}</h3>
          {tag}
        </div>
        {children}
      </div>
    </section>
  );
}
function StatusIcon({ status }: { status: string }) {
  const Icon =
    status === "success"
      ? CheckCircle2
      : status === "failure"
        ? XCircle
        : status === "running"
          ? Loader2
          : status === "skipped"
            ? MinusCircle
            : Circle;
  return (
    <Icon
      size={16}
      className={`${status} ${status === "running" ? "spin" : ""}`}
      aria-hidden="true"
    />
  );
}
type AReplay = {
  state: "idle" | "running" | "completed" | "failed" | "not_configured";
  run_id: string | null;
  error?: string | null;
  c_port?: number;
  report?: {
    event_count: number;
    http_accepted: number;
    alert_returned: number;
    ack_only: number;
    failed: number;
    unknown: number;
    elapsed_seconds: number;
  } | null;
  c?: {
    reachable: boolean;
    error?: string;
    model_version?: string | null;
    policy_mode?: string;
    brief_worker?: { mode?: string; generator?: string; llm_real?: boolean };
    alerts?: number;
    priorities?: Record<string, number>;
    brief_status?: Record<string, number>;
  };
};
// Trang prototype đóng vai A: server chạy simulator A replay 50 event không nhãn tới backend C;
// kết quả xem trên dashboard C. Không gửi URL từ trình duyệt; khi server bật khóa ingestion,
// nút kích hoạt gửi cùng khóa người dùng đã nhập ở ô Analyze (review #25).
function AReplayPanel({ ingestKey, onNeedsKey }: { ingestKey: string; onNeedsKey: () => void }) {
  const [status, setStatus] = useState<AReplay | null>(null),
    [err, setErr] = useState(""),
    [starting, setStarting] = useState(false);
  const pending =
    status?.state === "running" || !!status?.c?.brief_status?.pending;
  const load = () =>
    api<AReplay>("/prototype/a-replay")
      .then((v) => {
        setStatus(v);
        setErr("");
      })
      .catch((e) => setErr("Không đọc được trạng thái replay A. " + e.message));
  useEffect(() => {
    load();
  }, []);
  useEffect(() => {
    if (!pending) return;
    const id = setInterval(load, 2500);
    return () => clearInterval(id);
  }, [pending]);
  async function start() {
    setStarting(true);
    setErr("");
    try {
      setStatus(
        await api<AReplay>("/prototype/a-replay", {
          method: "POST",
          headers: ingestKey ? { "X-API-Key": ingestKey } : {},
        }),
      );
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) {
        onNeedsKey();
        setErr("Server yêu cầu khóa ingestion. Nhập khóa ở ô Khóa ingestion rồi chạy lại.");
        return;
      }
      const body = e instanceof ApiError ? (e.body as { detail?: string }) : null;
      setErr(body?.detail || (e as Error).message);
    } finally {
      setStarting(false);
    }
  }
  if (status?.state === "not_configured") return null;
  const dashboard =
    status?.c_port != null
      ? `${window.location.protocol}//${window.location.hostname}:${status.c_port}/`
      : null;
  const r = status?.report,
    c = status?.c;
  const fmt = (m?: Record<string, number>) =>
    m && Object.keys(m).length
      ? Object.entries(m)
          .map(([k, v]) => `${k} ${v}`)
          .join(" · ")
      : "—";
  return (
    <Panel
      title="3. Kích hoạt A → Dashboard C"
      tag={<span className="badge">{status?.state ?? "…"}</span>}
    >
      <div className="panel-body stack">
        <div className="helper">
          Simulator A gửi 50 event development không nhãn qua HTTP tới backend
          C (model B thật, worker brief D). Kết quả xuất hiện trên dashboard C,
          không ở trace bên phải.
        </div>
        <button
          className="btn primary wide"
          disabled={starting || status?.state === "running"}
          onClick={start}
        >
          {starting || status?.state === "running" ? (
            <Loader2 size={18} className="spin" />
          ) : (
            <Send size={18} />
          )}{" "}
          {status?.state === "running"
            ? "A đang replay tới C…"
            : "Chạy replay A → C (50 event)"}
        </button>
        {dashboard && (
          <a className="btn wide" href={dashboard} target="_blank" rel="noopener noreferrer">
            <ExternalLink size={18} /> Mở dashboard C
          </a>
        )}
        {status?.run_id && (
          <div className="notice" aria-live="polite">
            <strong>Run</strong> <code>{status.run_id}</code>
            {r && (
              <>
                <br />A gửi: {r.http_accepted}/{r.event_count} được C nhận
                {r.failed ? ` · lỗi ${r.failed}` : ""}
                {r.unknown ? ` · không rõ ${r.unknown}` : ""} ·{" "}
                {r.elapsed_seconds.toFixed(1)} s
                <br />C trả: alert {r.alert_returned} · không gắn cờ (ack){" "}
                {r.ack_only}
              </>
            )}
            {status.error && <><br />Lỗi replay: {status.error}</>}
            {c &&
              (c.reachable ? (
                <>
                  <br />Dashboard C: {c.alerts} alert ({fmt(c.priorities)}) ·
                  brief {fmt(c.brief_status)}
                  <br />
                  <span className="helper">
                    Model {c.model_version ?? "?"} · policy {c.policy_mode} ·
                    brief {c.brief_worker?.mode}
                    {c.brief_worker?.generator ? ` (${c.brief_worker.generator})` : ""}
                    {c.brief_worker?.llm_real ? "" : " · chưa phải LLM thật"}
                  </span>
                </>
              ) : (
                <>
                  <br />Không đọc được backend C ({c.error}).
                </>
              ))}
          </div>
        )}
        {err && (
          <div role="alert" className="notice error">
            {err}
          </div>
        )}
      </div>
    </Panel>
  );
}

// crypto.randomUUID chỉ có trong secure context (HTTPS/localhost); khi mở qua http://<IP>
// nó undefined và Analyze lỗi im lặng. getRandomValues có trong mọi context.
function shortRandomId(): string {
  if (typeof crypto.randomUUID === "function") return crypto.randomUUID().slice(0, 8);
  return Array.from(crypto.getRandomValues(new Uint8Array(4)), (b) =>
    b.toString(16).padStart(2, "0"),
  ).join("");
}

function App() {
  const [health, setHealth] = useState<Health | null>(null),
    [samples, setSamples] = useState<Event[]>([]),
    [sample, setSample] = useState("evt-0013");
  const [mode, setMode] = useState<"sample" | "json">("sample"),
    [editor, setEditor] = useState(""),
    [error, setError] = useState(""),
    [submitting, setSubmitting] = useState(false);
  const [active, setActive] = useState<{ run: string; event: string } | null>(
      null,
    ),
    [trace, setTrace] = useState<Trace | null>(null),
    [rows, setRows] = useState<Row[]>([]);
  const [step, setStep] = useState(2),
    [tab, setTab] = useState<"overview" | "input" | "output">("overview"),
    [inputOpen, setInputOpen] = useState(false);
  const [brief, setBrief] = useState<BriefResult | null>(null),
    [flow, setFlow] = useState<Alert | null>(null),
    [modalError, setModalError] = useState("");
  const [key, setKey] = useState(""),
    [needsKey, setNeedsKey] = useState(false),
    [pollError, setPollError] = useState(""),
    [pollVersion, setPollVersion] = useState(0);
  const generation = useRef(0),
    busy = useRef(false),
    mounted = useRef(true),
    file = useRef<HTMLInputElement>(null);
  const currentSample = samples.find((e) => e.event_id === sample);
  const refreshHistory = () =>
    api<Row[]>("/prototype/history").then((v) => {
      if (mounted.current) setRows(v);
    });
  useEffect(() => {
    mounted.current = true;
    Promise.all([
      api<Health>("/health"),
      api<Event[]>("/prototype/samples"),
      refreshHistory(),
    ])
      .then(([h, s]) => {
        if (mounted.current) {
          setHealth(h);
          setSamples(s);
          setEditor(json(s.find((e) => e.event_id === "evt-0013") || s[0]));
        }
      })
      .catch((e) => setError("Không kết nối được server. " + e.message));
    return () => {
      mounted.current = false;
    };
  }, []);
  useEffect(() => {
    if (!active) return;
    let cancelled = false,
      timer: ReturnType<typeof setTimeout>;
    const controller = new AbortController();
    const poll = async () => {
      try {
        const value = await api<Trace>(traceURL(active.run, active.event), {
          signal: controller.signal,
        });
        if (cancelled) return;
        setTrace(value);
        setPollError("");
        if (!terminal.has(value.state)) timer = setTimeout(poll, 450);
        else refreshHistory().catch(() => {});
      } catch (e) {
        if (!cancelled)
          setPollError(
            "Không đọc được tiến trình. Lần chạy có thể vẫn đang xử lý; hãy kết nối lại để xem kết quả.",
          );
      }
    };
    poll();
    return () => {
      cancelled = true;
      controller.abort();
      clearTimeout(timer);
    };
  }, [active, pollVersion]);
  async function analyze() {
    if (busy.current) return;
    setError("");
    setModalError("");
    setPollError("");
    let input: Event;
    try {
      input =
        mode === "sample"
          ? structuredClone(currentSample!)
          : JSON.parse(editor);
      if (
        !input ||
        Array.isArray(input) ||
        typeof input !== "object" ||
        !input.features ||
        typeof input.features !== "object" ||
        Array.isArray(input.features)
      )
        throw new Error("Event phải là một object JSON có trường features.");
      if (
        typeof input.event_id !== "string" ||
        !input.event_id ||
        input.event_id.length > 120
      )
        throw new Error("event_id phải là chuỗi từ 1–120 ký tự.");
    } catch (e) {
      setError("Chưa gửi event: " + (e as Error).message);
      return;
    }
    const run =
      "demo-" +
      new Date().toISOString().replace(/[:.]/g, "-") +
      "-" +
      shortRandomId();
    input = { ...input, run_id: run };
    const token = ++generation.current;
    busy.current = true;
    setSubmitting(true);
    setTrace(null);
    setActive(null);
    setInputOpen(false);
    try {
      await api("/api/v1/events", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          ...(key ? { "X-API-Key": key } : {}),
        },
        body: JSON.stringify(input),
      });
      if (token === generation.current) {
        setActive({ run, event: input.event_id });
        setTab("overview");
        setStep(2);
      }
    } catch (e) {
      if (token !== generation.current) return;
      if (e instanceof ApiError && e.status === 401) {
        setNeedsKey(true);
        setError(
          "Server yêu cầu khóa ingestion. Nhập khóa bên dưới rồi Analyze lại.",
        );
      } else {
        // A 422 can contain a recorded rejection; network failure can follow successful ingestion.
        try {
          const saved = await api<Trace>(traceURL(run, input.event_id));
          setTrace(saved);
          setActive({ run, event: input.event_id });
          setStep(saved.state === "rejected" ? 1 : 2);
          setTab(saved.state === "rejected" ? "output" : "overview");
        } catch {
          setError(
            "Không xác nhận được kết quả gửi event. " +
              (e as Error).message +
              " · Run ID: " +
              run,
          );
        }
      }
    } finally {
      if (token === generation.current) {
        busy.current = false;
        setSubmitting(false);
        refreshHistory().catch(() => {});
      }
    }
  }
  function openHistory(row: Row) {
    if (busy.current) return;
    generation.current++;
    setTrace(null);
    setActive({ run: row.run_id, event: row.event_id });
    setPollError("");
    setError("");
    setStep(2);
    setTab("overview");
  }
  async function showBrief() {
    if (!trace?.alert_id) return;
    try {
      setBrief(
        await api<BriefResult>(
          `/api/v1/alerts/${encodeURIComponent(trace.alert_id)}/brief`,
        ),
      );
      setModalError("");
    } catch (e) {
      setModalError("Brief chưa sẵn sàng. " + (e as Error).message);
    }
  }
  async function showFlow() {
    if (!trace?.alert_id) return;
    try {
      const a = await api<Alert>(
        `/api/v1/alerts/${encodeURIComponent(trace.alert_id)}`,
      );
      setFlow({ ...a, flow_features: trace.input.features });
      setModalError("");
    } catch (e) {
      setModalError((e as Error).message);
    }
  }
  function download() {
    if (!trace) return;
    const url = URL.createObjectURL(
      new Blob([json(trace)], { type: "application/json" }),
    );
    const a = document.createElement("a");
    a.href = url;
    a.download = trace.run_id + "-" + trace.event_id + ".json";
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
  const done = trace && terminal.has(trace.state),
    stage = trace?.stages[step];
  const failed =
    trace &&
    [
      "rejected",
      "unscored",
      "brief_failed",
      "callback_failed",
      "interrupted",
      "internal_error",
    ].includes(trace.state);
  const briefStage = trace?.stages.find((s) => s.id === "brief");
  const stored = trace?.stages.find((s) => s.id === "store")?.output as
    { alert?: Alert } | undefined;
  const generatorMode =
    briefStage?.status === "skipped"
      ? "skipped"
      : briefStage &&
          briefStage.status !== "not_started" &&
          briefStage.status !== "skipped"
        ? briefStage.mode
        : health?.llm;
  const shownInput = inputOpen
    ? trace?.input || (mode === "sample" ? currentSample : null)
    : null;
  return (
    <>
      <header className="demo-header">
        <div className="demo-brand">
          <div className="demo-logo">
            <ShieldAlert size={23} />
          </div>
          <div>
            <h1>
              SOC Copilot <span className="badge">Interactive demo</span>
            </h1>
            <p>Network flow analysis & incident triage</p>
          </div>
        </div>
        <div className="flex gap-2 items-center flex-wrap">
          <span className={`badge ${health?.llm_configured === false ? "amber" : health ? "green" : ""}`}>
            <Activity size={13} />
            {health?.llm_configured === false ? "Gemini chưa được cấu hình" : health ? "Hệ thống sẵn sàng" : "Đang kết nối"}
          </span>
          <a
            className="btn"
            href="/prototype/trace"
            target="_blank"
            rel="noreferrer"
          >
            Workflow chi tiết <ArrowRight size={13} />
          </a>
        </div>
      </header>
      <Layout>
        <div className="demo-intro">
          <div>
            <div className="eyebrow">Analyze workspace</div>
            <h2>Từ network event đến hướng điều tra</h2>
            <p>
              Chọn một event, bắt đầu phân tích và khám phá kết quả ở từng bước.
            </p>
          </div>
          <span className="badge amber">
            {health?.llm === "stub"
              ? "ML thật · Retrieval thật · Brief giả lập"
              : `Generator: ${health?.llm || "đang kiểm tra"}`}
          </span>
        </div>
        <div className="demo-grid">
          <div className="stack">
            <Panel
              title="1. Chuẩn bị event"
              tag={<FileJson size={17} className="text-accent" />}
            >
              <div className="panel-body stack">
                <div className="segment" aria-label="Nguồn event">
                  <button
                    aria-pressed={mode === "sample"}
                    onClick={() => setMode("sample")}
                  >
                    Event mẫu
                  </button>
                  <button
                    aria-pressed={mode === "json"}
                    onClick={() => setMode("json")}
                  >
                    Nhập JSON
                  </button>
                </div>
                {mode === "sample" ? (
                  <>
                    <label className="field">
                      Chọn event development
                      <select
                        className="control"
                        value={sample}
                        onChange={(e) => setSample(e.target.value)}
                        disabled={!samples.length}
                      >
                        {samples.map((e) => (
                          <option key={e.event_id} value={e.event_id}>
                            {e.event_id} ·{" "}
                            {String(e.features.proto || "flow").toUpperCase()} /{" "}
                            {String(e.features.service || "—")}
                          </option>
                        ))}
                      </select>
                    </label>
                    <div className="facts">
                      <div className="fact">
                        Protocol
                        <strong>
                          {String(
                            currentSample?.features.proto || "—",
                          ).toUpperCase()}
                        </strong>
                      </div>
                      <div className="fact">
                        Service
                        <strong>
                          {String(currentSample?.features.service || "—")}
                        </strong>
                      </div>
                      <div className="fact">
                        Features
                        <strong>
                          {currentSample
                            ? Object.keys(currentSample.features).length
                            : "—"}
                        </strong>
                      </div>
                    </div>
                    <div className="helper">
                      Dữ liệu UNSW-NB15 development, không chứa nhãn. Kết quả
                      chỉ xuất hiện sau khi phân tích.
                    </div>
                    <button
                      className="btn"
                      onClick={() => {
                        if (currentSample) {
                          setEditor(json(currentSample));
                          setMode("json");
                        }
                      }}
                    >
                      Xem & chỉnh sửa JSON <ArrowRight size={14} />
                    </button>
                  </>
                ) : (
                  <>
                    <label className="field">
                      Event JSON
                      <textarea
                        className="control json-editor"
                        aria-label="Event JSON"
                        spellCheck={false}
                        value={editor}
                        onChange={(e) => setEditor(e.target.value)}
                      />
                    </label>
                    <input
                      ref={file}
                      type="file"
                      accept=".json,application/json"
                      hidden
                      onChange={async (e) => {
                        const f = e.target.files?.[0];
                        if (!f) return;
                        try {
                          if (f.size > 1024 * 1024)
                            throw new Error("File JSON tối đa 1 MB.");
                          setEditor(await f.text());
                          setError("");
                        } catch (err) {
                          setError((err as Error).message);
                        } finally {
                          e.target.value = "";
                        }
                      }}
                    />
                    <button
                      className="btn"
                      onClick={() => file.current?.click()}
                    >
                      <Upload size={14} />
                      Mở file JSON
                    </button>
                    <p className="helper">
                      Mỗi lần Analyze tạo run_id mới; giữ event_id và features
                      bạn nhập. Không đưa label / attack_cat vào event.
                    </p>
                  </>
                )}
                {needsKey && (
                  <label className="field">
                    Khóa ingestion
                    <input
                      type="password"
                      className="control"
                      autoComplete="off"
                      value={key}
                      onChange={(e) => setKey(e.target.value)}
                    />
                    <span className="helper">
                      Chỉ giữ trong bộ nhớ trang, gửi đến server này.
                    </span>
                  </label>
                )}
                <button
                  className="btn primary wide"
                  disabled={
                    submitting ||
                    !health ||
                    (health.llm === "gemini" && health.llm_configured === false) ||
                    !samples.length ||
                    !!(trace && !done && !pollError)
                  }
                  onClick={analyze}
                >
                  {submitting ? (
                    <Loader2 size={18} className="spin" />
                  ) : (
                    <Play size={18} />
                  )}{" "}
                  {submitting ? "Đang gửi & phân tích…" : "Bắt đầu Analyze"}
                </button>
                <div className="helper">
                  Pipeline tự chạy toàn bộ. Chọn các bước bên phải để xem dữ
                  liệu thực tế; bước chạy nhanh có thể hoàn tất ngay.
                </div>
                {error && (
                  <div role="alert" className="notice error">
                    {error}
                  </div>
                )}
              </div>
            </Panel>
            {health?.llm === "gemini" && health.llm_configured === false && (
              <div role="alert" className="notice error">
                Gemini chưa nhận được API key hợp lệ. Khởi động lại server từ Terminal
                có GEMINI_API_KEY hoặc GEMINI_KEY, rồi tải lại trang. Không nhập key vào event JSON.
              </div>
            )}
            <div className="notice">
              <strong>Chế độ demo</strong>
              <br />
              {health?.llm === "stub"
                ? "Brief được sinh bằng stub có gắn nhãn, chưa gọi Gemini."
                : "Chế độ generator: " +
                  (health?.llm || "đang kiểm tra") +
                  "."}{" "}
              Không bị gắn cờ không đồng nghĩa an toàn. Hệ thống không tự thực
              thi xử lý sự cố.
            </div>
            <AReplayPanel ingestKey={key} onNeedsKey={() => setNeedsKey(true)} />
          </div>
          <div>
            <Panel
              title="2. Phân tích & kết quả"
              tag={
                trace ? (
                  <span className="badge">{trace.event_id}</span>
                ) : (
                  <span className="badge">Sẵn sàng nhận event</span>
                )
              }
            >
              {!trace ? (
                <div className="empty" aria-live="polite">
                  {submitting || active ? (
                    <Loader2 size={42} className="spin" />
                  ) : (
                    <ShieldAlert size={42} />
                  )}
                  <h3>
                    {submitting || active
                      ? "Đang nhận kết quả phân tích"
                      : "Bắt đầu với một event"}
                  </h3>
                  <p>
                    {submitting || active
                      ? "Server đang xử lý event. Input/output và kết luận sẽ hiển thị tại đây."
                      : "Chọn event mẫu bên trái, hoặc nhập JSON của bạn, rồi nhấn Bắt đầu Analyze. Không cần dùng terminal."}
                  </p>
                  {!submitting && !active && (
                    <div className="instruction">
                      01 Chọn event → 02 Analyze → 03 Xem từng bước
                    </div>
                  )}
                </div>
              ) : (
                <>
                  <div
                    className={`result ${failed ? "failed" : trace.state === "not_flagged" ? "good" : ""}`}
                    aria-live="polite"
                  >
                    <div className="eyebrow">
                      {done ? "Kết quả phân tích" : "Đang xử lý"}
                    </div>
                    <h3>{outcomes[trace.state] || "Đang phân tích event…"}</h3>
                    <p className="helper">
                      {trace.state === "not_flagged"
                        ? "Model không gắn cờ event này. Không tạo alert hoặc brief; đây không phải xác nhận an toàn."
                        : trace.state === "rejected"
                          ? "Event không hợp lệ. Mở bước Kiểm tra dữ liệu để xem nguyên nhân; model chưa phân tích."
                          : trace.state === "unscored"
                            ? "Không có prediction hợp lệ. Alert Unscored được giữ để xem xét."
                            : trace.state === "brief_ready"
                              ? "Alert đã được lưu, tài liệu đã được truy xuất và brief sẵn sàng để xem xét."
                              : failed
                                ? "Kết quả lỗi được giữ trong trace. Nếu đã có alert, lỗi brief không xóa alert."
                                : "Các bước hiển thị trạng thái thực tế từ server."}
                    </p>
                    <div className="result-meta mt-3">
                      <span>
                        ML score:{" "}
                        <strong>
                          {trace.prediction?.score == null
                            ? "—"
                            : trace.prediction.score.toFixed(4)}
                        </strong>
                      </span>
                      {stored?.alert && (
                        <PriorityBadge priority={stored.alert.priority} />
                      )}
                      <span>
                        {
                          trace.stages.filter(
                            (s) =>
                              s.status === "success" ||
                              s.status === "failure" ||
                              s.status === "skipped",
                          ).length
                        }
                        /{trace.stages.length} bước kết thúc
                      </span>
                      <span>
                        Brief mode:{" "}
                        {generatorMode === "skipped"
                          ? "Không yêu cầu"
                          : generatorMode || "—"}
                      </span>
                    </div>
                    <div className="flex gap-2 flex-wrap mt-4">
                      <button
                        className="btn"
                        onClick={() => setInputOpen(true)}
                      >
                        <FileJson size={14} />
                        Event đầu vào
                      </button>
                      {trace.alert_id && (
                        <button className="btn" onClick={showFlow}>
                          Chi tiết alert
                        </button>
                      )}
                      {briefStage?.output != null && trace.alert_id && done && (
                        <button className="btn" onClick={showBrief}>
                          <BookOpen size={14} />
                          Xem brief{generatorMode === "stub" ? " giả lập" : ""}
                        </button>
                      )}
                      <button className="btn" onClick={download}>
                        <Download size={14} />
                        Tải trace JSON
                      </button>
                    </div>
                  </div>
                  <div className="steps" aria-label="Các bước phân tích">
                    {trace.stages.map((s, i) => (
                      <button
                        className="step"
                        key={s.id}
                        aria-pressed={step === i}
                        onClick={() => {
                          setStep(i);
                          setTab("overview");
                        }}
                      >
                        <div className="step-top">
                          <span>
                            {String(i + 1).padStart(2, "0")} · {s.owner}
                          </span>
                          <StatusIcon status={s.status} />
                        </div>
                        <strong>{titles[s.id] || s.title}</strong>
                        <small>
                          {statusNames[s.status] || s.status}
                          {s.duration_ms != null
                            ? " · " + s.duration_ms.toFixed(1) + " ms"
                            : ""}
                        </small>
                      </button>
                    ))}
                  </div>
                  {stage && (
                    <div className="inspector">
                      <div className="inspector-heading">
                        <strong>
                          {step + 1}. {titles[stage.id] || stage.title}
                        </strong>
                        <span
                          className={`badge ${stage.mode === "stub" ? "amber" : ""}`}
                        >
                          {stage.mode || "Chưa chạy"}
                        </span>
                      </div>
                      <div
                        className="tabs"
                        role="tablist"
                        aria-label="Chi tiết bước"
                      >
                        {(["overview", "input", "output"] as const).map((t) => (
                          <button
                            role="tab"
                            aria-selected={tab === t}
                            aria-controls="step-content"
                            id={"tab-" + t}
                            key={t}
                            onClick={() => setTab(t)}
                          >
                            {t === "overview"
                              ? "Tổng quan"
                              : t === "input"
                                ? "Input"
                                : "Output"}
                          </button>
                        ))}
                      </div>
                      <div
                        id="step-content"
                        role="tabpanel"
                        aria-labelledby={"tab-" + tab}
                      >
                        {tab === "overview" ? (
                          <div className="panel-body stack">
                            <div className="result-meta">
                              <span>
                                Trạng thái:{" "}
                                <strong>{statusNames[stage.status]}</strong>
                              </span>
                              <span>
                                Thời gian:{" "}
                                {stage.duration_ms == null
                                  ? "—"
                                  : stage.duration_ms.toFixed(2) + " ms"}
                              </span>
                            </div>
                            {stage.error_code && (
                              <div className="notice error">
                                {stage.error_code}
                              </div>
                            )}
                            <p className="helper">
                              {stage.status === "skipped"
                                ? "Bước được bỏ qua theo quyết định pipeline. Xem Output để biết lý do."
                                : stage.status === "not_started"
                                  ? "Bước này chưa bắt đầu."
                                  : stage.mode === "stub"
                                    ? "Nội dung brief giả lập để trình diễn luồng, không phải kết quả Gemini."
                                    : "Input và Output được ghi tại bước xử lý thực tế. Bạn có thể mở từng tab để kiểm tra."}
                            </p>
                            <div className="helper">
                              {stage.started_at && (
                                <>
                                  Bắt đầu: {stage.started_at}
                                  <br />
                                </>
                              )}
                              {stage.ended_at && (
                                <>Kết thúc: {stage.ended_at}</>
                              )}
                            </div>
                            <div className="flex gap-2">
                              <button
                                className="btn"
                                onClick={() => setTab("input")}
                              >
                                Xem Input
                              </button>
                              <button
                                className="btn primary"
                                onClick={() => setTab("output")}
                              >
                                Xem Output
                              </button>
                            </div>
                          </div>
                        ) : (
                          <pre className="payload">{json(stage[tab])}</pre>
                        )}
                      </div>
                      <div className="step-nav">
                        <button
                          className="btn"
                          disabled={step === 0}
                          onClick={() => setStep((n) => n - 1)}
                        >
                          <ArrowLeft size={13} />
                          Bước trước
                        </button>
                        <span className="helper">
                          Xem lại dữ liệu · không chạy lại pipeline
                        </span>
                        <button
                          className="btn"
                          disabled={step === trace.stages.length - 1}
                          onClick={() => setStep((n) => n + 1)}
                        >
                          Bước sau
                          <ArrowRight size={13} />
                        </button>
                      </div>
                    </div>
                  )}
                  <div className="px-5 pb-4 text-[11px] text-muted break-all">
                    Run: {trace.run_id} · Model:{" "}
                    {trace.prediction?.model_version || "—"}
                  </div>
                </>
              )}
              {pollError && (
                <div role="alert" className="panel-body">
                  <div className="notice error">
                    {pollError}
                    <br />
                    <button
                      className="btn mt-2"
                      onClick={() => setPollVersion((n) => n + 1)}
                    >
                      Kết nối lại
                    </button>
                  </div>
                </div>
              )}
              {modalError && (
                <div role="alert" className="panel-body notice error">
                  {modalError}
                </div>
              )}
            </Panel>
          </div>
        </div>
        <div className="history">
          <Panel
            title="Lịch sử phân tích"
            tag={<History size={17} className="text-accent" />}
          >
            <div className="history-list">
              {rows.length ? (
                rows.map((r) => (
                  <button
                    disabled={submitting}
                    key={r.run_id + "/" + r.event_id}
                    className="history-item"
                    onClick={() => openHistory(r)}
                  >
                    <span>
                      <strong>
                        {r.event_id}{" "}
                        <span className="muted">
                          · {outcomes[r.state] || r.state}
                        </span>
                      </strong>
                      <small>{r.run_id}</small>
                    </span>
                    <span className="flex items-center gap-3">
                      <span className="muted text-xs">
                        {r.score == null ? "—" : r.score.toFixed(4)}
                      </span>
                      <ArrowRight size={15} />
                    </span>
                  </button>
                ))
              ) : (
                <p className="panel-body helper">
                  Chưa có lần chạy. Nhấn Bắt đầu Analyze để tạo lần đầu tiên.
                </p>
              )}
            </div>
          </Panel>
        </div>
                <AutomatedEvaluation />
      </Layout>
      {inputOpen && (
        <div
          className="modal-json"
          role="dialog"
          aria-modal="true"
          aria-label="Event đầu vào"
        >
          <Panel
            title="Event đầu vào thực tế"
            tag={
              <button
                className="btn"
                aria-label="Đóng event đầu vào"
                onClick={() => setInputOpen(false)}
              >
                <X size={15} />
              </button>
            }
          >
            <pre className="payload">{json(shownInput)}</pre>
          </Panel>
        </div>
      )}
      <IncidentBrief
        brief={brief}
        isLoading={false}
        onClose={() => setBrief(null)}
      />
      <FlowDetailsModal alert={flow} onClose={() => setFlow(null)} />
    </>
  );
}
createRoot(document.getElementById("root")!).render(<App />);
