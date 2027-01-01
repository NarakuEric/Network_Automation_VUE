import paramiko

from app_network_automation.utils import (
    DISABLED_ALGORITHMS_FOR_LEGACY,
    _is_kex_error,
    _legacy_ssh_algorithms,
)


def test_curve25519_standard_name_registered():
    """Paramiko 4.x 缺少 RFC 8731 标准名 curve25519-sha256，需注册兼容别名。"""
    assert 'curve25519-sha256' in paramiko.Transport._kex_info
    assert 'curve25519-sha256' in paramiko.Transport._preferred_kex
    # 首选算法必须全部在注册表内，避免协商时抛 KeyError
    assert all(k in paramiko.Transport._kex_info for k in paramiko.Transport._preferred_kex)
    assert all(k in paramiko.Transport._key_info for k in paramiko.Transport._preferred_keys)
    assert all(k in paramiko.Transport._cipher_info for k in paramiko.Transport._preferred_ciphers)
    assert all(k in paramiko.Transport._mac_info for k in paramiko.Transport._preferred_macs)


def _kex_of_new_transport():
    """在当前线程实例化一个 Transport 并读取它实际采用的 KEX 顺序。"""
    import socket
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        t = paramiko.Transport(sock)
        return tuple(t._preferred_kex)
    finally:
        sock.close()


def test_legacy_kex_context_is_per_thread_instance():
    """B1 回归：兼容旧设备的 KEX 顺序只作用于当前线程新建的连接，不修改全局类属性。"""
    import threading

    before = paramiko.Transport._preferred_kex
    with _legacy_ssh_algorithms():
        assert paramiko.Transport._preferred_kex == before
        assert _kex_of_new_transport()[0] == 'diffie-hellman-group14-sha1'
        other = {}

        def worker():
            other['kex'] = _kex_of_new_transport()

        th = threading.Thread(target=worker)
        th.start()
        th.join()
        assert other['kex'] == before  # 并发线程不受影响
    assert paramiko.Transport._preferred_kex == before
    assert _kex_of_new_transport() == before


def test_kex_error_classification():
    assert _is_kex_error(KeyError('curve25519-sha256'))
    assert _is_kex_error(paramiko.ssh_exception.SSHException('No matching key exchange method found'))
    assert not _is_kex_error(paramiko.AuthenticationException('bad password'))
    assert DISABLED_ALGORITHMS_FOR_LEGACY.get('pubkeys')
