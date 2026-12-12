#!/usr/bin/env bash
# pcap -> Argus (ra CSV) + Zeek (conn/http/ftp log). Không cần quyền đặc biệt
# (đọc file pcap tĩnh). Dùng cho cả pcap testbed ns-3 và một phần pcap gốc
# UNSW-NB15 ở bước kiểm độ trung thực.
#
# Cần: argus + ra (client), zeek. Nếu thiếu công cụ, script báo lỗi rõ và thoát
# khác 0 (không bịa output).
#
#   bash pcap_to_features.sh <input.pcap> <output_dir>
set -eu

PCAP="${1:?can duong dan pcap}"
OUT="${2:?can thu muc output}"
mkdir -p "$OUT"

need() { command -v "$1" >/dev/null 2>&1 || { echo "THIEU cong cu: $1" >&2; exit 4; }; }
need argus
need ra
need racluster
need zeek

# 1) Argus: sinh file .argus (cau hinh bat jitter/packet size/tcp perf), gop ban ghi
# trang thai theo flow bang racluster, roi xuat CSV dung thu tu truong features.py.
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ARGUS_CONF="${ARGUS_CONF:-$HERE/argus.conf}"
argus -F "$ARGUS_CONF" -r "$PCAP" -w "$OUT/flows-raw.argus"
racluster -r "$OUT/flows-raw.argus" -w "$OUT/flows.argus"

FIELDS="stime,ltime,saddr,sport,daddr,dport,proto,state,dur,sbytes,dbytes,sttl,dttl,sloss,dloss,sload,dload,spkts,dpkts,swin,dwin,stcpb,dtcpb,smeansz,dmeansz,sjit,djit,sintpkt,dintpkt,tcprtt,synack,ackdat"
# Header CSV khop ten cot features.py (doi nhan ra sang ten chuan).
echo "$FIELDS" >"$OUT/argus.csv"
# -u: thoi gian unix; -nn: dia chi va cong dang so; -L -1: khong in dong nhan.
# Bo khoang trang ra chen quanh tung o.
ra -r "$OUT/flows.argus" -u -nn -c ',' -s ${FIELDS//,/ } -L -1 | sed '/^$/d; s/ *, */,/g; s/^ *//; s/ *$//' >>"$OUT/argus.csv"

# 2) Zeek: sinh conn/http/ftp log (JSON-lines de features.py doc).
( cd "$OUT" && zeek -C -r "$PCAP" LogAscii::use_json=T >/dev/null 2>&1 ) || \
  ( cd "$OUT" && zeek -C -r "$PCAP" >/dev/null 2>&1 )

echo "argus_csv=$OUT/argus.csv"
for log in conn http ftp; do
  if [ -f "$OUT/$log.log" ]; then echo "$log=$OUT/$log.log"; fi
done
