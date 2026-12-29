from datetime import timedelta

from django.utils import timezone

from app_network_automation.models import Device, _fmt_dt
from app_network_automation.views.common import _compute_device_status


def test_fmt_dt_uses_localtime():
    utc = timezone.now()
    local = timezone.localtime(utc)
    assert _fmt_dt(utc) == local.strftime('%Y-%m-%d %H:%M:%S')
    assert _fmt_dt(None) == ''


def test_device_status_and_monitor_list_share_local_time(client):
    now = timezone.now()
    d = Device.objects.create(
        name='tz-switch', ip_address='10.99.1.1',
        monitor_updated=now, cpu_usage=10, mem_usage=20,
    )
    status, updated = _compute_device_status(d)
    assert status == 'online'
    assert updated == _fmt_dt(now)

    mon = client.get('/api/monitor/').json()
    row = next(x for x in mon['devices'] if x['id'] == d.id)
    assert row['updated_at'] == _fmt_dt(now)

    from app_network_automation.views.monitor import _fmt_dt as monitor_fmt
    assert row['updated_at'] == monitor_fmt(now)


def test_alarm_threshold_inclusive_and_offline_included(client):
    now = timezone.now()
    online_alarm = Device.objects.create(
        name='boundary-cpu', ip_address='10.99.1.2',
        monitor_updated=now, cpu_usage=80,
    )
    offline = Device.objects.create(
        name='offline-dev', ip_address='10.99.1.3',
        monitor_updated=now - timedelta(seconds=300),
    )
    summary = client.get('/api/dashboard/monitor_summary/').json()
    ids = {a['id'] for a in summary['alarms']}
    assert online_alarm.id in ids
    assert offline.id in ids
    assert any('离线' in ''.join(a['reasons']) for a in summary['alarms'] if a['id'] == offline.id)
