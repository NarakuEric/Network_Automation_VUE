"""测试环境初始化：隔离 userData / 临时数据库，避免污染真实设备数据。"""
import os
import shutil
import sys
import tempfile
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

TEST_DATA_DIR = Path(tempfile.mkdtemp(prefix='naop-tests-'))
os.environ['NAOP_DATA_DIR'] = str(TEST_DATA_DIR)
os.environ['NAOP_DB_PATH'] = str(TEST_DATA_DIR / 'db.sqlite3')
os.environ['NAOP_MEDIA_ROOT'] = str(TEST_DATA_DIR / 'media')
os.environ['NAOP_API_TOKEN'] = 'naop-test-token-0123456789'
os.environ['NAOP_PORT'] = '18765'
os.environ['DJANGO_SETTINGS_MODULE'] = 'network_automation.settings'

import django  # noqa: E402

django.setup()

from django.core.management import call_command  # noqa: E402

call_command('migrate', verbosity=0, interactive=False)

import pytest  # noqa: E402


@pytest.fixture
def client():
    from django.test import Client
    return Client(
        HTTP_HOST='127.0.0.1:18765',
        HTTP_X_NAOP_TOKEN=os.environ['NAOP_API_TOKEN'],
        HTTP_ORIGIN='naop://app',
    )


def pytest_sessionfinish(session, exitstatus):
    shutil.rmtree(TEST_DATA_DIR, ignore_errors=True)
