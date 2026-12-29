from app_network_automation.simulator_intel import classify_simulator_device
from app_network_automation.views.common import _guess_device_category


def test_eve_ng_intel_catalog_classification():
    assert classify_simulator_device({'hostname': 'AR6700', 'model': 'AR6700', 'vendor': 'Huawei'})[0] == 'router'
    assert classify_simulator_device({'hostname': 'SW1', 'model': 'vIOS-L2', 'vendor': 'Cisco'})[0] == 'switch'
    assert classify_simulator_device({'hostname': 'vMX_26', 'model': 'vmx', 'vendor': 'Juniper'})[0] == 'router'
    assert classify_simulator_device({'hostname': 'USG6000V', 'model': 'USG6000v', 'vendor': 'Huawei'})[0] == 'firewall'
    assert classify_simulator_device({'hostname': 'C9800CL', 'model': 'C9800-CL', 'vendor': 'Cisco'})[0] == 'ac'
    assert classify_simulator_device({'hostname': 'C9K', 'model': 'Cat9K', 'vendor': 'Cisco'})[0] == 'switch'


def test_simulator_vs_real_device_dispatch():
    info = {'hostname': 'AR6700', 'model': 'AR6700', 'vendor': 'Huawei'}
    assert _guess_device_category(info, is_simulator=True) == 'router'
    # 真实设备不依赖 EVE-NG 目录，但匹配厂商/型号特征
    assert _guess_device_category({'model': 'Cisco Catalyst 2960'}) == 'switch'
    assert _guess_device_category({}) == 'switch'
