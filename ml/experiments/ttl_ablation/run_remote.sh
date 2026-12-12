#!/usr/bin/env bash
# Chạy thí nghiệm ablation TTL + hiệu chỉnh ngưỡng trên máy thuê (protocol
# ml/experiments/v1.0.0-B-ttl-ablation-recal.prereg.json). Không chứa secret.
#
# Bố cục mong đợi trên máy thuê:
#   /root/soc   mã nguồn ở đúng commit đã push (git archive), có file COMMIT ghi hash commit
#   /root/raw   8 file raw UNSW-NB15 (UNSW-NB15_1..4.csv, features, ...)
# Đầu ra: /root/out (kéo về máy cá nhân, chỉ commit bản tổng hợp).
set -euo pipefail
mkdir -p /root/out
exec > >(tee -a /root/out/remote-log.txt) 2>&1
echo "start_utc $(date -u +%FT%TZ)"
echo "vcpu $(nproc) mem_kb $(grep MemTotal /proc/meminfo | awk '{print $2}')"
export OMP_NUM_THREADS="${OMP_NUM_THREADS:-$(nproc)}"
echo "omp_threads ${OMP_NUM_THREADS}"
cd /root/soc
COMMIT="$(cat COMMIT)"
echo "commit ${COMMIT}"

# 1. Dựng dataset v2 (môi trường prepare riêng, như các lần dựng trước).
python3 -m venv /root/venv-prep
/root/venv-prep/bin/pip install -q --upgrade pip
/root/venv-prep/bin/pip install -q -r data/requirements-prepare-split.txt
echo "prepare_start $(date -u +%FT%TZ)"
/root/venv-prep/bin/python -m data.prepare_grouped --input-root /root/raw --output-root /root/ds-v2 \
  > /root/out/prepare.txt 2>&1
echo "prepare_end $(date -u +%FT%TZ)"

# 2. Xóa test_* ngay, không đọc, không hash (protocol: không mở final test).
rm -f /root/ds-v2/test_*
ls /root/ds-v2

# 3. Kiểm sha256 của 8 artifact train_* và validation_* theo split_manifest đã commit; lệch thì dừng.
/root/venv-prep/bin/python - <<'PY' | tee /root/out/rebuild-hash-check.json
import hashlib, json
from pathlib import Path
rec = json.load(open("data/reports/unsw-nb15-dataset-v2/split_manifest.json", encoding="utf-8-sig"))["artifacts"]
names = sorted(n for n in rec if n.startswith(("train_", "validation_")))
out = {n: ("match" if hashlib.sha256(Path("/root/ds-v2", n).read_bytes()).hexdigest() == rec[n]["sha256"]
           else "MISMATCH") for n in names}
out["checked"] = len(names)
out["test_files_present"] = sorted(p.name for p in Path("/root/ds-v2").glob("test_*"))
out["all_match"] = len(names) == 8 and all(out[n] == "match" for n in names) and not out["test_files_present"]
print(json.dumps(out, indent=2))
assert out["all_match"], "hash lệch hoặc còn file test_*; dừng"
PY

# 4. Môi trường ML theo pin của B, chạy test trước khi chạy thí nghiệm.
python3 -m venv /root/venv-ml
/root/venv-ml/bin/pip install -q --upgrade pip
/root/venv-ml/bin/pip install -q -r ml/requirements-test.txt
/root/venv-ml/bin/python --version
/root/venv-ml/bin/python -m pytest -q -p no:cacheprovider tests/ml/test_ttl_ablation_recal.py \
  tests/ml/test_ttl_perturbation.py 2>&1 | tail -3

# 5. Thí nghiệm.
echo "study_start $(date -u +%FT%TZ)"
/root/venv-ml/bin/python ml/experiments/ttl_ablation/ttl_ablation_recal.py \
  --dataset-root /root/ds-v2 \
  --bundle ml/reports/v0.4.0-B-error-analysis-fixed/bundles/baseline/seed-42 \
  --output-dir /root/out/study --commit "${COMMIT}" --restore-crlf
echo "finish_utc $(date -u +%FT%TZ)"
touch /root/out/DONE
