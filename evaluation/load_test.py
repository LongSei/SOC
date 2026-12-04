"""Load test 10.000 event qua HTTP tới backend cô lập: bundle ML thật, binary-review, brief stub.

Không gọi LLM thật (SOC_BRIEF_WORKER=stub: retrieval thật, generator xác định). Repo không có
bộ UNSW đầy đủ nên 10.000 event được nhân từ 50 event development
(data/fixtures/unsw-v2-development/runtime/replay.jsonl): mỗi event có event_id và
replay_timestamp riêng, features giữ nguyên. Tỉ lệ alert được điều khiển bằng cách chọn
nguồn từ các event mà bundle gắn cờ hoặc không gắn cờ (đo bằng một lượt probe).

    python -m evaluation.load_test --output artifacts/load-test
"""
from __future__ import annotations

import argparse
import json
import os
import random
import secrets
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

from simulator.events import canonical_bytes, load_replay

ROOT = Path(__file__).resolve().parents[1]
REPLAY = ROOT / "data/fixtures/unsw-v2-development/runtime/replay.jsonl"
SCENARIOS = [
    # Tỉ lệ alert 6,2% = 12.760/205.942 alert tại t_R trên test (mục 4.1 báo cáo).
    {"name": "ngay-thuong", "events": 10000, "alert_share": 0.062, "rate": 20.0, "concurrency": 4},
    # Ngày bị tấn công: 1.250 alert/10.000 event = 25 x K, gửi dồn dập.
    {"name": "ngay-tan-cong-burst", "events": 10000, "alert_share": 0.125, "rate": None, "concurrency": 8},
]


def pct(values, q):
    if not values:
        return None
    s = sorted(values)
    return s[min(len(s) - 1, max(0, int(round(q * len(s) + 0.5)) - 1))]


class Server:
    def __init__(self, workdir: Path, extra_env=None):
        self.workdir = workdir
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0)); self.port = s.getsockname()[1]
        self.base = f"http://127.0.0.1:{self.port}"
        self.ingest = secrets.token_urlsafe(24)
        self.reader = secrets.token_urlsafe(24)
        self.db = workdir / "load.sqlite"
        self.env = dict(os.environ,
                        DATABASE_URL="sqlite:///" + str(self.db),
                        SOC_AUTH_MODE="keys",
                        SOC_AUTH_TOKENS=f"ingest:loadtest:{self.ingest},reader:loadtest-reader:{self.reader}",
                        SOC_ML_ADAPTER="bundle", SOC_POLICY_MODE="binary-review",
                        SOC_BRIEF_WORKER="stub", SOC_BRIEF_ASYNC="true",
                        GEMINI_API_KEY="", GEMINI_KEY="",
                        D_RETRIEVAL_CONFIG="llm/runtime/legacy-development.v1.json", **(extra_env or {}))

    def __enter__(self):
        self.log = (self.workdir / "server.log").open("w")
        self.proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.backend.main:app",
                                      "--host", "127.0.0.1", "--port", str(self.port), "--log-level", "warning"],
                                     cwd=ROOT, env=self.env, stdout=self.log, stderr=self.log)
        deadline = time.time() + 180
        while time.time() < deadline:
            if self.proc.poll() is not None:
                self.log.flush()
                raise RuntimeError("server exited:\n" + (self.workdir / "server.log").read_text()[-4000:])
            try:
                with urllib.request.urlopen(self.base + "/ready", timeout=2) as r:
                    if r.status == 200:
                        return self
            except (urllib.error.URLError, OSError):
                pass
            time.sleep(0.5)
        self.log.flush()
        raise RuntimeError("server not ready in 180 s:\n" + (self.workdir / "server.log").read_text()[-4000:])

    def __exit__(self, *exc):
        self.proc.terminate()
        try:
            self.proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.proc.kill(); self.proc.wait(timeout=10)
        self.log.close()

    def proc_stats(self):
        out = {}
        try:
            for line in Path(f"/proc/{self.proc.pid}/status").read_text().splitlines():
                if line.startswith(("VmRSS", "VmHWM")):
                    out[line.split(":")[0]] = int(line.split()[1]) // 1024  # MiB
            fields = Path(f"/proc/{self.proc.pid}/stat").read_text().rsplit(")", 1)[1].split()
            out["cpu_s"] = (int(fields[11]) + int(fields[12])) / os.sysconf("SC_CLK_TCK")
        except OSError:
            pass
        return out

    def get(self, path):
        req = urllib.request.Request(self.base + path, headers={"X-API-Key": self.reader})
        with urllib.request.urlopen(req, timeout=10) as r:
            return json.load(r)

    def q(self, sql, args=()):
        conn = sqlite3.connect(f"file:{self.db}?mode=ro", uri=True, timeout=10)
        try:
            return conn.execute(sql, args).fetchall()
        finally:
            conn.close()


def post(server, event, timeout=30):
    body = canonical_bytes(event)
    req = urllib.request.Request(server.base + "/api/v1/events", data=body,
                                 headers={"Content-Type": "application/json", "X-API-Key": server.ingest})
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            r.read(); code = r.status
    except urllib.error.HTTPError as e:
        code = e.code; e.close()
    except (urllib.error.URLError, OSError, TimeoutError) as e:
        code = "error:" + type(e).__name__
    return code, (time.perf_counter() - t0) * 1000


def build_events(source, flagged, n, share, run_id, seed):
    rng = random.Random(seed)
    flag = [e for e in source if e["event_id"] in flagged]
    rest = [e for e in source if e["event_id"] not in flagged]
    k = round(n * share) if flag else 0
    if not rest:
        k = n
    picks = [rng.choice(flag) for _ in range(k)] + [rng.choice(rest) for _ in range(n - k)]
    rng.shuffle(picks)
    base = datetime(2026, 12, 1, tzinfo=timezone.utc)
    out = []
    for i, src in enumerate(picks):
        ts = base + timedelta(seconds=i * 86400 // n)
        out.append({"run_id": run_id, "event_id": f"lt-{i:05d}", "schema_version": src["schema_version"],
                    "replay_timestamp": ts.strftime("%Y-%m-%dT%H:%M:%SZ"), "features": dict(src["features"])})
    return out, k


def send_all(server, events, rate, concurrency):
    results = [None] * len(events)
    start = time.perf_counter()
    idx = iter(range(len(events)))
    lock = threading.Lock()

    def worker():
        while True:
            with lock:
                i = next(idx, None)
            if i is None:
                return
            if rate:
                wait = start + i / rate - time.perf_counter()
                if wait > 0:
                    time.sleep(wait)
            code, ms = post(server, events[i])
            results[i] = (time.perf_counter() - start, code, ms)

    with ThreadPoolExecutor(concurrency) as pool:
        for _ in range(concurrency):
            pool.submit(worker)
    return results, time.perf_counter() - start


def run_scenario(sc, source, flagged, workroot, drain_timeout):
    work = workroot / sc["name"]; work.mkdir(parents=True)
    events, k = build_events(source, flagged, sc["events"], sc["alert_share"], "lt-" + sc["name"], 42)
    with Server(work) as srv:
        before = srv.proc_stats()
        samples = []
        stop = threading.Event()

        def sampler():
            t0 = time.perf_counter()
            while not stop.is_set():
                try:
                    jobs = dict(srv.q("SELECT status, COUNT(*) FROM brief_jobs GROUP BY status"))
                except sqlite3.Error:
                    jobs = None
                samples.append({"t_s": round(time.perf_counter() - t0, 1), "jobs": jobs, **srv.proc_stats()})
                stop.wait(2)

        th = threading.Thread(target=sampler, daemon=True); th.start()
        results, send_s = send_all(srv, events, sc["rate"], sc["concurrency"])
        t_sent = time.perf_counter()
        drained = False
        while time.perf_counter() - t_sent < drain_timeout:
            pending = srv.q("SELECT COUNT(*) FROM brief_jobs WHERE status IN ('queued','leased')")[0][0]
            if pending == 0:
                drained = True; break
            time.sleep(2)
        drain_s = time.perf_counter() - t_sent
        stop.set(); th.join(timeout=5)
        after = srv.proc_stats()
        lat = [r[2] for r in results if r and r[1] in (200, 201)]
        lat_alert = [r[2] for r in results if r and r[1] == 201]
        codes = {}
        for r in results:
            key = str(r[1]) if r else "not_sent"
            codes[key] = codes.get(key, 0) + 1
        job_times = [r[0] for r in srv.q(
            "SELECT updated_at_ms - created_at_ms FROM brief_jobs WHERE status NOT IN ('queued','leased')")]
        rep = {
            "scenario": sc, "events_sent": len(events), "alerts_expected_from_mix": k,
            "send_seconds": round(send_s, 1),
            "throughput_events_per_s": round(len(events) / send_s, 1),
            "http_status_counts": codes,
            "latency_ms_ok": {"n": len(lat), "p50": pct(lat, .5), "p95": pct(lat, .95),
                              "p99": pct(lat, .99), "max": max(lat) if lat else None,
                              "note": "200 = Not flagged, 201 = tạo alert"},
            "latency_ms_201_alert": {"n": len(lat_alert), "p50": pct(lat_alert, .5), "p95": pct(lat_alert, .95),
                                     "p99": pct(lat_alert, .99), "max": max(lat_alert) if lat_alert else None},
            "latency_target_p95_ms": 2000,
            "db": {"events": srv.q("SELECT COUNT(*) FROM events")[0][0],
                   "predictions_by_status": dict(srv.q("SELECT status, COUNT(*) FROM predictions GROUP BY status")),
                   "alerts": srv.q("SELECT COUNT(*) FROM alerts")[0][0],
                   "alerts_by_brief_status": dict(srv.q("SELECT brief_status, COUNT(*) FROM alerts GROUP BY brief_status")),
                   "brief_jobs_by_status": dict(srv.q("SELECT status, COUNT(*) FROM brief_jobs GROUP BY status")),
                   "brief_job_errors": dict(srv.q("SELECT COALESCE(last_error,''), COUNT(*) FROM brief_jobs WHERE status IN ('failed','expired') GROUP BY 1")),
                   "db_file_mb": round(srv.db.stat().st_size / 2**20, 1)},
            "brief_queue": {"drained": drained, "drain_seconds_after_send": round(drain_s, 1),
                            "max_queued_plus_leased": max(((s["jobs"] or {}).get("queued", 0) + (s["jobs"] or {}).get("leased", 0)
                                                           for s in samples), default=None),
                            "job_ms_created_to_terminal": {"p50": pct(job_times, .5), "p95": pct(job_times, .95),
                                                           "max": max(job_times) if job_times else None}},
            "server": {"before": before, "after": after},
            "metrics_endpoint": srv.get("/api/v1/metrics"),
        }
        (work / "samples.json").write_text(json.dumps(samples))
        (work / "requests.jsonl").write_text("".join(json.dumps({"t_s": round(r[0], 3), "code": r[1], "ms": round(r[2], 2)}) + "\n"
                                                     for r in results if r))
    return rep


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--drain-timeout", type=float, default=1200)
    a = p.parse_args()
    out = a.output; out.mkdir(parents=True, exist_ok=False)
    source, manifest, _ = load_replay(REPLAY)
    # Probe: 50 event gốc qua server để biết event nào bundle gắn cờ (thành alert).
    with tempfile.TemporaryDirectory() as tmp, Server(Path(tmp)) as srv:
        for e in source:
            ev = dict(e, run_id="probe")
            code, _ = post(srv, ev)
            if code not in (200, 201):
                raise RuntimeError(f"probe event {e['event_id']} -> {code}")
        flagged = {r[0] for r in srv.q("SELECT event_id FROM alerts WHERE run_id='probe'")}
        bundle = json.loads((ROOT / "ml/bundle/metadata.json").read_text())
    report = {"generated_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
              "commit": subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip(),
              "runner": {"cpus": os.cpu_count(), "python": sys.version.split()[0]},
              "config": {"SOC_ML_ADAPTER": "bundle", "SOC_POLICY_MODE": "binary-review", "SOC_BRIEF_WORKER": "stub",
                         "other": "giá trị mặc định của app/backend/core/config.py (brief_workers=2, queue_max=1000)"},
              "bundle_metadata": bundle,
              "probe": {"source_events": len(source), "flagged_by_bundle": len(flagged)},
              "limits": ["Event nhân từ 50 event development, không phải 10.000 flow thật của test",
                         "Brief dùng worker stub (retrieval thật, generator xác định), không gọi Gemini",
                         "Retrieval dùng profile legacy-development (corpus development.md trong repo) vì corpus PDF build nằm ngoài repo",
                         "Một runner GitHub Actions, server và client cùng máy",
                         "Bundle 37 feature đang serve trên main, không phải bundle 43 feature đã đánh giá"],
              "scenarios": []}
    with tempfile.TemporaryDirectory() as tmp:
        for sc in SCENARIOS:
            rep = run_scenario(sc, source, flagged, Path(tmp), a.drain_timeout)
            report["scenarios"].append(rep)
            for f in ("samples.json", "requests.jsonl"):
                src = Path(tmp) / sc["name"] / f
                (out / f"{sc['name']}-{f}").write_bytes(src.read_bytes())
            log = Path(tmp) / sc["name"] / "server.log"
            (out / f"{sc['name']}-server.log").write_bytes(log.read_bytes()[-200000:])
    (out / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    lines = ["# Load test 10.000 event", "", f"Commit `{report['commit'][:7]}`, {report['runner']['cpus']} CPU, "
             f"probe: {len(flagged)}/{len(source)} event mẫu được bundle gắn cờ.", "",
             "| Kịch bản | Gửi (s) | event/s | HTTP | p50 ms | p95 ms | p99 ms | Alert | Brief | Hàng đợi max | Xả hàng đợi (s) |",
             "|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in report["scenarios"]:
        L = r["latency_ms_ok"]; d = r["db"]; b = r["brief_queue"]
        f = lambda v: "-" if v is None else f"{v:.0f}"
        lines.append(f"| {r['scenario']['name']} | {r['send_seconds']} | {r['throughput_events_per_s']} | "
                     f"{r['http_status_counts']} | {f(L['p50'])} | {f(L['p95'])} | {f(L['p99'])} | {d['alerts']} | "
                     f"{d['alerts_by_brief_status']} | {b['max_queued_plus_leased']} | "
                     f"{b['drain_seconds_after_send']}{'' if b['drained'] else ' (chưa xả hết)'} |")
    lines += ["", "Giới hạn: " + "; ".join(report["limits"]) + "."]
    (out / "summary.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
