import json
import os

from cryptography.fernet import Fernet
from django.conf import settings
from django.test import Client

from app_network_automation.models import Device
from app_network_automation.utils import is_dangerous_command, is_readonly_command
from network_automation.keys import LEGACY_ENCRYPTION_KEY, migrate_legacy_passwords


def test_keys_are_machine_generated_and_persisted():
    assert settings.ENCRYPTION_KEY != LEGACY_ENCRYPTION_KEY
    assert 'django-insecure-' not in settings.SECRET_KEY
    key_file = os.path.join(settings.NAOP_DATA_DIR, 'secrets.json')
    assert os.path.exists(key_file)
    with open(key_file, encoding='utf-8') as f:
        data = json.load(f)
    assert data['encryption_key'] == settings.ENCRYPTION_KEY.decode('ascii')
    assert data['secret_key'] == settings.SECRET_KEY


def test_legacy_password_migration():
    plain = 'OldLegacyPassword!123'
    enc = Fernet(LEGACY_ENCRYPTION_KEY).encrypt(plain.encode()).decode()
    d = Device.objects.create(name='legacy-sw', ip_address='10.99.0.1', password_enc=enc)
    # 迁移标记可能已由其它测试写入，直接删除以触发一次迁移
    marker = os.path.join(settings.NAOP_DATA_DIR, '.legacy-key-migrated')
    if os.path.exists(marker):
        os.remove(marker)
    assert migrate_legacy_passwords() >= 1
    d.refresh_from_db()
    assert d.password == plain
    assert d.password_enc != enc


def test_token_and_origin_enforcement():
    c = Client(HTTP_HOST='127.0.0.1:18765')
    assert c.get('/api/health/').status_code == 200
    assert c.get('/api/devices/').status_code == 401
    assert c.get('/api/devices/', HTTP_X_NAOP_TOKEN='wrong').status_code == 401
    assert c.get('/api/devices/', HTTP_X_NAOP_TOKEN=os.environ['NAOP_API_TOKEN']).status_code == 200
    # DNS rebinding / 跨站来源
    assert c.get('/api/devices/', HTTP_X_NAOP_TOKEN=os.environ['NAOP_API_TOKEN'],
                 HTTP_ORIGIN='https://evil.example').status_code == 403
    assert c.get('/api/devices/', HTTP_HOST='evil.example',
                 HTTP_X_NAOP_TOKEN=os.environ['NAOP_API_TOKEN']).status_code == 403
    # 预检请求只需校验来源
    pre = c.options('/api/config/exec/', HTTP_ORIGIN='naop://app')
    assert pre.status_code == 200
    assert pre.headers['Access-Control-Allow-Headers'].find('X-NAOP-Token') >= 0


def test_debug_and_media_static_disabled():
    assert settings.DEBUG is False
    from django.urls import resolve
    from django.urls.exceptions import Resolver404
    try:
        resolve('/media/backups/anything.txt')
        raise AssertionError('/media/ 不应挂载静态路由')
    except Resolver404:
        pass


def test_make_ssh_client_hostkey_policy_paramiko4():
    """Paramiko 4.x HostKeys.add 需要 (hostname, keytype, key)，防止 TOFU 写入时报 TypeError。"""
    from app_network_automation.utils import _TrustOnFirstUsePolicy, make_ssh_client
    from paramiko.hostkeys import HostKeys
    from pathlib import Path
    import tempfile

    class FakeKey:
        def get_name(self):
            return 'ssh-ed25519'

        def get_fingerprint(self):
            return b'\x01' * 16

        def get_base64(self):
            return 'AAAAC3NzaC1lZDI1NTE5AAAAIA=='

    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / 'known_hosts'
        policy = _TrustOnFirstUsePolicy(HostKeys(), path)
        policy.missing_host_key(None, '192.0.2.1', FakeKey())
        assert path.exists()
        assert '192.0.2.1 ssh-ed25519' in path.read_text(encoding='utf-8')
    client = make_ssh_client()
    assert client is not None
    client.close()


def test_dangerous_and_readonly_command_classification():
    assert is_dangerous_command('reload')
    assert is_dangerous_command('write erase')
    assert is_dangerous_command('undo save')
    assert not is_dangerous_command('display current-configuration')
    assert not is_dangerous_command('no shutdown')
    assert is_readonly_command('display ip interface brief')
    assert is_readonly_command('show version')
    assert not is_readonly_command('reload')
    assert not is_readonly_command('show version; reload')


def test_cors_headers_on_preflight_and_denied_responses(client):
    """2.0.1 回归：预检与拒绝响应也必须带 ACAO，否则浏览器报 Network Error 而非明确错误。"""
    pre = client.options('/api/devices/', HTTP_ORIGIN='naop://app')
    assert pre.status_code == 200
    assert pre.headers.get('Access-Control-Allow-Origin') == 'naop://app'

    c = Client(HTTP_HOST='127.0.0.1:18765', HTTP_ORIGIN='naop://app')
    deny = c.get('/api/devices/', HTTP_X_NAOP_TOKEN='wrong')
    assert deny.status_code == 401
    assert deny.headers.get('Access-Control-Allow-Origin') == 'naop://app'
