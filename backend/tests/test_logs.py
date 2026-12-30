"""日志中心回归测试：脱敏、审计查询、运行日志、导出、清空与保留策略。"""
import json

from app_network_automation.audit import (
    command_summary,
    log_operation,
    prune_operation_logs,
    sanitize_text,
)
from app_network_automation.models import OperationLog


def test_sanitize_text_redacts_secrets():
    raw = 'login admin password=Huawei@123 token: abcDEF123456 secret=xyz'
    out = sanitize_text(raw)
    assert 'Huawei@123' not in out
    assert 'abcDEF123456' not in out
    assert 'xyz' not in out
    assert '***' in out


def test_command_summary_never_leaks_arguments():
    assert command_summary('show running-config | include password secret') == 'show …(+5 参数)'
    assert command_summary('reload') == 'reload'
    assert command_summary('') == ''


def test_audit_api_and_redaction(client):
    log_operation('device', 'device_add', device_name='R1', device_ip='192.168.1.1',
                  detail='password=TopSecret123 添加成功')
    log_operation('terminal', 'terminal_connect', result='failure', level='WARNING',
                  device_name='R1', detail='SSH 认证失败')

    r = client.get('/api/logs/')
    assert r.status_code == 200
    data = r.json()
    assert data['ok'] and data['total'] >= 2
    assert all('TopSecret123' not in x['detail'] for x in data['logs'])

    r = client.get('/api/logs/?level=WARNING&q=认证')
    assert r.status_code == 200
    assert r.json()['total'] == 1
    assert r.json()['logs'][0]['result'] == 'failure'


def test_run_log_export_and_frontend_report(client):
    r = client.get('/api/logs/?source=file')
    assert r.status_code == 200
    assert r.json()['source'] == 'file'
    assert isinstance(r.json()['logs'], list)

    r = client.post('/api/logs/frontend/',
                    json.dumps({'level': 'ERROR', 'message': 'password=abc 前端异常', 'url': '/api/devices/'}),
                    content_type='application/json')
    assert r.status_code == 200
    assert OperationLog.objects.filter(category='frontend').exists()
    assert 'abc' not in OperationLog.objects.filter(category='frontend').first().detail

    r = client.get('/api/logs/export/')
    assert r.status_code == 200
    assert 'text/csv' in r['Content-Type']
    assert '时间' in r.content.decode('utf-8-sig')


def test_clear_and_prune(client):
    log_operation('system', 'test_event', detail='hello')
    r = client.post('/api/logs/clear/', json.dumps({'source': 'audit'}), content_type='application/json')
    assert r.status_code == 200
    assert r.json()['ok']
    assert not OperationLog.objects.filter(action='test_event').exists()

    for _ in range(8):
        log_operation('system', 'prune_event')
    assert prune_operation_logs(max_days=30, max_rows=5) >= 3
    assert OperationLog.objects.count() <= 5
