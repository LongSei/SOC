#!/usr/bin/env bash
# Chạy trên instance thuê (label soc-ns3-testbed). Không chứa secret.
set -uo pipefail
mkdir -p /root/out
exec > >(tee -a /root/out/remote-log.txt) 2>&1
mark() { echo "MARK $1 $(date -u +%FT%TZ)"; }
mark start
. /etc/os-release; echo "os $ID $VERSION_ID"; echo "nproc $(nproc)"; free -g | head -2
cd /root/soc && echo "commit $(cat COMMIT)"

mark apt_start
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq build-essential cmake ninja-build python3 python3-venv wget bzip2 \
  ca-certificates curl gnupg argus-client argus-server libpcap-dev iproute2 tcpdump >/root/out/apt.txt 2>&1
echo "apt_rc $?"
echo "deb http://download.opensuse.org/repositories/security:/zeek/xUbuntu_${VERSION_ID}/ /" > /etc/apt/sources.list.d/zeek.list
curl -fsSL "https://download.opensuse.org/repositories/security:zeek/xUbuntu_${VERSION_ID}/Release.key" | gpg --dearmor > /etc/apt/trusted.gpg.d/zeek.gpg
apt-get update -qq
apt-get install -y -qq zeek-lts >/root/out/apt-zeek.txt 2>&1 || apt-get install -y -qq zeek >>/root/out/apt-zeek.txt 2>&1
echo "zeek_rc $?"
export PATH=/opt/zeek/bin:$PATH
which argus ra racluster zeek; argus -h 2>&1 | head -2; ra -h 2>&1 | head -2; zeek --version
mark apt_end

mark venv_start
curl -LsSf https://astral.sh/uv/install.sh | sh >/root/out/uv.txt 2>&1
export PATH=/root/.local/bin:$PATH
uv venv -q -p 3.13 /root/venv && uv pip install -q -p /root/venv/bin/python -r ml/requirements.txt pytest==8.4.2
echo "venv_rc $?"
/root/venv/bin/python -m pytest -q -p no:cacheprovider tests/simulator/attack_testbed 2>&1 | tail -2
mark venv_end

mark ns3_start
cd /root
wget -q https://www.nsnam.org/releases/ns-allinone-3.42.tar.bz2 && tar xjf ns-allinone-3.42.tar.bz2
export NS3_DIR=/root/ns-allinone-3.42/ns-3.42
cp /root/soc/simulator/attack_testbed/scenarios/*.cc "$NS3_DIR/scratch/"
cd "$NS3_DIR"
# ns-3 tu choi chay voi root; may thue la container dung mot lan nen bo kiem tra nay (ghi trong report)
sed -i 's/^\( *\)refuse_run_as_root()$/\1pass/' ./ns3
grep -c "refuse_run_as_root()" ./ns3
./ns3 configure -d release --enable-modules="core;network;internet;applications;csma;tap-bridge" > /root/out/ns3-configure.txt 2>&1
echo "ns3_configure_rc $?"
./ns3 build -j "$(nproc)" > /root/out/ns3-build.txt 2>&1
RC=$?
echo "ns3_build_rc $RC"
tail -20 /root/out/ns3-build.txt
mark ns3_end
touch /root/out/BOOTSTRAP_DONE
if [ "$RC" = 0 ]; then
  bash /root/soc/stage2.sh
fi
