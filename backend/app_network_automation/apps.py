from django.apps import AppConfig


def _configure_sqlite(sender, connection, **kwargs):
    """SQLite 连接建立时启用 WAL / busy_timeout，并迁移旧版硬编码密钥密码。"""
    from django.db.utils import OperationalError, ProgrammingError
    from network_automation.keys import migrate_legacy_passwords

    if connection.vendor != 'sqlite':
        return
    with connection.cursor() as cur:
        cur.execute('PRAGMA journal_mode=WAL;')
        cur.execute('PRAGMA busy_timeout=10000;')
    try:
        migrate_legacy_passwords()
    except (OperationalError, ProgrammingError):
        # 首次建库前表不存在，等待下次连接再迁移
        pass


class AppNetworkAutomationConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'app_network_automation'

    def ready(self):
        import os
        import sys
        from django.db.backends.signals import connection_created

        # Django 信号默认弱引用，局部函数会被 GC 回收导致回调静默失效，必须 weak=False
        connection_created.connect(
            _configure_sqlite, dispatch_uid='naop_sqlite_pragmas', weak=False,
        )

        argv = ' '.join(sys.argv)
        # 桌面壳以 `python -m daphne` 启动，sys.argv 里没有独立的 'daphne' 项，
        # 通过 NAOP_EMBEDDED / asgi:application 识别，确保自动迁移与后台线程启动。
        embedded = (os.environ.get('NAOP_EMBEDDED') == '1'
                    or 'asgi:application' in argv
                    or 'runserver' in argv
                    or 'gunicorn' in argv)
        if embedded:
            # 安装版覆盖升级不会执行 manage.py migrate，启动内嵌服务时自动补齐新迁移
            if os.environ.get('NAOP_EMBEDDED') == '1' or 'asgi:application' in argv:
                from django.core.management import call_command
                from django.db.utils import OperationalError, ProgrammingError
                try:
                    call_command('migrate', verbosity=0, interactive=False)
                except (OperationalError, ProgrammingError):
                    pass
            from network_automation.keys import migrate_legacy_passwords
            try:
                migrate_legacy_passwords()
            except (OperationalError, ProgrammingError):
                pass
            from . import tasks
            tasks.start_background_tasks()
