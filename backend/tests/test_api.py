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
