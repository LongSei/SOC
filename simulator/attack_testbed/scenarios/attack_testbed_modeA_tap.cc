// Chế độ A (thực tế hơn): ns-3 dựng topology + điều kiện đường truyền, nối ra
// container/namespace thật qua TapBridge. Công cụ tấn công thật (nmap, hping3,
// slowloris, fuzzer HTTP) chạy trong namespace attacker; traffic nền web/DNS/FTP
// chạy trong namespace client. ns-3 tạo trễ/mất gói/băng thông giữa các tap.
//
// YÊU CẦU QUYỀN: cần CAP_NET_ADMIN và /dev/net/tun để tạo tap và bật
// UseBridge. Thường có trên runner GitHub Actions ubuntu (sudo/docker) và máy
// ảo đầy đủ; thường THIẾU trên container máy thuê hạn chế quyền. Nếu thiếu, dùng
// chế độ B.
//
// Build: đặt vào scratch/ của ns-3.42, cần cấu hình --enable-sudo hoặc chạy bằng
// quyền phù hợp. Chi tiết dựng tap/namespace ở README mục "Chế độ A".
//
//   ./ns3 run "attack_testbed_modeA_tap --duration=120" (cần quyền)
//
// File này chỉ dựng xương topology tap + điều kiện đường truyền + pcap. Việc
// tạo namespace, veth và gán tap do script ngoài (attacks/setup_namespaces.sh)
// làm, vì phần đó phụ thuộc hệ điều hành máy chạy.

#include "ns3/core-module.h"
#include "ns3/csma-module.h"
#include "ns3/internet-module.h"
#include "ns3/network-module.h"
#include "ns3/tap-bridge-module.h"

using namespace ns3;

NS_LOG_COMPONENT_DEFINE("AttackTestbedModeATap");

int
main(int argc, char* argv[])
{
    double duration = 120.0;
    std::string pcapPrefix = "attack-testbed-modeA";
    std::string tapVictim = "tap-victim";
    std::string tapAttacker = "tap-attacker";
    std::string tapClient = "tap-client";

    CommandLine cmd(__FILE__);
    cmd.AddValue("duration", "Thoi luong (giay)", duration);
    cmd.AddValue("pcap", "Tien to pcap", pcapPrefix);
    cmd.AddValue("tapVictim", "Ten tap victim", tapVictim);
    cmd.AddValue("tapAttacker", "Ten tap attacker", tapAttacker);
    cmd.AddValue("tapClient", "Ten tap client", tapClient);
    cmd.Parse(argc, argv);

    // Chế độ real-time để khớp traffic từ namespace thật.
    GlobalValue::Bind("SimulatorImplementationType",
                      StringValue("ns3::RealtimeSimulatorImpl"));
    GlobalValue::Bind("ChecksumEnabled", BooleanValue(true));

    NodeContainer nodes;
    nodes.Create(3); // 0 victim, 1 attacker, 2 client

    CsmaHelper csma;
    csma.SetChannelAttribute("DataRate", StringValue("100Mbps"));
    // Điều kiện đường truyền: trễ + (tùy chọn) mất gói mô phỏng mạng thật.
    csma.SetChannelAttribute("Delay", TimeValue(MilliSeconds(5)));
    NetDeviceContainer devices = csma.Install(nodes);

    // TapBridge nối mỗi node ns-3 ra một tap trên host (namespace thật).
    TapBridgeHelper tapBridge;
    tapBridge.SetAttribute("Mode", StringValue("UseBridge"));
    tapBridge.SetAttribute("DeviceName", StringValue(tapVictim));
    tapBridge.Install(nodes.Get(0), devices.Get(0));
    tapBridge.SetAttribute("DeviceName", StringValue(tapAttacker));
    tapBridge.Install(nodes.Get(1), devices.Get(1));
    tapBridge.SetAttribute("DeviceName", StringValue(tapClient));
    tapBridge.Install(nodes.Get(2), devices.Get(2));

    csma.EnablePcap(pcapPrefix, devices.Get(0), true);

    Simulator::Stop(Seconds(duration + 1.0));
    Simulator::Run();
    Simulator::Destroy();
    return 0;
}
