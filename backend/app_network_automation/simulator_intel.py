"""EVE-NG Pro 模拟器节点类型判断（依据官方 intel/*.yml 节点目录）。

真实设备沿用 _guess_device_category 的厂商/型号启发式；
模拟器设备优先按 intel 目录中的 name / description / device_family / icon 归类，
避免 EVE-NG 自定义主机名（如 AR6700、vMX_26、C9K）被误判。
"""
import json
import re
from functools import lru_cache
from pathlib import Path

VALID_CATEGORIES = frozenset({'router', 'switch', 'firewall', 'ac', 'server'})
_DATA_FILE = Path(__file__).resolve().parent / 'data' / 'eve_ng_intel.json'


@lru_cache(maxsize=1)
def load_intel_catalog():
    if not _DATA_FILE.exists():
        return []
    data = json.loads(_DATA_FILE.read_text(encoding='utf-8'))
    return data.get('devices', [])


def _norm(text):
    return re.sub(r'[^a-z0-9]+', '', str(text or '').lower())


def classify_simulator_device(info):
    """返回 (category, matched_node_id)；无法匹配时返回 (None, None)。"""
    if not isinstance(info, dict):
        return None, None
    parts = [
        info.get('model'), info.get('hostname'), info.get('name'),
        info.get('os_type'), info.get('netmiko_type'), info.get('vendor'),
    ]
    text = ' '.join(str(p or '') for p in parts).lower()
    text_norm = _norm(text)
    if not text_norm:
        return None, None

    best = (0, 0, None)
    for entry in load_intel_catalog():
        score = 0
        eid = _norm(entry['id'])
        ename = _norm(entry['name'])
        # 匹配越长越具体（viosl2 优先于 vios，huaweiar6700 优先于 ar6700）
        for key, bonus in ((ename, 6), (eid, 0)):
            if len(key) < 3:
                continue
            if re.search(r'(?<![a-z0-9])' + re.escape(key) + r'(?![a-z0-9])', text):
                score = max(score, 100 + len(key) * 10 + bonus)
            elif key in text_norm:
                score = max(score, 90 + len(key) * 10 + bonus)
        desc = str(entry.get('description') or '').lower()
        if desc and len(desc) >= 5 and desc in text:
            score = max(score, 260)
        vendor = str(info.get('vendor') or '').lower()
        model = str(info.get('model') or '').lower()
        if vendor and model and vendor in desc and model in desc:
            score = max(score, 300)
        if score > 0 and (score, len(eid)) > best[:2]:
            best = (score, len(eid), entry)

    if best[2] is None:
        return None, None
    cat = best[2].get('category')
    return (cat if cat in VALID_CATEGORIES else None), best[2].get('id')
