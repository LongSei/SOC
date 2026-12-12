#!/usr/bin/env bash
# Giai đoạn 2 cho protocol attack-testbed-fidelity.v1 (label soc-ns3-fidelity).
# C2: seed mới 1213, Delay CSMA 100 us, ISN hậu xử lý; C2_noisn: cùng pcap chưa
# hậu xử lý ISN; C1: pcap cũ (seed 42) qua bộ trích mới. Không chấm ở đây (chấm
# V0/V3 chạy local). Không chứa secret.
set -uo pipefail
mark() { echo "MARK $1 $(date -u +%FT%TZ)"; }
export PATH=/opt/zeek/bin:/root/.local/bin:$PATH
export NS3_DIR=/root/ns-allinone-3.42/ns-3.42
export PYTHON=/root/venv/bin/python PYTHONPATH=/root/soc
SOC=/root/soc
TB=$SOC/simulator/attack_testbed
RULES=$TB/scenarios/scenario_rules.modeB.json
rm -rf /root/work && mkdir -p /root/work
mark run_start

# Bằng chứng ns-3.42 không có thuộc tính ISN (S2).
{
  echo "# grep ISN trong TcpSocketBase/TcpSocketState ns-3.42"
  grep -n "m_nextTxSequence\b.*=\|m_nextTxSequence{\|m_nextTxSequence(" "$NS3_DIR"/src/internet/model/tcp-socket-state.h "$NS3_DIR"/src/internet/model/tcp-socket-state.cc 2>/dev/null | head -5
  echo "# AddAttribute co chu Seq/ISN:"
  grep -n "AddAttribute" -A1 "$NS3_DIR"/src/internet/model/tcp-socket-base.cc "$NS3_DIR"/src/internet/model/tcp-socket.cc | grep -i "seq\|isn" || echo "khong co"
} > /root/out/ns3-isn-evidence.txt 2>&1

# C2: chạy mới.
mark c2_start
WORK=/root/work/c2 SEED=1213 CSMA_DELAY_US=100 ISN_SEED=1213 RUN_ID=attack-testbed-fidelity-c2-1213 \
  bash "$TB/run_remote.sh" > /root/out/c2_run_remote.txt 2>&1
echo "c2_rc $?"
tail -8 /root/out/c2_run_remote.txt

# C2_noisn: cùng pcap, không hậu xử lý ISN.
mark c2noisn_start
RAW=$(ls -1 /root/work/c2/modeB-[0-9]*.pcap 2>/dev/null | head -1)
if [ -n "$RAW" ]; then
  bash "$TB/pcap_to_features.sh" "$RAW" /root/work/c2-noisn/features > /root/out/c2noisn.txt 2>&1
  $PYTHON -m simulator.attack_testbed.build_events --argus /root/work/c2-noisn/features/argus.csv \
    --conn /root/work/c2-noisn/features/conn.log --http /root/work/c2-noisn/features/http.log \
    --ftp /root/work/c2-noisn/features/ftp.log --scenario-rules "$RULES" \
    --run-id attack-testbed-fidelity-c2noisn-1213 --output-dir /root/work/c2-noisn/events >> /root/out/c2noisn.txt 2>&1
  echo "c2noisn_rc $?"
fi

# C1: pcap cũ qua bộ trích mới.
mark c1_start
if [ -f "$SOC/old-modeB.pcap" ]; then
  bash "$TB/pcap_to_features.sh" "$SOC/old-modeB.pcap" /root/work/c1/features > /root/out/c1.txt 2>&1
  $PYTHON -m simulator.attack_testbed.build_events --argus /root/work/c1/features/argus.csv \
    --conn /root/work/c1/features/conn.log --http /root/work/c1/features/http.log \
    --ftp /root/work/c1/features/ftp.log --scenario-rules "$RULES" \
    --run-id attack-testbed-fidelity-c1-42 --output-dir /root/work/c1/events >> /root/out/c1.txt 2>&1
  echo "c1_rc $?"
fi
rm -f /root/work/*/features/*.argus
mark run_end
touch /root/out/RUN_DONE
