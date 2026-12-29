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
