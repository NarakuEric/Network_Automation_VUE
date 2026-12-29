"""本机密钥生成、持久化与旧版硬编码密钥迁移。

密钥文件保存在 userData（桌面壳）或项目 local-data（开发模式），
不随安装包分发，也不进入 Git 仓库。首次安装生成后即固定，
覆盖升级不会丢失，因此已加密的设备密码仍可解密。
"""
import json
import os
import secrets
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

# 1.3.27 及更早版本源码中的固定密钥，仅用于一次性迁移已存在的设备密码
LEGACY_ENCRYPTION_KEY = b'lOKObQklzbAnBTHX32vxRZ2ETAkoIT3JzFQjJILYU6Q='


def resolve_data_dir(base_dir):
    """确定密钥、媒体与本地数据的持久化目录。"""
    for var in ('NAOP_DATA_DIR', 'NAOP_USER_DATA'):
        val = os.environ.get(var)
        if val:
            p = Path(val).expanduser()
            p.mkdir(parents=True, exist_ok=True)
            return p
    db_path = os.environ.get('NAOP_DB_PATH')
    if db_path:
        p = Path(db_path).expanduser().parent
        p.mkdir(parents=True, exist_ok=True)
        return p
    p = Path(base_dir) / 'local-data'
    p.mkdir(parents=True, exist_ok=True)
    return p


def load_or_create_keys(base_dir):
    """返回 (django_secret_key, fernet_key, key_path, created)。"""
    data_dir = resolve_data_dir(base_dir)
    key_path = data_dir / 'secrets.json'
    if key_path.exists():
        try:
            data = json.loads(key_path.read_text(encoding='utf-8'))
            enc = str(data.get('encryption_key') or '').encode('ascii')
            secret = str(data.get('secret_key') or '')
            Fernet(enc)
            if secret:
                return secret, enc, key_path, False
        except Exception:
            # 密钥文件损坏时不再回退到硬编码密钥，直接生成新密钥，
            # 并保留损坏文件为 secrets.json.bad 供排查。
            try:
                key_path.replace(data_dir / 'secrets.json.bad')
            except OSError:
                pass

    enc = Fernet.generate_key()
    secret = 'django-naop-' + secrets.token_urlsafe(48)
    tmp = key_path.with_name('secrets.json.tmp')
    tmp.write_text(
        json.dumps({'version': 1, 'encryption_key': enc.decode('ascii'), 'secret_key': secret}, indent=2) + '\n',
        encoding='utf-8',
    )
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    os.replace(tmp, key_path)
    return secret, enc, key_path, True


def migrate_legacy_passwords():
    """把旧版硬编码密钥加密的设备密码一次性迁移到本机密钥。"""
    from django.conf import settings
    from app_network_automation.models import Device

    marker = Path(settings.NAOP_DATA_DIR) / '.legacy-key-migrated'
    if marker.exists():
        return 0

    old_fernet = Fernet(LEGACY_ENCRYPTION_KEY)
    new_fernet = Fernet(settings.ENCRYPTION_KEY)
    count = 0
    for device in Device.objects.exclude(password_enc=''):
        try:
            plain = old_fernet.decrypt(device.password_enc.encode('ascii')).decode('utf-8')
        except (InvalidToken, ValueError, UnicodeDecodeError):
            continue
        device.password_enc = new_fernet.encrypt(plain.encode('utf-8')).decode('ascii')
        device.save(update_fields=['password_enc'])
        count += 1

    marker.write_text('ok\n', encoding='utf-8')
    return count
