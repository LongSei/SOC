// Chế độ B: traffic tấn công + nền sinh hoàn toàn bằng ứng dụng ns-3, xuất pcap.
// Không cần quyền NET_ADMIN hay /dev/net/tun. Chạy được trên container/CI.
//
// Topology: một CSMA LAN, subnet testbed 10.77.1.0/24 (nằm trong 10.77.0.0/16).
//   node 0: router/sink nền (web/DNS/FTP server mô phỏng)
//   node 1: victim (bị quét/flood/fuzz), bật pcap trên thiết bị của node này
//   node 2..k: client nền (web/DNS/FTP)
//   node k+1..n: attacker (port scan, SYN-flood kiểu connect-storm, HTTP fuzz)
//
// Kịch bản bật/tắt theo thời gian khai báo ở protocol; seed cố định. Nhãn kịch
// bản gán ngoài (theo srcip + cửa sổ thời gian), không nhúng vào traffic.
//
// Build (trên máy có ns-3.42): đặt file vào scratch/ của ns-3 rồi
//   ./ns3 build attack_testbed_modeB
//   ./ns3 run "attack_testbed_modeB --duration=120 --seed=42 --pcap=out/modeB"
//
// Lưu ý phạm vi: chỉ quét/DoS/fuzz HTTP/traffic nền. Exploits, Backdoor,
// Shellcode, Worms ngoài phạm vi (không có lỗ hổng thật để khai thác ở đây).

#include "ns3/applications-module.h"
#include "ns3/core-module.h"
#include "ns3/csma-module.h"
#include "ns3/internet-module.h"
#include "ns3/network-module.h"

#include <vector>

using namespace ns3;

NS_LOG_COMPONENT_DEFINE("AttackTestbedModeB");

// Guard subnet: mọi socket tấn công chỉ nối tới đích trong dải testbed.
static const Ipv4Address kTestbedBase("10.77.1.0");
static const Ipv4Mask kTestbedMask("255.255.255.0");

static bool InTestbed(Ipv4Address addr)
{
    return addr.CombineMask(kTestbedMask) == kTestbedBase.CombineMask(kTestbedMask);
}

// Ứng dụng quét cổng: lần lượt connect tới nhiều cổng của victim, giữ ngắn.
class PortScanApp : public Application
{
  public:
    static TypeId GetTypeId()
    {
        static TypeId tid = TypeId("PortScanApp")
                                .SetParent<Application>()
                                .AddConstructor<PortScanApp>();
        return tid;
    }

    void Setup(Ipv4Address victim, uint16_t firstPort, uint16_t lastPort, double gap)
    {
        m_victim = victim;
        m_firstPort = firstPort;
        m_lastPort = lastPort;
        m_gap = gap;
    }

  private:
    void StartApplication() override
    {
        NS_ABORT_MSG_UNLESS(InTestbed(m_victim), "Guard: dich quet ngoai subnet testbed");
        m_current = m_firstPort;
        ScheduleNext();
    }

    void StopApplication() override
    {
        if (m_timer.IsPending())
        {
            Simulator::Cancel(m_timer);
        }
    }

    void ScheduleNext()
    {
        if (m_current > m_lastPort)
        {
            return;
        }
        m_timer = Simulator::Schedule(Seconds(m_gap), &PortScanApp::ProbePort, this);
    }

    void ProbePort()
    {
        Ptr<Socket> socket = Socket::CreateSocket(GetNode(), TcpSocketFactory::GetTypeId());
        socket->Bind();
        socket->Connect(InetSocketAddress(m_victim, m_current));
        // Đóng sớm: tạo flow quét ngắn (SYN/RST), không giữ kết nối.
        Simulator::Schedule(Seconds(0.05), &Socket::Close, socket);
        m_current++;
        ScheduleNext();
    }

    Ipv4Address m_victim;
    uint16_t m_firstPort{1};
    uint16_t m_lastPort{1024};
    uint16_t m_current{1};
    double m_gap{0.01};
    EventId m_timer;
};

// SYN-flood kiểu connect-storm: mở rất nhiều kết nối TCP ngắn tới một cổng.
// Không dùng raw socket (mode B không cần quyền); ở mức flow tạo nhiều bản ghi
// trạng thái INT/REQ/RST tới cùng (dstip, dsport) giống dấu hiệu SYN flood.
class SynFloodApp : public Application
{
  public:
    static TypeId GetTypeId()
    {
        static TypeId tid = TypeId("SynFloodApp")
                                .SetParent<Application>()
                                .AddConstructor<SynFloodApp>();
        return tid;
    }

    void Setup(Ipv4Address victim, uint16_t port, double interval, uint32_t count)
    {
        m_victim = victim;
        m_port = port;
        m_interval = interval;
        m_count = count;
    }

  private:
    void StartApplication() override
    {
        NS_ABORT_MSG_UNLESS(InTestbed(m_victim), "Guard: dich flood ngoai subnet testbed");
        m_sent = 0;
        Fire();
    }

    void StopApplication() override
    {
        if (m_timer.IsPending())
        {
            Simulator::Cancel(m_timer);
        }
    }

    void Fire()
    {
        if (m_sent >= m_count)
        {
            return;
        }
        Ptr<Socket> socket = Socket::CreateSocket(GetNode(), TcpSocketFactory::GetTypeId());
        socket->Bind();
        socket->Connect(InetSocketAddress(m_victim, m_port));
        Simulator::Schedule(Seconds(0.02), &Socket::Close, socket);
        m_sent++;
        m_timer = Simulator::Schedule(Seconds(m_interval), &SynFloodApp::Fire, this);
    }

    Ipv4Address m_victim;
    uint16_t m_port{80};
    double m_interval{0.005};
    uint32_t m_count{2000};
    uint32_t m_sent{0};
    EventId m_timer;
};

int
main(int argc, char* argv[])
{
    uint32_t nClients = 3;
    uint32_t nAttackers = 2;
    double duration = 120.0;
    uint32_t seed = 42;
    std::string pcapPrefix = "attack-testbed-modeB";

    CommandLine cmd(__FILE__);
    cmd.AddValue("clients", "So client nen", nClients);
    cmd.AddValue("attackers", "So may tan cong", nAttackers);
    cmd.AddValue("duration", "Thoi luong mo phong (giay)", duration);
    cmd.AddValue("seed", "Seed RNG", seed);
    cmd.AddValue("pcap", "Tien to file pcap xuat", pcapPrefix);
    cmd.Parse(argc, argv);

    RngSeedManager::SetSeed(seed);
    RngSeedManager::SetRun(1);

    uint32_t nNodes = 2 + nClients + nAttackers; // sink + victim + clients + attackers
    NodeContainer nodes;
    nodes.Create(nNodes);

    CsmaHelper csma;
    csma.SetChannelAttribute("DataRate", StringValue("100Mbps"));
    csma.SetChannelAttribute("Delay", TimeValue(MilliSeconds(2)));
    NetDeviceContainer devices = csma.Install(nodes);

    InternetStackHelper stack;
    stack.Install(nodes);

    Ipv4AddressHelper address;
    address.SetBase("10.77.1.0", "255.255.255.0");
    Ipv4InterfaceContainer interfaces = address.Assign(devices);

    Ipv4Address sinkAddr = interfaces.GetAddress(0);
    Ipv4Address victimAddr = interfaces.GetAddress(1);

    // Server nền trên sink: TCP (web/ftp) + UDP (dns) sink.
    uint16_t webPort = 80;
    uint16_t dnsPort = 53;
    uint16_t ftpPort = 21;
    PacketSinkHelper webSink("ns3::TcpSocketFactory",
                             InetSocketAddress(Ipv4Address::GetAny(), webPort));
    PacketSinkHelper ftpSink("ns3::TcpSocketFactory",
                             InetSocketAddress(Ipv4Address::GetAny(), ftpPort));
    PacketSinkHelper dnsSink("ns3::UdpSocketFactory",
                             InetSocketAddress(Ipv4Address::GetAny(), dnsPort));
    ApplicationContainer sinks;
    sinks.Add(webSink.Install(nodes.Get(0)));
    sinks.Add(ftpSink.Install(nodes.Get(0)));
    sinks.Add(dnsSink.Install(nodes.Get(0)));
    // Victim cũng mở cổng web để bị quét/flood/fuzz tạo kết nối thật.
    sinks.Add(webSink.Install(nodes.Get(1)));
    sinks.Start(Seconds(0.0));
    sinks.Stop(Seconds(duration));

    // Traffic nền: client gửi web (TCP OnOff), DNS (UDP OnOff), FTP (BulkSend).
    for (uint32_t i = 0; i < nClients; ++i)
    {
        Ptr<Node> client = nodes.Get(2 + i);

        OnOffHelper web("ns3::TcpSocketFactory", InetSocketAddress(sinkAddr, webPort));
        web.SetAttribute("DataRate", StringValue("500kbps"));
        web.SetAttribute("PacketSize", UintegerValue(512));
        web.SetAttribute("OnTime", StringValue("ns3::ExponentialRandomVariable[Mean=1.0]"));
        web.SetAttribute("OffTime", StringValue("ns3::ExponentialRandomVariable[Mean=2.0]"));
        ApplicationContainer a = web.Install(client);
        a.Start(Seconds(1.0 + i * 0.3));
        a.Stop(Seconds(duration - 1.0));

        OnOffHelper dns("ns3::UdpSocketFactory", InetSocketAddress(sinkAddr, dnsPort));
        dns.SetAttribute("DataRate", StringValue("40kbps"));
        dns.SetAttribute("PacketSize", UintegerValue(80));
        dns.SetAttribute("OnTime", StringValue("ns3::ConstantRandomVariable[Constant=0.1]"));
        dns.SetAttribute("OffTime", StringValue("ns3::ExponentialRandomVariable[Mean=1.5]"));
        ApplicationContainer b = dns.Install(client);
        b.Start(Seconds(1.0 + i * 0.2));
        b.Stop(Seconds(duration - 1.0));

        BulkSendHelper ftp("ns3::TcpSocketFactory", InetSocketAddress(sinkAddr, ftpPort));
        ftp.SetAttribute("MaxBytes", UintegerValue(200000));
        ApplicationContainer c = ftp.Install(client);
        c.Start(Seconds(5.0 + i * 1.0));
        c.Stop(Seconds(duration - 1.0));
    }

    // Tấn công: máy thứ k+1.. ; quét cổng, SYN-flood, fuzz HTTP (OnOff payload lớn, thất thường).
    for (uint32_t i = 0; i < nAttackers; ++i)
    {
        Ptr<Node> attacker = nodes.Get(2 + nClients + i);

        Ptr<PortScanApp> scan = CreateObject<PortScanApp>();
        scan->Setup(victimAddr, 1, 1024, 0.01);
        attacker->AddApplication(scan);
        scan->SetStartTime(Seconds(10.0 + i * 5.0));
        scan->SetStopTime(Seconds(duration));

        Ptr<SynFloodApp> flood = CreateObject<SynFloodApp>();
        flood->Setup(victimAddr, webPort, 0.005, 2000);
        attacker->AddApplication(flood);
        flood->SetStartTime(Seconds(40.0 + i * 5.0));
        flood->SetStopTime(Seconds(duration));

        OnOffHelper fuzz("ns3::TcpSocketFactory", InetSocketAddress(victimAddr, webPort));
        fuzz.SetAttribute("DataRate", StringValue("2Mbps"));
        fuzz.SetAttribute("PacketSize", UintegerValue(1400));
        fuzz.SetAttribute("OnTime", StringValue("ns3::UniformRandomVariable[Min=0.01|Max=0.3]"));
        fuzz.SetAttribute("OffTime", StringValue("ns3::UniformRandomVariable[Min=0.0|Max=0.1]"));
        ApplicationContainer f = fuzz.Install(attacker);
        f.Start(Seconds(70.0 + i * 5.0));
        f.Stop(Seconds(duration - 1.0));
    }

    // Xuất pcap ở thiết bị victim (node 1) và sink (node 0): nơi hội tụ traffic.
    csma.EnablePcap(pcapPrefix, devices.Get(1), true);
    csma.EnablePcap(pcapPrefix + "-sink", devices.Get(0), true);

    Simulator::Stop(Seconds(duration + 1.0));
    Simulator::Run();
    Simulator::Destroy();
    return 0;
}
