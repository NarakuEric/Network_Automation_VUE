import json

from app_network_automation.models import DevicePort, Subnet, IPRecord, OidTemplate
from app_network_automation.views.common import _guess_device_category
from app_network_automation.views.oids import is_valid_oid


def test_device_category_never_returns_terminal():
    assert _guess_device_category({}) == 'switch'
    assert _guess_device_category({'vendor': 'unknown', 'model': 'mystery'}) == 'switch'
    assert _guess_device_category({'model': 'Cisco Catalyst 2960'}) == 'switch'
    assert _guess_device_category({'model': 'Huawei USG6525E'}) == 'firewall'
    valid = {c[0] for c in __import__('app_network_automation.models', fromlist=['Device']).Device.DEVICE_CATEGORIES}
    for info in [{}, {'vendor': 'foo'}, {'hostname': 'mystery-box'}]:
        assert _guess_device_category(info) in valid


def test_oid_format_validation():
    assert is_valid_oid('1.3.6.1.2.1.1.1.0')
    assert is_valid_oid('.1.3.6.1')
    assert not is_valid_oid('1.3.6.1.2.1.1.1.bad')
    assert not is_valid_oid('3.99.1')
    assert not is_valid_oid('1.3.6.1; reload')


def test_subnet_membership_validation(client):
    s = Subnet.objects.create(cidr='10.88.1.0/24', name='test')
    out = client.post('/api/ips/add/', json.dumps({'subnet_id': s.id, 'ip': '10.88.2.5'}),
                      content_type='application/json')
    assert out.status_code == 400
    assert '不在网段' in out.json()['error']

    batch = client.post('/api/ips/batch_add/', json.dumps({
        'subnet_id': s.id, 'start_ip': '10.88.1.1', 'end_ip': '10.88.2.1',
    }), content_type='application/json')
    assert batch.status_code == 400

    imported = client.post('/api/ips/import/', json.dumps({
        'subnet_id': s.id, 'content': 'ip,status\n10.88.1.10,used\n10.88.2.10,used\n',
    }), content_type='application/json')
    data = imported.json()
    assert data['created'] == 1
    assert len(data['errors']) == 1
    assert IPRecord.objects.filter(ip='10.88.1.10').exists()

    oid_bad = client.post('/api/oids/add/', json.dumps({'name': 'bad', 'oid': '1.3.6.x'}),
                          content_type='application/json')
    assert oid_bad.status_code == 400
    assert not OidTemplate.objects.filter(name='bad').exists()


def test_port_status_validation(client):
    from app_network_automation.models import Device
    d = Device.objects.create(name='port-dev', ip_address='10.88.3.1')
    bad = client.post('/api/ports/add/', json.dumps({
        'device_id': d.id, 'name': 'GE0/0/1', 'status': 'bogus',
    }), content_type='application/json')
    assert bad.status_code == 400
    assert not DevicePort.objects.filter(device=d, name='GE0/0/1').exists()


def test_config_danger_confirm_required(client):
    from app_network_automation.models import Device
    from app_network_automation.utils import _CONFIG_SESSIONS, _SESSION_LOCK
    d = Device.objects.create(name='cfg-dev', ip_address='10.88.4.1')
    sid = 'test-session'
    with _SESSION_LOCK:
        _CONFIG_SESSIONS[sid] = {'conn': None, 'device_id': d.id, 'device_type': 'huawei', 'created': 0}
    try:
        r = client.post('/api/config/exec/', json.dumps({'session_id': sid, 'command': 'reload'}),
                        content_type='application/json')
        assert r.status_code == 400
        assert r.json().get('code') == 'danger_confirm_required'
    finally:
        with _SESSION_LOCK:
            _CONFIG_SESSIONS.pop(sid, None)


def test_ip_scan_only_registers_ips_in_selected_subnet(client, monkeypatch):
    """B3 回归：扫描结果中不属于所选网段的存活 IP 不应被登记到该网段。"""
    from app_network_automation.views import devices as devices_view
    from app_network_automation.models import IPRecord

    s = Subnet.objects.create(cidr='10.88.9.0/24', name='scan-subnet')
    # api_ip_scan 内部从 devices 模块导入 _check_port，直接替换该函数
    monkeypatch.setattr(devices_view, '_check_port',
                        lambda ip, port, timeout=1.0: (ip, True))
    r = client.post('/api/ips/scan/', json.dumps({
        'targets': '10.88.9.5,10.88.10.5',
        'port': 22, 'concurrency': 2, 'timeout': 0.2,
        'subnet_id': s.id,
    }), content_type='application/json')
    assert r.status_code == 200
    data = r.json()
    assert data['ok'] and data['found'] == 2
    assert IPRecord.objects.filter(ip='10.88.9.5', subnet=s).exists()
    assert not IPRecord.objects.filter(ip='10.88.10.5').exists()


def test_subnet_update_safe_text_no_500(client):
    """B9 回归：JSON 字段为非字符串类型时不应抛 500。"""
    s = Subnet.objects.create(cidr='10.88.11.0/24', name='safe-text')
    r = client.post(f'/api/subnets/{s.id}/update/', json.dumps({
        'name': 12345, 'vlan': {'bad': True}, 'description': ['x'],
    }), content_type='application/json')
    assert r.status_code == 200
    s.refresh_from_db()
    assert s.name == '12345'
    assert s.vlan == ''
    assert s.description == ''
