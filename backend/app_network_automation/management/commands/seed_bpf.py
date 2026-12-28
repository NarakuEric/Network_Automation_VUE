from django.core.management.base import BaseCommand
from app_network_automation.models import BpfFilterTemplate, BpfScene


class Command(BaseCommand):
    help = '把内置的 BPF 模板/案例数据初始化到数据库'

    def handle(self, *args, **kwargs):
        self._seed_templates()
        self._seed_scenes()

    # ======================================================================
    # 一、BPF 过滤器模板
    # ======================================================================
    def _seed_templates(self):
        if BpfFilterTemplate.objects.exists():
            self.stdout.write('模板已存在数据，跳过')
            return

        # 格式：(分组, 分组说明, 名称, 表达式, 描述, 组内排序)
        templates = [

            # ============================================================
            # 基础协议
            # ============================================================
            ('基础协议', '最常用的协议过滤，新手从这里开始',
             'IP 全部', 'ip', '抓取所有 IPv4 报文', 1),
            ('基础协议', '最常用的协议过滤，新手从这里开始',
             'TCP 全部', 'tcp', '抓取所有 TCP 报文', 2),
            ('基础协议', '最常用的协议过滤，新手从这里开始',
             'UDP 全部', 'udp', '抓取所有 UDP 报文', 3),
            ('基础协议', '最常用的协议过滤，新手从这里开始',
             'ICMP 全部', 'icmp', 'Ping/Tracert 等 ICMP 报文', 4),
            ('基础协议', '最常用的协议过滤，新手从这里开始',
             'Ping 双向', 'icmp[0] == 8 or icmp[0] == 0', 'Ping 请求 + 响应', 5),
            ('基础协议', '最常用的协议过滤，新手从这里开始',
             'ARP 全部', 'arp', 'ARP 地址解析协议', 6),
            ('基础协议', '最常用的协议过滤，新手从这里开始',
             'ARP 请求', 'arp[6:2] == 1', 'Who-has（谁拥有该 IP）', 7),
            ('基础协议', '最常用的协议过滤，新手从这里开始',
             'ARP 响应', 'arp[6:2] == 2', 'Is-at（该 IP 的 MAC）', 8),
            ('基础协议', '最常用的协议过滤，新手从这里开始',
             '免费 ARP', 'arp and src host 0.0.0.0', 'Gratuitous ARP，IP 冲突检测', 9),
            ('基础协议', '最常用的协议过滤，新手从这里开始',
             'IPv6 全部', 'ip6', '抓取所有 IPv6 报文', 10),
            ('基础协议', '最常用的协议过滤，新手从这里开始',
             'ICMPv6 全部', 'icmp6', 'IPv6 的 ICMP 报文', 11),

            # ============================================================
            # 路由协议
            # ============================================================
            ('路由协议', 'OSPF、BGP、EIGRP、RIP、IS-IS 等路由协议',
             'OSPF 全部', 'ip proto 89', 'OSPF 路由协议所有报文', 1),
            ('路由协议', 'OSPF、BGP、EIGRP、RIP、IS-IS 等路由协议',
             'OSPF Hello', 'ip proto 89 and ip[((ip[0]&0xf)<<2)+1] == 1', '邻居发现与保活', 2),
            ('路由协议', 'OSPF、BGP、EIGRP、RIP、IS-IS 等路由协议',
             'OSPF DBD', 'ip proto 89 and ip[((ip[0]&0xf)<<2)+1] == 2', '数据库描述交换', 3),
            ('路由协议', 'OSPF、BGP、EIGRP、RIP、IS-IS 等路由协议',
             'OSPF LSR', 'ip proto 89 and ip[((ip[0]&0xf)<<2)+1] == 3', '链路状态请求', 4),
            ('路由协议', 'OSPF、BGP、EIGRP、RIP、IS-IS 等路由协议',
             'OSPF LSU', 'ip proto 89 and ip[((ip[0]&0xf)<<2)+1] == 4', '链路状态更新', 5),
            ('路由协议', 'OSPF、BGP、EIGRP、RIP、IS-IS 等路由协议',
             'OSPF LSAck', 'ip proto 89 and ip[((ip[0]&0xf)<<2)+1] == 5', '链路状态确认', 6),
            ('路由协议', 'OSPF、BGP、EIGRP、RIP、IS-IS 等路由协议',
             'OSPF 组播', 'ip host 224.0.0.5 or ip host 224.0.0.6', 'OSPF 组播地址', 7),
            ('路由协议', 'OSPF、BGP、EIGRP、RIP、IS-IS 等路由协议',
             'OSPFv3 组播', 'ip6 host ff02::5 or ip6 host ff02::6', 'OSPFv3 组播地址', 8),
            ('路由协议', 'OSPF、BGP、EIGRP、RIP、IS-IS 等路由协议',
             'BGP 全部', 'tcp port 179', 'BGP 路由协议所有报文', 9),
            ('路由协议', 'OSPF、BGP、EIGRP、RIP、IS-IS 等路由协议',
             'BGP Open', 'tcp port 179 and tcp[((tcp[12]&0xf0)>>2)+18] == 1', 'BGP 邻居建立握手', 10),
            ('路由协议', 'OSPF、BGP、EIGRP、RIP、IS-IS 等路由协议',
             'BGP Update', 'tcp port 179 and tcp[((tcp[12]&0xf0)>>2)+18] == 2', 'BGP 路由更新', 11),
            ('路由协议', 'OSPF、BGP、EIGRP、RIP、IS-IS 等路由协议',
             'BGP Notification', 'tcp port 179 and tcp[((tcp[12]&0xf0)>>2)+18] == 3', 'BGP 邻居异常断开', 12),
            ('路由协议', 'OSPF、BGP、EIGRP、RIP、IS-IS 等路由协议',
             'BGP Keepalive', 'tcp port 179 and tcp[((tcp[12]&0xf0)>>2)+18] == 4', 'BGP 心跳保活', 13),
            ('路由协议', 'OSPF、BGP、EIGRP、RIP、IS-IS 等路由协议',
             'EIGRP 全部', 'ip proto 88', 'EIGRP 路由协议全部报文', 14),
            ('路由协议', 'OSPF、BGP、EIGRP、RIP、IS-IS 等路由协议',
             'EIGRP Update', 'ip proto 88 and ip[((ip[0]&0xf)<<2)+1] == 1', 'EIGRP 路由更新', 15),
            ('路由协议', 'OSPF、BGP、EIGRP、RIP、IS-IS 等路由协议',
             'EIGRP Hello', 'ip proto 88 and ip[((ip[0]&0xf)<<2)+1] == 5', 'EIGRP 邻居发现', 16),
            ('路由协议', 'OSPF、BGP、EIGRP、RIP、IS-IS 等路由协议',
             'RIP', 'udp port 520', 'RIP 路由协议报文', 17),
            ('路由协议', 'OSPF、BGP、EIGRP、RIP、IS-IS 等路由协议',
             'RIPng', 'udp port 521', 'RIPng 路由协议报文', 18),
            ('路由协议', 'OSPF、BGP、EIGRP、RIP、IS-IS 等路由协议',
             'IS-IS', 'isis', 'IS-IS 路由协议', 19),
            ('路由协议', 'OSPF、BGP、EIGRP、RIP、IS-IS 等路由协议',
             'VRRP', 'ip proto 112', '虚拟路由冗余协议', 20),
            ('路由协议', 'OSPF、BGP、EIGRP、RIP、IS-IS 等路由协议',
             'HSRP', 'udp port 1985', '热备份路由协议', 21),
            ('路由协议', 'OSPF、BGP、EIGRP、RIP、IS-IS 等路由协议',
             'GLBP', 'udp port 3222', '网关负载均衡协议', 22),

            # ============================================================
            # 交换协议 / 二层
            # ============================================================
            ('交换协议', 'STP、LLDP、VLAN、LACP 等二层协议',
             'STP BPDU', 'ether dst 01:80:c2:00:00:00', 'STP/RSTP/MSTP 通用 BPDU', 1),
            ('交换协议', 'STP、LLDP、VLAN、LACP 等二层协议',
             'STP Config', 'ether dst 01:80:c2:00:00:00 and ether[20] == 0x00', '配置 BPDU（选根桥）', 2),
            ('交换协议', 'STP、LLDP、VLAN、LACP 等二层协议',
             'STP TCN', 'ether dst 01:80:c2:00:00:00 and ether[20] == 0x80', '拓扑变更通知', 3),
            ('交换协议', 'STP、LLDP、VLAN、LACP 等二层协议',
             'STP RSTP', 'ether dst 01:80:c2:00:00:00 and ether[20] == 0x02', '快速生成树', 4),
            ('交换协议', 'STP、LLDP、VLAN、LACP 等二层协议',
             'Cisco PVST+', 'ether dst 01:00:0c:cc:cc:cd', 'Cisco 私有 STP', 5),
            ('交换协议', 'STP、LLDP、VLAN、LACP 等二层协议',
             'LLDP', 'ether proto 0x88cc', '链路层发现协议', 6),
            ('交换协议', 'STP、LLDP、VLAN、LACP 等二层协议',
             'LACP', 'ether proto 0x8809', '链路聚合控制协议', 7),
            ('交换协议', 'STP、LLDP、VLAN、LACP 等二层协议',
             'CDP', 'ether host 01:00:0c:cc:cc:cc and ether[20:2] == 0x2000', 'Cisco 发现协议', 8),
            ('交换协议', 'STP、LLDP、VLAN、LACP 等二层协议',
             'VLAN 全部', 'vlan', '带 802.1Q 标签的流量', 9),
            ('交换协议', 'STP、LLDP、VLAN、LACP 等二层协议',
             'VLAN 100', 'vlan 100', '仅 VLAN 100 的流量', 10),
            ('交换协议', 'STP、LLDP、VLAN、LACP 等二层协议',
             'VLAN 100 ICMP', 'vlan 100 and icmp', 'VLAN 100 内的 ICMP', 11),
            ('交换协议', 'STP、LLDP、VLAN、LACP 等二层协议',
             'Q-in-Q', 'ether[12:2] == 0x88a8 and ether[16:2] == 0x8100', '双层 VLAN 标签', 12),
            ('交换协议', 'STP、LLDP、VLAN、LACP 等二层协议',
             'MPLS', 'mpls', 'MPLS 标签流量', 13),
            ('交换协议', 'STP、LLDP、VLAN、LACP 等二层协议',
             'PPPoE 发现', 'pppoed', 'PPPoE Discovery 阶段', 14),
            ('交换协议', 'STP、LLDP、VLAN、LACP 等二层协议',
             'PPPoE 会话', 'pppoes', 'PPPoE Session 阶段', 15),
            ('交换协议', 'STP、LLDP、VLAN、LACP 等二层协议',
             '802.1X', 'ether proto 0x888E', 'EAPOL 端口认证', 16),

            # ============================================================
            # 应用层服务
            # ============================================================
            ('应用层服务', 'HTTP、DNS、DHCP、SSH 等常用服务',
             'HTTP', 'tcp port 80', 'HTTP 明文流量', 1),
            ('应用层服务', 'HTTP、DNS、DHCP、SSH 等常用服务',
             'HTTPS', 'tcp port 443', 'HTTPS 加密流量', 2),
            ('应用层服务', 'HTTP、DNS、DHCP、SSH 等常用服务',
             'HTTP+HTTPS', 'tcp port 80 or tcp port 443', 'Web 流量汇总', 3),
            ('应用层服务', 'HTTP、DNS、DHCP、SSH 等常用服务',
             'DNS', 'udp port 53', 'DNS 域名解析', 4),
            ('应用层服务', 'HTTP、DNS、DHCP、SSH 等常用服务',
             'DHCP', 'udp port 67 or udp port 68', 'DHCP 地址分配', 5),
            ('应用层服务', 'HTTP、DNS、DHCP、SSH 等常用服务',
             'DHCP Discover', 'udp port 67 and udp[250:1] == 1', 'DHCP 客户端发现', 6),
            ('应用层服务', 'HTTP、DNS、DHCP、SSH 等常用服务',
             'DHCP Request', 'udp port 67 and udp[250:1] == 3', 'DHCP 客户端请求', 7),
            ('应用层服务', 'HTTP、DNS、DHCP、SSH 等常用服务',
             'DHCP ACK', 'udp port 68 and udp[250:1] == 5', 'DHCP 服务器确认', 8),
            ('应用层服务', 'HTTP、DNS、DHCP、SSH 等常用服务',
             'SSH', 'tcp port 22', 'SSH 远程管理', 9),
            ('应用层服务', 'HTTP、DNS、DHCP、SSH 等常用服务',
             'Telnet', 'tcp port 23', 'Telnet 明文管理', 10),
            ('应用层服务', 'HTTP、DNS、DHCP、SSH 等常用服务',
             'SNMP', 'udp port 161 or udp port 162', 'SNMP 网管', 11),
            ('应用层服务', 'HTTP、DNS、DHCP、SSH 等常用服务',
             'NTP', 'udp port 123', 'NTP 时间同步', 12),
            ('应用层服务', 'HTTP、DNS、DHCP、SSH 等常用服务',
             'TFTP', 'udp port 69', 'TFTP 文件传输', 13),
            ('应用层服务', 'HTTP、DNS、DHCP、SSH 等常用服务',
             'LDAP', 'tcp port 389 or tcp port 636', 'LDAP / LDAPS 目录服务', 14),
            ('应用层服务', 'HTTP、DNS、DHCP、SSH 等常用服务',
             'TACACS+', 'tcp port 49', 'AAA 认证服务', 15),
            ('应用层服务', 'HTTP、DNS、DHCP、SSH 等常用服务',
             'RADIUS 认证', 'udp port 1812', 'RADIUS 认证服务', 16),
            ('应用层服务', 'HTTP、DNS、DHCP、SSH 等常用服务',
             'RADIUS 计费', 'udp port 1813', 'RADIUS 计费服务', 17),
            ('应用层服务', 'HTTP、DNS、DHCP、SSH 等常用服务',
             'Syslog', 'udp port 514', '系统日志服务', 18),
            ('应用层服务', 'HTTP、DNS、DHCP、SSH 等常用服务',
             'SIP', 'udp port 5060', 'VoIP 会话建立协议', 19),

            # ============================================================
            # 隧道 / VPN
            # ============================================================
            ('隧道 / VPN', 'GRE、IPsec、VXLAN 等封装协议',
             'GRE', 'ip proto 47', 'GRE 通用路由封装', 1),
            ('隧道 / VPN', 'GRE、IPsec、VXLAN 等封装协议',
             'IPsec ESP', 'ip proto 50', 'IPsec 加密载荷', 2),
            ('隧道 / VPN', 'GRE、IPsec、VXLAN 等封装协议',
             'IPsec AH', 'ip proto 51', 'IPsec 认证头', 3),
            ('隧道 / VPN', 'GRE、IPsec、VXLAN 等封装协议',
             'IKE 协商', 'udp port 500 or udp port 4500', 'IPsec 密钥协商', 4),
            ('隧道 / VPN', 'GRE、IPsec、VXLAN 等封装协议',
             'VXLAN', 'udp port 4789', 'VXLAN 隧道流量', 5),
            ('隧道 / VPN', 'GRE、IPsec、VXLAN 等封装协议',
             'VXLAN 内层 IPv4', 'udp port 4789 and ether[62:2] == 0x0800', 'VXLAN 内层是 IPv4', 6),
            ('隧道 / VPN', 'GRE、IPsec、VXLAN 等封装协议',
             'VXLAN 内层 ICMP', 'udp port 4789 and ether[73] == 1', 'VXLAN 内层是 ICMP', 7),
            ('隧道 / VPN', 'GRE、IPsec、VXLAN 等封装协议',
             'VXLAN 内层 TCP', 'udp port 4789 and ether[73] == 6', 'VXLAN 内层是 TCP', 8),
            ('隧道 / VPN', 'GRE、IPsec、VXLAN 等封装协议',
             'L2TP', 'udp port 1701', 'L2TP 二层隧道', 9),
            ('隧道 / VPN', 'GRE、IPsec、VXLAN 等封装协议',
             'PPTP', 'tcp port 1723', 'PPTP 点对点隧道', 10),
            ('隧道 / VPN', 'GRE、IPsec、VXLAN 等封装协议',
             'BFD', 'udp port 3784 or udp port 3785', '双向转发检测', 11),
            ('隧道 / VPN', 'GRE、IPsec、VXLAN 等封装协议',
             'LISP 数据', 'udp port 4341', 'LISP 数据平面', 12),
            ('隧道 / VPN', 'GRE、IPsec、VXLAN 等封装协议',
             'LISP 控制', 'udp port 4342', 'LISP 控制平面', 13),
            ('隧道 / VPN', 'GRE、IPsec、VXLAN 等封装协议',
             'Geneve', 'udp port 6081', 'Geneve 隧道封装', 14),

            # ============================================================
            # 高级排错
            # ============================================================
            ('高级排错', 'TTL、分片、TCP 标志等诊断类过滤',
             'TCP SYN', 'tcp[tcpflags] & tcp-syn != 0 and tcp[tcpflags] & tcp-ack == 0', 'TCP 新建连接请求', 1),
            ('高级排错', 'TTL、分片、TCP 标志等诊断类过滤',
             'TCP SYN-ACK', 'tcp[tcpflags] & tcp-syn != 0 and tcp[tcpflags] & tcp-ack != 0', 'TCP 握手应答', 2),
            ('高级排错', 'TTL、分片、TCP 标志等诊断类过滤',
             'TCP RST', 'tcp[tcpflags] & tcp-rst != 0', '连接被重置', 3),
            ('高级排错', 'TTL、分片、TCP 标志等诊断类过滤',
             'TCP FIN', 'tcp[tcpflags] & tcp-fin != 0', 'TCP 关闭连接', 4),
            ('高级排错', 'TTL、分片、TCP 标志等诊断类过滤',
             'TCP 零窗口', 'tcp[14:2] == 0', '接收端零窗口（拥塞）', 5),
            ('高级排错', 'TTL、分片、TCP 标志等诊断类过滤',
             'TTL 异常', 'ip[8] < 3', '路由环路/异常', 6),
            ('高级排错', 'TTL、分片、TCP 标志等诊断类过滤',
             'TTL = 64', 'ip[8] == 64', 'Linux/macOS 默认 TTL', 7),
            ('高级排错', 'TTL、分片、TCP 标志等诊断类过滤',
             'TTL = 128', 'ip[8] == 128', 'Windows 默认 TTL', 8),
            ('高级排错', 'TTL、分片、TCP 标志等诊断类过滤',
             'IP 分片', 'ip[6:2] & 0x1fff > 0', '非首片分片包', 9),
            ('高级排错', 'TTL、分片、TCP 标志等诊断类过滤',
             'IP DF 置位', 'ip[6:2] & 0x4000 != 0', '不分片标志', 10),
            ('高级排错', 'TTL、分片、TCP 标志等诊断类过滤',
             'ICMP 超时', 'icmp[0] == 11', 'Traceroute 超时', 11),
            ('高级排错', 'TTL、分片、TCP 标志等诊断类过滤',
             'ICMP 不可达', 'icmp[0] == 3', '目标不可达', 12),
            ('高级排错', 'TTL、分片、TCP 标志等诊断类过滤',
             'MTU 问题', 'icmp[0] == 3 and icmp[1] == 4', '需要分片但 DF 已置位', 13),
            ('高级排错', 'TTL、分片、TCP 标志等诊断类过滤',
             '大包 >1000', 'greater 1000', '抓大包（业务数据）', 14),
            ('高级排错', 'TTL、分片、TCP 标志等诊断类过滤',
             '小包 <100', 'less 100', '抓小包（控制报文）', 15),
            ('高级排错', 'TTL、分片、TCP 标志等诊断类过滤',
             '排除 SSH', 'not port 22', '排除管理流量', 16),
        ]

        # 批量创建，效率更高
        objs = [
            BpfFilterTemplate(
                group=g, group_hint=h,
                label=l, expr=e, desc=d, order=o,
            )
            for g, h, l, e, d, o in templates
        ]
        BpfFilterTemplate.objects.bulk_create(objs)
        self.stdout.write(self.style.SUCCESS(
            f'已创建 {len(objs)} 条过滤器模板'
        ))

    # ======================================================================
    # 二、EVE-NG 实验案例
    # ======================================================================
    def _seed_scenes(self):
        if BpfScene.objects.exists():
            self.stdout.write('实验案例已存在数据，跳过')
            return

        scenes = [
            {
                'title': '实验 1：观察 OSPF 邻居建立全过程',
                'desc':  '从 Init 到 Full，一步一步看清 OSPF 邻居是怎么建立的。建议先启动抓包，再触发 OSPF 邻居重置。',
                'order': 1,
                'steps': [
                    {'step': '总览', 'label': '全部 OSPF 报文', 'expr': 'ip proto 89',                                   'note': '一次性抓所有 OSPF'},
                    {'step': '①',    'label': 'Hello 邻居发现', 'expr': 'ip proto 89 and ip[((ip[0]&0xf)<<2)+1] == 1',     'note': '每 10 秒一次 Hello 保活'},
                    {'step': '②',    'label': 'DBD 数据库描述', 'expr': 'ip proto 89 and ip[((ip[0]&0xf)<<2)+1] == 2',     'note': '主从选举与数据库同步'},
                    {'step': '③',    'label': 'LSR 请求',       'expr': 'ip proto 89 and ip[((ip[0]&0xf)<<2)+1] == 3',     'note': '请求缺失的 LSA'},
                    {'step': '④',    'label': 'LSU 更新',       'expr': 'ip proto 89 and ip[((ip[0]&0xf)<<2)+1] == 4',     'note': '携带完整 LSA 信息'},
                    {'step': '⑤',    'label': 'LSAck 确认',     'expr': 'ip proto 89 and ip[((ip[0]&0xf)<<2)+1] == 5',     'note': '邻居到 Full 状态'},
                ],
            },
            {
                'title': '实验 2：TCP 三次握手与四次挥手',
                'desc':  '用抓包看清 TCP 建连和断连过程，理解 SYN/ACK/FIN 的作用。',
                'order': 2,
                'steps': [
                    {'step': '总览', 'label': '所有 TCP',           'expr': 'tcp',                                                         'note': '全部 TCP 流量'},
                    {'step': '①',    'label': 'SYN 客户端请求',     'expr': 'tcp[tcpflags] & tcp-syn != 0 and tcp[tcpflags] & tcp-ack == 0', 'note': '客户端发起连接'},
                    {'step': '②',    'label': 'SYN-ACK 服务端应答', 'expr': 'tcp[tcpflags] & tcp-syn != 0 and tcp[tcpflags] & tcp-ack != 0', 'note': '服务端同意连接'},
                    {'step': '③',    'label': 'ACK 客户端确认',     'expr': 'tcp[tcpflags] & tcp-ack != 0 and tcp[tcpflags] & tcp-syn == 0', 'note': '握手完成'},
                    {'step': '④',    'label': 'FIN 关闭',           'expr': 'tcp[tcpflags] & tcp-fin != 0',                                'note': '任一方发起关闭'},
                    {'step': '⑤',    'label': 'RST 重置',           'expr': 'tcp[tcpflags] & tcp-rst != 0',                                'note': '异常断开'},
                ],
            },
            {
                'title': '实验 3：ARP 地址解析',
                'desc':  '观察主机如何通过 ARP 找到对端 MAC 地址，理解广播请求与单播应答。',
                'order': 3,
                'steps': [
                    {'step': '总览', 'label': '全部 ARP', 'expr': 'arp',                       'note': '所有 ARP 报文'},
                    {'step': '①',    'label': 'ARP 请求', 'expr': 'arp[6:2] == 1',             'note': '广播：谁是 192.168.1.1？'},
                    {'step': '②',    'label': 'ARP 响应', 'expr': 'arp[6:2] == 2',             'note': '单播：我就是，MAC 是 xx'},
                    {'step': '*',    'label': '免费 ARP', 'expr': 'arp and src host 0.0.0.0', 'note': 'IP 冲突检测'},
                ],
            },
            {
                'title': '实验 4：DHCP 地址获取四步曲',
                'desc':  '看清 DHCP 客户端如何从 Discover 到 ACK 拿到 IP 地址。',
                'order': 4,
                'steps': [
                    {'step': '总览', 'label': '全部 DHCP',     'expr': 'udp port 67 or udp port 68',     'note': '所有 DHCP 报文'},
                    {'step': '①',    'label': 'Discover 发现', 'expr': 'udp port 67 and udp[250:1] == 1', 'note': '客户端广播找服务器'},
                    {'step': '②',    'label': 'Offer 提供',    'expr': 'udp port 68 and udp[250:1] == 2', 'note': '服务器提供 IP'},
                    {'step': '③',    'label': 'Request 请求',  'expr': 'udp port 67 and udp[250:1] == 3', 'note': '客户端确认使用'},
                    {'step': '④',    'label': 'ACK 确认',      'expr': 'udp port 68 and udp[250:1] == 5', 'note': '服务器最终确认'},
                ],
            },
            {
                'title': '实验 5：BGP 邻居建立与路由交换',
                'desc':  '跟踪 BGP 从 TCP 179 握手到路由更新的全过程。',
                'order': 5,
                'steps': [
                    {'step': '总览', 'label': '全部 BGP',        'expr': 'tcp port 179',                                  'note': '所有 BGP 报文'},
                    {'step': '①',    'label': 'OPEN 握手',       'expr': 'tcp port 179 and tcp[((tcp[12]&0xf0)>>2)+18] == 1', 'note': '邻居参数协商'},
                    {'step': '②',    'label': 'KEEPALIVE 保活',  'expr': 'tcp port 179 and tcp[((tcp[12]&0xf0)>>2)+18] == 4', 'note': '每 60 秒一次心跳'},
                    {'step': '③',    'label': 'UPDATE 路由更新', 'expr': 'tcp port 179 and tcp[((tcp[12]&0xf0)>>2)+18] == 2', 'note': '携带路由前缀'},
                    {'step': '*',    'label': 'NOTIFICATION',    'expr': 'tcp port 179 and tcp[((tcp[12]&0xf0)>>2)+18] == 3', 'note': '邻居异常断开'},
                ],
            },
            {
                'title': '实验 6：STP 生成树选举',
                'desc':  '观察根桥选举和拓扑变更通知（TCN），理解 STP 收敛过程。',
                'order': 6,
                'steps': [
                    {'step': '总览', 'label': '全部 BPDU',   'expr': 'ether dst 01:80:c2:00:00:00',                       'note': '所有 STP BPDU'},
                    {'step': '①',    'label': 'Config BPDU', 'expr': 'ether dst 01:80:c2:00:00:00 and ether[20] == 0x00', 'note': '选根桥'},
                    {'step': '②',    'label': 'TCN BPDU',    'expr': 'ether dst 01:80:c2:00:00:00 and ether[20] == 0x80', 'note': '拓扑变更'},
                    {'step': '③',    'label': 'RSTP BPDU',   'expr': 'ether dst 01:80:c2:00:00:00 and ether[20] == 0x02', 'note': '快速生成树'},
                ],
            },
            {
                'title': '实验 7：VXLAN 隧道封装分析',
                'desc':  '看清 VXLAN 内外层报文的封装关系，理解 Overlay 网络。',
                'order': 7,
                'steps': [
                    {'step': '总览', 'label': '全部 VXLAN',  'expr': 'udp port 4789',                           'note': '所有 VXLAN 流量'},
                    {'step': '①',    'label': '外层隧道头',  'expr': 'udp port 4789',                           'note': '外层 UDP 4789'},
                    {'step': '②',    'label': '内层 IPv4',   'expr': 'udp port 4789 and ether[62:2] == 0x0800', 'note': '内层是 IPv4'},
                    {'step': '③',    'label': '内层 ICMP',   'expr': 'udp port 4789 and ether[73] == 1',        'note': '内层是 ICMP'},
                    {'step': '④',    'label': '内层 TCP',    'expr': 'udp port 4789 and ether[73] == 6',        'note': '内层是 TCP'},
                ],
            },
            {
                'title': '实验 8：Ping 排障三板斧',
                'desc':  '遇到 Ping 不通时，按步骤排查每一段。',
                'order': 8,
                'steps': [
                    {'step': '①', 'label': 'Ping 请求', 'expr': 'icmp[0] == 8',                 'note': '客户端发出 Echo Request'},
                    {'step': '②', 'label': 'Ping 响应', 'expr': 'icmp[0] == 0',                 'note': '服务端回复 Echo Reply'},
                    {'step': '③', 'label': 'Ping 双向', 'expr': 'icmp[0] == 8 or icmp[0] == 0', 'note': '完整的 Ping 交互'},
                    {'step': '*', 'label': '不可达',    'expr': 'icmp[0] == 3',                 'note': '目标不可达'},
                    {'step': '*', 'label': 'TTL 超时',  'expr': 'icmp[0] == 11',                'note': '路由环路或超时'},
                ],
            },
        ]

        objs = [
            BpfScene(
                title=s['title'],
                desc=s['desc'],
                steps=s['steps'],
                order=s['order'],
            )
            for s in scenes
        ]
        BpfScene.objects.bulk_create(objs)
        self.stdout.write(self.style.SUCCESS(
            f'已创建 {len(objs)} 个实验案例'
        ))