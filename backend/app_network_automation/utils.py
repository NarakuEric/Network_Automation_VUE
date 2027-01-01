import contextlib
import logging
import platform
import re
import socket
import subprocess
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path

import paramiko
from cryptography.exceptions import InvalidSignature as _InvalidSignature
from cryptography.hazmat.primitives import hashes as _hashes
from cryptography.hazmat.primitives.asymmetric import padding as _padding
from netmiko import SSHDetect
from netmiko.exceptions import (
    NetmikoAuthenticationException,
    NetmikoTimeoutException,
)
from paramiko.rsakey import RSAKey

logger = logging.getLogger(__name__)

# 现代算法优先；老旧算法仅置末尾以兼容存量网络设备，不再作为首选
_key_info = getattr(paramiko.Transport, '_key_info', {})
if 'ssh-rsa' not in _key_info:
    _key_info['ssh-rsa'] = RSAKey

# Paramiko 4.x 只注册了 curve25519-sha256@libssh.org，缺少 RFC 8731 标准名
# curve25519-sha256（华为 VRP / EVE-NG 设备常只提供标准名），建立别名避免 KeyError
_kex_info = getattr(paramiko.Transport, '_kex_info', {})
if 'curve25519-sha256' not in _kex_info and 'curve25519-sha256@libssh.org' in _kex_info:
    _kex_info['curve25519-sha256'] = _kex_info['curve25519-sha256@libssh.org']

# 只保留当前 Paramiko 实际支持的算法，防止首选列表 advertise 不存在的算法导致协商 KeyError
def _supported(preferred, registry):
    return tuple(name for name in preferred if name in registry)


paramiko.Transport._preferred_keys = _supported((
    'ssh-ed25519',
    'ecdsa-sha2-nistp256', 'ecdsa-sha2-nistp384', 'ecdsa-sha2-nistp521',
    'rsa-sha2-512', 'rsa-sha2-256',
    'ssh-rsa',
), _key_info)

paramiko.Transport._preferred_kex = _supported((
    'curve25519-sha256', 'curve25519-sha256@libssh.org',
    'ecdh-sha2-nistp256', 'ecdh-sha2-nistp384', 'ecdh-sha2-nistp521',
    'diffie-hellman-group16-sha512', 'diffie-hellman-group14-sha256',
    'diffie-hellman-group-exchange-sha256',
    'diffie-hellman-group14-sha1',
    'diffie-hellman-group-exchange-sha1',
    'diffie-hellman-group1-sha1',
), _kex_info)

_cipher_info = getattr(paramiko.Transport, '_cipher_info', {})
paramiko.Transport._preferred_ciphers = _supported((
    'aes256-ctr', 'aes192-ctr', 'aes128-ctr',
    'aes256-cbc', 'aes192-cbc', 'aes128-cbc', '3des-cbc',
), _cipher_info)

_mac_info = getattr(paramiko.Transport, '_mac_info', {})
paramiko.Transport._preferred_macs = _supported((
    'hmac-sha2-512', 'hmac-sha2-256', 'hmac-sha1', 'hmac-md5',
), _mac_info)

# 老旧设备降级顺序：优先 DH group14 SHA1 / group-exchange SHA256，再回退现代算法
_LEGACY_PREFERRED_KEX = (
    'diffie-hellman-group14-sha1',
    'diffie-hellman-group-exchange-sha256',
    'diffie-hellman-group14-sha256',
) + tuple(k for k in paramiko.Transport._preferred_kex if k not in (
    'diffie-hellman-group14-sha1', 'diffie-hellman-group-exchange-sha256',
    'diffie-hellman-group14-sha256',
))

# 每个线程独立的 KEX 偏好覆盖：不修改 paramiko 全局类属性，并发连接互不影响
_SSH_KEX_OVERRIDE = threading.local()
_ORIG_TRANSPORT_INIT = paramiko.Transport.__init__


def _transport_init_with_kex_override(self, *args, **kwargs):
    _ORIG_TRANSPORT_INIT(self, *args, **kwargs)
    override = getattr(_SSH_KEX_OVERRIDE, 'preferred_kex', None)
    if override:
        self._preferred_kex = override


paramiko.Transport.__init__ = _transport_init_with_kex_override


@contextlib.contextmanager
def _legacy_ssh_algorithms():
    """仅在当前线程新建的连接上使用兼容旧设备的 KEX 顺序，避免影响并发连接的全局算法表。"""
    previous = getattr(_SSH_KEX_OVERRIDE, 'preferred_kex', None)
    _SSH_KEX_OVERRIDE.preferred_kex = _LEGACY_PREFERRED_KEX
    try:
        yield
    finally:
        _SSH_KEX_OVERRIDE.preferred_kex = previous


def _patched_rsa_verify_ssh_sig(self, data, msg):
    """按声明的签名算法严格校验 RSA 签名，禁止 SHA-1 降级伪装。"""
    try:
        sig_alg = msg.get_text()
        sig = msg.get_binary()
    except Exception:
        return False
    key_obj = getattr(self, 'key', None)
    if key_obj is None:
        return False
    hash_alg = {
        'rsa-sha2-256': _hashes.SHA256(),
        'rsa-sha2-512': _hashes.SHA512(),
        'ssh-rsa': _hashes.SHA1(),
    }.get(sig_alg)
    if hash_alg is None:
        return False
    try:
        key_obj.verify(sig, data, _padding.PKCS1v15(), hash_alg)
        return True
    except (_InvalidSignature, ValueError, TypeError):
        return False


RSAKey.verify_ssh_sig = _patched_rsa_verify_ssh_sig


def known_hosts_path():
    """主机密钥指纹库，与数据库/密钥同在 userData 下持久化。"""
    from django.conf import settings
    return Path(getattr(settings, 'NAOP_DATA_DIR', '.')) / 'known_hosts'


class _TrustOnFirstUsePolicy(paramiko.MissingHostKeyPolicy):
    """首次连接记录主机指纹，后续指纹变化则拒绝，抵抗中间人攻击。"""

    def __init__(self, host_keys, path):
        self.host_keys = host_keys
        self.path = path

    def missing_host_key(self, client, hostname, key):
        # Paramiko 4.x 起 HostKeys.add 需要 (hostname, keytype, key)
        self.host_keys.add(hostname, key.get_name(), key)
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.host_keys.save(str(self.path))
        except OSError as e:
            logger.warning('保存 known_hosts 失败: %s', e)
        logger.info('已记录新主机密钥指纹 %s: %s', hostname, key.get_fingerprint().hex())


def make_ssh_client():
    """创建带主机密钥校验的 SSH 客户端（首次信任、变更拒绝）。"""
    path = known_hosts_path()
    host_keys = paramiko.HostKeys()
    try:
        if path.exists():
            host_keys.load(str(path))
    except Exception as e:
        logger.warning('读取 known_hosts 失败: %s', e)
    client = paramiko.SSHClient()
    client.load_host_keys(str(path)) if path.exists() else None
    client.set_missing_host_key_policy(_TrustOnFirstUsePolicy(host_keys, path))
    return client


VENDOR_MAP = {
    'cisco_ios': 'Cisco',
    'cisco_xe': 'Cisco',
    'cisco_xr': 'Cisco',
    'cisco_nxos': 'Cisco',

    'huawei': 'Huawei',
    'huawei_vrp8': 'Huawei',
    'huawei_vrpv8': 'Huawei',
    'huawei_vrp': 'Huawei',

    'juniper_junos': 'Juniper',

    'hp_comware': 'H3C',
    'h3c_comware': 'H3C',

    'linux': 'Linux',
    'linux_ssh': 'Linux',
}

LLDP_CONFIG_CMDS = {
    'cisco_ios': ['lldp run'],
    'cisco_xe': ['lldp run'],
    'cisco_nxos': ['feature lldp'],
    'cisco_xr': ['lldp'],

    'huawei': ['lldp enable'],
    'huawei_vrp': ['lldp enable'],
    'huawei_vrp8': ['lldp enable'],
    'huawei_vrpv8': ['lldp enable'],

    'juniper_junos': ['set protocols lldp interface all', 'commit'],

    'hp_comware': ['lldp global enable'],
    'h3c_comware': ['lldp global enable'],
}

VENDOR_CLI = {
    'cisco_ios': {'enter': 'configure terminal', 'save': 'write memory', 'exit': 'end'},
    'cisco_xe': {'enter': 'configure terminal', 'save': 'write memory', 'exit': 'end'},
    'cisco_xr': {'enter': 'configure', 'save': 'commit', 'exit': 'end'},
    'cisco_nxos': {'enter': 'configure terminal', 'save': 'copy running-config startup-config', 'exit': 'end'},

    'huawei': {'enter': 'system-view', 'save': 'save', 'exit': 'return'},
    'huawei_vrp': {'enter': 'system-view', 'save': 'save', 'exit': 'return'},
    'huawei_vrpv8': {'enter': 'system-view', 'save': 'commit', 'exit': 'return'},
    'huawei_vrp8': {'enter': 'system-view', 'save': 'commit', 'exit': 'return'},

    'juniper_junos': {'enter': 'configure', 'save': 'commit', 'exit': 'exit'},

    'hp_comware': {'enter': 'system-view', 'save': 'save', 'exit': 'return'},
    'h3c_comware': {'enter': 'system-view', 'save': 'save', 'exit': 'return'},
}

BACKUP_CMDS = {
    'cisco_ios': 'show running-config',
    'cisco_xe': 'show running-config',
    'cisco_xr': 'show running-config',
    'cisco_nxos': 'show running-config',

    'huawei': 'display current-configuration',
    'huawei_vrp': 'display current-configuration',
    'huawei_vrpv8': 'display current-configuration',
    'huawei_vrp8': 'display current-configuration',

    'juniper_junos': 'show configuration | display set',

    'hp_comware': 'display current-configuration',
    'h3c_comware': 'display current-configuration',
}

DISABLED_ALGORITHMS_FOR_LEGACY = {
    "pubkeys": ["rsa-sha2-512", "rsa-sha2-256"],
}

SSH_SEMAPHORE = threading.BoundedSemaphore(5)


def _is_kex_error(exc):
    s = f'{type(exc).__name__}: {exc}'.lower()
    return isinstance(exc, KeyError) or any(
        kw in s for kw in ('no matching key exchange', 'kex', 'no matching cipher', 'no matching mac')
    )


def _safe_ssh_connect(**kwargs):
    """现代算法优先，老设备 KEX 不兼容自动降级；瞬时连接重置自动重试。"""
    from netmiko import ConnectHandler
    for attempt in range(3):
        try:
            with SSH_SEMAPHORE:
                try:
                    return ConnectHandler(**kwargs)
                except Exception as first_exc:
                    if not _is_kex_error(first_exc):
                        raise
                    logger.info('[ssh] 现代算法协商失败，尝试兼容旧设备算法：%s', first_exc)
                    with _legacy_ssh_algorithms():
                        legacy_kwargs = dict(kwargs)
                        legacy_kwargs.setdefault('disabled_algorithms', DISABLED_ALGORITHMS_FOR_LEGACY)
                        return ConnectHandler(**legacy_kwargs)
        except Exception as exc:
            msg = str(exc).lower()
            transient = ('10054' in msg or 'connection reset' in msg
                         or 'error reading ssh protocol banner' in msg
                         or 'connection aborted' in msg)
            if attempt < 2 and transient:
                logger.info('[ssh] 连接被瞬时重置，准备重试 %d/2：%s', attempt + 1, exc)
                time.sleep(0.8 * (attempt + 1))
                continue
            raise


def classify_connect_error(exc):
    s = f'{type(exc).__name__}: {exc}'

    if '设备密码解密失败' in s:
        return 'credential', '设备密码无法解密（密钥已变更或密文损坏），请编辑设备重新录入密码'

    if isinstance(exc, NetmikoAuthenticationException) or 'Authentication' in s:
        return 'auth', '认证失败：用户名或密码错误'

    if isinstance(exc, NetmikoTimeoutException) or 'timed out' in s.lower():
        return 'timeout', '连接超时：请检查 IP / 端口 / 网络可达性'

    if isinstance(exc, KeyError) or ('diffie-hellman' in s and 'Unknown exception' in s):
        algo = str(exc).strip("'\"")
        return 'kex', (
            f'SSH 算法仍不兼容（已自动尝试旧设备降级）：`{algo}`。\n'
            f'可在设备侧 SSH 配置中启用 diffie-hellman-group14-sha256 或 '
            f'curve25519-sha256@libssh.org 后重试。'
        )

    if 'Incompatible' in s or 'no matching' in s.lower() or 'not supported' in s.lower():
        return 'kex', f'SSH 算法协商失败：{exc}'

    if ('No existing session' in s
            or 'EOFError' in s
            or 'Socket is closed' in s
            or 'Error reading SSH protocol banner' in s):
        return 'ssh', f'SSH 会话建立失败：{exc}'

    return 'other', f'连接失败：{exc}'


def _guess_device_by_prompt(ip, username, password, port=22, timeout=15):
    last_exc = None
    prompt = ''
    try:
        conn = _safe_ssh_connect(
            host=ip, username=username, password=password,
            port=port, timeout=timeout,
            device_type='terminal_server',
            disabled_algorithms=DISABLED_ALGORITHMS_FOR_LEGACY,
        )
        prompt = conn.find_prompt()
        logger.info(f'[detect] terminal_server 连上，prompt = {prompt!r}')
        conn.disconnect()
    except Exception as e:
        logger.info(f'[detect] terminal_server 尝试失败: {e}')
        last_exc = e

    if not prompt:
        if last_exc is not None:
            raise last_exc
        return None

    if re.match(r'^[\w\-\.]+@[\w\-\.]+[>%#]\s*$', prompt):
        logger.info('[detect] prompt 匹配 Juniper → juniper_junos')
        return 'juniper_junos'

    if re.match(r'^[<\[]~?[\w\-\.]+[>\]]\s*$', prompt):
        try:
            conn2 = _safe_ssh_connect(
                host=ip, username=username, password=password,
                port=port, timeout=timeout,
                device_type='hp_comware',
                disabled_algorithms=DISABLED_ALGORITHMS_FOR_LEGACY,
            )
            out = conn2.send_command('display version', read_timeout=15)
            conn2.disconnect()

            out_lower = out.lower()
            if 'comware' in out_lower or 'h3c' in out_lower:
                logger.info('[detect] 确认 H3C → hp_comware')
                return 'hp_comware'
            elif 'vrp' in out_lower or 'huawei' in out_lower or 'yunshan' in out_lower:
                logger.info('[detect] 确认 Huawei → huawei')
                return 'huawei'
            else:
                logger.info('[detect] 无法区分 H3C/Huawei，默认 hp_comware')
                return 'hp_comware'
        except Exception as e:
            logger.info(f'[detect] H3C/Huawei 区分失败: {e}')
            return 'hp_comware'

    if re.match(r'^[\w\-\.]+(\([\w\-\./]+\))?[>#]\s*$', prompt):
        logger.info('[detect] prompt 匹配 Cisco → cisco_ios')
        return 'cisco_ios'

    if re.match(r'^[\w\-\.]+@[\w\-\.]+:[^\s]*[#\$]\s*$', prompt):
        logger.info('[detect] prompt 匹配 Linux → linux')
        return 'linux'

    logger.info(f'[detect] prompt 无法识别厂商: {prompt!r}')
    return None


def _detect_device_type(ip, username, password, port=22, timeout=15):
    base = {
        'host': ip,
        'username': username,
        'password': password,
        'port': port,
        'timeout': timeout,
    }

    ssh_detect_error = None
    try:
        guesser = SSHDetect(**{**base, 'device_type': 'autodetect'},
                            disabled_algorithms=DISABLED_ALGORITHMS_FOR_LEGACY,
                            )
        device_type = guesser.autodetect()
        if device_type:
            return device_type
    except Exception as e:
        logger.info(f'[detect] SSHDetect 异常: {e}')
        ssh_detect_error = e

    logger.info('[detect] SSHDetect 失败，尝试 prompt 兜底识别…')
    try:
        device_type = _guess_device_by_prompt(
            ip, username, password, port, timeout,
        )
        if device_type:
            return device_type
    except Exception as e:
        raise e

    if ssh_detect_error is not None:
        raise ssh_detect_error

    return None


def collect_device_info(ip, username, password, port=22, device_type=None,
                        with_lldp=True, with_metrics=True):
    base = {
        'host': ip,
        'username': username,
        'password': password,
        'port': port,
        'timeout': 15,
        'banner_timeout': 20,
        'conn_timeout': 15,
        'disabled_algorithms': DISABLED_ALGORITHMS_FOR_LEGACY,
    }

    if not device_type:
        device_type = _detect_device_type(ip, username, password, port, timeout=15)
        if not device_type:
            raise RuntimeError('无法识别设备类型...')

    conn = None
    last_err = None
    for attempt in range(3):
        try:
            conn = _safe_ssh_connect(**{**base, 'device_type': device_type})
            break
        except Exception as e:
            last_err = e
            if 'Error reading SSH protocol banner' in str(e):
                logger.info(f'[SSH] {ip} 读取 Banner 失败 (10054)，正在重试 {attempt + 1}/3...')
                time.sleep(2)
            else:
                raise e

    if not conn:
        raise last_err

    info = {
        'netmiko_type': device_type,
        'vendor': VENDOR_MAP.get(device_type, device_type),
        'model': '',
        'serial': '',
        'os_type': '',
        'os_version': '',
        'hostname': '',
        'lldp_enabled': False,
        'metrics': {},
    }

    try:
        if device_type.startswith('cisco'):
            _parse_cisco(conn, info)
        elif device_type.startswith('huawei'):
            _parse_huawei(conn, info)
        elif device_type.startswith('juniper'):
            _parse_juniper(conn, info)
        elif device_type.startswith(('hp', 'h3c')):
            _parse_h3c(conn, info)
        elif device_type.startswith('linux'):
            _parse_linux(conn, info)

        effective_type = info.get('netmiko_type') or device_type

        if with_metrics:
            info['metrics'] = collect_monitor_metrics(conn, effective_type)

        if with_lldp:
            info['lldp_enabled'] = enable_lldp(conn, effective_type)
    finally:
        conn.disconnect()

    return info


def _find_lldp_cmds(device_type):
    if device_type in LLDP_CONFIG_CMDS:
        return LLDP_CONFIG_CMDS[device_type]

    parts = device_type.split('_')
    for i in range(len(parts) - 1, 0, -1):
        candidate = '_'.join(parts[:i])
        if candidate in LLDP_CONFIG_CMDS:
            return LLDP_CONFIG_CMDS[candidate]

    return None


_LLDP_ERR_PATTERNS = (
    'unrecognized',
    'invalid input',
    'syntax error',
    'incomplete command',
    'ambiguous command',
    'error:',
    '% invalid',
    'unknown command',
)


def _lldp_output_ok(out: str) -> bool:
    low = (out or '').lower()
    return not any(p in low for p in _LLDP_ERR_PATTERNS)


def enable_lldp(conn, device_type):
    if device_type.startswith('linux'):
        return _enable_lldp_linux(conn)

    cmds = _find_lldp_cmds(device_type)
    if not cmds:
        logger.info(f'[LLDP] 无 {device_type} 对应的 LLDP 命令，跳过')
        return False

    try:
        if device_type in ('huawei_vrp8', 'huawei_vrpv8'):
            out = conn.send_command_timing(
                'system-view immediately', read_timeout=15,
            )

            if _lldp_output_ok(out):
                logger.info('[LLDP] 使用 system-view immediately（单阶段，不 commit）')
                out += conn.send_command_timing(
                    'lldp enable', read_timeout=15,
                )
                out += conn.send_command_timing('return', read_timeout=15)
            else:
                logger.info('[LLDP] 设备不支持 system-view immediately，'
                      '回退到 system-view + commit')
                out = conn.send_command_timing('system-view', read_timeout=15)
                out += conn.send_command_timing(
                    'lldp enable', read_timeout=15,
                )
                out += conn.send_command_timing('commit', read_timeout=30)
                out += conn.send_command_timing('return', read_timeout=15)

        elif device_type == 'cisco_xr':
            logger.info('[LLDP] 使用 configure + commit（XR 候选配置）')
            out = conn.send_command_timing('configure', read_timeout=15)
            out += conn.send_command_timing('lldp', read_timeout=15)
            out += conn.send_command_timing('commit', read_timeout=30)
            out += conn.send_command_timing('end', read_timeout=15)

        else:
            out = conn.send_config_set(cmds, read_timeout=30)

        logger.info(f'[LLDP] {device_type} 下发:\n{out}')

        if not _lldp_output_ok(out):
            logger.info(f'[LLDP] {device_type} 设备回显含报错，视为失败')
            return False
        return True

    except Exception as e:
        logger.info(f'[LLDP] 下发失败 ({device_type}): {e}')
        return False


def _enable_lldp_linux(conn):
    try:
        out = conn.send_command('which lldpd lldpad 2>/dev/null')
        if 'lldpd' in out:
            conn.send_command(
                'sudo systemctl enable --now lldpd 2>/dev/null '
                '|| sudo lldpd 2>/dev/null'
            )
        elif 'lldpad' in out:
            conn.send_command('sudo lldpad -d 2>/dev/null')
        else:
            return False
        return True
    except Exception as e:
        logger.info(f'[LLDP] Linux 开启失败: {e}')
        return False


def _parse_cisco(conn, info):
    try:
        prompt = conn.find_prompt()
    except Exception:
        prompt = ''

    out = conn.send_command('show version', read_timeout=30)

    m = re.search(r'^(\S+)\s+uptime\s+is', out, re.MULTILINE)
    if m:
        info['hostname'] = m.group(1)
    else:
        m = re.match(r'^([\w\-\.]+)', prompt)
        if m:
            info['hostname'] = m.group(1)

    out_lower = out.lower()
    if 'ios-xe' in out_lower or 'ios xe' in out_lower or '[iosxe]' in out_lower:
        info['os_type'] = 'IOS-XE'
    elif 'ios xr' in out_lower or 'ios-xr' in out_lower:
        info['os_type'] = 'IOS-XR'
    elif 'nx-os' in out_lower or 'nxos' in out_lower:
        info['os_type'] = 'NX-OS'
    else:
        info['os_type'] = 'IOS'

    m = re.search(r'\bVersion\s+(\d+(?:\.\d+)*)', out)
    if m:
        info['os_version'] = m.group(1)

    m = re.search(r'[Cc]isco\s+([A-Z0-9\-]+)\s+\([^)]+\)\s+processor', out)
    if m:
        info['model'] = m.group(1)
    else:
        m = re.search(r'[Mm]odel\s+[Nn]umber\s*:\s*(\S+)', out)
        if m:
            info['model'] = m.group(1)
        else:
            m = re.search(r'[Cc]isco\s+IOSv\s+\(revision\s+[^)]+\)', out)
            if m:
                info['model'] = 'IOSv'
            else:
                m = re.search(r'[Cc]isco\s+(Catalyst\s+\S+)', out)
                if m:
                    info['model'] = m.group(1)
                else:
                    m = re.search(
                        r'Cisco IOS Software[^,]*,\s*(\S+)\s+Software', out)
                    if m:
                        model = m.group(1)
                        if 'unetlab' in out.lower() or '/opt/unetlab' in out:
                            info['model'] = 'IOL'
                        else:
                            info['model'] = model

    try:
        inv = conn.send_command('show inventory', read_timeout=30)
        m = re.search(r'SN:\s*(\S+)', inv)
        if m:
            info['serial'] = m.group(1)
    except Exception:
        pass

    if not info.get('serial'):
        m = re.search(r'Processor\s+board\s+ID\s+(\S+)', out)
        if m:
            info['serial'] = m.group(1)


def _parse_huawei(conn, info):
    prompt = conn.find_prompt()
    info['hostname'] = prompt.strip('<>[] ').strip()

    out = conn.send_command('display version', read_timeout=30)

    out_lower = out.lower()
    if 'yunshan' in out_lower:
        info['os_type'] = 'YunShan OS'
    elif 'vrp' in out_lower:
        info['os_type'] = 'VRP'
    else:
        info['os_type'] = 'Huawei'

    is_vrp8 = (
            info['os_type'] == 'YunShan OS'
            or re.search(
        r'VRP\s+\(R\)\s+software,\s+Version\s+8\.',
        out, re.IGNORECASE,
    ) is not None
    )
    if is_vrp8 and info.get('netmiko_type') in ('huawei', 'huawei_vrp'):
        info['netmiko_type'] = 'huawei_vrpv8'
        logger.info('[parse-huawei] 识别为 VRP8，修正 netmiko_type → huawei_vrpv8')

    model_candidates = []
    ver_candidates = []

    m_up = re.search(r'HUAWEI\s+(.+?)\s+uptime\s+is', out, re.IGNORECASE)
    if m_up:
        raw_model = m_up.group(1).strip()
        for suffix in (' Routing Switch', ' Switch'):
            if raw_model.endswith(suffix):
                raw_model = raw_model[:-len(suffix)].strip()
                break
        model_candidates.append(raw_model)

    m_ver = re.search(r'Version\s+([\w\.]+)\s+\(([^)]+)\)', out)
    if m_ver:
        ver_num = m_ver.group(1)
        ver_candidates.append(ver_num)

        inside = m_ver.group(2).strip()
        parts = inside.split()

        if len(parts) > 1 and parts[-1].upper().startswith('V'):
            model_candidates.append(' '.join(parts[:-1]))
            ver_candidates.append(parts[-1])
        else:
            model_candidates.append(inside)

    if model_candidates:
        model_candidates.sort(key=len, reverse=True)
        info['model'] = model_candidates[0]

    if ver_candidates:
        full_ver = next((v for v in ver_candidates if v.upper().startswith('V')), '')
        info['os_version'] = full_ver or ver_candidates[0]

    if not info.get('os_version'):
        m_v = re.search(r'Version\s+([\w\.]+)', out)
        if m_v:
            info['os_version'] = m_v.group(1)

    try:
        esn = conn.send_command('display device esn', read_timeout=30)
        m = re.search(r'ESN of slot\s*\d+\s*:\s*(\S+)', esn, re.IGNORECASE)
        if m:
            info['serial'] = m.group(1)
    except Exception:
        pass


def _parse_juniper(conn, info):
    out = conn.send_command('show version', read_timeout=30)

    m = re.search(r'Hostname:\s*(\S+)', out)
    if m:
        info['hostname'] = m.group(1)

    m = re.search(r'Model:\s*(\S+)', out)
    if m:
        info['model'] = m.group(1)

    m = re.search(r'Junos:\s*(\S+)', out)
    if m:
        info['os_version'] = m.group(1)

    info['os_type'] = 'Junos'

    try:
        chas = conn.send_command('show chassis hardware', read_timeout=30)
        m = re.search(r'Chassis\s+\S+\s+(\S+)', chas)
        if m:
            info['serial'] = m.group(1)
    except Exception:
        pass


def _parse_linux(conn, info):
    info['hostname'] = conn.send_command('hostname').strip()

    out = conn.send_command('cat /etc/os-release 2>/dev/null', read_timeout=15)
    m = re.search(r'^NAME="?([^"\n]+)', out, re.MULTILINE)
    if m:
        info['os_type'] = m.group(1)

    m = re.search(r'^VERSION_ID="?([^"\n]+)', out, re.MULTILINE)
    if m:
        info['os_version'] = m.group(1)

    try:
        model = conn.send_command(
            'cat /sys/class/dmi/id/product_name 2>/dev/null').strip()
        info['model'] = model or 'Unknown'
    except Exception:
        pass

    try:
        serial = conn.send_command(
            'cat /sys/class/dmi/id/product_serial 2>/dev/null').strip()
        info['serial'] = serial or '—'
    except Exception:
        pass


def _parse_h3c(conn, info):
    prompt = conn.find_prompt()
    info['hostname'] = prompt.strip('<>[] ').strip()
    info['os_type'] = 'Comware'

    out = conn.send_command('display version', read_timeout=30)

    m = re.search(r'Comware Software.*?Version\s+([\w\.]+)', out)
    if m:
        info['os_version'] = m.group(1)

    m = re.search(r'H3C\s+(\S+)\s+uptime', out)
    if m:
        info['model'] = m.group(1)

    try:
        manu = conn.send_command('display device manuinfo', read_timeout=30)
        m = re.search(r'DEVICE_SERIAL_NUMBER\s*:\s*(\S+)', manu, re.IGNORECASE)
        if m:
            info['serial'] = m.group(1)
    except Exception:
        pass


def _to_float(s):
    try:
        return float(str(s).strip())
    except (TypeError, ValueError):
        return None


def _send(conn, cmd, timeout=20):
    try:
        return conn.send_command(cmd, read_timeout=timeout)
    except Exception:
        return ''


def collect_monitor_metrics(conn, device_type):
    m = {'cpu': None, 'mem': None, 'temp': None,
         'fan': '', 'power': '', 'uptime': ''}
    try:
        if device_type.startswith('huawei'):
            _metrics_huawei(conn, m)
        elif device_type.startswith('cisco'):
            _metrics_cisco(conn, m)
        elif device_type.startswith('juniper'):
            _metrics_juniper(conn, m)
        elif device_type.startswith('linux'):
            _metrics_linux(conn, m)
        elif device_type.startswith(('hp', 'h3c')):
            _metrics_h3c(conn, m)
    except Exception as e:
        logger.info(f'[监控] 采集异常 ({device_type}): {e}')
    return m


def _metrics_huawei(conn, m):
    out = _send(conn, 'display cpu-usage')

    cpu_val = None

    mm = re.search(r'System\s+cpu\s+use\s+rate\s+is\s*:\s*(\d+)\s*%',
                   out, re.IGNORECASE)
    if mm:
        cpu_val = _to_float(mm.group(1))
        logger.info(f'[cpu] 格式1（NE: System cpu use rate is）命中: {cpu_val}%')

    if cpu_val is None:
        mm = re.search(
            r'System\s+CPU\s+Using\s+Percentage\s*(?:Is)?\s*:\s*(\d+)\s*%',
            out, re.IGNORECASE)
        if mm:
            cpu_val = _to_float(mm.group(1))
            logger.info(f'[cpu] 格式2（CE: System CPU Using Percentage）命中: {cpu_val}%')

    if cpu_val is None:
        mm = re.search(
            r'Cpu\s+utilization\s+for\s+five\s+seconds\s*:\s*(\d+)\s*%',
            out, re.IGNORECASE)
        if mm:
            cpu_val = _to_float(mm.group(1))
            logger.info(f'[cpu] 格式3（VRP5: Cpu utilization for five seconds）命中: {cpu_val}%')

    if cpu_val is None:
        mm = re.search(r'(?<!Max\s)CPU\s+Usage\s*(?:Is)?\s*:\s*(\d+)\s*%',
                       out, re.IGNORECASE)
        if mm:
            cpu_val = _to_float(mm.group(1))
            logger.info(f'[cpu] 格式4（VRP5: CPU Usage）命中: {cpu_val}%')

    if cpu_val is None:
        core_values = []
        for line in out.splitlines():
            m2 = re.match(r'^\s*cpu\d+\s+(\d+)\s*%', line, re.IGNORECASE)
            if m2:
                core_values.append(int(m2.group(1)))
        if core_values:
            cpu_val = round(sum(core_values) / len(core_values), 1)
            logger.info(f'[cpu] 格式5（NE 多核表格）：{len(core_values)} 核，'
                  f'各核 Current = {core_values}，平均 = {cpu_val}%')

    if cpu_val is None:
        logger.info('[cpu] ⚠ 未解析出 CPU，display cpu-usage 前 400 字符:')
        logger.debug(out[:400])

    m['cpu'] = cpu_val

    out = _send(conn, 'display memory-usage')

    mem_val = None

    mm = re.search(r'Memory Using Percentage\s*(?:Is)?\s*:\s*(\d+)%',
                   out, re.IGNORECASE)
    if mm:
        mem_val = _to_float(mm.group(1))
        logger.info(f'[mem] 格式1 命中: {mem_val}%')

    if mem_val is None:
        mm = re.search(r'Memory Using Percentage[^\d]*(\d+)\s*%',
                       out, re.IGNORECASE)
        if mm:
            mem_val = _to_float(mm.group(1))
            logger.info(f'[mem] 格式2 兜底命中: {mem_val}%')

    if mem_val is None:
        out2 = _send(conn, 'display memory')
        mm = re.search(
            r'Physical Memory Using Percentage\s*(?:Is)?\s*:\s*(\d+)%',
            out2, re.IGNORECASE)
        if not mm:
            mm = re.search(
                r'Memory Using Percentage\s*(?:Is)?\s*:\s*(\d+)%',
                out2, re.IGNORECASE)
        if not mm:
            mm = re.search(r'Memory Using Percentage[^\d]*(\d+)\s*%',
                           out2, re.IGNORECASE)
        if mm:
            mem_val = _to_float(mm.group(1))
            logger.info(f'[mem] 格式3（display memory）命中: {mem_val}%')
            out = out2

    if mem_val is None:
        logger.info('[mem] 未解析出 MEM，display memory-usage 前 300 字符:')
        logger.debug(out[:300])
        logger.debug('[mem] 原始输出结束')

    m['mem'] = mem_val

    out = _send(conn, 'display temperature all')
    if not out.strip() or 'Unrecognized' in out or 'Error' in out:
        out = _send(conn, 'display temperature')

    temps = re.findall(r'\b(\d{1,3})\b\s+(?:Normal|Abnormal)', out)
    if not temps:
        temps = re.findall(r'(\d{1,3})\s*(?:Celsius|degree|°C)',
                           out, re.IGNORECASE)
    if not temps:
        for line in out.splitlines():
            m2 = re.match(r'^\s*\d+\s+(\d{1,3})\s+\d{1,3}\s+\d{1,3}', line)
            if m2:
                temps.append(m2.group(1))
    if temps:
        m['temp'] = max(_to_float(t) for t in temps if t)

    out = _send(conn, 'display fan')
    if out.strip() and 'Unrecognized' not in out and 'Error' not in out:
        if re.search(r'\b(Abnormal|Faulty|Fail|Absent)\b', out, re.IGNORECASE):
            m['fan'] = 'err'
        elif re.search(r'\bNormal\b', out, re.IGNORECASE):
            m['fan'] = 'ok'
        else:
            if re.search(r'\b(Present|Running|OK)\b', out, re.IGNORECASE):
                m['fan'] = 'ok'

    out = _send(conn, 'display power')
    if out.strip() and 'Unrecognized' not in out and 'Error' not in out:
        if re.search(r'\b(Abnormal|Faulty|Fail|Absent|Offline)\b',
                     out, re.IGNORECASE):
            m['power'] = 'err'
        elif re.search(r'\bNormal\b', out, re.IGNORECASE):
            m['power'] = 'ok'
        else:
            if re.search(r'\b(Present|Supply|Running|OK)\b',
                         out, re.IGNORECASE):
                m['power'] = 'ok'

    out = _send(conn, 'display version')
    mm = re.search(r'uptime is\s+(.+)', out)
    if mm:
        m['uptime'] = mm.group(1).strip()


def _metrics_cisco(conn, m):
    try:
        out = conn.send_command(
            'show processes cpu | include CPU utilization', read_timeout=20)
        mm = re.search(r'five seconds:\s*(\d+)%', out)
        if mm:
            m['cpu'] = _to_float(mm.group(1))
    except Exception:
        pass

    try:
        out = conn.send_command(
            'show processes memory | include Processor', read_timeout=20)
        mm = re.search(r'Total:\s*(\d+)\s+Used:\s*(\d+)', out)
        if mm:
            total, used = float(mm.group(1)), float(mm.group(2))
            if total > 0:
                m['mem'] = round(used / total * 100, 1)
    except Exception:
        pass

    try:
        out = conn.send_command('show environment temperature', read_timeout=20)
        temps = re.findall(r'(\d+)\s*Celsius', out)
        if temps:
            m['temp'] = max(_to_float(t) for t in temps if t)
    except Exception:
        pass

    try:
        out = conn.send_command('show environment fan', read_timeout=20)
        m['fan'] = ('err' if re.search(r'Faulty|Fail|Not Present',
                                       out, re.IGNORECASE) else 'ok')
    except Exception:
        pass

    try:
        out = conn.send_command('show environment power', read_timeout=20)
        m['power'] = ('err' if re.search(r'Faulty|Fail|Not Present|Off',
                                         out, re.IGNORECASE) else 'ok')
    except Exception:
        pass

    try:
        out = conn.send_command('show version', read_timeout=20)
        mm = re.search(r'uptime is\s+(.+)', out)
        if mm:
            m['uptime'] = mm.group(1).strip()
    except Exception:
        pass


def _metrics_juniper(conn, m):
    try:
        out = conn.send_command('show chassis routing-engine', read_timeout=20)
        mm = re.search(r'Memory\s+utilization\s+(\d+)\s*percent', out)
        if mm:
            m['mem'] = _to_float(mm.group(1))

        cpu_matched = False
        m5 = re.search(
            r'5\s*sec\s+CPU\s+utilization:(.*?)'
            r'(?=\d+\s*min\s+CPU\s+utilization|$)',
            out, re.DOTALL | re.IGNORECASE,
        )
        if m5:
            seg = m5.group(1)
            mm = re.search(r'Idle\s+(\d+)\s*percent', seg)
            if mm:
                idle = _to_float(mm.group(1))
                if idle is not None:
                    m['cpu'] = round(100 - idle, 1)
                    cpu_matched = True

        if not cpu_matched:
            m1 = re.search(
                r'1\s*min\s+CPU\s+utilization:(.*?)'
                r'(?=\d+\s*min\s+CPU\s+utilization|$)',
                out, re.DOTALL | re.IGNORECASE,
            )
            if m1:
                mm = re.search(r'Idle\s+(\d+)\s*percent', m1.group(1))
                if mm:
                    idle = _to_float(mm.group(1))
                    if idle is not None:
                        m['cpu'] = round(100 - idle, 1)

        mm = re.search(r'Uptime\s+(.+)', out)
        if mm:
            m['uptime'] = mm.group(1).strip()
        if not m.get('uptime'):
            mm = re.search(r'Start\s+time\s+(.+)', out)
            if mm:
                m['uptime'] = 'since ' + mm.group(1).strip()
    except Exception as e:
        logger.info(f'[Juniper 指标] routing-engine 异常: {e}')

    try:
        out = conn.send_command('show chassis environment', read_timeout=20)
        temps = re.findall(r'(\d+)\s+degrees C', out)
        if temps:
            m['temp'] = max(_to_float(t) for t in temps if t)
        if re.search(r'\bFans\b.*\bOK\b', out):
            m['fan'] = 'ok'
        elif re.search(r'\bFans\b.*(Fail|Absent|Bad|Check)',
                       out, re.IGNORECASE):
            m['fan'] = 'err'
        elif 'Fans' in out:
            m['fan'] = 'warn'
        if re.search(r'\bPower\b.*\bOK\b', out):
            m['power'] = 'ok'
        elif re.search(r'\bPower\b.*(Fail|Absent|Bad|Check)',
                       out, re.IGNORECASE):
            m['power'] = 'err'
        elif 'Power' in out:
            m['power'] = 'warn'
    except Exception as e:
        logger.info(f'[Juniper 指标] environment 异常: {e}')


def _metrics_linux(conn, m):
    try:
        out = conn.send_command('top -bn1 | grep "%Cpu"', read_timeout=15)
        mm = re.search(r'(\d+\.?\d*)\s*id', out)
        if mm:
            m['cpu'] = round(100 - float(mm.group(1)), 1)
    except Exception:
        pass
    try:
        out = conn.send_command('free | grep Mem', read_timeout=15)
        parts = out.split()
        if len(parts) >= 3:
            total, used = float(parts[1]), float(parts[2])
            if total > 0:
                m['mem'] = round(used / total * 100, 1)
    except Exception:
        pass
    try:
        out = conn.send_command('uptime -p', read_timeout=15)
        m['uptime'] = out.strip()
    except Exception:
        pass


def _metrics_h3c(conn, m):
    try:
        out = conn.send_command('display cpu-usage', read_timeout=20)
        mm = re.search(r'(\d+)%\s+in last 5 minutes', out)
        if not mm:
            mm = re.search(r'CPU usage:\s*(\d+)%', out)
        if mm:
            m['cpu'] = _to_float(mm.group(1))
    except Exception:
        pass
    try:
        out = conn.send_command('display memory', read_timeout=20)
        mm = re.search(r'(\d+\.?\d*)%\s+in last 5 minutes', out)
        if not mm:
            mm = re.search(r'Memory usage:\s*(\d+)%', out)
        if mm:
            m['mem'] = _to_float(mm.group(1))
    except Exception:
        pass
    try:
        out = conn.send_command('display environment', read_timeout=20)
        temps = re.findall(r'(\d+)\s*degrees? C', out)
        if temps:
            m['temp'] = max(_to_float(t) for t in temps if t)
    except Exception:
        pass
    try:
        out = conn.send_command('display fan', read_timeout=20)
        m['fan'] = 'ok' if 'Normal' in out else 'err'
    except Exception:
        pass
    try:
        out = conn.send_command('display power', read_timeout=20)
        m['power'] = 'ok' if 'Normal' in out else 'err'
    except Exception:
        pass


_CONFIG_SESSIONS = {}
_SESSION_LOCK = threading.Lock()
_SESSION_EXEC_LOCKS = {}
_SESSION_EXEC_GUARD = threading.Lock()
SESSION_TTL = 10 * 60

_YN_PATTERN = re.compile(
    r'\[Y/N\]|\[y/n\]|continue\s*\?|confirm|proceed\s*\[|是否继续|'
    r'Are you sure|Do you want to',
    re.IGNORECASE,
)

# 仅保存/提交类交互命令允许自动回复 Y；删除、重启等破坏性命令必须显式确认
_SAFE_SAVE_CMD_RE = re.compile(
    r'^\s*(?:commit|save|write(?:\s+mem(?:ory)?)?|'
    r'copy\s+run(?:ning-config)?\s+start(?:up-config)?)\b',
    re.IGNORECASE,
)

DANGER_COMMAND_RE = re.compile(
    r'(?:^|[;\n|&])\s*(?:reload|reboot|poweroff|halt|erase|delete|format|'
    r'factory-reset|write\s+erase|clear\s+startup-config|'
    r'reset\s+saved-configuration|undo\s+save|undo\s+startup-config)\b',
    re.IGNORECASE,
)

READONLY_COMMAND_RE = re.compile(
    r'^\s*(?:show|display|get|cat|df|free|uptime|uname|whoami|pwd|ls|'
    r'ip\s+(?:addr|address|route|link|neigh)|netstat|ss|ps|ping|'
    r'traceroute|tracert)\b',
    re.IGNORECASE,
)

_COMMAND_CHAIN_RE = re.compile(r'[;\n|&]')


def is_dangerous_command(command):
    """判断配置命令是否为需要二次确认的破坏性操作。"""
    text = str(command or '').strip()
    return bool(DANGER_COMMAND_RE.search(text))


def is_readonly_command(command):
    """信息采集事件仅允许只读查询命令，禁止命令拼接。"""
    text = str(command or '').strip()
    if not text or _COMMAND_CHAIN_RE.search(text):
        return False
    return bool(READONLY_COMMAND_RE.match(text))


def _session_exec_lock(session_id):
    with _SESSION_EXEC_GUARD:
        return _SESSION_EXEC_LOCKS.setdefault(session_id, threading.Lock())


def _send_with_confirm(conn, command, timeout=60, max_confirm=3,
                       initial_timeout=30, allow_confirm=False):
    out = conn.send_command_timing(
        command,
        read_timeout=initial_timeout,
        strip_prompt=False,
        strip_command=False,
    )

    if allow_confirm:
        for _ in range(max_confirm):
            if _YN_PATTERN.search(out):
                out += '\n' + conn.send_command_timing(
                    'Y',
                    read_timeout=timeout,
                    strip_prompt=False,
                    strip_command=False,
                )
            else:
                break

    return out


def _find_cli(device_type):
    cli = VENDOR_CLI.get(device_type)
    if cli:
        return cli
    prefix = device_type.split('_')[0]
    for k, v in VENDOR_CLI.items():
        if k.startswith(prefix):
            return v
    return None


def _cleanup_expired_sessions():
    now = time.time()
    with _SESSION_LOCK:
        expired = [sid for sid, s in _CONFIG_SESSIONS.items()
                   if now - s['created'] > SESSION_TTL]
    for sid in expired:
        close_config_session(sid)


def open_config_session(device):
    _cleanup_expired_sessions()

    base = {
        'host': device.ip_address,
        'username': device.username,
        'password': device.password,
        'port': device.port,
        'timeout': 15,
        'disabled_algorithms': DISABLED_ALGORITHMS_FOR_LEGACY,
    }

    device_type = device.netmiko_type
    if not device_type:
        device_type = _detect_device_type(
            device.ip_address, device.username, device.password,
            device.port, timeout=15,
        )
        if not device_type:
            raise RuntimeError(
                '无法识别设备类型，请重新采集设备信息或手动指定驱动。'
            )

    if device_type.startswith('linux'):
        raise RuntimeError('Linux 主机不支持配置下发')

    cli = _find_cli(device_type)
    if not cli:
        raise RuntimeError(f'暂不支持该设备类型的配置下发：{device_type}')

    start = time.time()
    conn = _safe_ssh_connect(**{**base, 'device_type': device_type})
    elapsed = int((time.time() - start) * 1000)

    session_id = str(uuid.uuid4())
    with _SESSION_LOCK:
        _CONFIG_SESSIONS[session_id] = {
            'conn': conn,
            'device_id': device.id,
            'device_type': device_type,
            'created': time.time(),
        }

    return session_id, elapsed, device_type, cli


_INTERACTIVE_CMD_RE = _SAFE_SAVE_CMD_RE


def exec_config_command(session_id, command, confirm_danger=False):
    sess = _CONFIG_SESSIONS.get(session_id)
    if not sess:
        raise RuntimeError('会话不存在或已过期，请重新连接')

    if is_dangerous_command(command) and not confirm_danger:
        raise PermissionError('该命令可能影响设备运行或配置，请确认后再执行')

    with _session_exec_lock(session_id):
        sess['created'] = time.time()
        conn = sess['conn']

        try:
            if _SAFE_SAVE_CMD_RE.match(command.strip()):
                output = _send_with_confirm(conn, command, timeout=60, allow_confirm=True)
            else:
                output = conn.send_command_timing(
                    command,
                    read_timeout=15,
                    strip_prompt=False,
                    strip_command=False,
                )
        except Exception as e:
            raise RuntimeError(f'命令执行失败：{e}')

        # 非保存命令出现的确认提示不再自动回复 Y，避免误操作
        return output


def save_config_on_session(session_id):
    sess = _CONFIG_SESSIONS.get(session_id)
    if not sess:
        raise RuntimeError('会话不存在或已过期，请重新连接')

    with _session_exec_lock(session_id):
        sess['created'] = time.time()
        conn = sess['conn']
        dtype = sess['device_type']
        return _save_config_on_conn(conn, dtype)


def _save_config_on_conn(conn, dtype):
    try:
        if dtype.startswith('juniper'):
            return _send_with_confirm(conn, 'commit', timeout=60, allow_confirm=True)

        if dtype.startswith('cisco'):
            if 'xr' in dtype:
                out = _send_with_confirm(conn, 'commit', timeout=60, allow_confirm=True)
                out += '\n' + conn.send_command_timing(
                    'end', read_timeout=15,
                    strip_prompt=False, strip_command=False,
                )
                return out

            if 'nxos' in dtype:
                out = conn.send_command_timing(
                    'end', read_timeout=15,
                    strip_prompt=False, strip_command=False,
                )
                out += '\n' + _send_with_confirm(
                    conn, 'copy running-config startup-config', timeout=30,
                    allow_confirm=True,
                )
                return out

            out = conn.send_command_timing(
                'end', read_timeout=15,
                strip_prompt=False, strip_command=False,
            )
            out += '\n' + _send_with_confirm(conn, 'write memory', timeout=30, allow_confirm=True)
            return out

        if dtype.startswith('huawei'):
            out = ''

            if dtype in ('huawei_vrp8', 'huawei_vrpv8'):
                out += _send_with_confirm(conn, 'commit', timeout=60, allow_confirm=True)
                out += '\n'

            out += conn.send_command_timing(
                'return', read_timeout=15,
                strip_prompt=False, strip_command=False,
            )
            out += '\n'

            out += _send_with_confirm(conn, 'save', timeout=30, allow_confirm=True)
            return out

        if dtype.startswith(('hp', 'h3c')):
            out = conn.send_command_timing(
                'return', read_timeout=15,
                strip_prompt=False, strip_command=False,
            )
            out += '\n' + _send_with_confirm(conn, 'save', timeout=30, allow_confirm=True)
            return out

        return conn.save_config()

    except Exception as e:
        raise RuntimeError(f'保存失败：{e}')


def close_config_session(session_id):
    with _SESSION_LOCK:
        sess = _CONFIG_SESSIONS.pop(session_id, None)
    with _SESSION_EXEC_GUARD:
        _SESSION_EXEC_LOCKS.pop(session_id, None)
    if sess:
        try:
            sess['conn'].disconnect()
        except Exception:
            pass


def _find_backup_cmd(device_type):
    cmd = BACKUP_CMDS.get(device_type)
    if cmd:
        return cmd
    prefix = device_type.split('_')[0]
    for k, v in BACKUP_CMDS.items():
        if k.startswith(prefix):
            return v
    return None


def backup_device_config(device):
    base = {
        'host': device.ip_address,
        'username': device.username,
        'password': device.password,
        'port': device.port,
        'timeout': 15,
        'disabled_algorithms': DISABLED_ALGORITHMS_FOR_LEGACY,
    }

    device_type = device.netmiko_type
    if not device_type:
        device_type = _detect_device_type(
            device.ip_address, device.username, device.password,
            device.port, timeout=15,
        )
        if not device_type:
            raise RuntimeError(
                '无法识别设备类型，请重新采集设备信息或手动指定驱动。'
            )

    if device_type.startswith('linux'):
        raise RuntimeError('Linux 主机不支持配置备份')

    cmd = _find_backup_cmd(device_type)
    if not cmd:
        raise RuntimeError(f'暂不支持该设备类型的备份：{device_type}')

    conn = _safe_ssh_connect(**{**base, 'device_type': device_type})

    try:
        if device_type.startswith(('cisco', 'hp', 'h3c')):
            try:
                conn.send_command('terminal length 0', read_timeout=10)
            except Exception:
                pass
        elif device_type.startswith('huawei'):
            try:
                conn.send_command('screen-length 0 temporary', read_timeout=10)
            except Exception:
                pass
        elif device_type.startswith('juniper'):
            try:
                conn.send_command('set cli screen-length 0', read_timeout=10)
            except Exception:
                pass

        output = conn.send_command(cmd, read_timeout=120)
    finally:
        try:
            conn.disconnect()
        except Exception:
            pass

    ts = datetime.now().strftime('%Y%m%d-%H%M%S')
    ext = 'set' if device_type.startswith('juniper') else 'cfg'
    filename = f'{device.name}-{ts}.{ext}'

    return filename, output


def _clean_snmp_value(v):
    v = (v or '').strip()
    if len(v) >= 2 and v[0] == '"' and v[-1] == '"':
        v = v[1:-1]
    return v


def _friendly_snmp_error(err, ip, version, v3_user):
    low = (err or '').lower()

    if not err:
        return 'snmp 命令执行失败（无错误输出）'

    if 'timeout' in low or 'no response' in low:
        return (f'Timeout：设备 {ip} 无响应\n'
                f'  排查：\n'
                f'    1) IP 是否可达？ping 一下试试\n'
                f'    2) {("v3 用户名/密码" if version == "3" else "团体名 community")} 是否正确？\n'
                f'    3) 设备上是否配置了 ACL 限制源地址？\n'
                f'    4) 161/udp 是否被防火墙拦截？')

    if 'authentication failure' in low or 'authentication' in low:
        if version == '3':
            return '认证失败：v3 用户名 / 认证密码 / 认证协议 有误'
        return '认证失败：团体名（community）不正确'

    if 'unknown user name' in low or 'unknown user' in low:
        return f'v3 用户不存在：{v3_user}'

    if 'decryption' in low or 'encryption' in low:
        return '加密失败：加密协议 / 加密密码 与设备不一致'

    if 'no such object' in low or 'no such name' in low or 'no such instance' in low:
        return '该 OID 在设备上不存在（noSuchObject / noSuchName）'

    if 'no access' in low or 'authorization' in low:
        return '无访问权限：该 OID 不在团体名 / v3 用户的可见视图中'

    if 'wrong digest' in low:
        return '认证失败：认证密码错误或认证协议不匹配'

    if 'unsupported' in low or 'not supported' in low:
        return f'设备不支持该操作：{err}'

    if 'reason: unknown' in low:
        return f'设备返回未知原因（可能是 OID 不属于该 MIB）：{err}'

    return err


def snmp_query(ip, oid, version='2c', community='public',
               v3_user='', v3_level='noAuthNoPriv',
               v3_auth_proto='MD5', v3_auth_pass='',
               v3_priv_proto='DES', v3_priv_pass='',
               operation='get', timeout=2, retries=1):
    """SNMP 探测：v1/v2c 用纯 Python 标准库 BER 编解码，v3 优先使用本机 net-snmp 命令行。"""
    start = time.time()

    def elapsed_ms():
        return int((time.time() - start) * 1000)

    # 统一校验 IP / OID（v1/v2c 与 v3 都需要），防止非法主机或命令行注入
    import ipaddress
    ip_clean = str(ip).strip()
    try:
        ipaddress.ip_address(ip_clean)
    except ValueError:
        return {'ok': False, 'error': '目标 IP 格式无效', 'elapsed': elapsed_ms()}
    if not re.match(r'^\.?\d+(?:\.\d+)+\.?$', str(oid).strip()):
        return {'ok': False, 'error': 'OID 格式无效（需为数字点分形式）', 'elapsed': elapsed_ms()}

    # v1/v2c：纯 Python 标准库 BER 编解码，EXE 内无需 net-snmp 或第三方依赖
    if str(version) != '3':
        return _snmp_v1v2c_query(
            ip_clean, oid, version=version, community=community,
            operation=operation, timeout=timeout, retries=retries,
            start=start,
        )

    # v3：安全级别与协议白名单校验
    if v3_level not in ('noAuthNoPriv', 'authNoPriv', 'authPriv'):
        return {'ok': False, 'error': 'SNMPv3 安全级别无效', 'elapsed': elapsed_ms()}
    if v3_auth_proto not in ('MD5', 'SHA', 'SHA-224', 'SHA-256', 'SHA-384', 'SHA-512'):
        return {'ok': False, 'error': 'SNMPv3 认证协议无效', 'elapsed': elapsed_ms()}
    if v3_priv_proto not in ('DES', 'AES', 'AES-192', 'AES-256'):
        return {'ok': False, 'error': 'SNMPv3 加密协议无效', 'elapsed': elapsed_ms()}

    # v3：凭据写入 0600 临时 snmp.conf（通过 SNMPCONFPATH 指定），避免密码出现在进程命令行
    import os as _os
    import shutil as _shutil
    import tempfile as _tempfile
    bin_name = 'snmpwalk' if operation == 'walk' else ('snmpgetnext' if operation == 'getnext' else 'snmpget')
    conf_dir = _tempfile.mkdtemp(prefix='naop-snmp-')
    try:
        conf_lines = [
            f'defSecurityName {v3_user or ""}',
            f'defSecurityLevel {v3_level}',
            f'defAuthType {v3_auth_proto}',
            f'defPrivType {v3_priv_proto}',
        ]
        if v3_auth_pass:
            conf_lines.append(f'defAuthPassphrase {v3_auth_pass}')
        if v3_priv_pass:
            conf_lines.append(f'defPrivPassphrase {v3_priv_pass}')
        conf_path = _os.path.join(conf_dir, 'snmp.conf')
        fd = _os.open(conf_path, _os.O_WRONLY | _os.O_CREAT | _os.O_TRUNC, 0o600)
        with _os.fdopen(fd, 'w', encoding='utf-8') as f:
            f.write('\n'.join(conf_lines) + '\n')
        env = dict(_os.environ)
        env['SNMPCONFPATH'] = conf_dir
        cmd = [
            bin_name, '-v', '3', '-l', v3_level,
            '-t', str(max(1, min(10, int(timeout)))),
            '-r', str(max(0, min(3, int(retries)))),
            '-On', f'{ip_clean}:161', oid,
        ]
        try:
            result = subprocess.run(cmd, capture_output=True, text=True,
                                    timeout=timeout * (retries + 1) + 5, env=env)
        except FileNotFoundError:
            return {'ok': False, 'error': f'SNMPv3 需要本机安装 net-snmp（{bin_name}）；SNMP v1/v2c 内置无需安装'}
        except subprocess.TimeoutExpired:
            return {'ok': False, 'error': f'Timeout：设备 {ip} 无响应（检查 IP / 用户 / ACL / 防火墙）', 'elapsed': elapsed_ms()}
    finally:
        _shutil.rmtree(conf_dir, ignore_errors=True)

    if result.returncode != 0:
        return {'ok': False, 'error': _friendly_snmp_error((result.stderr or result.stdout or '').strip(), ip, version, v3_user), 'elapsed': elapsed_ms()}
    stdout = (result.stdout or '').strip()
    if operation == 'walk':
        rows = []
        for line in stdout.splitlines():
            m = re.match(r'^(\S+)\s*=\s*(\S+):\s*(.*)$', line.rstrip())
            if m:
                rows.append({'oid': m.group(1), 'type': m.group(2), 'value': _clean_snmp_value(m.group(3))})
            elif rows:
                rows[-1]['value'] += '\n' + line
        return {'ok': True, 'operation': 'walk', 'results': rows, 'count': len(rows), 'elapsed': elapsed_ms()}
    m = re.match(r'^(\S+)\s*=\s*(\S+):\s*(.*)$', stdout)
    if m:
        return {'ok': True, 'operation': operation, 'oid': m.group(1), 'type': m.group(2), 'value': _clean_snmp_value(m.group(3)), 'elapsed': elapsed_ms()}
    return {'ok': False, 'error': '无返回数据（设备可能不支持该 OID）', 'elapsed': elapsed_ms()}


def _ber_len(n):
    if n < 0x80:
        return bytes([n])
    b = n.to_bytes((n.bit_length() + 7) // 8, 'big')
    return bytes([0x80 | len(b)]) + b


def _ber_tlv(tag, content):
    return bytes([tag]) + _ber_len(len(content)) + content


def _ber_int(value, tag=0x02):
    if value == 0:
        raw = b'\x00'
    elif value > 0:
        raw = value.to_bytes((value.bit_length() + 8) // 8, 'big')
    else:
        n = (-value).to_bytes(((-value).bit_length() + 7) // 8, 'big')
        raw = bytes(b ^ 0xFF for b in n)
        while len(raw) > 1 and raw[0] == 0xFF and (raw[1] & 0x80):
            raw = raw[1:]
        raw = b'\xFF' + raw if not (raw[0] & 0x80) else raw
    return _ber_tlv(tag, raw)


def _ber_oid(oid_str):
    parts = [int(x) for x in str(oid_str).strip().split('.') if x != '']
    if len(parts) < 2:
        raise ValueError('OID 格式无效')
    out = bytearray([parts[0] * 40 + parts[1]])
    for p in parts[2:]:
        chunk = [p & 0x7F]
        p >>= 7
        while p:
            chunk.append((p & 0x7F) | 0x80)
            p >>= 7
        out.extend(reversed(chunk))
    return _ber_tlv(0x06, bytes(out))


def _ber_read(data, pos):
    total = len(data)
    if pos < 0 or pos + 2 > total:
        raise ValueError('SNMP 响应长度不足')
    tag = data[pos]
    length = data[pos + 1]
    pos += 2
    if length & 0x80:
        n = length & 0x7F
        if n == 0 or n > 4 or pos + n > total:
            raise ValueError('SNMP 响应长度字段无效')
        length = int.from_bytes(data[pos:pos + n], 'big')
        pos += n
    if length < 0 or pos + length > total or length > 65535:
        raise ValueError('SNMP 响应内容越界')
    return tag, data[pos:pos + length], pos + length


def _ber_oid_str(content):
    parts = []
    first = content[0]
    parts.extend([first // 40, first % 40])
    val = 0
    for b in content[1:]:
        val = (val << 7) | (b & 0x7F)
        if not (b & 0x80):
            parts.append(val)
            val = 0
    return '.'.join(str(p) for p in parts)


_SNMP_TYPE_NAMES = {
    0x02: 'INTEGER', 0x04: 'OCTET STRING', 0x06: 'OBJECT IDENTIFIER',
    0x30: 'SEQUENCE', 0x40: 'IpAddress', 0x41: 'Counter32',
    0x42: 'Gauge32', 0x43: 'TimeTicks', 0x44: 'Opaque',
    0x46: 'Counter64', 0x80: 'NoSuchObject',
    0x81: 'NoSuchInstance', 0x82: 'EndOfMibView',
}


def _snmp_pdu(pdu_tag, req_id, oid):
    varbind = _ber_tlv(0x30, _ber_oid(oid) + _ber_tlv(0x05, b''))
    body = _ber_int(req_id) + _ber_int(0) + _ber_int(0) + _ber_tlv(0x30, varbind)
    return _ber_tlv(pdu_tag, body)


def _snmp_packet(version, community, pdu):
    ver = 0 if str(version) == '1' else 1
    body = _ber_int(ver) + _ber_tlv(0x04, (community or 'public').encode('utf-8')) + pdu
    return _ber_tlv(0x30, body)


def _snmp_parse_packet(data, oid, expected_req_id=None):
    tag, body, _ = _ber_read(data, 0)
    if tag != 0x30:
        raise ValueError('无效 SNMP 响应')
    _, _, pos = _ber_read(body, 0)          # version
    _, _, pos = _ber_read(body, pos)        # community
    pdu_tag, pdu, _ = _ber_read(body, pos)
    if pdu_tag != 0xA2:
        raise ValueError('非 GetResponse PDU')
    req_tag, req_content, pdu_pos = _ber_read(pdu, 0)  # request-id
    if req_tag != 0x02:
        raise ValueError('SNMP request-id 无效')
    if expected_req_id is not None:
        resp_id = int.from_bytes(req_content, 'big', signed=True)
        if resp_id != expected_req_id:
            raise ValueError('SNMP 响应 request-id 不匹配')
    err_tag, err_content, pdu_pos = _ber_read(pdu, pdu_pos)
    error_status = int.from_bytes(err_content, 'big') if err_content else 0
    _, _, pdu_pos = _ber_read(pdu, pdu_pos) # error-index
    _, vbs, _ = _ber_read(pdu, pdu_pos)
    rows = []
    p = 0
    while p < len(vbs):
        _, vb, p = _ber_read(vbs, p)
        oid_tag, oid_content, vp = _ber_read(vb, 0)
        val_tag, val_content, _ = _ber_read(vb, vp)
        rows.append({
            'oid': _ber_oid_str(oid_content) if oid_tag == 0x06 else str(oid),
            'type': _SNMP_TYPE_NAMES.get(val_tag, 'UNKNOWN'),
            'value': _clean_snmp_value(_ber_decode_value(val_tag, val_content)),
        })
    return error_status, rows


def _ber_decode_value(tag, content):
    if tag == 0x02:
        return str(int.from_bytes(content, 'big', signed=True))
    if tag in (0x41, 0x42, 0x43, 0x46):
        return str(int.from_bytes(content, 'big'))
    if tag == 0x40:
        return '.'.join(str(b) for b in content)
    if tag == 0x06:
        return _ber_oid_str(content)
    if tag == 0x04:
        return content.decode('utf-8', errors='replace')
    if tag in (0x80, 0x81, 0x82):
        return _SNMP_TYPE_NAMES.get(tag, '?')
    return content.hex()


def _snmp_v1v2c_query(ip, oid, version='2c', community='public',
                      operation='get', timeout=2, retries=1, start=None):
    start = start or time.time()
    pdu_tag = 0xA1 if operation in ('walk', 'getnext') else 0xA0
    req_id = int(time.time() * 1000) % 2147483647
    rows = []
    prefix = str(oid).rstrip('.')
    cur_oid = oid
    max_rows = 200

    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.settimeout(max(1, int(timeout)))
            for _ in range(max_rows):
                packet = _snmp_packet(version, community, _snmp_pdu(pdu_tag, req_id, cur_oid))
                sock.sendto(packet, (ip, 161))
                data = None
                for _r in range(max(0, int(retries)) + 1):
                    try:
                        data, _ = sock.recvfrom(65535)
                        break
                    except socket.timeout:
                        pass
                if data is None:
                    return {
                        'ok': False,
                        'error': _friendly_snmp_error(f'Timeout：设备 {ip} 无响应', ip, version, ''),
                        'elapsed': int((time.time() - start) * 1000),
                    }
                error_status, parsed = _snmp_parse_packet(data, cur_oid, expected_req_id=req_id)
                if error_status:
                    return {
                        'ok': False,
                        'error': _friendly_snmp_error(f'SNMP errorStatus={error_status}', ip, version, ''),
                        'elapsed': int((time.time() - start) * 1000),
                    }
                if not parsed:
                    break
                row = parsed[0]
                if row['type'] in ('NoSuchObject', 'NoSuchInstance', 'EndOfMibView'):
                    break
                if operation == 'walk' and not row['oid'].startswith(prefix):
                    break
                rows.append(row)
                req_id = (req_id + 1) % 2147483647
                if operation != 'walk':
                    break
                cur_oid = row['oid']
    except Exception as e:
        return {
            'ok': False,
            'error': _friendly_snmp_error(f'无法连接设备 {ip}:161（{e}）', ip, version, ''),
            'elapsed': int((time.time() - start) * 1000),
        }

    elapsed = int((time.time() - start) * 1000)
    if operation == 'walk':
        return {'ok': True, 'operation': 'walk', 'results': rows, 'count': len(rows), 'elapsed': elapsed}
    if not rows:
        return {'ok': False, 'error': '无返回数据（设备可能不支持该 OID）', 'elapsed': elapsed}
    row = rows[0]
    return {
        'ok': True, 'operation': operation, 'oid': row['oid'],
        'type': row['type'], 'value': row['value'], 'elapsed': elapsed,
    }


def snmp_get(ip, community, oid, timeout=2, retries=1, version='2c'):
    return snmp_query(
        ip, oid,
        version=version,
        community=community,
        operation='get',
        timeout=timeout,
        retries=retries,
    )


def _decode_bytes(data):
    if isinstance(data, str):
        return data
    for enc in ('utf-8', 'gbk', 'cp936', 'latin-1'):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode('utf-8', errors='replace')


def _is_ipv4(s):
    if not re.match(r'^(\d{1,3}\.){3}\d{1,3}$', s):
        return False
    return all(0 <= int(n) <= 255 for n in s.split('.'))


def _parse_ping_windows(text, expected_count):
    times = [None] * expected_count
    idx = 0
    for line in text.splitlines():
        line_lower = line.lower()
        if ('来自' in line and '回复' in line) or 'reply from' in line_lower:
            m = (re.search(r'时间[=<]\s*(\d+)\s*ms', line) or
                 re.search(r'time[=<]\s*(\d+)\s*ms', line_lower))
            if m:
                if idx < expected_count:
                    times[idx] = int(m.group(1))
                idx += 1
                continue
            if '时间<1ms' in line or 'time<1ms' in line_lower:
                if idx < expected_count:
                    times[idx] = 1
                idx += 1
                continue
        if '请求超时' in line or 'request timed out' in line_lower:
            if idx < expected_count:
                times[idx] = None
            idx += 1
    return times


def _parse_ping_unix(text, expected_count):
    times = [None] * expected_count
    for line in text.splitlines():
        m = re.search(r'icmp_seq[=:](\d+).*?time[=<](\d+\.?\d*)\s*ms', line)
        if m:
            idx = int(m.group(1)) - 1
            if 0 <= idx < expected_count:
                times[idx] = int(round(float(m.group(2))))
    return times


def icmp_ping(host, count=4, timeout_ms=1000, size=56):
    host = (host or '').strip()
    if not host:
        return {'ok': False, 'error': '目标地址为空'}

    count = max(1, min(20, int(count)))
    timeout_ms = max(100, min(10000, int(timeout_ms)))
    size = max(8, min(65500, int(size)))

    is_domain = False
    ip = host
    if not _is_ipv4(host):
        is_domain = True
        try:
            ip = socket.gethostbyname(host)
        except socket.gaierror:
            return {'ok': False, 'error': f'域名解析失败：{host}'}

    system = platform.system().lower()

    if system == 'windows':
        cmd = ['ping', '-n', str(count), '-w', str(timeout_ms),
               '-l', str(size), ip]
    else:
        sec = max(1, int(timeout_ms / 1000))
        cmd = ['ping', '-c', str(count), '-W', str(sec),
               '-s', str(size), ip]

    start = time.time()
    total_timeout = count * (timeout_ms / 1000 + 1) + 5

    try:
        result = subprocess.run(cmd, capture_output=True, timeout=total_timeout)
    except subprocess.TimeoutExpired:
        return {'ok': False, 'error': 'ping 命令执行超时'}
    except FileNotFoundError:
        return {'ok': False, 'error': '系统未找到 ping 命令'}

    elapsed = int((time.time() - start) * 1000)

    out = _decode_bytes(result.stdout) + '\n' + _decode_bytes(result.stderr)

    if system == 'windows':
        times = _parse_ping_windows(out, count)
    else:
        times = _parse_ping_unix(out, count)

    recv = sum(1 for t in times if t is not None)

    if recv == 0:
        low = out.lower()
        if ('could not find host' in low
                or 'unknown host' in low
                or 'name or service not known' in low):
            return {'ok': False, 'error': f'无法解析主机：{host}',
                    'ip': ip, 'is_domain': is_domain, 'elapsed': elapsed}
        if 'destination host unreachable' in low or '无法访问目标主机' in out:
            return {'ok': False, 'error': '目标主机不可达',
                    'ip': ip, 'is_domain': is_domain, 'elapsed': elapsed}
        if 'general failure' in low or '一般故障' in out:
            return {'ok': False, 'error': '常规网络故障（检查本机网络）',
                    'ip': ip, 'is_domain': is_domain, 'elapsed': elapsed}

    sent = count
    loss = int(round((sent - recv) / sent * 100)) if sent else 0
    valid = [t for t in times if t is not None]

    resp = {
        'ok': True,
        'ip': ip,
        'is_domain': is_domain,
        'times': times,
        'sent': sent,
        'recv': recv,
        'loss': loss,
        'elapsed': elapsed,
    }

    if valid:
        resp['min'] = min(valid)
        resp['avg'] = round(sum(valid) / len(valid), 1)
        resp['max'] = max(valid)

    return resp


def collect_lldp_neighbors(device):
    dtype = device.netmiko_type
    if not dtype or dtype.startswith('linux'):
        return []

    base = {
        'host': device.ip_address,
        'username': device.username,
        'password': device.password,
        'port': device.port,
        'timeout': 15,
        'disabled_algorithms': DISABLED_ALGORITHMS_FOR_LEGACY,
    }

    try:
        conn = _safe_ssh_connect(**{**base, 'device_type': dtype})
    except Exception as e:
        logger.info(f'[LLDP] {device.name} 连接失败: {e}')
        return []

    try:
        if dtype.startswith('huawei'):
            out = conn.send_command('display lldp neighbor brief',
                                    read_timeout=30)
            logger.debug(f'[LLDP] {device.name} 原始输出:\n{out}')
            items = _parse_huawei_lldp(out)
        elif dtype.startswith('cisco'):
            out = conn.send_command('show lldp neighbors', read_timeout=30)
            logger.debug(f'[LLDP] {device.name} 原始输出:\n{out}')
            items = _parse_cisco_lldp(out)
        elif dtype.startswith('juniper'):
            out = conn.send_command('show lldp neighbors', read_timeout=30)
            logger.debug(f'[LLDP] {device.name} 原始输出:\n{out}')
            items = _parse_juniper_lldp(out)
        elif dtype.startswith(('hp', 'h3c')):
            out = conn.send_command('display lldp neighbor-information list',
                                    read_timeout=30)
            logger.debug(f'[LLDP] {device.name} 原始输出:\n{out}')
            items = _parse_h3c_lldp(out)
        else:
            items = []
        # 统一在采集源头归一化对端端口（如 Juniper ifIndex 528 → ge-0/0/1），
        # 让拓扑、端口台账、设备详情等所有消费方都拿到真实接口名
        return _normalize_lldp_items(items)
    except Exception as e:
        logger.info(f'[LLDP] {device.name} 采集异常: {e}')
        return []
    finally:
        try:
            conn.disconnect()
        except Exception:
            pass

    return []


def collect_aggregations(device):
    dtype = device.netmiko_type
    if not dtype or dtype.startswith('linux'):
        return {}

    base = {
        'host': device.ip_address,
        'username': device.username,
        'password': device.password,
        'port': device.port,
        'timeout': 15,
        'device_type': dtype,
        'disabled_algorithms': DISABLED_ALGORITHMS_FOR_LEGACY,
    }

    try:
        conn = _safe_ssh_connect(**base)
    except Exception as e:
        logger.info(f'[LAG] {device.name} 连接失败: {e}')
        return {}

    try:
        if dtype.startswith('huawei'):
            try:
                conn.send_command('screen-length 0 temporary', read_timeout=10)
            except Exception:
                pass

        if dtype.startswith('cisco'):
            return _parse_cisco_lag(conn)
        elif dtype.startswith('huawei'):
            return _parse_huawei_lag(conn)
        elif dtype.startswith(('hp', 'h3c')):
            return _parse_h3c_lag(conn)
        elif dtype.startswith('juniper'):
            return _parse_juniper_lag(conn)
    except Exception as e:
        logger.info(f'[LAG] {device.name} 采集异常: {e}')
        return {}
    finally:
        try:
            conn.disconnect()
        except Exception:
            pass

    return {}


def _parse_cisco_lag(conn):
    out = conn.send_command('show etherchannel summary', read_timeout=30)
    result = {}

    for line in out.splitlines():
        line = line.strip()
        if not line:
            continue
        if line.startswith('Group'):
            continue
        if line.startswith('------'):
            continue
        if line.startswith('Flags:'):
            continue
        if line.startswith('Number of channel-groups'):
            continue

        m = re.match(r'^\d+\s+(\S+?)\(([\w\*]+)\)\s+(\S*)\s+(.+)$', line)
        if not m:
            continue

        group_name = m.group(1)
        protocol = m.group(3).upper()
        members_raw = m.group(4)

        if protocol == 'PAGP':
            logger.info(f'[LAG-CISCO] 跳过 PAgP: {group_name}')
            continue

        members = re.findall(r'(\S+?)\(P\)', members_raw)
        if members:
            result[group_name] = members
            logger.info(f'[LAG-CISCO] {group_name} '
                  f'({protocol or "Static"}): {members}')

    return result


def _parse_huawei_lag(conn):
    out = conn.send_command('display eth-trunk', read_timeout=30)

    result = {}
    current_group = None

    for line in out.splitlines():
        line = line.rstrip()
        if not line.strip():
            continue

        m = re.match(r'^(Eth-Trunk\d+)', line, re.IGNORECASE)
        if m:
            current_group = m.group(1)
            result[current_group] = []
            continue

        if not current_group:
            continue

        parts = line.strip().split()
        if len(parts) >= 2:
            port_name_raw = parts[0]
            status = parts[1].lower()

            if re.match(r'^[A-Za-z]', port_name_raw) and any(c.isdigit() for c in port_name_raw):
                if status in ('selected', 'up', 'unselect', 'down'):
                    port_name = re.sub(r'\(.*?\)', '', port_name_raw)
                    if status in ('selected', 'up'):
                        result[current_group].append(port_name)

    result = {g: m for g, m in result.items() if m}

    if result:
        for g, m in result.items():
            logger.info(f'[LAG-HUAWEI] 成功解析 {g}: {m}')
    else:
        logger.debug('[LAG-HUAWEI] 未解析到任何有效聚合组')

    return result


def _parse_h3c_lag(conn):
    out = conn.send_command('display link-aggregation verbose', read_timeout=30)
    result = {}

    current_group = None
    in_members = False

    for line in out.splitlines():
        line = line.rstrip()

        m = re.match(r'^Aggregate Interface:\s+(\S+)', line)
        if m:
            current_group = m.group(1)
            result[current_group] = []
            in_members = False
            continue

        if line.strip().startswith('Port') and 'Status' in line:
            in_members = True
            continue

        if line.strip().startswith((
                'Aggregation Mode:', 'Loadsharing', 'Management VLANs',
                'Port Status', 'Port:', 'Flags:',
                'A --', 'B --', 'C --', 'D --',
                'E --', 'F --', 'G --', 'H --',
                'Aggregation Interface Type',
                'BAGG --', 'Actor System ID')):
            continue

        if in_members and current_group:
            m = re.match(r'^\s*(\S+?)(?:\([\w]+\))?\s+(S|U|I)\s+', line)
            if m and m.group(2) == 'S':
                result[current_group].append(m.group(1))

    result = {g: m for g, m in result.items() if m}
    for g, m in result.items():
        logger.info(f'[LAG-H3C] {g}: {m}')

    return result


def _parse_juniper_lag(conn):
    out = conn.send_command('show lacp interfaces', read_timeout=30)
    result = {}

    current_group = None
    actor_members = set()

    for line in out.splitlines():
        line = line.rstrip()

        m = re.match(r'^Aggregated interface:\s+(\S+)', line)
        if m:
            if current_group and actor_members:
                result[current_group] = sorted(actor_members)
            current_group = m.group(1)
            actor_members = set()
            continue

        m = re.match(r'^\s+(\S+)\s+Actor\s+', line)
        if m:
            actor_members.add(m.group(1))

    if current_group and actor_members:
        result[current_group] = sorted(actor_members)

    for g, m in result.items():
        logger.info(f'[LAG-JUNIPER] {g}: {m}')

    return result


_CISCO_INTF_RE = re.compile(
    r'(?:'
    r'HundredGigE(?:thernet)?|'
    r'FortyGigabitEthernet|'
    r'TwentyFiveGigE(?:thernet)?|'
    r'TenGigabitEthernet|'
    r'GigabitEthernet|'
    r'FastEthernet|'
    r'Ethernet|'
    r'Port-?channel|'
    r'Loopback|'
    r'Vlan|'
    r'Tunnel|'
    r'Serial|'
    r'Hu\d+(?:/\d+)*|'
    r'Fo\d+(?:/\d+)*|'
    r'Te\d+(?:/\d+)*|'
    r'Tw\d+(?:/\d+)*|'
    r'Gi\d+(?:/\d+)*|'
    r'Fa\d+(?:/\d+)*|'
    r'Et\d+(?:/\d+)*|'
    r'Po\d+(?:/\d+)*|'
    r'Lo\d+(?:/\d+)*|'
    r'Tu\d+(?:/\d+)*|'
    r'Se\d+(?:/\d+)*'
    r')',
    re.IGNORECASE,
)


def _split_device_and_intf(s):
    if not s:
        return s, None
    last = None
    for m in _CISCO_INTF_RE.finditer(s):
        last = m
    if not last or last.start() <= 0:
        return s.strip(), None
    return s[:last.start()].strip(), s[last.start():].strip()


def _parse_huawei_lldp(text):
    out = []
    for raw in text.splitlines():
        line = raw.rstrip()
        if not line.strip():
            continue

        stripped = line.strip()

        if stripped.lower().startswith('local'):
            continue
        if set(stripped) <= set('- '):
            continue
        if re.match(r'^\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2}', stripped):
            continue

        parts = stripped.split()
        if len(parts) < 3:
            logger.info(f'[LLDP-PARSE] 字段不足，跳过: {line!r}')
            continue

        local_port = parts[0]
        neighbor_name = ''
        neighbor_port = ''

        if parts[1].isdigit():
            if len(parts) >= 4:
                neighbor_port = parts[2]
                neighbor_name = parts[3]
            else:
                neighbor_port = parts[2]

        else:
            neighbor_name = parts[1]
            neighbor_port = parts[2]

        if not neighbor_name or not neighbor_port:
            logger.info(f'[LLDP-PARSE] 无法完整解析: {line!r}')
            continue

        out.append({
            'local_port': local_port,
            'neighbor_name': neighbor_name,
            'neighbor_port': neighbor_port,
        })

    return out


def _parse_cisco_lldp(text):
    out = []
    for line in text.splitlines():
        if not line.strip():
            continue
        stripped = line.strip()

        if stripped.startswith('Device ID'):
            continue
        if stripped.startswith('Capability codes'):
            continue
        if stripped.startswith('(R) Router'):
            continue
        if stripped.startswith('(W) WLAN'):
            continue
        if set(stripped) <= set('- '):
            continue
        if stripped.startswith('Total entries'):
            continue

        m = re.search(r'(\d+)\s+([A-Z]\S*)\s+(\S+)\s*$', line)
        if not m:
            logger.info(f'[LLDP-PARSE-CISCO] 未识别行: {line!r}')
            continue

        port_id = m.group(3)
        head = line[:m.start()].rstrip()

        dev, intf = _split_device_and_intf(head)
        if intf:
            device_id = dev
            local_intf = intf
        else:
            parts = head.split()
            if len(parts) >= 2:
                device_id = ' '.join(parts[:-1])
                local_intf = parts[-1]
            elif len(parts) == 1:
                device_id = parts[0]
                local_intf = ''
            else:
                device_id = ''
                local_intf = ''

        if not device_id or not local_intf:
            parts = stripped.split()
            if len(parts) >= 4:
                device_id = parts[0]
                local_intf = parts[1]
                port_id = parts[-1]
            else:
                logger.info(f'[LLDP-PARSE-CISCO] 未识别行: {line!r}')
                continue

        out.append({
            'local_port': local_intf,
            'neighbor_name': device_id,
            'neighbor_port': port_id,
        })
        logger.info(f'[LLDP-PARSE-CISCO] 本地={local_intf} → {device_id} ({port_id})')

    return out


def _parse_juniper_lldp(text):
    out = []
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith('Local Interface') or line.startswith('---'):
            continue
        parts = line.split()
        if len(parts) >= 5:
            out.append({
                'local_port': parts[0],
                'neighbor_name': parts[-1],
                'neighbor_port': parts[3],
            })
    return out


def _parse_h3c_lldp(text):
    out = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        if line.startswith('Local Interface'):
            continue
        if line.startswith('Chassis ID'):
            continue
        if line.startswith('#'):
            continue
        if line.startswith('Default'):
            continue
        if set(line) <= set('- '):
            continue

        parts = line.split()
        if len(parts) < 4:
            logger.info(f'[LLDP-PARSE-H3C] 未识别行: {line!r}')
            continue

        local_port = parts[0]
        neighbor_port = parts[2]
        neighbor_name = parts[-1]

        out.append({
            'local_port': local_port,
            'neighbor_name': neighbor_name,
            'neighbor_port': neighbor_port,
        })
        logger.info(f'[LLDP-PARSE-H3C] 本地={local_port} → {neighbor_name} ({neighbor_port})')

    return out


_TOPO_CACHE = {'data': None, 'ts': 0}
_TOPO_TTL = 3600
_TOPO_BUILD_LOCK = threading.Lock()
_TOPO_REFRESHING = threading.Event()


def invalidate_topology_cache():
    """设备增删改或 IP 变更后立即失效拓扑缓存（仅替换缓存引用，不等待正在进行的构建）。"""
    _TOPO_CACHE['data'] = None
    _TOPO_CACHE['ts'] = 0


def _device_status(d):
    from .views.common import _compute_device_status
    status, _ = _compute_device_status(d)
    return status


def _normalize_name(name):
    if not name:
        return ''
    return str(name).strip().lower().split('.')[0]


def _norm_intf(port):
    if not port:
        return ''
    s = str(port).strip().lower()

    for prefix in (
            'hundredgige', 'hu',
            'fortygigabitethernet', 'fo',
            'twentyfivegige', 'twe',
            'tengigabitethernet', 'te',
            'gigabitethernet', 'gi', 'ge',
            'fastethernet', 'fa', 'fe',
            'ethernet', 'eth', 'et',
            'port-channel', 'po',
            'eth-trunk', 'ethtrunk',
            'meth', 'mgmt',
    ):
        if s.startswith(prefix):
            rest = s[len(prefix):]
            if rest and (rest[0].isdigit() or rest[0] in '-/:'):
                s = rest
                break

    s = s.lstrip('-/:')
    return s


def _lookup_peer(neighbor_name, by_name_exact, by_name_norm, by_ip):
    if not neighbor_name:
        return None

    name = neighbor_name.strip()

    if name in by_ip:
        return by_ip[name]

    lower = name.lower()
    if lower in by_name_exact:
        return by_name_exact[lower]

    short = _normalize_name(name)
    if short in by_name_norm:
        return by_name_norm[short]

    return None


def _find_lag_group(port, device_aggs):
    if not port or not device_aggs:
        return None, 0
    p_norm = _norm_intf(port)
    for group_name, members in device_aggs.items():
        for m in members:
            if _norm_intf(m) == p_norm:
                return group_name, len(members)
    return None, 0


def _lookup_intf_rate(intf_rates, port):
    if not intf_rates or not port:
        return {}

    if port in intf_rates:
        return intf_rates[port]

    p_low = str(port).lower()
    for name, rate in intf_rates.items():
        if name.lower() == p_low:
            return rate

    p_norm = _norm_intf(port)
    for name, rate in intf_rates.items():
        if _norm_intf(name) == p_norm:
            return rate

    p_tail = re.sub(r'^[a-zA-Z\-]+', '', str(port))
    if p_tail:
        for name, rate in intf_rates.items():
            n_tail = re.sub(r'^[a-zA-Z\-]+', '', name)
            if n_tail and n_tail == p_tail:
                return rate

    return {}


def _refresh_topology_async():
    """后台重建拓扑缓存；同一时刻最多一个刷新线程。"""
    if _TOPO_REFRESHING.is_set():
        return

    def _run():
        try:
            build_topology(force=True)
        except Exception as e:
            logger.warning('[topo] 后台刷新失败: %s', e)
        finally:
            _TOPO_REFRESHING.clear()

    _TOPO_REFRESHING.set()
    threading.Thread(target=_run, daemon=True, name='naop-topo-refresh').start()


def build_topology(force=False):
    """读取拓扑数据。

    - 非 force 且缓存有效：直接返回，不加构建锁；
    - 非 force 且缓存过期：立即返回旧缓存并后台异步重建，避免普通页面请求被强制采集长时间挂起；
    - force（后台任务）：串行重建并原子替换缓存引用。
    """
    now = time.time()
    cached = _TOPO_CACHE['data']
    if not force:
        if cached and now - _TOPO_CACHE['ts'] < _TOPO_TTL:
            return cached
        if cached:
            _refresh_topology_async()
            return cached
    with _TOPO_BUILD_LOCK:
        latest = _TOPO_CACHE['data']
        if not force and latest and time.time() - _TOPO_CACHE['ts'] < _TOPO_TTL:
            return latest
        return _build_topology_locked(time.time())


def _build_topology_locked(now):
    from .models import Device

    # 拓扑节点以管理 IP 作为唯一标识，排除无 IP 设备避免 id=None 冲突
    devices = list(Device.objects.filter(is_managed=True, ip_address__isnull=False))

    by_name_exact = {d.name.lower(): d for d in devices if d.name}
    by_name_norm = {}
    for d in devices:
        if d.name:
            by_name_norm.setdefault(_normalize_name(d.name), d)
    by_ip = {d.ip_address: d for d in devices}

    nodes = []
    for d in devices:
        nodes.append({
            'id': d.ip_address,
            'name': d.name,
            'type': d.device_category,
            'vendor': d.vendor or '—',
            'model': d.model or '—',
            'ip': d.ip_address,
            'status': _device_status(d),
        })

    ssh_devices = [
        d for d in devices
        if d.netmiko_type and not d.netmiko_type.startswith('linux')
    ]

    # 统一并发池采集 LLDP、聚合与带宽，避免逐台串行阻塞数十分钟
    def _safe_collect(fn, d):
        try:
            return fn(d)
        except Exception as e:
            logger.warning('[topo] %s 采集失败: %s', d.name, e)
            return {}

    neighbor_map = {}
    agg_map = {}
    intf_map = {}
    if ssh_devices:
        with ThreadPoolExecutor(max_workers=8) as ex:
            futures = {}
            for d in ssh_devices:
                futures[ex.submit(_safe_collect, collect_lldp_neighbors, d)] = ('lldp', d)
                futures[ex.submit(_safe_collect, collect_aggregations, d)] = ('agg', d)
                futures[ex.submit(_safe_collect, _collect_intf_safe, d)] = ('intf', d)
            for f in as_completed(futures, timeout=300):
                kind, d = futures[f]
                try:
                    res = f.result()
                except Exception as e:
                    logger.warning('[topo] %s %s 线程异常: %s', d.name, kind, e)
                    continue
                if kind == 'lldp':
                    neighbor_map[d.id] = res if isinstance(res, list) else []
                elif kind == 'agg':
                    agg_map[d.ip_address] = res if isinstance(res, dict) else {}
                elif kind == 'intf':
                    if isinstance(res, tuple) and len(res) == 2:
                        intf_map[res[0]] = res[1]
                    elif isinstance(res, dict):
                        intf_map[d.id] = res

    peer_report_index = {}
    for peer_dev in devices:
        if peer_dev.id not in neighbor_map:
            continue
        index = {}
        for nb2 in neighbor_map[peer_dev.id]:
            key = _normalize_name(nb2['neighbor_name'])
            index.setdefault(key, []).append({
                'peer_local': nb2['local_port'],
                'peer_remote': nb2['neighbor_port'],
            })
        peer_report_index[peer_dev.ip_address] = index

    device_neighbors = {}

    for d in devices:
        entries = []
        d_aggs = agg_map.get(d.ip_address, {})

        for nb in neighbor_map.get(d.id, []):
            peer = _lookup_peer(
                nb['neighbor_name'], by_name_exact, by_name_norm, by_ip,
            )
            if not peer or peer.id == d.id:
                continue

            local_port = resolve_lldp_remote_port(d, nb['local_port'])
            remote_port = resolve_lldp_remote_port(peer, nb['neighbor_port'])

            if not local_port:
                continue

            peer_local_real = remote_port or '—'

            if peer.ip_address in peer_report_index:
                index = peer_report_index[peer.ip_address]
                d_key = _normalize_name(d.name)
                candidates = index.get(d_key, [])
                for cand in candidates:
                    cand_remote = resolve_lldp_remote_port(peer, cand['peer_remote'])
                    local_real = resolve_lldp_remote_port(d, local_port)
                    if _norm_intf(cand_remote) == _norm_intf(local_real):
                        peer_local_real = cand['peer_local']
                        break

            a_group, a_members = _find_lag_group(local_port, d_aggs)

            entries.append({
                'peer_ip': peer.ip_address,
                'peer_name': peer.name,
                'local_port': local_port,
                'remote_port': peer_local_real,
                'aggregation': {
                    'isAggregated': bool(a_group),
                    'group': a_group,
                    'memberCount': a_members,
                },
            })

        device_neighbors[d.ip_address] = entries

    raw_links = []
    for d in devices:
        for nb in neighbor_map.get(d.id, []):
            peer = _lookup_peer(
                nb['neighbor_name'], by_name_exact, by_name_norm, by_ip,
            )
            if not peer or peer.id == d.id:
                continue

            local_port = resolve_lldp_remote_port(d, nb['local_port'])
            remote_port = resolve_lldp_remote_port(peer, nb['neighbor_port'])

            if not local_port or not remote_port or remote_port == '0':
                continue

            raw_links.append({
                'a_ip': d.ip_address,
                'b_ip': peer.ip_address,
                'a_port': local_port,
                'b_port': remote_port,
                'a_dev_id': d.id,
                'b_dev_id': peer.id,
            })

    pair_ports = {}
    for r in raw_links:
        pair_key = tuple(sorted([r['a_ip'], r['b_ip']]))
        pair_ports.setdefault(pair_key, {}).setdefault(
            r['a_ip'], []).append(r['a_port'])

    seen = set()
    links = []
    for pair_key, sides in pair_ports.items():
        ip_a, ip_b = pair_key
        a_ports = sides.get(ip_a, [])
        b_ports = sides.get(ip_b, [])

        if a_ports and b_ports:
            n_links = min(len(a_ports), len(b_ports))
        elif a_ports:
            n_links = len(a_ports)
        elif b_ports:
            n_links = len(b_ports)
        else:
            continue

        a_ports_uniq = list(dict.fromkeys(a_ports))
        b_ports_uniq = list(dict.fromkeys(b_ports))

        for i in range(n_links):
            a_port = a_ports_uniq[i] if i < len(a_ports_uniq) else '—'
            b_port = b_ports_uniq[i] if i < len(b_ports_uniq) else '—'

            norm_key = tuple(sorted([
                (ip_a, _norm_intf(a_port)),
                (ip_b, _norm_intf(b_port)),
            ]))
            if norm_key in seen:
                continue
            seen.add(norm_key)

            a_dev = by_ip.get(ip_a)
            b_dev = by_ip.get(ip_b)

            local_rate = (_lookup_intf_rate(intf_map.get(a_dev.id, {}), a_port)
                          if a_dev else {})
            remote_rate = (_lookup_intf_rate(intf_map.get(b_dev.id, {}), b_port)
                           if b_dev else {})

            local_util = max(local_rate.get('in_uti', 0),
                             local_rate.get('out_uti', 0))
            remote_util = max(remote_rate.get('in_uti', 0),
                              remote_rate.get('out_uti', 0))
            util = max(local_util, remote_util)

            a_aggs = agg_map.get(ip_a, {})
            b_aggs = agg_map.get(ip_b, {})

            a_group, a_members = _find_lag_group(a_port, a_aggs)
            b_group, b_members = _find_lag_group(b_port, b_aggs)

            is_aggregated = bool(a_group or b_group)
            lag_group = a_group or b_group
            member_count = max(a_members, b_members)

            links.append({
                'source': ip_a,
                'target': ip_b,
                'localPort': a_port,
                'remotePort': b_port,
                'util': util,
                'localUtil': local_util,
                'remoteUtil': remote_util,
                'localInUtil': local_rate.get('in_uti', 0),
                'localOutUtil': local_rate.get('out_uti', 0),
                'remoteInUtil': remote_rate.get('in_uti', 0),
                'remoteOutUtil': remote_rate.get('out_uti', 0),
                'localSpeed': local_rate.get('speed', '') or '',
                'remoteSpeed': remote_rate.get('speed', '') or '',
                'localStatus': local_rate.get('status', 'unknown'),
                'remoteStatus': remote_rate.get('status', 'unknown'),
                'aggregation': {
                    'isAggregated': is_aggregated,
                    'group': lag_group,
                    'localGroup': a_group,
                    'remoteGroup': b_group,
                    'memberCount': member_count,
                },
            })

    from collections import defaultdict
    lag_groups = defaultdict(list)

    for link in links:
        agg = link.get('aggregation', {})
        if agg.get('isAggregated'):
            key = (
                tuple(sorted([link['source'], link['target']])),
                agg.get('group', ''),
            )
            lag_groups[key].append(link)

    for key, group_links in lag_groups.items():
        n = len(group_links)
        for i, link in enumerate(group_links):
            if n == 1:
                offset = 0
            else:
                offset = (i - (n - 1) / 2) * 16
            link['lagOffset'] = offset
            link['aggregation']['memberCount'] = n
            link['aggregation']['memberIndex'] = i

    data = {
        'nodes': nodes,
        'links': links,
        'device_neighbors': device_neighbors,
    }

    if nodes:
        _TOPO_CACHE['data'] = data
        _TOPO_CACHE['ts'] = now
    else:
        logger.info('[topo] 采集结果为空，跳过缓存')

    return data


def collect_interface_rates(device):
    dtype = device.netmiko_type
    if not dtype or dtype.startswith('linux'):
        return {}

    base = {
        'host': device.ip_address,
        'username': device.username,
        'password': device.password,
        'port': device.port,
        'timeout': 15,
        'device_type': dtype,
        'disabled_algorithms': DISABLED_ALGORITHMS_FOR_LEGACY,
    }

    try:
        conn = _safe_ssh_connect(**base)
    except Exception as e:
        logger.info(f'[intf] {device.name} 连接失败: {e}')
        return {}

    try:
        t0 = time.time()
        result = {}

        if dtype.startswith('huawei'):
            try:
                conn.send_command('screen-length 0 temporary', read_timeout=10)
            except Exception:
                pass

            brief_out = conn.send_command('display interface brief', read_timeout=60)
            full_out = conn.send_command('display interface', read_timeout=180)

            speed_map = _parse_huawei_speed_map(full_out)
            logger.info(f'[intf] {device.name} speed_map 解析到 {len(speed_map)} 个 key')
            if speed_map:
                logger.info(f'[intf] {device.name} speed_map 示例: '
                      f'{list(speed_map.keys())[:6]}')

            result = _parse_huawei_intf_brief(brief_out, speed_map)

        elif dtype.startswith('cisco'):
            if 'nxos' in dtype:
                brief_out = conn.send_command('show interface brief', read_timeout=30)
                result = _parse_cisco_nxos_intf_brief(brief_out)
            else:
                status_out = conn.send_command(
                    'show interfaces | include line protocol|reliability|BW',
                    read_timeout=30)
                status_map = _parse_cisco_ios_intf_status(status_out)

                out = conn.send_command('show interfaces', read_timeout=120)
                result = _parse_cisco_ios_intf_rates(out, status_map)

        elif dtype.startswith('juniper'):
            out = conn.send_command('show interfaces statistics', read_timeout=90)
            result = _parse_juniper_intf_rates(out)
            _JUNIPER_IFINDEX_CACHE[device.ip_address] = _parse_juniper_ifindex_map(out)

        elif dtype.startswith(('hp', 'h3c')):
            out = conn.send_command('display interface', read_timeout=90)
            result = _parse_h3c_intf_rates(out)

        elapsed = int((time.time() - t0) * 1000)
        logger.info(f'[intf] {device.name} ({dtype}) 采集 {len(result)} 个接口，'
              f'耗时 {elapsed} ms')

        _add_intf_aliases(result)

        return result

    except Exception as e:
        logger.info(f'[intf] {device.name} 采集异常: {e}')
        return {}
    finally:
        try:
            conn.disconnect()
        except Exception:
            pass


def _parse_huawei_intf_brief(text, speed_map=None):
    speed_by_digits = {}
    if speed_map:
        for k, v in speed_map.items():
            m = re.match(r'^[A-Za-z][A-Za-z\-]*?(\d.*)$', k)
            if m:
                speed_by_digits.setdefault(m.group(1), v)

    def _lookup_speed(name):
        if not speed_map:
            return ''
        if name in speed_map:
            return speed_map[name]
        low = name.lower()
        for k, v in speed_map.items():
            if k.lower() == low:
                return v
        m = re.match(r'^[A-Za-z][A-Za-z\-]*?(\d.*)$', name)
        if m:
            return speed_by_digits.get(m.group(1), '')
        return ''

    result = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith('Interface') or line.startswith('PHY:'):
            continue
        if set(line) <= set('- '):
            continue

        parts = line.split()
        if len(parts) < 5:
            continue

        name = parts[0]
        phy = parts[1]

        in_uti = None
        out_uti = None
        for tok in parts[2:]:
            if tok.endswith('%'):
                v = _to_float(tok.rstrip('%'))
                if in_uti is None:
                    in_uti = v
                elif out_uti is None:
                    out_uti = v
                else:
                    break

        speed = _lookup_speed(name)

        entry = {
            'status': 'up' if phy == 'up' else 'down',
            'in_uti': in_uti if in_uti is not None else 0,
            'out_uti': out_uti if out_uti is not None else 0,
            'speed': speed or '',
        }

        result[name] = entry
    return result


def _huawei_short_name(full):
    if not full:
        return ''
    m = re.match(r'^([A-Za-z][A-Za-z\-]*?)(\d.*)$', full)
    if not m:
        return ''
    prefix = m.group(1).lower()
    digits = m.group(2)

    if prefix.startswith('hundredgig'):    return '100GE' + digits
    if prefix.startswith('fortygig'):      return '40GE' + digits
    if prefix.startswith('twentyfivegig'): return '25GE' + digits
    if prefix.startswith('tengig'):        return '10GE' + digits
    if prefix.startswith('xgigabit'):      return 'XGE' + digits
    if prefix.startswith('gigabit'):       return 'GE' + digits
    if prefix.startswith('fastethernet'):  return 'FE' + digits
    if prefix.startswith('ethernet'):      return 'Eth' + digits
    if prefix.startswith('managementeth'): return 'MEth' + digits
    if prefix.startswith('meth'):          return 'MEth' + digits
    return ''


def _huawei_speed_from_bw(bw_str):
    if not bw_str:
        return ''
    m = re.match(r'^(\d+(?:\.\d+)?)\s*([GMK])?bps?$', bw_str.strip(), re.IGNORECASE)
    if not m:
        m2 = re.match(r'^(\d+(?:\.\d+)?)([GMK])?$', bw_str.strip(), re.IGNORECASE)
        if not m2:
            return ''
        val = float(m2.group(1))
        unit = (m2.group(2) or 'M').upper()
    else:
        val = float(m.group(1))
        unit = (m.group(2) or 'M').upper()

    if unit == 'G':
        mbps = val * 1000
    elif unit == 'K':
        mbps = val / 1000
    else:  # M
        mbps = val

    if mbps >= 100000:
        return '100G'
    elif mbps >= 40000:
        return '40G'
    elif mbps >= 25000:
        return '25G'
    elif mbps >= 10000:
        return '10G'
    elif mbps >= 1000:
        return f'{round(mbps / 1000)}G'
    elif mbps >= 100:
        return f'{round(mbps)}M'
    else:
        return f'{round(mbps)}M'


def _huawei_normalize(name):
    if not name:
        return ''
    m = re.match(r'^[A-Za-z][A-Za-z\-]*?(\d.*)$', name.strip())
    return m.group(1) if m else ''


def _huawei_speed_from_name(name):
    if not name:
        return ''
    low = name.strip().lower()

    if re.match(r'^(eth-?trunk|vlan|vl\d|loopback|lo\d|tunnel|tu\d|'
                r'meth|me\d|mgmt|management)', low):
        return ''

    if re.match(r'^100ge', low):           return '100G'
    if re.match(r'^(40ge|fortygig)', low): return '40G'
    if re.match(r'^25ge', low):            return '25G'
    if re.match(r'^(10ge|xge)', low):      return '10G'
    if re.match(r'^ge', low):              return '1G'
    if re.match(r'^fe', low):              return '100M'
    if re.match(r'^eth(ernet)?\d', low):   return '10M'
    return ''


def _parse_huawei_speed_map(text):
    result = {}
    current_name = None
    candidates = {'current_bw': None, 'maximal_bw': None,
                  'port_bw': None, 'speed': None}

    re_state = re.compile(r'^(\S+)\s+current\s+state\s*:\s*(\S+)', re.I)
    re_current_bw = re.compile(r'current\s+BW\s*:\s*(\d+(?:\.\d+)?\s*[GMK])', re.I)
    re_max_bw = re.compile(r'maximal\s+BW\s*:\s*(\d+(?:\.\d+)?\s*[GMK])', re.I)
    re_port_bw = re.compile(r'Port\s+BW\s*:\s*(\d+(?:\.\d+)?\s*[GMK])', re.I)
    re_speed = re.compile(r'\bSpeed\s*:\s*(\S+)', re.I)

    _NOISE_PREFIXES = (
        'line protocol', 'link state', 'physical layer',
        'duplex:', 'input flow-control:', 'output flow-control:',
        'mdi:', 'port mode:',
    )

    def _is_mgmt(name):
        if not name:
            return False
        low = name.strip().lower()
        return bool(re.match(
            r'^(meth|me\d*|mgmt|management|m-?gigabit|mge|fxp|vme|em\d+)',
            low
        ))

    def _store(name, speed):
        if not name or not speed or _is_mgmt(name):
            return
        result[name] = speed
        norm = _huawei_normalize(name)
        if norm:
            result[norm] = speed
        result[name.upper()] = speed
        result[name.lower()] = speed

    def _flush():
        nonlocal current_name, candidates
        if not current_name:
            candidates = {k: None for k in candidates}
            return

        speed = None

        for key in ('current_bw', 'maximal_bw', 'port_bw'):
            bw_val = candidates.get(key)
            if bw_val:
                s = _huawei_speed_from_bw(bw_val)
                if s:
                    speed = s
                    break

        if not speed and candidates.get('speed'):
            val = candidates['speed']
            if val.isdigit():
                mbps = int(val)
                if mbps >= 100000:
                    speed = '100G'
                elif mbps >= 40000:
                    speed = '40G'
                elif mbps >= 25000:
                    speed = '25G'
                elif mbps >= 10000:
                    speed = '10G'
                elif mbps >= 1000:
                    speed = '1G'
                elif mbps >= 100:
                    speed = '100M'
                else:
                    speed = f'{mbps}M'
            else:
                speed = _huawei_speed_from_name(current_name)

        if speed:
            _store(current_name, speed)

        current_name = None
        candidates = {k: None for k in candidates}

    for raw in text.splitlines():
        line = raw.rstrip()
        if not line.strip():
            continue

        head = line.lstrip().lower()
        if any(head.startswith(p) for p in _NOISE_PREFIXES):
            continue

        m = re_state.match(line)
        if m:
            _flush()
            name = m.group(1)
            if not any(c.isdigit() for c in name):
                continue
            current_name = name
            continue

        if not current_name:
            continue

        m = re_current_bw.search(line)
        if m:
            candidates['current_bw'] = m.group(1).strip()
        m = re_max_bw.search(line)
        if m:
            candidates['maximal_bw'] = m.group(1).strip()
        m = re_port_bw.search(line)
        if m:
            candidates['port_bw'] = m.group(1).strip()
        m = re_speed.search(line)
        if m:
            candidates['speed'] = m.group(1).strip().rstrip(',').upper()

    _flush()
    return result


def _parse_cisco_ios_intf_status(text):

    def _norm_speed(raw):
        if not raw:
            return '—'
        s = str(raw).strip().replace('a-', '').lower()
        if s in ('auto', 'unknown', '—', '-'):
            return '—'
        if '100g' in s: return '100G'
        if '40g' in s:  return '40G'
        if '25g' in s:  return '25G'
        if '10g' in s:  return '10G'
        if s in ('1g', '1000', '1000m', 'ge', 'gi'): return '1G'
        if s in ('100', '100m', 'fa', 'fe'):         return '100M'
        if s in ('10', '10m'):                       return '10M'
        return '—'

    def _name_prefix_speed(name):
        low = name.lower()
        if low.startswith(('hu', 'hundredgig')):           return '100G'
        if low.startswith(('fo', 'fortygig')):             return '40G'
        if low.startswith(('twe', 'twentyfive')):          return '25G'
        if low.startswith(('te', 'tengig', 'xge', 'xe-')): return '10G'
        if low.startswith(('gi', 'gigabit')):              return '1G'
        if low.startswith(('fa', 'fastethernet')):         return '100M'
        if low.startswith(('et', 'eth', 'ethernet')):      return '10M'
        return '—'

    result = {}

    for line in text.splitlines():
        line = line.rstrip()
        if not line or line.startswith('Port') or line.startswith('---'):
            continue
        if set(line.strip()) <= set('- '):
            continue

        parts = line.split()
        if len(parts) < 3:
            continue

        name = parts[0]
        speed = '—'

        for p in parts[1:]:
            if re.match(r'^(a-)?\d+(M|G)?$', p, re.IGNORECASE):
                norm = _norm_speed(p)
                if norm != '—':
                    speed = norm
                    break

        if speed == '—':
            type_col = parts[-1].upper()
            if '100GBASE' in type_col:
                speed = '100G'
            elif '40GBASE' in type_col:
                speed = '40G'
            elif '25GBASE' in type_col:
                speed = '25G'
            elif '10GBASE' in type_col:
                speed = '10G'
            elif '1000BASE' in type_col:
                speed = '1G'
            elif '100BASE' in type_col:
                speed = '100M'
            elif '10BASE' in type_col:
                speed = '10M'

        if speed == '—':
            speed = _name_prefix_speed(name)

        result[name] = {'speed': speed}

    return result


def _parse_cisco_ios_intf_rates(text, status_map=None):

    def _is_lag(name):
        low = name.lower().replace('-', '').replace('_', '').replace(' ', '')
        for pat in ('portchannel', 'bundleether', 'ethtrunk',
                    'bridgeagg', 'bridgeaggregation'):
            if low.startswith(pat):
                return True
        if re.match(r'^(po|ae|lag)\d', low):
            return True
        return False

    def _is_logical_only(name):
        low = name.lower().replace('-', '').replace('_', '')
        for pat in ('vlan', 'vl', 'loopback', 'lo', 'tunnel', 'tu',
                    'null', 'nve', 'vxlan'):
            if low.startswith(pat):
                rest = low[len(pat):]
                if rest and rest[0].isdigit():
                    return True
        return False

    def _speed_from_name(name):
        low = name.lower()
        if low.startswith(('hu', 'hundredgig')):    return '100G'
        if low.startswith(('fo', 'fortygig')):      return '40G'
        if low.startswith(('twe', 'twentyfive')):   return '25G'
        if low.startswith(('te', 'tengig', 'xge')): return '10G'
        if low.startswith(('gi', 'gigabit')):       return '1G'
        if low.startswith(('fa', 'fastethernet')):  return '100M'
        if low.startswith(('et', 'eth')):           return '10M'
        return '—'

    def _speed_from_bw(kbit):
        if kbit <= 0:
            return '—'
        if kbit >= 100_000_000: return '100G'
        if kbit >= 10_000_000:  return f'{kbit // 1_000_000}G'
        if kbit >= 1_000_000:   return f'{kbit // 1_000_000}G'
        if kbit >= 100_000:     return f'{kbit // 1_000}M'
        if kbit >= 1_000:       return f'{kbit // 1_000}M'
        return f'{kbit}K'

    result = {}

    current_name = None
    current_status = None
    current_bw = None
    current_in_uti = 0
    current_out_uti = 0

    def _commit():
        nonlocal current_name, current_status, current_bw
        nonlocal current_in_uti, current_out_uti

        if not current_name:
            return

        if _is_logical_only(current_name):
            speed = '—'

        elif _is_lag(current_name):
            if current_bw and current_bw > 0:
                speed = _speed_from_bw(current_bw)
            else:
                speed = '—'

        else:
            speed = _speed_from_name(current_name)
            if speed == '—' and current_bw and current_bw > 0:
                speed = _speed_from_bw(current_bw)

        if speed == '—' and status_map and current_name in status_map:
            s = status_map[current_name].get('speed', '')
            if s and s != '—':
                speed = s

        result[current_name] = {
            'status': current_status or 'down',
            'in_uti': current_in_uti,
            'out_uti': current_out_uti,
            'speed': speed,
        }

        logger.info(f'[cisco-intf] {current_name} status={current_status} '
              f'speed={speed} (bw={current_bw})')

        current_name = None
        current_status = None
        current_bw = None
        current_in_uti = 0
        current_out_uti = 0

    for line in text.splitlines():
        line = line.rstrip()
        if not line.strip():
            continue

        m = re.match(
            r'^(\S+)\s+is\s+(.+?),\s+line protocol is\s+(\S+)',
            line,
        )
        if m:
            _commit()
            current_name = m.group(1)
            state = m.group(2).strip().lower()
            proto = m.group(3).strip().lower()

            if 'administratively down' in state:
                current_status = 'admin_down'
            elif 'down' in state or proto == 'down':
                current_status = 'down'
            else:
                current_status = 'up'
            continue

        if not current_name:
            continue

        m = re.search(r'\bBW\s+(\d+)\s+Kbit', line)
        if m:
            current_bw = int(m.group(1))
            continue

        m = re.search(
            r'reliability\s+\d+/255,\s+txload\s+(\d+)/255,\s+rxload\s+(\d+)/255',
            line,
        )
        if m:
            tx = int(m.group(1))
            rx = int(m.group(2))
            current_in_uti = round(rx / 255 * 100, 1) if rx > 1 else 0
            current_out_uti = round(tx / 255 * 100, 1) if tx > 1 else 0
            _commit()
            continue

    _commit()

    if status_map:
        for name, data in status_map.items():
            if name not in result:
                if _is_logical_only(name):
                    speed = '—'
                elif _is_lag(name):
                    speed = '—'
                else:
                    speed = _speed_from_name(name)
                    if speed == '—':
                        s = data.get('speed', '')
                        if s and s != '—':
                            speed = s
                result[name] = {
                    'status': 'down',
                    'in_uti': 0,
                    'out_uti': 0,
                    'speed': speed if speed else '—',
                }

    return result


def _parse_cisco_nxos_intf_brief(text):
    result = {}
    for line in text.splitlines():
        line = line.rstrip()
        if not line or line.startswith('-'):
            continue

        if line.strip().startswith('Port') and 'Status' in line:
            continue

        parts = line.split()
        if len(parts) < 3:
            continue

        name = parts[0]
        status = parts[2].lower()

        if status == 'disabled':
            state = 'admin_down'
        elif status == 'up':
            state = 'up'
        elif status in ('down', 'notconnect', 'err-disabled',
                        'err_disabled', 'sfpabsent', 'sfp_absent'):
            state = 'down'
        else:
            continue

        speed = '—'
        for p in parts[3:]:
            if re.match(r'^\d+(G|M)?$', p, re.IGNORECASE):
                if p.upper().endswith('G'):
                    speed = p.upper()
                elif p.upper().endswith('M'):
                    speed = p.upper()
                else:
                    mbps = int(p)
                    if mbps >= 100000:
                        speed = '100G'
                    elif mbps >= 40000:
                        speed = '40G'
                    elif mbps >= 25000:
                        speed = '25G'
                    elif mbps >= 10000:
                        speed = '10G'
                    elif mbps >= 1000:
                        speed = '1G'
                    elif mbps >= 100:
                        speed = '100M'
                break

        result[name] = {
            'status': state,
            'in_uti': 0,
            'out_uti': 0,
            'speed': speed,
        }

    return result


# Juniper 物理口 SNMP ifIndex → 接口名映射（按设备 IP 缓存，供 LLDP 对端端口归一化）
_JUNIPER_IFINDEX_CACHE = {}


def _parse_juniper_ifindex_map(text):
    """从 `show interfaces statistics` 解析 SNMP ifIndex → 物理接口名。"""
    mapping = {}
    for block in re.split(r'\n(?=Physical interface:\s)', text):
        m = re.match(r'Physical interface:\s+([^,\s]+),', block)
        if not m:
            continue
        name = m.group(1)
        for idx in re.findall(r'SNMP ifIndex:\s*(\d+)', block):
            mapping[idx] = name
        im = re.search(r'Interface index:\s*(\d+)', block)
        if im:
            mapping.setdefault(im.group(1), name)
    return mapping


def get_juniper_ifindex_map(device, refresh=False):
    """获取 Juniper 设备的 ifIndex 映射；未缓存时按需采集一次。"""
    if not device or not (device.netmiko_type or '').startswith('juniper'):
        return {}
    ip = device.ip_address
    if not refresh and ip in _JUNIPER_IFINDEX_CACHE:
        return _JUNIPER_IFINDEX_CACHE[ip]
    try:
        collect_interface_rates(device)
    except Exception as e:
        logger.info('[ifindex] %s 采集失败: %s', device.name, e)
    return _JUNIPER_IFINDEX_CACHE.get(ip, {})


def _normalize_lldp_items(items):
    """把 LLDP 解析结果中的数字 ifIndex 统一映射为对端真实接口名。"""
    from .models import Device
    for nb in items or []:
        name = (nb.get('neighbor_name') or '').strip()
        peer = None
        if name:
            peer = Device.objects.filter(ip_address=name).first()
            if not peer:
                peer = Device.objects.filter(name__iexact=name).first()
            short = name.rstrip('.').split('.')[0].strip()
            if not peer and short:
                peer = Device.objects.filter(name__iexact=short).first()
            if not peer and short:
                peer = Device.objects.filter(name__icontains=short).first()
        nb['neighbor_port'] = resolve_lldp_remote_port(peer, nb.get('neighbor_port'))
    return items


def resolve_lldp_remote_port(peer_device, remote_port):
    """
    归一化 LLDP 对端端口：Juniper 默认以 SNMP ifIndex（如 528）作为 LLDP Port ID，
    对端设备看到的是数字端口，这里映射为真实接口名（如 ge-0/0/1）。
    """
    port = str(remote_port or '').strip()
    if not port.isdigit() or not peer_device:
        return port
    if not (peer_device.netmiko_type or '').startswith('juniper'):
        return port
    mapping = get_juniper_ifindex_map(peer_device)
    return mapping.get(port, port)


def _parse_juniper_intf_rates(text):
    result = {}
    blocks = re.split(r'\n(?=Physical interface:\s)', text)

    for block in blocks:
        # 逗号不能落入管理状态捕获组，否则 Enabled, 会被误判为 admin_down
        m = re.match(
            r'Physical interface:\s+([^,\s]+),\s*([^,\s]+)'
            r'(?:,\s*Physical link is\s*([^,\s]+))?',
            block,
            re.IGNORECASE,
        )
        if not m:
            continue

        name = m.group(1)
        enabled = m.group(2).lower()
        link = (m.group(3) or '').lower()

        if enabled != 'enabled':
            status = 'admin_down'
        elif link == 'up':
            status = 'up'
        else:
            status = 'down'

        speed_bps = 0
        sp_mbps = re.search(r'Speed:\s+(\d+)\s*mbps', block, re.IGNORECASE)
        if sp_mbps:
            speed_bps = int(sp_mbps.group(1)) * 1_000_000
        else:
            sp_gbps = re.search(r'Speed:\s+(\d+)\s*Gbps', block, re.IGNORECASE)
            if sp_gbps:
                speed_bps = int(sp_gbps.group(1)) * 1_000_000_000

        if speed_bps >= 100_000_000_000:
            speed_str = '100G'
        elif speed_bps >= 40_000_000_000:
            speed_str = '40G'
        elif speed_bps >= 25_000_000_000:
            speed_str = '25G'
        elif speed_bps >= 10_000_000_000:
            speed_str = '10G'
        elif speed_bps >= 1_000_000_000:
            speed_str = '1G'
        elif speed_bps > 0:
            speed_str = '100M'
        else:
            speed_str = '—'

        in_uti = 0
        out_uti = 0
        if speed_bps > 0:
            in_m = re.search(r'Input rate\s*:\s+(\d+)\s+bps', block)
            out_m = re.search(r'Output rate\s*:\s+(\d+)\s+bps', block)
            if in_m:
                in_uti = round(int(in_m.group(1)) / speed_bps * 100, 1)
            if out_m:
                out_uti = round(int(out_m.group(1)) / speed_bps * 100, 1)

        in_uti = max(0.0, min(100.0, in_uti))
        out_uti = max(0.0, min(100.0, out_uti))

        result[name] = {
            'status': status,
            'in_uti': in_uti,
            'out_uti': out_uti,
            'speed': speed_str,
        }

    return result


def _parse_h3c_intf_rates(text):
    result = {}

    blocks = re.split(
        r'\n(?='
        r'[A-Za-z][\w\-/\.]*\n\s*[Cc]urrent\s+state\s*:'
        r'|'
        r'[A-Za-z][\w\-/\.]*\s+[Cc]urrent\s+state\s*:'
        r')',
        text,
    )

    for block in blocks:
        block = block.strip()
        if not block:
            continue

        m = re.match(
            r'^([A-Za-z][\w\-/\.]*)'
            r'\s*\n?\s*'
            r'[Cc]urrent\s+state\s*:\s*([^\n]+)',
            block,
        )
        if not m:
            continue

        name = m.group(1).strip()
        state = m.group(2).strip().upper()

        if 'ADMIN' in state:
            status = 'admin_down'
        elif state.startswith('UP'):
            status = 'up'
        else:
            status = 'down'

        speed_bps = 0
        bw_m = re.search(r'Bandwidth:\s+(\d+)\s*kbps', block)
        if bw_m:
            speed_bps = int(bw_m.group(1)) * 1000
        else:
            sp_m = re.search(
                r'\bSpeed\s*:\s*(\d+)\s*(kbps|mbps|gbps)',
                block, re.IGNORECASE,
            )
            if sp_m:
                val = int(sp_m.group(1))
                unit = sp_m.group(2).lower()
                if unit == 'gbps':
                    speed_bps = val * 1_000_000_000
                elif unit == 'mbps':
                    speed_bps = val * 1_000_000
                else:
                    speed_bps = val * 1000

        if speed_bps >= 100_000_000_000:
            speed_str = '100G'
        elif speed_bps >= 40_000_000_000:
            speed_str = '40G'
        elif speed_bps >= 25_000_000_000:
            speed_str = '25G'
        elif speed_bps >= 10_000_000_000:
            speed_str = '10G'
        elif speed_bps >= 1_000_000_000:
            speed_str = '1G'
        elif speed_bps > 0:
            speed_str = '100M'
        else:
            speed_str = '—'

        in_uti = 0
        out_uti = 0
        if speed_bps > 0:
            in_m = re.search(
                r'Last 300 seconds input rate:\s+(\d+)\s+(bits|bytes)/sec',
                block,
            )
            out_m = re.search(
                r'Last 300 seconds output rate:\s+(\d+)\s+(bits|bytes)/sec',
                block,
            )

            if in_m:
                rate = int(in_m.group(1))
                if in_m.group(2) == 'bytes':
                    rate *= 8
                in_uti = round(rate / speed_bps * 100, 1)

            if out_m:
                rate = int(out_m.group(1))
                if out_m.group(2) == 'bytes':
                    rate *= 8
                out_uti = round(rate / speed_bps * 100, 1)

        in_uti = max(0.0, min(100.0, in_uti))
        out_uti = max(0.0, min(100.0, out_uti))

        result[name] = {
            'status': status,
            'in_uti': in_uti,
            'out_uti': out_uti,
            'speed': speed_str,
        }

    return result


def _add_intf_aliases(result):
    if not result:
        return

    PREFIX_PAIRS = (
        ('HundredGigE', 'Hu'),
        ('FortyGigabitEthernet', 'Fo'),
        ('TwentyFiveGigE', 'Twe'),
        ('TenGigabitEthernet', 'Te'),
        ('GigabitEthernet', 'Gi'),
        ('FastEthernet', 'Fa'),
        ('Ethernet', 'Et'),
        ('Port-channel', 'Po'),
        ('Port-Channel', 'Po'),
        ('Loopback', 'Lo'),
        ('Tunnel', 'Tu'),
        ('Vlan', 'Vl'),
    )

    aliases = {}

    for name, rate in list(result.items()):
        if not name or not name[0].isalpha():
            continue

        for full_prefix, short_prefix in PREFIX_PAIRS:
            if name.startswith(full_prefix) and len(name) > len(full_prefix):
                suffix = name[len(full_prefix):]
                if suffix[0].isdigit():
                    short_name = short_prefix + suffix
                    if short_name not in result and short_name not in aliases:
                        aliases[short_name] = rate
                break

        for full_prefix, short_prefix in PREFIX_PAIRS:
            if name.startswith(short_prefix) and len(name) > len(short_prefix):
                suffix = name[len(short_prefix):]
                if suffix[0].isdigit():
                    full_name = full_prefix + suffix
                    if full_name not in result and full_name not in aliases:
                        aliases[full_name] = rate
                break

    result.update(aliases)


def _collect_intf_safe(device):
    try:
        return device.id, collect_interface_rates(device)
    except Exception as e:
        logger.info(f'[intf] {device.name} 采集异常: {e}')
        return device.id, {}


def _parse_ports(s, max_count=200):
    ports = set()

    items = s if isinstance(s, (list, tuple)) else str(s or '').split(',')

    for item in items:
        item = str(item).strip()
        if not item:
            continue
        if '-' in item:
            try:
                a, b = item.split('-', 1)
                a, b = int(a.strip()), int(b.strip())
                if 1 <= a <= b <= 65535:
                    for p in range(a, b + 1):
                        if len(ports) >= max_count:
                            break
                        ports.add(p)
            except ValueError:
                continue
        else:
            try:
                p = int(item)
                if 1 <= p <= 65535:
                    ports.add(p)
            except ValueError:
                continue
        if len(ports) >= max_count:
            break

    return sorted(ports)


def _grab_banner(sock, timeout=1.0):
    try:
        sock.settimeout(timeout)
        data = sock.recv(512)
        if not data:
            return ''
        return _decode_bytes(data).strip()
    except socket.timeout:
        return ''
    except Exception:
        return ''


def _tcp_banner_probe(host, port, timeout_ms, protocol_name='TCP'):
    host = (host or '').strip()
    if not host:
        return {'ok': False, 'error': '目标地址为空'}

    try:
        port = int(port)
        if not (1 <= port <= 65535):
            raise ValueError
    except (TypeError, ValueError):
        return {'ok': False, 'error': '端口号无效'}

    timeout_ms = max(100, min(30000, int(timeout_ms)))
    timeout_sec = timeout_ms / 1000.0

    is_domain = not _is_ipv4(host)
    try:
        ip = socket.gethostbyname(host)
    except socket.gaierror:
        return {'ok': False, 'error': f'域名解析失败：{host}'}

    start = time.time()
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(timeout_sec)

    try:
        rc = s.connect_ex((ip, port))
        if rc != 0:
            return {
                'ok': True,
                'ip': ip,
                'is_domain': is_domain,
                'port': port,
                'open': False,
                'error': f'TCP 端口 {port} 不可达'
                         f'（{protocol_name} 服务未启动或被防火墙拦截）',
                'elapsed': int((time.time() - start) * 1000),
            }

        banner = _grab_banner(s, timeout=min(3.0, timeout_sec))

        return {
            'ok': True,
            'ip': ip,
            'is_domain': is_domain,
            'port': port,
            'open': True,
            'banner': banner,
            'elapsed': int((time.time() - start) * 1000),
        }
    except Exception as e:
        return {'ok': False, 'error': f'{protocol_name} 测试失败：{e}'}
    finally:
        try:
            s.close()
        except Exception:
            pass


def tcp_port_probe(host, ports_input, timeout_ms=2000, grab_banner=True):
    host = (host or '').strip()
    if not host:
        return {'ok': False, 'error': '目标地址为空'}

    ports = _parse_ports(ports_input)
    if not ports:
        return {'ok': False, 'error': '未解析出有效端口（如 22、22,80,443、1-100）'}

    timeout_ms = max(100, min(10000, int(timeout_ms)))
    timeout_sec = timeout_ms / 1000.0

    is_domain = not _is_ipv4(host)
    try:
        ip = socket.gethostbyname(host)
    except socket.gaierror:
        return {'ok': False, 'error': f'域名解析失败：{host}'}

    start = time.time()
    results = []

    def _probe_one(port):
        t0 = time.time()
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(timeout_sec)
        is_open = False
        banner = ''
        try:
            rc = s.connect_ex((ip, port))
            if rc == 0:
                is_open = True
                if grab_banner:
                    banner = _grab_banner(s, timeout=min(1.0, timeout_sec))
        except Exception:
            pass
        finally:
            try:
                s.close()
            except Exception:
                pass
        return {
            'port': port,
            'open': is_open,
            'banner': banner,
            'elapsed': int((time.time() - t0) * 1000),
        }

    with ThreadPoolExecutor(max_workers=min(32, len(ports))) as ex:
        futures = {ex.submit(_probe_one, p): p for p in ports}
        for f in as_completed(futures):
            try:
                results.append(f.result())
            except Exception:
                pass
    results.sort(key=lambda r: r['port'])

    return {
        'ok': True,
        'ip': ip,
        'is_domain': is_domain,
        'results': results,
        'elapsed': int((time.time() - start) * 1000),
    }


def ssh_probe(host, port=22, timeout_ms=5000):
    data = _tcp_banner_probe(host, port, timeout_ms, 'SSH')
    if not data.get('ok') or not data.get('open'):
        return data

    banner = data.get('banner', '')
    proto = ''
    software = ''
    version_note = ''

    m = re.match(r'^SSH-([\d\.]+)-(\S+)(?:\s+(.*))?$', banner.strip())
    if m:
        proto = m.group(1)
        software = m.group(2)
        version_note = (m.group(3) or '').strip()
    elif banner.strip():
        version_note = banner.strip()

    data['protocol'] = proto
    data['software'] = software
    data['version_note'] = version_note
    return data


def telnet_probe(host, port=23, timeout_ms=5000):
    return _tcp_banner_probe(host, port, timeout_ms, 'Telnet')


def icmp_traceroute(host, max_hops=30, timeout_ms=2000):
    host = (host or '').strip()
    if not host:
        return {'ok': False, 'error': '目标地址为空'}

    max_hops = max(1, min(64, int(max_hops)))
    timeout_ms = max(100, min(10000, int(timeout_ms)))

    is_domain = not _is_ipv4(host)
    try:
        ip = socket.gethostbyname(host)
    except socket.gaierror:
        return {'ok': False, 'error': f'域名解析失败：{host}'}

    system = platform.system().lower()

    if system == 'windows':
        cmd = ['tracert', '-h', str(max_hops), '-w', str(timeout_ms), '-d', ip]
    else:
        timeout_sec = max(1, int(round(timeout_ms / 1000)))
        cmd = ['traceroute', '-n', '-m', str(max_hops),
               '-w', str(timeout_sec), ip]

    start = time.time()
    total_timeout = max_hops * (timeout_ms / 1000.0 + 0.5) + 5

    try:
        result = subprocess.run(cmd, capture_output=True, timeout=total_timeout)
    except FileNotFoundError:
        return {
            'ok': False,
            'error': (
                f'系统未安装 {cmd[0]} 命令\n'
                f'  Linux：  sudo apt install traceroute\n'
                f'  Windows：tracert 是系统自带，无需安装'
            ),
        }
    except subprocess.TimeoutExpired:
        return {'ok': False, 'error': 'traceroute 执行超时'}

    elapsed = int((time.time() - start) * 1000)
    out = _decode_bytes(result.stdout) + '\n' + _decode_bytes(result.stderr)

    hops = []
    for line in out.splitlines():
        line = line.rstrip()
        if not line:
            continue

        m = re.match(r'^\s*(\d+)\s+(.+)$', line)
        if not m:
            continue

        hop = int(m.group(1))
        rest = m.group(2).strip()

        if (rest == '*' or rest == '* * *'
                or 'Request timed out' in rest or '请求超时' in rest):
            hops.append({'hop': hop, 'host': '*', 'rtt': None})
            continue

        ip_match = re.findall(r'\d+\.\d+\.\d+\.\d+', rest)
        if not ip_match:
            hops.append({'hop': hop, 'host': '*', 'rtt': None})
            continue

        host_str = ip_match[0]

        rtts = []
        for t in re.findall(r'(\d+(?:\.\d+)?)\s*ms', rest):
            try:
                rtts.append(float(t))
            except ValueError:
                pass
        avg = round(sum(rtts) / len(rtts), 1) if rtts else None

        hops.append({'hop': hop, 'host': host_str, 'rtt': avg})

    return {
        'ok': True,
        'ip': ip,
        'is_domain': is_domain,
        'hops': hops,
        'elapsed': elapsed,
    }
