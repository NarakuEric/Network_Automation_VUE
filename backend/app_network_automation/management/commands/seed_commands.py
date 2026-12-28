from django.core.management.base import BaseCommand
from app_network_automation.models import CommandTemplate


DEFAULT_COMMANDS = [
    # ===== 系统 =====
    ('查看版本',           '',        'display version',                         'system'),
    ('查看版本',           'cisco',   'show version',                            'system'),
    ('查看版本',           'juniper', 'show version',                            'system'),
    ('查看版本',           'linux',   'uname -a',                                'system'),
    ('查看运行时间',       'huawei',  'display version | include uptime',        'system'),
    ('查看运行时间',       'cisco',   'show version | include uptime',           'system'),
    ('查看设备信息',       'huawei',  'display device',                          'system'),
    ('查看设备信息',       'cisco',   'show inventory',                          'system'),

    # ===== 路由 =====
    ('查看路由表',         'huawei',  'display ip routing-table',                'routing'),
    ('查看路由表',         'cisco',   'show ip route',                           'routing'),
    ('查看路由表',         'h3c',     'display ip routing-table',                'routing'),
    ('查看路由表',         'juniper', 'show route',                              'routing'),
    ('查看OSPF邻居',       'huawei',  'display ospf peer brief',                 'routing'),
    ('查看OSPF邻居',       'cisco',   'show ip ospf neighbor',                   'routing'),
    ('查看BGP邻居',        'huawei',  'display bgp peer',                        'routing'),
    ('查看BGP邻居',        'cisco',   'show ip bgp summary',                     'routing'),

    # ===== 接口 =====
    ('查看接口状态',       'huawei',  'display interface brief',                 'interface'),
    ('查看接口状态',       'cisco',   'show ip interface brief',                 'interface'),
    ('查看接口状态',       'h3c',     'display interface brief',                 'interface'),
    ('查看接口状态',       'juniper', 'show interfaces terse',                   'interface'),
    ('查看接口详情',       'huawei',  'display interface',                       'interface'),
    ('查看接口详情',       'cisco',   'show interfaces',                         'interface'),
    ('查看接口IP',         'huawei',  'display ip interface brief',              'interface'),
    ('查看接口IP',         'cisco',   'show ip interface brief',                 'interface'),

    # ===== ARP / MAC =====
    ('查看ARP表',          'huawei',  'display arp',                             'arp'),
    ('查看ARP表',          'cisco',   'show arp',                                'arp'),
    ('查看ARP表',          'h3c',     'display arp all',                         'arp'),
    ('查看MAC地址表',      'huawei',  'display mac-address',                     'mac'),
    ('查看MAC地址表',      'cisco',   'show mac address-table',                  'mac'),
    ('查看MAC地址表',      'h3c',     'display mac-address',                     'mac'),

    # ===== 邻居 / 拓扑 =====
    ('查看LLDP邻居',       'huawei',  'display lldp neighbor brief',             'lldp'),
    ('查看LLDP邻居',       'cisco',   'show lldp neighbors',                     'lldp'),
    ('查看LLDP邻居',       'h3c',     'display lldp neighbor-information list',  'lldp'),
    ('查看LLDP邻居',       'juniper', 'show lldp neighbors',                     'lldp'),

    # ===== 链路聚合 =====
    ('查看链路聚合',       'huawei',  'display eth-trunk',                       'lag'),
    ('查看链路聚合',       'cisco',   'show etherchannel summary',               'lag'),
    ('查看链路聚合',       'h3c',     'display link-aggregation verbose',        'lag'),
    ('查看链路聚合',       'juniper', 'show lacp interfaces',                    'lag'),

    # ===== VLAN =====
    ('查看VLAN',           'huawei',  'display vlan',                            'vlan'),
    ('查看VLAN',           'cisco',   'show vlan brief',                         'vlan'),
    ('查看VLAN',           'h3c',     'display vlan',                            'vlan'),

    # ===== 配置 =====
    ('查看当前配置',       'huawei',  'display current-configuration',           'config'),
    ('查看当前配置',       'cisco',   'show running-config',                     'config'),
    ('查看当前配置',       'h3c',     'display current-configuration',           'config'),
    ('查看当前配置',       'juniper', 'show configuration | display set',        'config'),

    # ===== 日志 =====
    ('查看日志',           'huawei',  'display logbuffer',                       'log'),
    ('查看日志',           'cisco',   'show logging',                            'log'),
    ('查看日志',           'h3c',     'display logbuffer',                       'log'),

    # ===== Linux =====
    ('查看磁盘',           'linux',   'df -h',                                   'system'),
    ('查看内存',           'linux',   'free -m',                                 'system'),
    ('查看进程',           'linux',   'ps aux',                                  'system'),
    ('查看网络接口',       'linux',   'ip addr',                                 'interface'),
    ('查看路由表',         'linux',   'ip route',                                'routing'),
]


class Command(BaseCommand):
    help = '预置默认命令模板（可重复执行，不会重复插入）'

    def add_arguments(self, parser):
        parser.add_argument(
            '--clear',
            action='store_true',
            help='先清空所有命令模板，再重新灌入',
        )

    def handle(self, *args, **options):
        if options['clear']:
            count = CommandTemplate.objects.count()
            CommandTemplate.objects.all().delete()
            self.stdout.write(self.style.WARNING(f'已清空 {count} 条命令'))

        created = 0
        existed = 0
        for name, vendor, cmd, cat in DEFAULT_COMMANDS:
            obj, is_new = CommandTemplate.objects.get_or_create(
                name=name,
                vendor=vendor,
                command=cmd,
                defaults={'category': cat, 'enabled': True},
            )
            if is_new:
                created += 1
            else:
                existed += 1

        total = CommandTemplate.objects.count()
        self.stdout.write(self.style.SUCCESS(
            f'✅ 预置完成：新增 {created} 条，跳过 {existed} 条，当前共 {total} 条'
        ))