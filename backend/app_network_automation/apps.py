from django.apps import AppConfig


class AppNetworkAutomationConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'app_network_automation'

    def ready(self):
        import os
        import sys
        from django.db.backends.signals import connection_created

        from network_automation.keys import migrate_legacy_passwords

        def _configure_sqlite(sender, connection, **kwargs):
            if connection.vendor == 'sqlite':
                with connection.cursor() as cur:
                    cur.execute('PRAGMA journal_mode=WAL;')
                    cur.execute('PRAGMA busy_timeout=10000;')
                # 首次连接时一次性迁移旧版硬编码密钥加密的设备密码
                try:
                    migrate_legacy_passwords()
                except Exception:
                    # 首次建库前表不存在，等待下次连接再迁移
                    pass

        connection_created.connect(_configure_sqlite, dispatch_uid='naop_sqlite_pragmas')

        argv = ' '.join(sys.argv)
        # 桌面壳以 `python -m daphne` 启动，sys.argv 里没有独立的 'daphne' 项，
        # 通过 NAOP_EMBEDDED / asgi:application 识别，确保心跳与指标后台线程启动。
        if (os.environ.get('NAOP_EMBEDDED') == '1'
                or 'asgi:application' in argv
                or 'runserver' in argv
                or 'gunicorn' in argv):
            from . import tasks
            tasks.start_background_tasks()
