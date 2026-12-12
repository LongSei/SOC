#!/usr/bin/env bash
# Chấm score cho protocol data/protocols/audit-sampling.v3.json trên máy thuê. Không chứa secret.
#
# Bố cục mong đợi (BASE mặc định là home):
#   $BASE/soc       mã nguồn ở commit đã push (git archive), có file COMMIT
#   $BASE/raw       8 file raw UNSW-NB15
#   $BASE/v3bundle  bundle V3 seed 42 (git archive của branch candidate V3)
#   $BASE/inputs    replay.jsonl, scores.jsonl (testbed ns-3) và scores-validation.npz (#155)
# Đầu ra: $BASE/out (kéo về máy cá nhân; chỉ commit bản tổng hợp).
set -euo pipefail
BASE="${BASE:-$HOME}"
mkdir -p "$BASE/out"
exec > >(tee -a "$BASE/out/remote-log.txt") 2>&1
mark() { echo "MARK $1 $(date -u +%FT%TZ)"; }
mark start
echo "vcpu $(nproc) mem_kb $(grep MemTotal /proc/meminfo | awk '{print $2}')"
cd "$BASE/soc"
COMMIT="$(cat COMMIT)"
echo "commit ${COMMIT}"

export DEBIAN_FRONTEND=noninteractive
if ! command -v curl >/dev/null 2>&1; then
  apt-get update -qq && apt-get install -y -qq curl ca-certificates >/dev/null
fi
curl -LsSf https://astral.sh/uv/install.sh | sh >"$BASE/out/uv.txt" 2>&1
export PATH="$HOME/.local/bin:$PATH"
uv venv -q -p 3.11 "$BASE/venv-prep"
uv pip install -q -p "$BASE/venv-prep/bin/python" -r data/requirements-prepare-split.txt
mark tools_done

mark prepare_start
"$BASE/venv-prep/bin/python" -m data.prepare_grouped --input-root "$BASE/raw" --output-root "$BASE/ds-v2" \
  > "$BASE/out/prepare.txt" 2>&1
mark prepare_end
rm -f "$BASE"/ds-v2/test_*
DS="$BASE/ds-v2" "$BASE/venv-prep/bin/python" - <<'PY' | tee "$BASE/out/rebuild-hash-check.json"
import hashlib, json, os
from pathlib import Path
ds = Path(os.environ["DS"])
rec = json.load(open("data/reports/unsw-nb15-dataset-v2/split_manifest.json", encoding="utf-8-sig"))["artifacts"]
names = sorted(n for n in rec if n.startswith(("train_", "validation_")))
out = {n: ("match" if hashlib.sha256((ds / n).read_bytes()).hexdigest() == rec[n]["sha256"] else "MISMATCH")
       for n in names}
out["checked"] = len(names)
out["test_files_present"] = sorted(p.name for p in ds.glob("test_*"))
out["all_match"] = len(names) == 8 and all(out[n] == "match" for n in names) and not out["test_files_present"]
print(json.dumps(out, indent=2))
assert out["all_match"], "hash lệch hoặc còn file test_*; dừng"
PY
mark hash_ok

uv venv -q -p 3.11 "$BASE/venv-ml"
uv pip install -q -p "$BASE/venv-ml/bin/python" -r ml/requirements-test.txt
"$BASE/venv-ml/bin/python" --version
"$BASE/venv-ml/bin/python" -m pytest -q -p no:cacheprovider tests/evaluation/test_audit_channel_v3.py 2>&1 | tail -3
mark tests_done

mark scoring_start
"$BASE/venv-ml/bin/python" -m evaluation.audit_v3_scoring \
  --dataset-root "$BASE/ds-v2" \
  --v0-bundle ml/reports/v0.4.0-B-error-analysis-fixed/bundles/baseline/seed-42 \
  --v3-bundle "$BASE/v3bundle" \
  --ns3-replay "$BASE/inputs/replay.jsonl" --ns3-v0-scores "$BASE/inputs/scores.jsonl" \
  --lofo-npz "$BASE/inputs/scores-validation.npz" \
  --output-dir "$BASE/out/scores" --commit "${COMMIT}"
mark RUN_DONE
touch "$BASE/out/DONE"
