#!/usr/bin/env bash
# Chạy candidate V3 bỏ TTL trên máy thuê (protocol ml/experiments/v1.0.0-B-v3-candidate.prereg.json).
# Không chứa secret. Dựng dataset v2 như ml/experiments/ttl_ablation/run_remote.sh (#204).
#
# Bố cục mong đợi trên máy thuê (BASE mặc định là thư mục home):
#   $BASE/soc   mã nguồn ở đúng commit đã push (git archive), có file COMMIT ghi hash commit
#   $BASE/raw   8 file raw UNSW-NB15 (UNSW-NB15_1..4.csv, features, ...)
# Đầu ra: $BASE/out (kéo về máy cá nhân, chỉ commit bản tổng hợp).
# Image ubuntu:22.04 không có Python 3.11: cài bằng uv (python-build-standalone), cùng bản 3.11 như #204.
set -euo pipefail
BASE="${BASE:-$HOME}"
mkdir -p "$BASE/out"
exec > >(tee -a "$BASE/out/remote-log.txt") 2>&1
mark() { echo "MARK $1 $(date -u +%FT%TZ)"; }
mark start
echo "vcpu $(nproc) mem_kb $(grep MemTotal /proc/meminfo | awk '{print $2}')"
export OMP_NUM_THREADS="${OMP_NUM_THREADS:-$(nproc)}"
echo "omp_threads ${OMP_NUM_THREADS}"
cd "$BASE/soc"
COMMIT="$(cat COMMIT)"
echo "commit ${COMMIT}"

# 0. Công cụ: curl + uv, Python 3.11.
export DEBIAN_FRONTEND=noninteractive
if ! command -v curl >/dev/null 2>&1; then
  apt-get update -qq && apt-get install -y -qq curl ca-certificates >/dev/null
fi
curl -LsSf https://astral.sh/uv/install.sh | sh >"$BASE/out/uv.txt" 2>&1
export PATH="$HOME/.local/bin:$PATH"
uv venv -q -p 3.11 "$BASE/venv-prep"
uv pip install -q -p "$BASE/venv-prep/bin/python" -r data/requirements-prepare-split.txt
mark tools_done

# 1. Dựng dataset v2.
mark prepare_start
"$BASE/venv-prep/bin/python" -m data.prepare_grouped --input-root "$BASE/raw" --output-root "$BASE/ds-v2" \
  > "$BASE/out/prepare.txt" 2>&1
mark prepare_end

# 2. Xóa test_* ngay, không đọc, không hash (protocol: không mở final test).
rm -f "$BASE"/ds-v2/test_*
ls "$BASE/ds-v2"

# 3. Kiểm sha256 của 8 artifact train_* và validation_* theo split_manifest đã commit; lệch thì dừng.
DS="$BASE/ds-v2" "$BASE/venv-prep/bin/python" - <<'PY' | tee "$BASE/out/rebuild-hash-check.json"
import hashlib, json, os
from pathlib import Path
ds = Path(os.environ["DS"])
rec = json.load(open("data/reports/unsw-nb15-dataset-v2/split_manifest.json", encoding="utf-8-sig"))["artifacts"]
names = sorted(n for n in rec if n.startswith(("train_", "validation_")))
out = {n: ("match" if hashlib.sha256((ds / n).read_bytes()).hexdigest() == rec[n]["sha256"]
           else "MISMATCH") for n in names}
out["checked"] = len(names)
out["test_files_present"] = sorted(p.name for p in ds.glob("test_*"))
out["all_match"] = len(names) == 8 and all(out[n] == "match" for n in names) and not out["test_files_present"]
print(json.dumps(out, indent=2))
assert out["all_match"], "hash lệch hoặc còn file test_*; dừng"
PY
mark hash_ok

# 4. Môi trường ML theo pin của B, chạy test trước khi chạy thí nghiệm.
uv venv -q -p 3.11 "$BASE/venv-ml"
uv pip install -q -p "$BASE/venv-ml/bin/python" -r ml/requirements-test.txt
"$BASE/venv-ml/bin/python" --version
"$BASE/venv-ml/bin/python" -m pytest -q -p no:cacheprovider tests/ml/test_v3_candidate.py \
  tests/ml/test_ttl_ablation_recal.py 2>&1 | tail -3
mark tests_done

# 5. Thí nghiệm.
mark study_start
"$BASE/venv-ml/bin/python" ml/experiments/v3_candidate/v3_candidate.py \
  --dataset-root "$BASE/ds-v2" \
  --bundle ml/reports/v0.4.0-B-error-analysis-fixed/bundles/baseline/seed-42 \
  --output-dir "$BASE/out/study" --commit "${COMMIT}" --restore-crlf
mark RUN_DONE
touch "$BASE/out/DONE"
