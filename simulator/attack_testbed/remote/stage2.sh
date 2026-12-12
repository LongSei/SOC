#!/usr/bin/env bash
# Giai đoạn 2: chạy run_remote.sh chế độ B (nohup từ bootstrap hoặc gọi lại tay).
set -uo pipefail
mark() { echo "MARK $1 $(date -u +%FT%TZ)"; }
export PATH=/opt/zeek/bin:/root/.local/bin:$PATH
export NS3_DIR=/root/ns-allinone-3.42/ns-3.42
export BUNDLE=/root/soc/ml/reports/v0.4.0-B-error-analysis-fixed/bundles/baseline/seed-42
export WORK=/root/work PYTHON=/root/venv/bin/python DURATION=120 SEED=42
rm -rf /root/work
mark run_start
cd /root/soc && bash simulator/attack_testbed/run_remote.sh > /root/out/run_remote.txt 2>&1
echo "run_remote_rc $?"
tail -25 /root/out/run_remote.txt
mark run_end
touch /root/out/RUN_DONE
