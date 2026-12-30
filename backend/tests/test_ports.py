"""端口采集数据归一化回归测试（Juniper 状态 / ifIndex / FQDN 对端名）。"""
from types import SimpleNamespace

from app_network_automation.utils import (
    _JUNIPER_IFINDEX_CACHE,
    _normalize_lldp_items,
    _parse_juniper_ifindex_map,
    _parse_juniper_intf_rates,
    resolve_lldp_remote_port,
)
from app_network_automation.views.ports import _match_peer_device

JUNIPER_STATS = """\
Physical interface: ge-0/0/1, Enabled, Physical link is Up
  Interface index: 151, SNMP ifIndex: 528
  Link-level type: Ethernet, MTU: 1514, Speed: 1000mbps
  Input rate     : 176 bps (0 pps)
  Output rate    : 8360 bps (5 pps)

  Logical interface ge-0/0/1.0 (Index 343) (SNMP ifIndex 548)

Physical interface: ge-0/0/2, Enabled, Physical link is Down
  Interface index: 152, SNMP ifIndex: 529
  Link-level type: Ethernet, MTU: 1514, Speed: 1000mbps

Physical interface: ge-0/0/3, Disabled, Physical link is Down
  Interface index: 153, SNMP ifIndex: 530
  Link-level type: Ethernet, MTU: 1514, Speed: 1000mbps
"""


def test_juniper_intf_status_and_speed():
    rates = _parse_juniper_intf_rates(JUNIPER_STATS)
    assert rates['ge-0/0/1']['status'] == 'up'
    assert rates['ge-0/0/1']['speed'] == '1G'
    assert rates['ge-0/0/2']['status'] == 'down'
    assert rates['ge-0/0/3']['status'] == 'admin_down'


def test_juniper_ifindex_resolution():
    mapping = _parse_juniper_ifindex_map(JUNIPER_STATS)
    assert mapping['528'] == 'ge-0/0/1'
    assert mapping['529'] == 'ge-0/0/2'
    peer = SimpleNamespace(ip_address='192.168.221.10', netmiko_type='juniper_junos')
    _JUNIPER_IFINDEX_CACHE[peer.ip_address] = mapping
    try:
        assert resolve_lldp_remote_port(peer, '528') == 'ge-0/0/1'
        assert resolve_lldp_remote_port(peer, '529') == 'ge-0/0/2'
        assert resolve_lldp_remote_port(peer, '999') == '999'
        assert resolve_lldp_remote_port(peer, 'Gi0/3') == 'Gi0/3'
        cisco = SimpleNamespace(ip_address='192.168.221.12', netmiko_type='cisco_ios')
        assert resolve_lldp_remote_port(cisco, '529') == '529'
    finally:
        _JUNIPER_IFINDEX_CACHE.pop(peer.ip_address, None)


def test_peer_fqdn_normalized_to_managed_name():
    from app_network_automation.models import Device

    dev = Device.objects.create(
        name='Cisco_Vios_R1', ip_address='192.168.221.12',
        username='admin', password_enc='', port=22,
    )
    for raw in ('Cisco_Vios_R1.cisco.com', 'Cisco_Vios_R1.cisco.', 'Cisco_Vios_R1'):
        matched, display = _match_peer_device(raw)
        assert matched and matched.id == dev.id
        assert display == 'Cisco_Vios_R1'
    unknown, display = _match_peer_device('Unmanaged_Switch.example.com')
    assert unknown is None
    assert display == 'Unmanaged_Switch.example.com'


def test_lldp_items_resolve_ifindex_at_source():
    from app_network_automation.models import Device

    juniper = Device.objects.create(
        name='Juniper_Vmx_R1', ip_address='192.168.221.10',
        username='admin', password_enc='', port=22,
        netmiko_type='juniper_junos',
    )
    _JUNIPER_IFINDEX_CACHE[juniper.ip_address] = {'528': 'ge-0/0/1'}
    try:
        items = _normalize_lldp_items([
            {'local_port': 'Gi0/3', 'neighbor_name': 'Juniper_Vmx_R1.cisco.com',
             'neighbor_port': '528'},
            {'local_port': 'Gi0/1', 'neighbor_name': 'Huawei_AR6700_R1',
             'neighbor_port': 'GE0/0/0'},
        ])
        assert items[0]['neighbor_port'] == 'ge-0/0/1'
        assert items[1]['neighbor_port'] == 'GE0/0/0'
    finally:
        _JUNIPER_IFINDEX_CACHE.pop(juniper.ip_address, None)
