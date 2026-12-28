from django.apps import AppConfig


class AppNetworkAutomationConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'app_network_automation'

    def ready(self):
        import sys
        if 'runserver' in sys.argv or 'daphne' in sys.argv or 'gunicorn' in sys.argv:
            from . import tasks
            tasks.start_background_tasks()
