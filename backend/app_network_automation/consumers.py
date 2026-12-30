import json
import socket
import asyncio
import threading
import time
import paramiko

from channels.generic.websocket import AsyncWebsocketConsumer
from channels.db import database_sync_to_async
from network_automation.security import verify_asgi_scope
from .utils import DISABLED_ALGORITHMS_FOR_LEGACY, make_ssh_client


class SshTerminalConsumer(AsyncWebsocketConsumer):
    RECV_TIMEOUT = 0.1
    RECV_IDLE_LIMIT = 200
    CONNECT_RETRIES = 2
    RETRY_BASE_DELAY = 1.

    async def connect(self):
        if not verify_asgi_scope(self.scope):
            await self.close(code=4003)
            return
        self.device_id = self.scope['url_route']['kwargs']['device_id']
        self.ssh = None
        self.channel = None
        self.read_thread = None
        self.stop_event = threading.Event()
        self.loop = asyncio.get_running_loop()

        device = await self.get_device()
        if not device:
            await self.accept()
            await self.send(text_data='\r\n[错误] 设备不存在\r\n')
            await self.close()
            return

        self.device = device
        await self.accept()

        # 离线设备先探活再解密密码，避免把「设备不可达」误报成「密码解密失败」
        try:
            reachable = await self.loop.run_in_executor(None, self._check_reachable)
        except Exception:
            reachable = False
        if not reachable:
            from .audit import log_operation
            await database_sync_to_async(log_operation)(
                'terminal', 'terminal_connect', result='failure', device=device,
                detail='设备离线或 SSH 端口不可达', level='WARNING',
            )
            await self.send(
                text_data=f'\r\n[连接失败] 设备 {device.name}（{device.ip_address}:{device.port or 22}）当前离线或 SSH 端口不可达，'
                          '请确认设备已开机且网络连通后再打开终端。\r\n'
            )
            await self.close(code=4001)
            return

        try:
            await self.loop.run_in_executor(None, self._connect_ssh)
        except paramiko.AuthenticationException:
            from .audit import log_operation
            await database_sync_to_async(log_operation)(
                'terminal', 'terminal_connect', result='failure', device=device,
                detail='SSH 认证失败', level='WARNING',
            )
            await self.send(
                text_data=(
                    '\r\n[认证失败] 用户名或密码错误。\r\n'
                    '为防止触发设备 IP 锁定，本次连接不会自动重试。\r\n'
                    '请核实数据库中的凭据后重试。\r\n'
                )
            )
            await self.close(code=4002)
            return
        except Exception as e:
            from .audit import log_operation
            await database_sync_to_async(log_operation)(
                'terminal', 'terminal_connect', result='failure', device=device,
                detail=str(e)[:120], level='WARNING',
            )
            await self.send(
                text_data=f'\r\n[连接失败] {self._humanize_err(e)}\r\n'
            )
            await self.close(code=4001)
            return

        from .audit import log_operation
        await database_sync_to_async(log_operation)(
            'terminal', 'terminal_connect', device=device, detail='SSH 终端已连接',
        )
        self.read_thread = threading.Thread(
            target=self._read_loop, daemon=True,
        )
        self.read_thread.start()

    @database_sync_to_async
    def get_device(self):
        from .models import Device
        try:
            if str(self.device_id).isdigit():
                return Device.objects.get(id=self.device_id)
            return Device.objects.get(ip_address=self.device_id)
        except Device.DoesNotExist:
            return None

    def _check_reachable(self):
        d = self.device
        if not d.ip_address:
            return False
        with socket.create_connection((d.ip_address, d.port or 22), timeout=3):
            return True

    def _connect_ssh(self):
        d = self.device
        last_err = None

        for attempt in range(self.CONNECT_RETRIES + 1):
            client = make_ssh_client()
            try:
                client.connect(
                    hostname=d.ip_address,
                    port=d.port or 22,
                    username=d.username,
                    password=d.password,
                    timeout=15,
                    banner_timeout=20,
                    auth_timeout=15,
                    channel_timeout=30,
                    look_for_keys=False,
                    allow_agent=False,
                    disabled_algorithms=DISABLED_ALGORITHMS_FOR_LEGACY,
                )
                self.ssh = client
                self.channel = client.invoke_shell(
                    term='xterm', width=120, height=30,
                )
                self.channel.settimeout(self.RECV_TIMEOUT)
                return
            except paramiko.AuthenticationException:
                try:
                    client.close()
                except Exception:
                    pass
                raise
            except (KeyError, paramiko.ssh_exception.SSHException) as e:
                msg = str(e).lower()
                # 现代算法协商失败时自动降级为旧设备兼容 KEX 重试一次
                if isinstance(e, KeyError) or 'key exchange' in msg:
                    from .utils import _legacy_ssh_algorithms
                    try:
                        client.close()
                    except Exception:
                        pass
                    client = make_ssh_client()
                    with _legacy_ssh_algorithms():
                        client.connect(
                            hostname=d.ip_address,
                            port=d.port or 22,
                            username=d.username,
                            password=d.password,
                            timeout=15,
                            banner_timeout=20,
                            auth_timeout=15,
                            channel_timeout=30,
                            look_for_keys=False,
                            allow_agent=False,
                            disabled_algorithms=DISABLED_ALGORITHMS_FOR_LEGACY,
                        )
                    self.ssh = client
                    self.channel = client.invoke_shell(term='xterm', width=120, height=30)
                    self.channel.settimeout(self.RECV_TIMEOUT)
                    return
                last_err = e
                try:
                    client.close()
                except Exception:
                    pass
                if ('banner' in msg
                        or '10054' in msg
                        or 'connection reset' in msg
                        or 'connection aborted' in msg):
                    if attempt < self.CONNECT_RETRIES:
                        time.sleep(self.RETRY_BASE_DELAY * (attempt + 1))
                        continue
                    raise
                raise
            except Exception:
                try:
                    client.close()
                except Exception:
                    pass
                raise

        if last_err:
            raise last_err
        raise RuntimeError('SSH 连接失败')

    def _read_loop(self):
        idle_streak = 0
        while not self.stop_event.is_set():
            ch = self.channel
            if ch is None:
                break
            try:
                data = ch.recv(4096)
                idle_streak = 0
                if not data:
                    break
                text = data.decode('utf-8', errors='replace')
                self._safe_send(text)
            except (socket.timeout, TimeoutError):
                idle_streak += 1
                if idle_streak >= self.RECV_IDLE_LIMIT:
                    if ch.closed or not ch.active:
                        break
                    idle_streak = 0
                continue
            except Exception as e:
                if self.stop_event.is_set():
                    break
                self._safe_send(
                    f'\r\n[通道异常] {type(e).__name__}: {e}\r\n'
                )
                break

        self._safe_close()

    def _safe_send(self, text):
        try:
            asyncio.run_coroutine_threadsafe(
                self.send(text_data=text), self.loop,
            )
        except Exception:
            pass

    def _safe_close(self):
        async def _do():
            try:
                await self.close()
            except Exception:
                pass

        try:
            asyncio.run_coroutine_threadsafe(_do(), self.loop)
        except Exception:
            pass

    async def receive(self, text_data=None, bytes_data=None):
        if not text_data:
            return

        try:
            msg = json.loads(text_data)
            if isinstance(msg, dict):
                if msg.get('type') == 'resize' and self.channel:
                    try:
                        self.channel.resize_pty(
                            width=int(msg.get('cols', 120)),
                            height=int(msg.get('rows', 30)),
                        )
                    except Exception:
                        pass
                    return
                if msg.get('type') == 'ping':
                    return
        except (json.JSONDecodeError, ValueError):
            pass

        if self.channel:
            try:
                self.channel.send(text_data)
            except Exception:
                pass

    async def disconnect(self, close_code):
        self.stop_event.set()

        ch = self.channel
        self.channel = None
        if ch:
            try:
                ch.close()
            except Exception:
                pass

        ssh = self.ssh
        self.ssh = None
        if ssh:
            try:
                ssh.close()
            except Exception:
                pass

    @staticmethod
    def _humanize_err(e):
        msg = str(e)
        low = msg.lower()
        if ('banner' in low or '10054' in low
                or 'connection reset' in low or 'connection aborted' in low):
            return (
                '设备 SSH 服务拒绝连接（可能已被限流 / 拉黑）。\n'
                '  排查：\n'
                '    1) 设备侧执行 reset ssh server (Huawei) '
                '/ clear ip ssh (Cisco)；\n'
                '    2) 等待 1~5 分钟后重试。'
            )
        if 'authentication' in low:
            return '认证失败：用户名或密码错误'
        if 'timed out' in low:
            return '连接超时：检查 IP / 端口 / 网络可达性'
        if 'no matching' in low or 'kex' in low:
            return f'SSH 算法协商失败：{msg}'
        return msg
