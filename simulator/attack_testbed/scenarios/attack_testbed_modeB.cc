// Chế độ B: traffic tấn công + nền sinh hoàn toàn bằng ứng dụng ns-3, xuất pcap.
// Không cần quyền NET_ADMIN hay /dev/net/tun. Chạy được trên container/CI.
//
// Topology: một CSMA LAN, subnet testbed 10.77.1.0/24 (nằm trong 10.77.0.0/16).
//   node 0 (10.77.1.1): server nền: HTTP :80, FTP control :21, DNS :53/udp
//   node 1 (10.77.1.2): victim: HTTP :80 (bị quét/flood/fuzz); pcap bật ở đây
//   node 2..4 (10.77.1.3-.5): client nền (web, DNS, FTP), kết nối ngắn
//   node 5..6 (10.77.1.6-.7): attacker (quét cổng, SYN-flood kiểu connect-storm,
//                             fuzz HTTP), mỗi lần thử là một kết nối mới
//
// Payload là văn bản giao thức thật (request/response HTTP, lệnh/trả lời FTP,
// gói DNS) để Zeek nhận diện service và sinh http.log/ftp.log/dns.log.
// Lịch kịch bản cố định khớp scenario_rules.modeB.json; seed cố định. Nhãn kịch
// bản gán ngoài (theo srcip + cửa sổ thời gian), không nhúng vào traffic.
//
// Build (ns-3.42): đặt file vào scratch/ rồi
//   ./ns3 build attack_testbed_modeB
//   ./ns3 run "attack_testbed_modeB --duration=120 --seed=42 --pcap=out/modeB"
//
// Phạm vi: chỉ quét/DoS/fuzz HTTP/traffic nền. Exploits, Backdoor, Shellcode,
// Worms ngoài phạm vi (không có lỗ hổng thật để khai thác ở đây).

#include "ns3/applications-module.h"
#include "ns3/core-module.h"
#include "ns3/csma-module.h"
#include "ns3/internet-module.h"
#include "ns3/network-module.h"

#include <set>
#include <string>
#include <vector>

using namespace ns3;

NS_LOG_COMPONENT_DEFINE("AttackTestbedModeB");

// Guard subnet: mọi socket chủ động chỉ nối tới đích trong dải testbed.
static const Ipv4Address kTestbedBase("10.77.1.0");
static const Ipv4Mask kTestbedMask("255.255.255.0");

static bool
InTestbed(Ipv4Address addr)
{
    return addr.CombineMask(kTestbedMask) == kTestbedBase.CombineMask(kTestbedMask);
}

static Ptr<Packet>
TextPacket(const std::string& text)
{
    return Create<Packet>(reinterpret_cast<const uint8_t*>(text.data()), text.size());
}

static std::string
FirstBytes(Ptr<Packet> p, uint32_t n)
{
    uint32_t len = std::min(n, p->GetSize());
    std::vector<uint8_t> buf(len);
    p->CopyData(buf.data(), len);
    return std::string(buf.begin(), buf.end());
}

// ---------------------------------------------------------------------------
// Server HTTP: mỗi kết nối, khi nhận request thì trả "HTTP/1.1 200" + body
// ngẫu nhiên, rồi đóng. Request lạ (fuzz) nhận 400.
class HttpServerApp : public Application
{
  public:
    static TypeId GetTypeId()
    {
        static TypeId tid =
            TypeId("HttpServerApp").SetParent<Application>().AddConstructor<HttpServerApp>();
        return tid;
    }

    void Setup(uint16_t port, uint32_t bodyMin, uint32_t bodyMax)
    {
        m_port = port;
        m_bodyMin = bodyMin;
        m_bodyMax = bodyMax;
        m_size = CreateObject<UniformRandomVariable>();
    }

  private:
    void StartApplication() override
    {
        m_listen = Socket::CreateSocket(GetNode(), TcpSocketFactory::GetTypeId());
        m_listen->Bind(InetSocketAddress(Ipv4Address::GetAny(), m_port));
        m_listen->Listen();
        m_listen->SetAcceptCallback(MakeNullCallback<bool, Ptr<Socket>, const Address&>(),
                                    MakeCallback(&HttpServerApp::Accept, this));
    }

    void StopApplication() override
    {
        if (m_listen)
        {
            m_listen->Close();
        }
    }

    void Accept(Ptr<Socket> s, const Address&)
    {
        s->SetRecvCallback(MakeCallback(&HttpServerApp::Read, this));
    }

    void Read(Ptr<Socket> s)
    {
        Ptr<Packet> p;
        std::string head;
        while ((p = s->Recv()))
        {
            if (p->GetSize() == 0)
            {
                break;
            }
            if (head.empty())
            {
                head = FirstBytes(p, 8);
            }
        }
        if (head.empty() || m_answered.count(s))
        {
            return;
        }
        m_answered.insert(s);
        bool ok = head.rfind("GET ", 0) == 0 || head.rfind("POST ", 0) == 0;
        uint32_t body = ok ? m_size->GetInteger(m_bodyMin, m_bodyMax) : 120;
        std::string status = ok ? "200 OK" : "400 Bad Request";
        std::string reply = "HTTP/1.1 " + status + "\r\nServer: testbed\r\nContent-Type: text/html\r\n" +
                            "Content-Length: " + std::to_string(body) + "\r\nConnection: close\r\n\r\n" +
                            std::string(body, 'a');
        s->Send(TextPacket(reply));
        Simulator::Schedule(MilliSeconds(50), &HttpServerApp::CloseSock, this, s);
    }

    void CloseSock(Ptr<Socket> s)
    {
        s->Close();
        m_answered.erase(s);
    }

    uint16_t m_port{80};
    uint32_t m_bodyMin{500};
    uint32_t m_bodyMax{20000};
    Ptr<UniformRandomVariable> m_size;
    Ptr<Socket> m_listen;
    std::set<Ptr<Socket>> m_answered;
};

// ---------------------------------------------------------------------------
// Server FTP control: chào 220, trả lời từng lệnh theo 4 ký tự đầu.
class FtpServerApp : public Application
{
  public:
    static TypeId GetTypeId()
    {
        static TypeId tid =
            TypeId("FtpServerApp").SetParent<Application>().AddConstructor<FtpServerApp>();
        return tid;
    }

  private:
    void StartApplication() override
    {
        m_listen = Socket::CreateSocket(GetNode(), TcpSocketFactory::GetTypeId());
        m_listen->Bind(InetSocketAddress(Ipv4Address::GetAny(), 21));
        m_listen->Listen();
        m_listen->SetAcceptCallback(MakeNullCallback<bool, Ptr<Socket>, const Address&>(),
                                    MakeCallback(&FtpServerApp::Accept, this));
    }

    void StopApplication() override
    {
        if (m_listen)
        {
            m_listen->Close();
        }
    }

    void Accept(Ptr<Socket> s, const Address&)
    {
        s->SetRecvCallback(MakeCallback(&FtpServerApp::Read, this));
        s->Send(TextPacket("220 testbed FTP ready\r\n"));
    }

    void Read(Ptr<Socket> s)
    {
        Ptr<Packet> p;
        while ((p = s->Recv()))
        {
            if (p->GetSize() == 0)
            {
                break;
            }
            std::string cmd = FirstBytes(p, 4);
            std::string reply = "200 OK\r\n";
            if (cmd == "USER")
            {
                reply = "331 Password required\r\n";
            }
            else if (cmd == "PASS")
            {
                reply = "230 Login successful\r\n";
            }
            else if (cmd == "PWD\r" || cmd == "PWD ")
            {
                reply = "257 \"/\" is current directory\r\n";
            }
            else if (cmd == "QUIT")
            {
                s->Send(TextPacket("221 Goodbye\r\n"));
                Simulator::Schedule(MilliSeconds(20), &FtpServerApp::CloseSock, this, s);
                continue;
            }
            s->Send(TextPacket(reply));
        }
    }

    void CloseSock(Ptr<Socket> s)
    {
        s->Close();
    }

    Ptr<Socket> m_listen;
};

// ---------------------------------------------------------------------------
// Server DNS: trả lời mỗi truy vấn UDP bằng một response cùng ID.
class DnsServerApp : public Application
{
  public:
    static TypeId GetTypeId()
    {
        static TypeId tid =
            TypeId("DnsServerApp").SetParent<Application>().AddConstructor<DnsServerApp>();
        return tid;
    }

  private:
    void StartApplication() override
    {
        m_socket = Socket::CreateSocket(GetNode(), UdpSocketFactory::GetTypeId());
        m_socket->Bind(InetSocketAddress(Ipv4Address::GetAny(), 53));
        m_socket->SetRecvCallback(MakeCallback(&DnsServerApp::Read, this));
    }

    void StopApplication() override
    {
        if (m_socket)
        {
            m_socket->Close();
        }
    }

    void Read(Ptr<Socket> s)
    {
        Ptr<Packet> p;
        Address from;
        while ((p = s->RecvFrom(from)))
        {
            uint32_t len = p->GetSize();
            if (len < 12)
            {
                continue;
            }
            std::vector<uint8_t> r(len);
            p->CopyData(r.data(), len);
            // Response: giữ ID + câu hỏi, flags 0x8180, ancount 1, một bản ghi A.
            r[2] = 0x81;
            r[3] = 0x80;
            r[6] = 0x00;
            r[7] = 0x01;
            const uint8_t answer[] = {0xc0, 0x0c, 0x00, 0x01, 0x00, 0x01, 0x00, 0x00,
                                      0x00, 0x3c, 0x00, 0x04, 10,   77,   1,    1};
            r.insert(r.end(), answer, answer + sizeof(answer));
            s->SendTo(Create<Packet>(r.data(), r.size()), 0, from);
        }
    }

    Ptr<Socket> m_socket;
};

// ---------------------------------------------------------------------------
// Client kết nối ngắn: mỗi lần mở kết nối TCP mới, gửi thông điệp (HTTP request,
// chuỗi lệnh FTP hoặc request fuzz), đọc trả lời, rồi đóng.
class ShortTcpClientApp : public Application
{
  public:
    enum Kind
    {
        WEB = 0,
        FTP = 1,
        FUZZ = 2
    };

    static TypeId GetTypeId()
    {
        static TypeId tid = TypeId("ShortTcpClientApp")
                                .SetParent<Application>()
                                .AddConstructor<ShortTcpClientApp>();
        return tid;
    }

    void Setup(Ipv4Address dst, uint16_t port, Kind kind, double meanGap, double closeAfter)
    {
        m_dst = dst;
        m_port = port;
        m_kind = kind;
        m_closeAfter = closeAfter;
        m_gap = CreateObject<ExponentialRandomVariable>();
        m_gap->SetAttribute("Mean", DoubleValue(meanGap));
        m_pick = CreateObject<UniformRandomVariable>();
    }

  private:
    void StartApplication() override
    {
        NS_ABORT_MSG_UNLESS(InTestbed(m_dst), "Guard: dich ngoai subnet testbed");
        m_running = true;
        Fire();
    }

    void StopApplication() override
    {
        m_running = false;
        if (m_timer.IsPending())
        {
            Simulator::Cancel(m_timer);
        }
    }

    std::string RandomToken(uint32_t lo, uint32_t hi)
    {
        static const std::string alphabet =
            "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789/%._-";
        uint32_t n = m_pick->GetInteger(lo, hi);
        std::string out;
        for (uint32_t i = 0; i < n; ++i)
        {
            out += alphabet[m_pick->GetInteger(0, alphabet.size() - 1)];
        }
        return out;
    }

    std::vector<std::string> Messages()
    {
        std::vector<std::string> msgs;
        if (m_kind == WEB)
        {
            static const char* pages[] = {"/", "/index.html", "/news", "/img/logo.png",
                                          "/api/items", "/login"};
            std::string path = pages[m_pick->GetInteger(0, 5)];
            bool post = m_pick->GetValue(0.0, 1.0) < 0.15;
            if (post)
            {
                std::string body = "user=alice&item=" + std::to_string(m_pick->GetInteger(1, 999));
                msgs.push_back("POST " + path + " HTTP/1.1\r\nHost: web.testbed\r\nUser-Agent: tb/1.0\r\n" +
                               "Content-Type: application/x-www-form-urlencoded\r\nContent-Length: " +
                               std::to_string(body.size()) + "\r\nConnection: close\r\n\r\n" + body);
            }
            else
            {
                msgs.push_back("GET " + path +
                               " HTTP/1.1\r\nHost: web.testbed\r\nUser-Agent: tb/1.0\r\n"
                               "Accept: */*\r\nConnection: close\r\n\r\n");
            }
        }
        else if (m_kind == FTP)
        {
            msgs.push_back("USER alice\r\n");
            msgs.push_back("PASS testbed\r\n");
            msgs.push_back("PWD\r\n");
            msgs.push_back("TYPE I\r\n");
            msgs.push_back("QUIT\r\n");
        }
        else
        {
            static const char* methods[] = {"GET", "POST", "PUT", "FUZZ", "HEAD", "OPTIONS",
                                            "XxX", "DELETE"};
            std::string method = methods[m_pick->GetInteger(0, 7)];
            std::string req = method + " /" + RandomToken(1, 60) + " HTTP/1.1\r\nHost: victim\r\n";
            uint32_t extra = m_pick->GetInteger(0, 8);
            for (uint32_t i = 0; i < extra; ++i)
            {
                req += "X-" + RandomToken(3, 10) + ": " + RandomToken(1, 200) + "\r\n";
            }
            std::string body = (method == "POST" || method == "PUT" || method == "FUZZ")
                                   ? RandomToken(0, 500)
                                   : std::string();
            req += "Content-Length: " + std::to_string(body.size()) + "\r\nConnection: close\r\n\r\n" + body;
            msgs.push_back(req);
        }
        return msgs;
    }

    void Fire()
    {
        if (!m_running)
        {
            return;
        }
        Ptr<Socket> s = Socket::CreateSocket(GetNode(), TcpSocketFactory::GetTypeId());
        s->Bind();
        s->SetConnectCallback(MakeCallback(&ShortTcpClientApp::Connected, this),
                              MakeCallback(&ShortTcpClientApp::Failed, this));
        s->SetRecvCallback(MakeCallback(&ShortTcpClientApp::Drain, this));
        s->Connect(InetSocketAddress(m_dst, m_port));
        Simulator::Schedule(Seconds(m_closeAfter), &ShortTcpClientApp::CloseSock, this, s);
        m_timer = Simulator::Schedule(Seconds(m_gap->GetValue()), &ShortTcpClientApp::Fire, this);
    }

    void Connected(Ptr<Socket> s)
    {
        std::vector<std::string> msgs = Messages();
        for (size_t i = 0; i < msgs.size(); ++i)
        {
            // Lệnh FTP cách nhau 30 ms (đợi lời chào 220 trước) để server trả lời từng lệnh.
            uint32_t slot = static_cast<uint32_t>(i) + (m_kind == FTP ? 1 : 0);
            Simulator::Schedule(MilliSeconds(30 * slot), &ShortTcpClientApp::SendText, this, s,
                                msgs[i]);
        }
    }

    void SendText(Ptr<Socket> s, std::string text)
    {
        s->Send(TextPacket(text));
    }

    void Failed(Ptr<Socket>)
    {
    }

    void Drain(Ptr<Socket> s)
    {
        Ptr<Packet> p;
        while ((p = s->Recv()))
        {
            if (p->GetSize() == 0)
            {
                break;
            }
        }
    }

    void CloseSock(Ptr<Socket> s)
    {
        s->Close();
    }

    Ipv4Address m_dst;
    uint16_t m_port{80};
    Kind m_kind{WEB};
    double m_closeAfter{1.0};
    bool m_running{false};
    Ptr<ExponentialRandomVariable> m_gap;
    Ptr<UniformRandomVariable> m_pick;
    EventId m_timer;
};

// ---------------------------------------------------------------------------
// Client DNS: mỗi truy vấn dùng socket UDP mới (cổng nguồn mới).
class DnsClientApp : public Application
{
  public:
    static TypeId GetTypeId()
    {
        static TypeId tid =
            TypeId("DnsClientApp").SetParent<Application>().AddConstructor<DnsClientApp>();
        return tid;
    }

    void Setup(Ipv4Address server, double meanGap)
    {
        m_server = server;
        m_gap = CreateObject<ExponentialRandomVariable>();
        m_gap->SetAttribute("Mean", DoubleValue(meanGap));
        m_pick = CreateObject<UniformRandomVariable>();
    }

  private:
    void StartApplication() override
    {
        NS_ABORT_MSG_UNLESS(InTestbed(m_server), "Guard: dich ngoai subnet testbed");
        m_running = true;
        Fire();
    }

    void StopApplication() override
    {
        m_running = false;
        if (m_timer.IsPending())
        {
            Simulator::Cancel(m_timer);
        }
    }

    void Fire()
    {
        if (!m_running)
        {
            return;
        }
        static const char* names[] = {"www", "mail", "api", "cdn", "intranet", "files"};
        std::string label = names[m_pick->GetInteger(0, 5)];
        uint16_t id = static_cast<uint16_t>(m_pick->GetInteger(1, 65535));
        std::vector<uint8_t> q = {static_cast<uint8_t>(id >> 8), static_cast<uint8_t>(id & 0xff),
                                  0x01, 0x00, 0x00, 0x01, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00};
        q.push_back(static_cast<uint8_t>(label.size()));
        q.insert(q.end(), label.begin(), label.end());
        const std::string dom = "testbed";
        q.push_back(static_cast<uint8_t>(dom.size()));
        q.insert(q.end(), dom.begin(), dom.end());
        const uint8_t tail[] = {0x00, 0x00, 0x01, 0x00, 0x01};
        q.insert(q.end(), tail, tail + sizeof(tail));

        Ptr<Socket> s = Socket::CreateSocket(GetNode(), UdpSocketFactory::GetTypeId());
        s->Bind();
        s->Connect(InetSocketAddress(m_server, 53));
        s->SetRecvCallback(MakeCallback(&DnsClientApp::Drain, this));
        s->Send(Create<Packet>(q.data(), q.size()));
        Simulator::Schedule(Seconds(1.0), &DnsClientApp::CloseSock, this, s);
        m_timer = Simulator::Schedule(Seconds(m_gap->GetValue()), &DnsClientApp::Fire, this);
    }

    void Drain(Ptr<Socket> s)
    {
        Ptr<Packet> p;
        while ((p = s->Recv()))
        {
            if (p->GetSize() == 0)
            {
                break;
            }
        }
    }

    void CloseSock(Ptr<Socket> s)
    {
        s->Close();
    }

    Ipv4Address m_server;
    bool m_running{false};
    Ptr<ExponentialRandomVariable> m_gap;
    Ptr<UniformRandomVariable> m_pick;
    EventId m_timer;
};

// ---------------------------------------------------------------------------
// Quét cổng: lần lượt connect tới các cổng của victim, đóng sớm.
class PortScanApp : public Application
{
  public:
    static TypeId GetTypeId()
    {
        static TypeId tid =
            TypeId("PortScanApp").SetParent<Application>().AddConstructor<PortScanApp>();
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
        socket->Connect(InetSocketAddress(m_victim, static_cast<uint16_t>(m_current)));
        Simulator::Schedule(Seconds(0.05), &PortScanApp::CloseSock, this, socket);
        m_current++;
        ScheduleNext();
    }

    void CloseSock(Ptr<Socket> s)
    {
        s->Close();
    }

    Ipv4Address m_victim;
    uint16_t m_firstPort{1};
    uint16_t m_lastPort{1024};
    uint32_t m_current{1};
    double m_gap{0.01};
    EventId m_timer;
};

// ---------------------------------------------------------------------------
// SYN-flood kiểu connect-storm: rất nhiều kết nối TCP ngắn tới một cổng.
// Không dùng raw socket (mode B không cần quyền).
class SynFloodApp : public Application
{
  public:
    static TypeId GetTypeId()
    {
        static TypeId tid =
            TypeId("SynFloodApp").SetParent<Application>().AddConstructor<SynFloodApp>();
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
        Simulator::Schedule(Seconds(0.02), &SynFloodApp::CloseSock, this, socket);
        m_sent++;
        m_timer = Simulator::Schedule(Seconds(m_interval), &SynFloodApp::Fire, this);
    }

    void CloseSock(Ptr<Socket> s)
    {
        s->Close();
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
    uint32_t csmaDelayUs = 100;

    CommandLine cmd(__FILE__);
    cmd.AddValue("clients", "So client nen", nClients);
    cmd.AddValue("attackers", "So may tan cong", nAttackers);
    cmd.AddValue("duration", "Thoi luong mo phong (giay)", duration);
    cmd.AddValue("seed", "Seed RNG", seed);
    cmd.AddValue("pcap", "Tien to file pcap xuat", pcapPrefix);
    cmd.AddValue("csmaDelayUs", "Delay lan truyen kenh CSMA (micro giay)", csmaDelayUs);
    cmd.Parse(argc, argv);

    RngSeedManager::SetSeed(seed);
    RngSeedManager::SetRun(1);

    uint32_t nNodes = 2 + nClients + nAttackers;
    NodeContainer nodes;
    nodes.Create(nNodes);

    // Delay CSMA: trong ns-3 kênh CSMA bận cả thời gian truyền lẫn thời gian lan
    // truyền của mỗi gói. Bản đầu dùng 2 ms nên kênh chỉ chịu khoảng 500 gói/s, nhỏ
    // hơn tải tấn công: kênh bão hòa, synack của flow nền tăng từ 2 ms lên 0,3-1,1 s
    // và gói đến trễ hàng chục giây làm dur dài giả. 100 us (tham số mạng LAN, không
    // đổi lịch hay tốc độ tấn công) giữ kênh dưới bão hòa. Protocol
    // attack-testbed-fidelity.v1, S4. Có thể đổi bằng --csmaDelayUs.
    CsmaHelper csma;
    csma.SetChannelAttribute("DataRate", StringValue("100Mbps"));
    csma.SetChannelAttribute("Delay", TimeValue(MicroSeconds(csmaDelayUs)));
    NetDeviceContainer devices = csma.Install(nodes);

    InternetStackHelper stack;
    stack.Install(nodes);

    Ipv4AddressHelper address;
    address.SetBase("10.77.1.0", "255.255.255.0");
    Ipv4InterfaceContainer interfaces = address.Assign(devices);

    Ipv4Address serverAddr = interfaces.GetAddress(0);
    Ipv4Address victimAddr = interfaces.GetAddress(1);

    // Server nền (node 0) và victim (node 1).
    Ptr<HttpServerApp> web = CreateObject<HttpServerApp>();
    web->Setup(80, 500, 20000);
    nodes.Get(0)->AddApplication(web);
    Ptr<FtpServerApp> ftp = CreateObject<FtpServerApp>();
    nodes.Get(0)->AddApplication(ftp);
    Ptr<DnsServerApp> dns = CreateObject<DnsServerApp>();
    nodes.Get(0)->AddApplication(dns);
    Ptr<HttpServerApp> victimWeb = CreateObject<HttpServerApp>();
    victimWeb->Setup(80, 300, 8000);
    nodes.Get(1)->AddApplication(victimWeb);
    std::vector<Ptr<Application>> servers{web, ftp, dns, victimWeb};
    for (auto& app : servers)
    {
        app->SetStartTime(Seconds(0.0));
        app->SetStopTime(Seconds(duration));
    }

    // Traffic nền: kết nối ngắn web (cả tới victim, để victim có traffic bình thường),
    // truy vấn DNS, phiên FTP control.
    for (uint32_t i = 0; i < nClients; ++i)
    {
        Ptr<Node> client = nodes.Get(2 + i);

        Ptr<ShortTcpClientApp> w = CreateObject<ShortTcpClientApp>();
        w->Setup(serverAddr, 80, ShortTcpClientApp::WEB, 0.6, 1.0);
        client->AddApplication(w);
        w->SetStartTime(Seconds(1.0 + i * 0.3));
        w->SetStopTime(Seconds(duration - 2.0));

        Ptr<ShortTcpClientApp> wv = CreateObject<ShortTcpClientApp>();
        wv->Setup(victimAddr, 80, ShortTcpClientApp::WEB, 3.0, 1.0);
        client->AddApplication(wv);
        wv->SetStartTime(Seconds(2.0 + i * 0.4));
        wv->SetStopTime(Seconds(duration - 2.0));

        Ptr<DnsClientApp> d = CreateObject<DnsClientApp>();
        d->Setup(serverAddr, 1.0);
        client->AddApplication(d);
        d->SetStartTime(Seconds(1.0 + i * 0.2));
        d->SetStopTime(Seconds(duration - 2.0));

        Ptr<ShortTcpClientApp> f = CreateObject<ShortTcpClientApp>();
        f->Setup(serverAddr, 21, ShortTcpClientApp::FTP, 6.0, 1.0);
        client->AddApplication(f);
        f->SetStartTime(Seconds(3.0 + i * 1.0));
        f->SetStopTime(Seconds(duration - 2.0));
    }

    // Tấn công: lịch khớp scenario_rules.modeB.json (attacker i lệch 5 s).
    for (uint32_t i = 0; i < nAttackers; ++i)
    {
        Ptr<Node> attacker = nodes.Get(2 + nClients + i);
        double offset = i * 5.0;

        Ptr<PortScanApp> scan = CreateObject<PortScanApp>();
        scan->Setup(victimAddr, 1, 1024, 0.01);
        attacker->AddApplication(scan);
        scan->SetStartTime(Seconds(10.0 + offset));
        scan->SetStopTime(Seconds(39.0 + offset));

        Ptr<SynFloodApp> flood = CreateObject<SynFloodApp>();
        flood->Setup(victimAddr, 80, 0.005, 2000);
        attacker->AddApplication(flood);
        flood->SetStartTime(Seconds(40.0 + offset));
        flood->SetStopTime(Seconds(69.0 + offset));

        Ptr<ShortTcpClientApp> fuzz = CreateObject<ShortTcpClientApp>();
        fuzz->Setup(victimAddr, 80, ShortTcpClientApp::FUZZ, 0.1, 0.5);
        attacker->AddApplication(fuzz);
        fuzz->SetStartTime(Seconds(70.0 + offset));
        fuzz->SetStopTime(Seconds(duration - 2.0));
    }

    // CSMA là bus chung: pcap promiscuous ở victim thấy toàn bộ LAN.
    csma.EnablePcap(pcapPrefix, devices.Get(1), true);

    Simulator::Stop(Seconds(duration + 1.0));
    Simulator::Run();
    Simulator::Destroy();
    return 0;
}
