#!/usr/bin/env bash
# Orchestrator chạy từ xa (máy thuê/CI). Dựng ns-3, sinh pcap testbed (chế độ B
# mặc định), trích feature, dựng Event + ground truth, kiểm độ trung thực nếu có
# pcap gốc, rồi chấm bằng bundle DEC04. KHÔNG tự thuê máy và KHÔNG tự chạy trên
# laptop: người vận hành gọi script này trên máy đã chuẩn bị.
#
# Thứ tự: build ns-3 -> (fidelity nếu có REF_PCAP + REF_CSV) -> campaign chế độ B
# -> chấm điểm. Chế độ A chỉ chạy khi có NET_ADMIN + /dev/net/tun.
#
# Biến môi trường:
#   NS3_DIR       thu muc ns-3.42 da giai nen (bat buoc de build/run)
#   WORK          thu muc lam viec (mac dinh ./ns3-testbed-work)
#   DURATION      thoi luong mo phong (mac dinh 120)
#   SEED          seed (mac dinh 42)
#   BUNDLE        thu muc bundle DEC04 (bat buoc de cham diem)
#   CSMA_DELAY_US delay kenh CSMA (mac dinh 100; ban dau 2000, xem protocol
#                 attack-testbed-fidelity.v1 S4)
#   ISN_SEED      seed hau xu ly ISN TCP (mac dinh = SEED; "off" de tat, S2)
#   REF_PCAP,REF_CSV  pcap goc UNSW + CSV goc (tuy chon, cho fidelity)
#   REPO_ROOT     goc repo SOC (mac dinh suy tu vi tri script)
set -eu

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="${REPO_ROOT:-$(cd "$HERE/../.." && pwd)}"
WORK="${WORK:-$PWD/ns3-testbed-work}"
DURATION="${DURATION:-120}"
SEED="${SEED:-42}"
CSMA_DELAY_US="${CSMA_DELAY_US:-100}"
ISN_SEED="${ISN_SEED:-$SEED}"
PY="${PYTHON:-python3}"
RUN_ID="${RUN_ID:-attack-testbed-modeB-$SEED}"
mkdir -p "$WORK"
export PYTHONPATH="$REPO_ROOT"

log() { echo "[run_remote] $*"; }

# 0) Kiem quyen che do A.
MODE_A_OK=0
if [ -e /dev/net/tun ] && command -v ip >/dev/null 2>&1; then
  if ip tuntap add name probe-tap mode tap >/dev/null 2>&1; then
    ip tuntap del name probe-tap mode tap >/dev/null 2>&1 || true
    MODE_A_OK=1
  fi
fi
log "MODE_A_OK=$MODE_A_OK (che do A can NET_ADMIN + /dev/net/tun)"

# 1) Build ns-3 + chay che do B.
if [ -z "${NS3_DIR:-}" ]; then
  log "THIEU NS3_DIR: khong build/run ns-3 duoc; dung."
  exit 4
fi
cp "$HERE/scenarios/attack_testbed_modeB.cc" "$NS3_DIR/scratch/"
cp "$HERE/scenarios/attack_testbed_modeA_tap.cc" "$NS3_DIR/scratch/" || true
( cd "$NS3_DIR" && ./ns3 build attack_testbed_modeB )
( cd "$NS3_DIR" && ./ns3 run "attack_testbed_modeB --duration=$DURATION --seed=$SEED --csmaDelayUs=$CSMA_DELAY_US --pcap=$WORK/modeB" )

PCAP="$(ls -1 "$WORK"/modeB-[0-9]*.pcap 2>/dev/null | head -1 || true)"
if [ -z "$PCAP" ]; then log "Khong thay pcap che do B; dung."; exit 5; fi
log "pcap che do B: $PCAP"

# 1b) ns-3 luon dung ISN 0: cong offset co dinh theo huong vao seq/ack (S2).
if [ "$ISN_SEED" != "off" ]; then
  "$PY" -m simulator.attack_testbed.pcap_isn --seed "$ISN_SEED" "$PCAP" "$WORK/modeB-isn.pcap"
  FEAT_PCAP="$WORK/modeB-isn.pcap"
else
  FEAT_PCAP="$PCAP"
fi
log "pcap dung trich feature: $FEAT_PCAP"

# 2) Trich feature tu pcap.
bash "$HERE/pcap_to_features.sh" "$FEAT_PCAP" "$WORK/features"

# 3) Fidelity (tuy chon).
if [ -n "${REF_PCAP:-}" ] && [ -n "${REF_CSV:-}" ]; then
  log "Kiem do trung thuc tren pcap goc"
  bash "$HERE/pcap_to_features.sh" "$REF_PCAP" "$WORK/ref-features"
  "$PY" -m simulator.attack_testbed.fidelity.check_fidelity \
    --argus "$WORK/ref-features/argus.csv" \
    --conn "$WORK/ref-features/conn.log" \
    --http "$WORK/ref-features/http.log" \
    --ftp "$WORK/ref-features/ftp.log" \
    --reference-csv "$REF_CSV" \
    --output "$WORK/fidelity-report.json" || log "Fidelity KHONG dat (xem report)"
else
  log "Bo qua fidelity: thieu REF_PCAP/REF_CSV"
fi

# 4) Dung Event + ground truth.
"$PY" -m simulator.attack_testbed.build_events \
  --argus "$WORK/features/argus.csv" \
  --conn "$WORK/features/conn.log" --http "$WORK/features/http.log" \
  --ftp "$WORK/features/ftp.log" \
  --scenario-rules "$HERE/scenarios/scenario_rules.modeB.json" \
  --run-id "$RUN_ID" --output-dir "$WORK/events"

# 5) Cham diem bang bundle DEC04.
if [ -n "${BUNDLE:-}" ]; then
  "$PY" -m simulator.attack_testbed.score_events \
    --replay "$WORK/events/runtime/replay.jsonl" \
    --ground-truth "$WORK/events/ground_truth.jsonl" \
    --bundle "$BUNDLE" --output "$WORK/score-report.json" \
    --scores-out "$WORK/scores.jsonl"
else
  log "Bo qua cham diem: thieu BUNDLE"
fi

log "Xong. Output o $WORK"
