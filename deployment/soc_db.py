"""Sao lưu / kiểm tra / khôi phục DB SQLite của C và tính T01/H01 (issue #40/#44).

Chỉ dùng thư viện chuẩn; không import app (chạy được khi server đang dừng hoặc trên bản sao).

  python3 deployment/soc_db.py backup  SRC.sqlite DEST.sqlite   # online backup (sqlite3 backup API)
  python3 deployment/soc_db.py verify  DB.sqlite                 # integrity_check + counts + hash nội dung
  python3 deployment/soc_db.py restore BACKUP.sqlite DEST.sqlite [--force]
  python3 deployment/soc_db.py metrics DB.sqlite                 # T01 / H01 / failsafe

Mỗi lệnh in JSON. Exit 0 = đạt; 1 = kiểm tra fail (integrity/khớp/metric < 100%); 2 = lỗi dùng.
``restore`` không ghi đè DB đang có trừ khi --force, và luôn ghi qua file tạm rồi rename, nên
DB hiện hành không bị xóa nếu bản sao hỏng. Dừng server trước khi restore.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sqlite3
import sys
from pathlib import Path
from typing import Any, Dict, List

TABLES = ("events", "predictions", "alerts", "brief_jobs", "brief_results", "analyst_actions", "audit_logs")
# Khóa sắp xếp ổn định cho hash nội dung từng bảng.
ORDER = {
    "events": "run_id, event_id",
    "predictions": "run_id, event_id",
    "alerts": "alert_id",
    "brief_jobs": "job_id",
    "brief_results": "job_id",
    "analyst_actions": "action_id",
    "audit_logs": "log_id",
}
DECISION_ACTIONS = ("close", "false_positive", "escalate")


def _connect_ro(path: str) -> sqlite3.Connection:
    if not Path(path).is_file():
        raise FileNotFoundError(path)
    conn = sqlite3.connect(f"file:{Path(path).resolve()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def _tables(conn: sqlite3.Connection) -> List[str]:
    names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    return [t for t in TABLES if t in names]


def verify(path: str) -> Dict[str, Any]:
    conn = _connect_ro(path)
    try:
        integrity = [r[0] for r in conn.execute("PRAGMA integrity_check")]
        counts, hashes = {}, {}
        for table in _tables(conn):
            counts[table] = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            digest = hashlib.sha256()
            for row in conn.execute(f"SELECT * FROM {table} ORDER BY {ORDER[table]}"):
                digest.update(json.dumps(list(row), default=str).encode())
                digest.update(b"\n")
            hashes[table] = digest.hexdigest()
    finally:
        conn.close()
    return {"path": str(path), "integrity": integrity, "ok": integrity == ["ok"], "counts": counts,
            "content_sha256": hashes}


def backup(src: str, dest: str) -> Dict[str, Any]:
    dest_path = Path(dest)
    if dest_path.exists():
        raise FileExistsError(f"{dest} đã tồn tại (không ghi đè bản sao)")
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    source = _connect_ro(src)
    tmp = dest_path.with_name(dest_path.name + ".partial")
    target = sqlite3.connect(tmp)
    try:
        source.backup(target)  # nhất quán kể cả khi server đang ghi (WAL)
    finally:
        target.close()
        source.close()
    os.replace(tmp, dest_path)
    before, after = verify(src), verify(dest)
    # Server đang ghi thì nguồn có thể đổi sau khi backup: match chỉ là thông tin; khi server
    # đã dừng, match phải là true.
    match = before["content_sha256"] == after["content_sha256"]
    return {"source": before, "backup": after, "source_match": match, "ok": after["ok"]}


def restore(backup_path: str, dest: str, force: bool) -> Dict[str, Any]:
    checked = verify(backup_path)
    if not checked["ok"]:
        return {"ok": False, "reason": "backup integrity_check failed", "backup": checked}
    dest_path = Path(dest)
    if dest_path.exists() and not force:
        raise FileExistsError(f"{dest} đã tồn tại; dùng --force sau khi đã dừng server và giữ bản cũ")
    previous = None
    if dest_path.exists():
        previous = dest_path.with_name(dest_path.name + ".before-restore")
        if previous.exists():
            raise FileExistsError(f"{previous} đã tồn tại; xử lý bản đó trước")
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest_path.with_name(dest_path.name + ".restoring")
    src = _connect_ro(backup_path)
    target = sqlite3.connect(tmp)
    try:
        src.backup(target)
    finally:
        target.close()
        src.close()
    if previous is not None:
        os.replace(dest_path, previous)  # giữ DB cũ, không xóa
        for suffix in ("-wal", "-shm"):
            side = Path(str(dest_path) + suffix)
            if side.exists():
                os.replace(side, Path(str(previous) + suffix))
    os.replace(tmp, dest_path)
    restored = verify(dest)
    match = restored["content_sha256"] == checked["content_sha256"]
    return {"ok": restored["ok"] and match, "match": match, "restored": restored,
            "previous_kept_at": str(previous) if previous else None}


def _pct(num: int, den: int) -> Any:
    return round(100.0 * num / den, 2) if den else None


def metrics(path: str) -> Dict[str, Any]:
    """T01: alert có trace đủ / mọi alert. H01: quyết định đóng/chuyển cấp có audit đủ / mọi quyết định.

    Trace đủ của alert: Event + Prediction lưu cùng (run_id, event_id), policy_version, audit
    EVENT_INGESTED trỏ alert_id với run/event/model/policy version; brief ready/failed phải có job
    (ready còn phải có BriefResult). Failsafe: prediction lỗi không bao giờ thành alert khác Unscored.
    """
    conn = _connect_ro(path)
    try:
        ingested = {}
        for row in conn.execute("SELECT entity_id, details_json FROM audit_logs WHERE event_type = 'EVENT_INGESTED'"):
            try:
                ingested[row["entity_id"]] = json.loads(row["details_json"] or "{}")
            except ValueError:
                ingested[row["entity_id"]] = {}
        jobs = {tuple(r) for r in conn.execute("SELECT alert_id, run_id, event_id FROM brief_jobs")}
        results = {tuple(r) for r in conn.execute(
            "SELECT r.alert_id, r.run_id, r.event_id FROM brief_results r JOIN brief_jobs j "
            "ON r.job_id = j.job_id AND r.alert_id = j.alert_id AND r.run_id = j.run_id AND r.event_id = j.event_id "
            "WHERE r.status = 'success'")}
        alerts = conn.execute(
            "SELECT a.*, (e.event_id IS NOT NULL) AS has_event, p.status AS pred_status, "
            "p.model_version AS pred_model FROM alerts a "
            "LEFT JOIN events e ON e.run_id = a.run_id AND e.event_id = a.event_id "
            "LEFT JOIN predictions p ON p.run_id = a.run_id AND p.event_id = a.event_id"
        ).fetchall()
        t01_missing: List[Dict[str, Any]] = []
        failsafe_violations = []
        for a in alerts:
            gaps = []
            if not a["has_event"]:
                gaps.append("event")
            if a["pred_status"] is None:
                gaps.append("prediction")
            if not a["policy_version"]:
                gaps.append("policy_version")
            audit = ingested.get(a["alert_id"])
            if audit is None:
                gaps.append("audit_ingested")
            else:
                audit = audit if isinstance(audit, dict) else {}
                expected = {"run_id": a["run_id"], "event_id": a["event_id"],
                            "model_version": a["pred_model"], "policy_version": a["policy_version"]}
                for key, value in expected.items():
                    if not audit.get(key):
                        gaps.append(f"audit.{key}")
                    elif audit[key] != value:
                        gaps.append(f"audit.{key}_mismatch")
            identity = (a["alert_id"], a["run_id"], a["event_id"])
            if a["brief_status"] in ("pending", "ready", "failed") and identity not in jobs:
                gaps.append("brief_job")
            if a["brief_status"] == "ready" and identity not in results:
                gaps.append("brief_result")
            if gaps:
                t01_missing.append({"alert_id": a["alert_id"], "missing": gaps})
            if a["pred_status"] not in (None, "success") and a["priority"] != "Unscored":
                failsafe_violations.append(a["alert_id"])

        audits = {}
        for row in conn.execute("SELECT user_id, entity_id, details_json FROM audit_logs WHERE event_type = 'ANALYST_ACTION'"):
            try:
                details = json.loads(row["details_json"] or "{}")
            except ValueError:
                continue
            if isinstance(details, dict) and details.get("action_id"):
                audits[details["action_id"]] = (row["user_id"], details, row["entity_id"])
        actions = conn.execute("SELECT * FROM analyst_actions").fetchall()
        h01_den, h01_missing, other_missing = 0, [], []
        for act in actions:
            audit = audits.get(act["action_id"])
            ok = (audit is not None and audit[0] == act["user_id"] and bool(act["user_id"])
                  and audit[2] == act["alert_id"]
                  and audit[1].get("action_type") == act["action_type"]
                  and bool(audit[1].get("from_status")) and bool(audit[1].get("to_status")))
            if act["action_type"] in DECISION_ACTIONS:
                h01_den += 1
                if not ok:
                    h01_missing.append(act["action_id"])
            elif not ok:
                other_missing.append(act["action_id"])
    finally:
        conn.close()
    t01_num = len(alerts) - len(t01_missing)
    h01_num = h01_den - len(h01_missing)
    report = {
        "path": str(path),
        "T01": {"numerator": t01_num, "denominator": len(alerts), "percent": _pct(t01_num, len(alerts)),
                "missing": t01_missing[:50]},
        "H01": {"numerator": h01_num, "denominator": h01_den, "percent": _pct(h01_num, h01_den),
                "decision_actions": list(DECISION_ACTIONS), "missing": h01_missing[:50]},
        "other_actions_missing_audit": other_missing[:50],
        "failsafe": {"error_predictions_not_unscored": failsafe_violations[:50]},
        "D01": "không tính từ DB: cần suite ca dữ liệu sai của A (PR #12) chạy qua API, xem RUNBOOK.",
    }
    report["ok"] = (not t01_missing and not h01_missing and not other_missing and not failsafe_violations)
    return report


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("backup"); p.add_argument("src"); p.add_argument("dest")
    p = sub.add_parser("verify"); p.add_argument("db")
    p = sub.add_parser("restore"); p.add_argument("backup"); p.add_argument("dest")
    p.add_argument("--force", action="store_true")
    p = sub.add_parser("metrics"); p.add_argument("db")
    args = parser.parse_args(argv)
    try:
        if args.cmd == "backup":
            out = backup(args.src, args.dest)
        elif args.cmd == "verify":
            out = verify(args.db)
        elif args.cmd == "restore":
            out = restore(args.backup, args.dest, args.force)
        else:
            out = metrics(args.db)
    except (FileNotFoundError, FileExistsError, sqlite3.Error) as exc:
        print(json.dumps({"ok": False, "error": type(exc).__name__, "detail": str(exc)}, ensure_ascii=False))
        return 2
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
