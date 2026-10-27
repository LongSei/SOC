#!/usr/bin/env bash
# Chạy từ thư mục bất kỳ; mỗi lần dùng server/SQLite tạm và output riêng.
set -euo pipefail

if [[ "${1:-}" == "--help" || "${1:-}" == "-h" ]]; then
  echo "Cách dùng: PYTHON=python3 bash simulator/test_http.sh [output_dir] [C_git_ref]"
  echo "Mặc định: runs/http-check-<UTC>-<PID>, origin/main đã fetch."
  exit 0
fi
if (( $# > 2 )); then
  echo "Quá nhiều tham số; dùng --help để xem cách chạy." >&2
  exit 2
fi

repo_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
python_bin="${PYTHON:-python3}"
output_dir="${1:-$repo_root/runs/http-check-$(date -u +%Y%m%dT%H%M%SZ)-$$}"
source_ref="${2:-origin/main}"
# Đường dẫn output tương đối được tính từ thư mục người dùng gọi script.
if [[ "$output_dir" != /* ]]; then output_dir="$PWD/$output_dir"; fi
if [[ -e "$output_dir" ]]; then
  echo "Output đã tồn tại; chọn thư mục mới: $output_dir" >&2
  exit 2
fi

cd -- "$repo_root"
export PYTHONPATH="$repo_root${PYTHONPATH:+:$PYTHONPATH}"
# Các assertions trong test harness phải được bật kể cả khi shell có cấu hình -O.
export PYTHONOPTIMIZE=0
"$python_bin" -c 'import jsonschema, fastapi, pydantic, uvicorn'
git rev-parse --verify "${source_ref}^{commit}" >/dev/null

echo "[1/2] Kiểm tra replay, validation và HTTP retry"
"$python_bin" -m unittest discover -s tests/simulator -p 'test_*.py' -v
echo "[2/2] Gửi 50 flow + gửi lặp, đối chiếu ID/features/brief trên C snapshot"
"$python_bin" tests/simulator/c_http_smoke.py \
  --replay "$repo_root/data/fixtures/unsw-v2-development/runtime/replay.jsonl" \
  --source-ref "$source_ref" --output-root "$output_dir"
echo "PASS — Báo cáo: $output_dir/integration_report.json"
