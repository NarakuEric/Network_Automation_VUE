import json

GET_ENDPOINTS = [
    '/api/devices/',
    '/api/devices/status/',
    '/api/monitor/',
    '/api/dashboard/monitor_summary/',
    '/api/dashboard/stats/',
    '/api/report/inspection/',
    '/api/commands/',
    '/api/events/',
    '/api/ports/',
    '/api/subnets/',
    '/api/ips/',
    '/api/ips/logs/',
    '/api/oids/',
    '/api/lldp/topology/',
]


def test_get_endpoints_smoke(client):
    for path in GET_ENDPOINTS:
        resp = client.get(path)
        assert resp.status_code == 200, f'{path}: {resp.status_code} {resp.content[:100]}'
        assert resp.json().get('ok') is True, path


def test_sse_requires_get(client):
    resp = client.post('/api/devices/status/stream/')
    assert resp.status_code == 405


def test_collect_exec_rejects_non_readonly_command(client):
    from app_network_automation.models import CommandTemplate, CollectEvent, Device
    d = Device.objects.create(name='collect-dev', ip_address='10.77.0.1')
    cmd = CommandTemplate.objects.create(name='reload-cmd', command='reload')
    event = CollectEvent.objects.create(name='unsafe-event')
    event.commands.add(cmd)
    resp = client.post('/api/collect/exec/', json.dumps({
        'device_id': d.id, 'event_id': event.id,
    }), content_type='application/json')
    assert resp.status_code == 400
    assert '只读' in resp.json()['error']


def test_device_detail_topology_card_fields(client):
    from app_network_automation.models import Device, DevicePort, BackupRecord
    d = Device.objects.create(name='card-dev', ip_address='10.77.0.2')
    peer = Device.objects.create(name='card-peer', ip_address='10.77.0.3')
    DevicePort.objects.create(
        device=d, name='Ge0/0/1', status='up', peer_device=peer, peer_port='Gi0/1',
        port_type='聚合成员', description='属于 ae0（2 口聚合）',
        extra={'inUtil': 35, 'outUtil': 42},
    )
    BackupRecord.objects.create(device=d, backup_type='config', filename='a.cfg', filepath='')
    resp = client.get(f'/api/devices/{d.id}/detail/')
    assert resp.status_code == 200
    data = resp.json()
    assert data['summary']['portUp'] == 1
    assert data['summary']['linkCount'] == 1
    assert data['summary']['lagCount'] == 1
    assert data['summary']['lagMemberCount'] == 1
    assert data['ports'][0]['inUtil'] == 35
    assert data['ports'][0]['outUtil'] == 42
    assert data['ports'][0]['isAggregated'] is True
    assert data['ports'][0]['lagGroup'] == 'ae0'
    assert data['collectedAt']
    assert data['backup']['backupCount'] == 1
    assert data['backup']['lastBackupAt']
