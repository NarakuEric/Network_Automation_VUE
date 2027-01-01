import logging
import os
import threading
import time
import tempfile
from datetime import timedelta
from concurrent.futures import ThreadPoolExecutor, as_completed

from django.db import connection
from django.utils import timezone

from .models import Device
from .views import (
    _probe_device_alive,
    _refresh_device_metrics,
)

logger = logging.getLogger(__name__)

_LOCK_FILE_PATH = os.path.join(tempfile.gettempdir(), 'net_autoops_tasks.lock')
_lock_file_handle = None


def _acquire_lock():
    global _lock_file_handle
    # 桌面壳内嵌单实例服务，无需跨进程文件锁（避免残留锁文件阻止后台线程启动）
    if os.environ.get('NAOP_EMBEDDED') == '1':
        return True
    try:
        # 以 'a+' 打开并回到文件头加锁，避免 'w' 先清空锁文件造成竞争
        _lock_file_handle = open(_LOCK_FILE_PATH, 'a+')
        _lock_file_handle.seek(0)
        if os.name == 'nt':
            import msvcrt
            msvcrt.locking(_lock_file_handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(_lock_file_handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)

        return True
    except (IOError, OSError):
        if _lock_file_handle:
            _lock_file_handle.close()
            _lock_file_handle = None
        return False


def heartbeat_worker():
    logger.info("[后台任务] 心跳探测线程已启动（全量探活）")
    while True:
        try:
            devices = list(Device.objects.filter(is_managed=True, ip_address__isnull=False))

            if devices:
                online_ids = []
                with ThreadPoolExecutor(max_workers=10) as ex:
                    futures = {
                        ex.submit(_probe_device_alive, d, 2): d
                        for d in devices
                    }
                    for f in as_completed(futures):
                        d = futures[f]
                        try:
                            if f.result():
                                online_ids.append(d.id)
                        except Exception:
                            pass
                # 批量更新心跳时间，减少 SQLite 写锁竞争
                if online_ids:
                    Device.objects.filter(id__in=online_ids).update(
                        monitor_updated=timezone.now(),
                    )
        except Exception as e:
            logger.warning("[后台任务] 心跳探测异常: %s", e)
        finally:
            connection.close()

        time.sleep(30)


def metrics_worker():
    logger.info("[后台任务] 指标采集线程已启动（含认证失败熔断保护）")
    while True:
        try:
            devices = list(Device.objects.filter(is_managed=True))

            ok_cnt = fail_cnt = 0
            with ThreadPoolExecutor(max_workers=2) as ex:
                futures = {
                    ex.submit(_refresh_device_metrics, d): d
                    for d in devices
                }
                for f in as_completed(futures):
                    try:
                        if f.result():
                            ok_cnt += 1
                        else:
                            fail_cnt += 1
                    except Exception as e:
                        fail_cnt += 1
                        logger.warning("[后台任务] 指标采集线程异常: %s", e)

            if devices:
                logger.info(
                    "[后台任务] 指标采集完成：成功 %d / 失败 %d / 共 %d 台",
                    ok_cnt, fail_cnt, len(devices),
                )
        except Exception as e:
            logger.warning("[后台任务] 指标采集异常: %s", e)
        finally:
            connection.close()

        time.sleep(300)


def cleanup_worker():
    """
    历史数据清理线程（每 1 小时）。
    """
    from .models import DeviceMetricsHistory

    logger.info("[后台任务] 历史数据清理线程已启动（每 1 小时）")
    time.sleep(60)

    while True:
        try:
            threshold = timezone.now() - timedelta(days=30)
            total = 0

            while True:
                batch_ids = list(
                    DeviceMetricsHistory.objects
                    .filter(created_at__lt=threshold)
                    .values_list('id', flat=True)[:1000]
                )
                if not batch_ids:
                    break
                DeviceMetricsHistory.objects.filter(
                    id__in=batch_ids,
                ).delete()
                total += len(batch_ids)
                time.sleep(0.1)

            if total:
                logger.info("[清理] 删除 %d 条 30 天前监控历史", total)
        except Exception as e:
            logger.warning("[后台任务] 历史数据清理异常: %s", e)
        finally:
            connection.close()

        time.sleep(3600)


def start_background_tasks():

    if os.environ.get('RUN_MAIN') == 'false':
        return
    if not _acquire_lock():
        logger.info("[后台任务] 检测到已有其他进程在运行后台任务，本进程将不重复启动")
        return

    logger.info("[后台任务] 成功获取文件锁，开始启动后台守护线程")

    t1 = threading.Thread(target=heartbeat_worker, daemon=True)
    t1.start()

    t2 = threading.Thread(target=metrics_worker, daemon=True)
    t2.start()

    t3 = threading.Thread(target=cleanup_worker, daemon=True)
    t3.start()