import * as d3 from 'd3';

/** 由旧版 D3 拓扑脚本移植，保留分层布局、设备图标、链路利用率、框选与右键交互。 */
const API_BASE = window.naop?.apiBase || '';
const API_TOKEN = window.naop?.apiToken || '';

async function apiFetch(url, options = {}) {
  const headers = { ...(options.headers || {}) };
  if (API_TOKEN) headers['X-NAOP-Token'] = API_TOKEN;
  const res = await fetch(url, { ...options, headers });
  if (!res.ok) {
    let detail = '';
    try { detail = (await res.json()).error || ''; } catch (e) { /* ignore */ }
    throw new Error(`HTTP ${res.status}${detail ? '：' + detail : ''}`);
  }
  return res;
}

export function initTopology(options = {}) {
  const onSubnets = options.onSubnets || (() => {});
  const onOpenTerminal = options.onOpenTerminal || (() => {});
  const onSearchText = options.onSearchText || (() => {});
  const onLoading = options.onLoading || (() => {});

  const stage = document.getElementById('topoStage');
  if (!stage) return null;

  const svgEl = document.getElementById('topoSvg');
  const subEl = document.getElementById('topoSub');
  const panel = document.getElementById('topoPanel');
  const panelTitle = document.getElementById('topoPanelTitle');
  const panelBody = document.getElementById('topoPanelBody');
  const boxSelEl = document.getElementById('topoBoxSelect');
  const ctxEl = document.getElementById('topoContext');

  const ICONS = {
    router: stage.dataset.iconRouter,
    switch: stage.dataset.iconSwitch,
    firewall: stage.dataset.iconFirewall,
    ac: stage.dataset.iconAc,
    server: stage.dataset.iconServer,
  };
  const defaultIcon = ICONS.server;

  const GRID = 60;
  const LEVEL_GAP = 240;
  const NODE_GAP = 120;

  const STORAGE_KEY = 'topo_node_positions_v2';
  const DATA_CACHE_KEY = 'topo_data_cache_v3';
  const DATA_SCHEMA = 3;

  const PORT_PREFIX_MAP = {
    'et': 'Ethernet', 'eth': 'Ethernet', 'fa': 'FastEthernet',
    'gi': 'GigabitEthernet', 'te': 'TenGigabitEthernet', 'twe': 'TwentyFiveGigE',
    'fo': 'FortyGigabitEthernet', 'hu': 'HundredGigE', 'ge': 'GigabitEthernet',
    'xe': '10GigabitEthernet', 'fe': 'FastEthernet', 'xge': '10GigabitEthernet',
    'meth': 'ManagementEthernet', 'mgmt': 'ManagementEthernet',
  };

  const STATUS_MAP = {
    online: ['在线', 'ok'],
    alarm: ['告警', 'warn'],
    offline: ['离线', 'err'],
  };

  const TYPE_LABEL = {
    router: '路由器', switch: '交换机', firewall: '防火墙',
    ac: '无线控制器', server: '服务器',
  };

  const ROOT_PRIORITY = {
    firewall: 0, router: 1, ac: 2, switch: 3,
    server: 4,
  };

  const ZOOM_LABEL_FULL = 0.85;
  const ZOOM_LABEL_MEDIUM = 0.50;

  let DATA = { nodes: [], links: [], device_neighbors: {} };
  let topoNodes = [];
  let topoLinks = [];

  let nodeIndex = new Map();

  let showLabels = true;
  let linkLabelMode = 'port';
  let endpointLabels = [];
  let bundleBadges = [];

  let searchKeyword = '';
  let subnetFilter = '';

  let filters = {
    online: true,
    alarm: true,
    offline: true,
    lagOnly: false,
  };

  let boxSelected = new Set();
  let currentScale = 1;
  let _justDragged = false;
  let _resizeObserver = null;
  let _destroyed = false;

  let topoStatusTimer = null;

  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, c =>
      ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  }

  function snap(v) {
    return Math.round(v / GRID) * GRID;
  }

  function prettyPort(port) {
    if (!port) return '';
    const s = String(port).trim();
    if (!s || s === '—' || s === '0') return s;

    const m1 = s.match(/^(\d+)([a-zA-Z]+)\s*(-?)(.*)$/);
    if (m1) return m1[1] + 'GigabitEthernet' + m1[3] + m1[4];

    const m = s.match(/^([a-zA-Z]+)\s*(-?)(.*)$/);
    if (!m) return s;

    const full = PORT_PREFIX_MAP[m[1].toLowerCase()];
    if (!full) return s;
    return full + m[2] + m[3];
  }

  function utilColor(u) {
    if (u >= 80) return '#dc2626';
    if (u >= 50) return '#d97706';
    if (u >= 20) return '#2563eb';
    return '#16a34a';
  }

  function utilWidth(u) {
    return 1.5 + Math.min(u / 100, 1) * 3;
  }

  function utilClass(u) {
    if (u >= 80) return 'util-max';
    if (u >= 50) return 'util-high';
    if (u >= 20) return 'util-mid';
    return 'util-low';
  }

  function setSub(text, type) {
    if (!subEl) return;

    if (!text) {
      subEl.innerHTML = '';
      subEl.className = 'topo-sub';
      return;
    }

    let icon = '';
    if (type === 'loading') {
      icon = '<span class="topo-spinner"></span> ';
    } else if (type === 'success') {
      icon = '<svg style="width:14px;height:14px;vertical-align:-2px;margin-right:6px;color:#16a34a;" fill="none" stroke="currentColor" stroke-width="2" viewBox="0 0 24 24"><path d="M22 11.08V12a10 10 0 1 1-5.93-9.14"></path><polyline points="22 4 12 14.01 9 11.01"></polyline></svg>';
    } else if (type === 'warning') {
      icon = '<svg style="width:14px;height:14px;vertical-align:-2px;margin-right:6px;color:#d97706;" fill="none" stroke="currentColor" stroke-width="2" viewBox="0 0 24 24"><path d="M10.29 3.86L1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"></path><line x1="12" y1="9" x2="12" y2="13"></line><line x1="12" y1="17" x2="12.01" y2="17"></line></svg>';
    } else if (type === 'error') {
      icon = '<svg style="width:14px;height:14px;vertical-align:-2px;margin-right:6px;color:#dc2626;" fill="none" stroke="currentColor" stroke-width="2" viewBox="0 0 24 24"><circle cx="12" cy="12" r="10"></circle><line x1="15" y1="9" x2="9" y2="15"></line><line x1="9" y1="9" x2="15" y2="15"></line></svg>';
    } else if (type === 'info') {
      icon = '<svg style="width:14px;height:14px;vertical-align:-2px;margin-right:6px;color:#2563eb;" fill="none" stroke="currentColor" stroke-width="2" viewBox="0 0 24 24"><circle cx="12" cy="12" r="10"></circle><line x1="12" y1="16" x2="12" y2="12"></line><line x1="12" y1="8" x2="12.01" y2="8"></line></svg>';
    }

    subEl.innerHTML = icon + text;
    subEl.classList.remove('is-info', 'is-success', 'is-warning', 'is-error', 'is-loading');
    if (type) subEl.classList.add('is-' + type);
  }

  function setLoadedHint(nodeCount, linkCount, applied, fromCache, cacheAgeMs) {
    if (fromCache) {
      const ageMin = Math.max(0, Math.round((cacheAgeMs || 0) / 60000));
      const ageText = ageMin <= 0 ? '刚刚' : `${ageMin} 分钟前`;
      setSub(`已显示本地缓存（${nodeCount} 台设备 · ${linkCount} 条链路 · ${ageText}），点击「获取拓扑信息」可更新`, 'info');
    } else if (applied > 0) {
      setSub(`成功发现 ${nodeCount} 台设备、${linkCount} 条链路。已恢复自定义布局。`, 'success');
    } else {
      setSub(`成功发现 ${nodeCount} 台设备、${linkCount} 条链路。支持拖拽调整布局。`, 'success');
    }
  }

  function loadSavedPositions() {
    try {
      const raw = localStorage.getItem(STORAGE_KEY);
      return raw ? JSON.parse(raw) : {};
    } catch (e) { return {}; }
  }

  function saveOnePosition(node) {
    if (typeof node.fx !== 'number' || typeof node.fy !== 'number') return;
    try {
      const data = loadSavedPositions();
      data[node.id] = { fx: node.fx, fy: node.fy };
      localStorage.setItem(STORAGE_KEY, JSON.stringify(data));
    } catch (e) { }
  }

  function savePositions(nodes) {
    const data = loadSavedPositions();
    nodes.forEach(n => {
      if (typeof n.fx === 'number' && typeof n.fy === 'number') {
        data[n.id] = { fx: n.fx, fy: n.fy };
      }
    });
    try { localStorage.setItem(STORAGE_KEY, JSON.stringify(data)); } catch (e) { }
  }

  function clearSavedPositions() {
    try { localStorage.removeItem(STORAGE_KEY); } catch (e) { }
  }

  function loadCachedData() {
    try {
      const raw = localStorage.getItem(DATA_CACHE_KEY);
      if (!raw) return null;
      const obj = JSON.parse(raw);
      if (!obj || obj.schema !== DATA_SCHEMA) return null;
      if (!obj.data || !Array.isArray(obj.data.nodes)) return null;
      if (obj.data.nodes.length === 0) return null;
      return obj;
    } catch (e) { return null; }
  }

  function saveCachedData(data) {
    if (!data || !Array.isArray(data.nodes) || data.nodes.length === 0) return;
    try {
      localStorage.setItem(DATA_CACHE_KEY, JSON.stringify({
        schema: DATA_SCHEMA,
        ts: Date.now(),
        data,
      }));
    } catch (e) { }
  }

  async function loadData(force, refreshStatus) {
    try {
      const params = [];
      if (force) params.push('force=1');
      if (refreshStatus) params.push('refresh_status=1');
      const qs = params.length ? ('?' + params.join('&')) : '';

      const res = await apiFetch(API_BASE + '/api/lldp/topology/' + qs);
      const json = await res.json();
      if (!json.ok) throw new Error(json.error || '加载失败');

      const newNodes = json.nodes || [];
      const newLinks = json.links || [];
      const newNeighbors = json.device_neighbors || {};

      if (newNodes.length === 0) {
        try {
          const dRes = await apiFetch(API_BASE + '/api/devices/?fast=1');
          const dJson = await dRes.json();
          const deviceCount = (dJson.devices || []).length;

          if (deviceCount === 0) {
            clearSavedPositions();
            try { localStorage.removeItem(DATA_CACHE_KEY); } catch (e) { }
            DATA = { nodes: [], links: [], device_neighbors: {} };
            return { ok: true, empty: true, cleared: true };
          }
        } catch (e) { }
        return { ok: true, empty: true };
      }

      let finalLinks = newLinks;
      if (finalLinks.length === 0 && DATA.links && DATA.links.length > 0 && newNodes.length > 0) {
        finalLinks = DATA.links;
      }

      DATA = {
        nodes: newNodes,
        links: finalLinks,
        device_neighbors: newNeighbors,
      };

      if (DATA.nodes.length > 0) {
        saveCachedData(DATA);
      }

      return { ok: true, empty: DATA.nodes.length === 0 };
    } catch (err) {
      return { ok: false, empty: false, error: err };
    }
  }

  async function syncDeviceInfo() {
    try {
      const res = await apiFetch(API_BASE + '/api/devices/');
      const json = await res.json();
      if (!json.ok || !Array.isArray(json.devices)) return false;

      const deviceById = new Map();
      const deviceByIp = new Map();
      json.devices.forEach(d => {
        deviceById.set(String(d.id), d);
        if (d.ip) deviceByIp.set(d.ip, d);
      });

      let changed = false;

      if (DATA && Array.isArray(DATA.nodes)) {
        const beforeLen = DATA.nodes.length;
        DATA.nodes = DATA.nodes.filter(node => {
          const dev = deviceById.get(String(node.id)) || deviceByIp.get(node.ip);
          return !!dev;
        });

        if (DATA.nodes.length !== beforeLen) {
          changed = true;
          const validIps = new Set(DATA.nodes.map(n => n.ip));
          DATA.links = DATA.links.filter(l =>
            validIps.has(l.source) && validIps.has(l.target)
          );
        }

        DATA.nodes.forEach(node => {
          const dev = deviceById.get(String(node.id)) || deviceByIp.get(node.ip);
          if (!dev) return;

          if (dev.type && node.type !== dev.type) { node.type = dev.type; changed = true; }
          if (dev.status && node.status !== dev.status) { node.status = dev.status; changed = true; }
          if (dev.name && node.name !== dev.name) node.name = dev.name;
          if (dev.vendor && node.vendor !== dev.vendor) node.vendor = dev.vendor;
          if (dev.model && node.model !== dev.model) node.model = dev.model;
        });
      }
      return changed;
    } catch (e) { return false; }
  }

  const svg = d3.select('#topoSvg');
  svg.selectAll('*').remove();

  const gridLayer = document.createElement('div');
  gridLayer.className = 'topo-grid-layer';
  stage.insertBefore(gridLayer, stage.firstChild);

  const g = svg.append('g').attr('class', 'topo-root');
  const linkLayer = g.append('g').attr('class', 'topo-links');
  const hitLayer = g.append('g').attr('class', 'topo-link-hits');
  const lagLayer = g.append('g').attr('class', 'topo-lag-marks');
  const labelLayer = g.append('g').attr('class', 'topo-link-labels');
  const nodeLayer = g.append('g').attr('class', 'topo-nodes');

  const zoomBehavior = d3.zoom()
    .scaleExtent([0.3, 3])
    .on('zoom', e => {
      g.attr('transform', e.transform);
      currentScale = e.transform.k;
      updateLabelLevel();

      const { x, y, k } = e.transform;
      gridLayer.style.backgroundPosition = `${x}px ${y}px`;
      gridLayer.style.backgroundSize = `${GRID * k}px ${GRID * k}px`;
    });
  svg.call(zoomBehavior);

  function updateLabelLevel() {
    stage.classList.remove('labels-level-0', 'labels-level-1');
    if (currentScale >= ZOOM_LABEL_FULL) {
    } else if (currentScale >= ZOOM_LABEL_MEDIUM) {
      stage.classList.add('labels-level-1');
    } else {
      stage.classList.add('labels-level-0');
    }
  }

  function computeLayout(nodes, links) {
    const nodeMap = new Map(nodes.map(n => [n.id, n]));
    const adj = new Map();
    nodes.forEach(n => adj.set(n.id, []));
    links.forEach(l => {
      const s = typeof l.source === 'object' ? l.source.id : l.source;
      const t = typeof l.target === 'object' ? l.target.id : l.target;
      if (adj.has(s)) adj.get(s).push(t);
      if (adj.has(t)) adj.get(t).push(s);
    });

    let root = nodes[0];
    let bestScore = Infinity;
    nodes.forEach(n => {
      const p = ROOT_PRIORITY[n.type] != null ? ROOT_PRIORITY[n.type] : 99;
      const deg = (adj.get(n.id) || []).length;
      const score = p * 1000 - deg;
      if (score < bestScore) { bestScore = score; root = n; }
    });

    const children = new Map();
    nodes.forEach(n => children.set(n.id, []));
    const level = new Map([[root.id, 0]]);
    const visited = new Set([root.id]);
    const queue = [root.id];

    while (queue.length) {
      const cur = queue.shift();
      const nbs = (adj.get(cur) || []).slice().sort((a, b) =>
        (adj.get(b) || []).length - (adj.get(a) || []).length
      );
      nbs.forEach(nb => {
        if (!visited.has(nb)) {
          visited.add(nb);
          children.get(cur).push(nb);
          level.set(nb, level.get(cur) + 1);
          queue.push(nb);
        }
      });
    }

    const maxLv = Math.max(0, ...level.values());
    nodes.forEach(n => {
      if (!level.has(n.id)) {
        level.set(n.id, maxLv + 1);
        children.get(root.id).push(n.id);
      }
    });

    const subtreeWidth = new Map();
    function calcWidth(id) {
      const kids = children.get(id) || [];
      if (kids.length === 0) { subtreeWidth.set(id, NODE_GAP); return NODE_GAP; }
      let w = 0;
      kids.forEach(k => { w += calcWidth(k); });
      if (w < NODE_GAP) w = NODE_GAP;
      subtreeWidth.set(id, w);
      return w;
    }
    calcWidth(root.id);

    nodes.forEach(n => { n.x = level.get(n.id) * LEVEL_GAP; });

    function assignY(id, topBound) {
      const w = subtreeWidth.get(id);
      const node = nodeMap.get(id);
      node.y = topBound + w / 2;
      let cursor = topBound;
      (children.get(id) || []).forEach(k => {
        const kw = subtreeWidth.get(k);
        assignY(k, cursor);
        cursor += kw;
      });
    }
    assignY(root.id, 0);

    const ys = nodes.map(n => n.y);
    const midY = (Math.min(...ys) + Math.max(...ys)) / 2;
    nodes.forEach(n => {
      n.y = snap(n.y - midY);
      n.x = snap(n.x);
      n.fx = n.x;
      n.fy = n.y;
    });

    const occupied = new Map();
    nodes.forEach(n => {
      let key = `${n.fx},${n.fy}`;
      while (occupied.has(key)) {
        n.fy += GRID;
        n.y = n.fy;
        key = `${n.fx},${n.fy}`;
      }
      occupied.set(key, n);
    });
  }

  function computeCurveOffsets(links) {
    const groups = new Map();
    links.forEach(l => {
      const s = typeof l.source === 'object' ? l.source.id : l.source;
      const t = typeof l.target === 'object' ? l.target.id : l.target;
      const key = [s, t].sort().join('|');
      if (!groups.has(key)) groups.set(key, []);
      groups.get(key).push(l);
    });

    groups.forEach(arr => {
      const n = arr.length;
      if (n <= 1) { arr[0] && (arr[0]._curveOffset = 0); return; }
      // LAG 成员链路采用后端下发的 lagOffset，逐条平行显示真实接口名
      if (arr.every(l => (l.aggregation || {}).isAggregated && typeof l.lagOffset === 'number')) {
        arr.forEach(l => { l._curveOffset = l.lagOffset; });
        return;
      }
      arr.forEach((l, i) => { l._curveOffset = (i - (n - 1) / 2) * 20; });
    });
  }

  function _endpoints(d) {
    const sx = d.source.fx != null ? d.source.fx : d.source.x;
    const sy = d.source.fy != null ? d.source.fy : d.source.y;
    const tx = d.target.fx != null ? d.target.fx : d.target.x;
    const ty = d.target.fy != null ? d.target.fy : d.target.y;
    return { sx, sy, tx, ty };
  }

  function buildLinkPath(d) {
    const { sx, sy, tx, ty } = _endpoints(d);
    const offset = d._curveOffset || 0;
    if (offset === 0) return `M${sx},${sy} L${tx},${ty}`;
    const dx = tx - sx, dy = ty - sy;
    const len = Math.sqrt(dx * dx + dy * dy) || 1;
    const nx = -dy / len, ny = dx / len;
    return `M${sx + nx * offset},${sy + ny * offset} L${tx + nx * offset},${ty + ny * offset}`;
  }

  function buildLinkMidpoint(d, ratio) {
    const { sx, sy, tx, ty } = _endpoints(d);
    const offset = d._curveOffset || 0;
    const r = ratio != null ? ratio : 0.3;
    let x = sx + (tx - sx) * r;
    let y = sy + (ty - sy) * r;
    if (offset !== 0) {
      const dx = tx - sx, dy = ty - sy;
      const len = Math.sqrt(dx * dx + dy * dy) || 1;
      x += (-dy / len) * offset;
      y += (dx / len) * offset;
    }
    return { x, y };
  }

  function buildNodeIndex(links) {
    nodeIndex = new Map();
    links.forEach(l => {
      const sId = l.source.id, tId = l.target.id;
      if (!nodeIndex.has(sId)) nodeIndex.set(sId, []);
      if (!nodeIndex.has(tId)) nodeIndex.set(tId, []);
      nodeIndex.get(sId).push(l);
      nodeIndex.get(tId).push(l);
    });
  }

  function _validPort(p) {
    const s = String(p || '').trim();
    return s && s !== '—' && s !== '0' ? s : '';
  }

  function _rectOverlap(a, b) {
    const x = Math.max(0, Math.min(a.x + a.w, b.x + b.w) - Math.max(a.x, b.x));
    const y = Math.max(0, Math.min(a.y + a.h, b.y + b.h) - Math.max(a.y, b.y));
    return x * y;
  }

  function _nodeObstacles() {
    const obstacles = [];
    (topoNodes || []).forEach(n => {
      const nx = n.fx != null ? n.fx : n.x;
      const ny = n.fy != null ? n.fy : n.y;
      obstacles.push({ x: nx - 30, y: ny - 30, w: 60, h: 60 });
      const nameW = Math.max(80, String(n.name || '').length * 9);
      obstacles.push({ x: nx - nameW / 2, y: ny + 32, w: nameW, h: 36 });
    });
    return obstacles;
  }

  function buildBundleBadges(links) {
    const groups = new Map();
    (links || []).forEach(l => {
      const agg = l.aggregation || {};
      const isLag = !!agg.isAggregated;
      const isBundle = !!l._isBundle && l._memberCount > 1;
      if (!isLag && !isBundle) return;
      const key = [l.source.id, l.target.id].sort().join('|') + '#' + (isLag ? (agg.group || 'LAG') : 'BUNDLE');
      if (!groups.has(key)) groups.set(key, { sample: l, count: 0, isLag, key });
      groups.get(key).count++;
    });
    bundleBadges = Array.from(groups.values()).map(b => {
      const text = b.isLag ? `LAG${b.count > 1 ? ' ×' + b.count : ''}` : `×${b.count}`;
      const w = Math.max(40, text.length * 6.6 + 14);
      const h = 18;
      const mid = buildLinkMidpoint(b.sample, 0.5);
      return {
        ...b, text, w, h,
        x: mid.x, y: mid.y,
        rect: { x: mid.x - w / 2 - 2, y: mid.y - h / 2 - 2, w: w + 4, h: h + 4 },
      };
    });
  }

  function renderBundleBadges() {
    const sel = lagLayer.selectAll('g.topo-bundle-mark')
      .data(bundleBadges, d => d.key)
      .join(enter => {
        const gn = enter.append('g').attr('class', 'topo-bundle-mark');
        gn.append('rect').attr('height', 18).attr('rx', 9)
          .attr('stroke', '#fff').attr('stroke-width', 1.5);
        gn.append('text').attr('text-anchor', 'middle').attr('dy', '0.35em')
          .attr('font-size', 10).attr('font-weight', 700).attr('fill', '#fff');
        return gn;
      });
    sel.attr('transform', d => `translate(${d.x},${d.y})`);
    sel.select('rect')
      .attr('x', d => -d.w / 2).attr('width', d => d.w)
      .attr('y', d => -d.h / 2)
      .attr('fill', d => d.isLag ? '#2563eb' : '#16a34a');
    sel.select('text').text(d => d.text);
  }

  // EVE-NG 风格：每条链路在两个端点旁各显示本端真实接口名
  function layoutLinkLabels(links) {
    endpointLabels = [];
    if (!links || !links.length || linkLabelMode === 'off') return;
    const obstacles = _nodeObstacles().concat(bundleBadges.map(b => b.rect));
    const placed = [];
    const dists = [48, 60, 74, 90, 110, 130];
    const perps = [12, -12, 22, -22, 32, -32, 0];

    links.forEach(l => {
      if (linkLabelMode === 'util') {
        const txt = (l.util || 0) + '%';
        const w = Math.max(42, txt.length * 6.6 + 14), h = 18;
        const pos = buildLinkMidpoint(l, 0.5);
        endpointLabels.push({
          link: l, side: 'util', text: txt, x: pos.x, y: pos.y,
          w, h, cls: utilClass(l.util || 0), hidden: false,
        });
        return;
      }
      const { sx, sy, tx, ty } = _endpoints(l);
      const dx = tx - sx, dy = ty - sy;
      const len = Math.sqrt(dx * dx + dy * dy) || 1;
      const ux = dx / len, uy = dy / len;
      const nx = -uy, ny = ux;
      const ends = [
        { side: 'local', text: _validPort(l.localPort), x0: sx, y0: sy, dir: 1 },
        { side: 'remote', text: _validPort(l.remotePort), x0: tx, y0: ty, dir: -1 },
      ];
      ends.forEach(e => {
        if (!e.text) return;
        const w = Math.max(42, e.text.length * 6.3 + 14), h = 18;
        let best = null;
        for (const d of dists) {
          for (const off of perps) {
            const x = e.x0 + ux * d * e.dir + nx * off;
            const y = e.y0 + uy * d * e.dir + ny * off;
            const rect = { x: x - w / 2 - 2, y: y - h / 2 - 2, w: w + 4, h: h + 4 };
            let score = Math.abs(d - 48) * 0.8 + Math.abs(off) * 0.7;
            for (const o of obstacles) score += _rectOverlap(rect, o) * 10;
            for (const o of placed) score += _rectOverlap(rect, o) * 14;
            if (!best || score < best.score) best = { x, y, rect, score };
          }
        }
        placed.push(best.rect);
        endpointLabels.push({
          link: l, side: e.side, text: e.text, x: best.x, y: best.y,
          w, h, cls: '', hidden: false,
        });
      });
    });
  }

  function renderLinkLabels() {
    const sel = labelLayer.selectAll('g.topo-endpoint-label')
      .data(endpointLabels, d => `${d.link.source.id}|${d.link.target.id}|${d.side}`)
      .join(enter => {
        const gn = enter.append('g').attr('class', 'topo-endpoint-label');
        gn.append('rect').attr('class', 'topo-endpoint-label-bg');
        gn.append('text').attr('class', 'topo-endpoint-label-text');
        return gn;
      });
    sel.attr('transform', d => `translate(${d.x},${d.y})`)
      .style('display', d => d.hidden ? 'none' : null);
    sel.select('rect')
      .attr('x', d => -d.w / 2).attr('y', d => -d.h / 2)
      .attr('width', d => d.w).attr('height', d => d.h).attr('rx', 4);
    sel.select('text').attr('class', d => 'topo-endpoint-label-text ' + (d.cls || ''))
      .text(d => d.text);
  }

  function buildNeighborMap(links) {
    const map = new Map();
    links.forEach(l => {
      const s = typeof l.source === 'object' ? l.source.id : l.source;
      const t = typeof l.target === 'object' ? l.target.id : l.target;
      if (!map.has(s)) map.set(s, new Set());
      if (!map.has(t)) map.set(t, new Set());
      map.get(s).add(t);
      map.get(t).add(s);
    });
    return map;
  }

  function updateStats() {
    const nodes = topoNodes || [];
    const rawLinks = (DATA && DATA.links) || [];
    let online = 0, alarm = 0, offline = 0;
    nodes.forEach(n => {
      if (n.status === 'online') online++;
      else if (n.status === 'alarm') alarm++;
      else offline++;
    });

    const lagSet = new Set();
    rawLinks.forEach(l => {
      const agg = l.aggregation || {};
      if (agg.isAggregated) lagSet.add(`${l.source}|${l.target}|${agg.group || ''}`);
    });

    const elNodes = document.getElementById('statNodes');
    const elLinks = document.getElementById('statLinks');
    const elLags = document.getElementById('statLags');
    const elMix = document.getElementById('statMix');

    if (elNodes) elNodes.textContent = nodes.length;
    if (elLinks) elLinks.textContent = rawLinks.length;
    if (elLags) elLags.textContent = lagSet.size;
    if (elMix) {
      elMix.innerHTML = `<span style="color:#16a34a">●</span> ${online} <span style="color:#d97706">●</span> ${alarm} <span style="color:#dc2626">●</span> ${offline}`;
    }

    const cOn = document.getElementById('chipCountOnline');
    const cAl = document.getElementById('chipCountAlarm');
    const cOff = document.getElementById('chipCountOffline');
    if (cOn) cOn.textContent = online;
    if (cAl) cAl.textContent = alarm;
    if (cOff) cOff.textContent = offline;
  }

  function applySearch() {
    const kw = searchKeyword;
    if (!kw) {
      nodeLayer.selectAll('.topo-node').classed('search-hit', false).classed('dimmed', false);
      return;
    }
    const hitIds = new Set();
    topoNodes.forEach(n => {
      const name = (n.name || '').toLowerCase(), ip = (n.ip || '').toLowerCase();
      if (name.includes(kw) || ip.includes(kw)) hitIds.add(n.id);
    });

    nodeLayer.selectAll('.topo-node')
      .classed('search-hit', n => hitIds.has(n.id))
      .classed('dimmed', n => !hitIds.has(n.id));

    if (hitIds.size > 0) setSub(`找到 ${hitIds.size} 个匹配「${kw}」的设备`, 'info');
    else setSub(`没有匹配「${kw}」的设备`, 'warning');
  }

  function focusFirstHit() {
    if (!searchKeyword) return;
    const hit = topoNodes.find(n => {
      const name = (n.name || '').toLowerCase(), ip = (n.ip || '').toLowerCase();
      return name.includes(searchKeyword) || ip.includes(searchKeyword);
    });
    if (hit) focusNode(hit);
  }

  function initSubnetFilter() {
    const subnets = new Set();
    topoNodes.forEach(n => {
      const ip = n.ip || '', parts = ip.split('.');
      if (parts.length === 4) subnets.add(`${parts[0]}.${parts[1]}.${parts[2]}.0/24`);
    });
    onSubnets(Array.from(subnets).sort());
  }

  function setSubnetFilter(value) {
    subnetFilter = value || '';
    applyFilter();
  }

  function applyFilter() {
    nodeLayer.selectAll('.topo-node').classed('filtered-out', n => {
      if (filters[n.status] === false) return true;
      if (subnetFilter && !(n.ip || '').startsWith(subnetFilter.replace('.0/24', ''))) return true;
      return false;
    });

    const isLinkHidden = l => {
      if (filters[l.source.status] === false) return true;
      if (filters[l.target.status] === false) return true;
      if (subnetFilter) {
        const prefix = subnetFilter.replace('.0/24', '');
        if (!(l.source.ip || '').startsWith(prefix)) return true;
        if (!(l.target.ip || '').startsWith(prefix)) return true;
      }
      if (filters.lagOnly && !(l.aggregation && l.aggregation.isAggregated)) return true;
      return false;
    };

    linkLayer.selectAll('path.topo-link').classed('filtered-out', isLinkHidden).style('display', d => isLinkHidden(d) ? 'none' : null);
    hitLayer.selectAll('path.topo-link-hit').classed('filtered-out', isLinkHidden).style('display', d => isLinkHidden(d) ? 'none' : null);
    endpointLabels.forEach(lb => { lb.hidden = isLinkHidden(lb.link); });
    renderLinkLabels();
    bundleBadges.forEach(b => { b.hidden = isLinkHidden(b.sample); });
    lagLayer.selectAll('g.topo-bundle-mark').classed('filtered-out', d => isLinkHidden(d.sample))
      .style('display', d => isLinkHidden(d.sample) ? 'none' : null);
  }

  function mergeParallelLinks(links) {
    const groups = new Map();
    const lagLinks = [];
    links.forEach(l => {
      // 聚合成员逐条绘制，保留每条成员的真实接口名（对齐 EVE-NG）
      if ((l.aggregation || {}).isAggregated) { lagLinks.push(l); return; }
      const key = [l.source.id, l.target.id].sort().join('|');
      if (!groups.has(key)) groups.set(key, []);
      groups.get(key).push(l);
    });

    const merged = [];
    groups.forEach(arr => {
      if (arr.length === 1) { merged.push(arr[0]); return; }
      const base = { ...arr[0] };
      base._isBundle = true; base._members = arr; base._memberCount = arr.length;
      base.util = Math.max(...arr.map(l => l.util || 0));
      base.localUtil = Math.max(...arr.map(l => l.localUtil || 0));
      base.remoteUtil = Math.max(...arr.map(l => l.remoteUtil || 0));
      merged.push(base);
    });
    return merged.concat(lagLinks);
  }

  function build(opts) {
    opts = opts || {};
    linkLayer.selectAll('*').remove(); hitLayer.selectAll('*').remove();
    lagLayer.selectAll('*').remove(); labelLayer.selectAll('*').remove();
    nodeLayer.selectAll('*').remove();

    if (!DATA.nodes || DATA.nodes.length === 0) {
      setSub('尚未获取到拓扑数据：请到「设备列表」添加设备，然后点击「获取拓扑信息」进行采集。', 'warning');
      topoNodes = []; topoLinks = []; updateStats();
      return;
    }

    const nodes = DATA.nodes.map(n => ({ ...n }));
    const links = DATA.links.map(l => ({
      ...l,
      source: typeof l.source === 'object' ? l.source.id : l.source,
      target: typeof l.target === 'object' ? l.target.id : l.target,
      aggregation: l.aggregation ? { ...l.aggregation } : {},
    }));

    computeLayout(nodes, links);

    const saved = loadSavedPositions();
    let applied = 0;
    nodes.forEach(n => {
      const s = saved[n.id];
      if (s && typeof s.fx === 'number' && typeof s.fy === 'number') {
        n.fx = s.fx; n.fy = s.fy; n.x = s.fx; n.y = s.fy; applied++;
      }
    });

    const nodeMap = new Map(nodes.map(n => [n.id, n]));
    links.forEach(l => {
      l.source = nodeMap.get(typeof l.source === 'object' ? l.source.id : l.source);
      l.target = nodeMap.get(typeof l.target === 'object' ? l.target.id : l.target);
    });
    const validLinks = links.filter(l => l.source && l.target);

    const mergedLinks = mergeParallelLinks(validLinks);
    computeCurveOffsets(mergedLinks);

    topoNodes = nodes; topoLinks = mergedLinks;
    buildNodeIndex(mergedLinks);

    const link = linkLayer.selectAll('path.topo-link')
      .data(mergedLinks, d => `${d.source.id}|${d.target.id}`)
      .join('path')
      .attr('class', d => 'topo-link' + ((d.aggregation || {}).isAggregated ? ' topo-link-lag' : ''))
      .classed('topo-link-flow', d => !(d.aggregation || {}).isAggregated && (d.util || 0) > 10)
      .style('animation-duration', d => {
        const util = d.util || 0;
        return util > 80 ? '0.6s' : (util > 50 ? '0.8s' : '1.2s');
      })
      .attr('fill', 'none')
      .attr('stroke', d => (d.aggregation || {}).isAggregated ? '#2563eb' : utilColor(d.util || 0))
      .attr('stroke-width', d => {
        if ((d.aggregation || {}).isAggregated) return 2.8 + Math.min((d._isBundle ? d._memberCount : 1) - 1, 4) * 0.5;
        return utilWidth(d.util || 0);
      })
      .attr('d', d => buildLinkPath(d));

    const linkHit = hitLayer.selectAll('path.topo-link-hit')
      .data(mergedLinks, d => `${d.source.id}|${d.target.id}`)
      .join('path').attr('class', 'topo-link-hit').attr('d', d => buildLinkPath(d));

    buildBundleBadges(mergedLinks);
    layoutLinkLabels(mergedLinks);

    const node = nodeLayer.selectAll('g.topo-node')
      .data(nodes, d => d.id)
      .join(enter => {
        const gn = enter.append('g').attr('class', d => `topo-node status-${d.status}`).attr('data-id', d => d.id);
        gn.append('circle').attr('class', 'node-halo').attr('r', 34);
        gn.append('circle').attr('class', 'node-status').attr('r', 26);
        gn.append('image').attr('class', 'node-image').attr('x', -18).attr('y', -18).attr('width', 36).attr('height', 36)
          .attr('preserveAspectRatio', 'xMidYMid meet').attr('href', d => ICONS[d.type] || defaultIcon);
        gn.append('text').attr('class', 'node-label').attr('y', 46);
        gn.append('text').attr('class', 'node-sub').attr('y', 60);
        return gn;
      })
      .attr('transform', d => `translate(${d.fx},${d.fy})`);

    node.attr('class', d => `topo-node status-${d.status}`);
    node.select('.node-label').text(d => d.name);
    node.select('.node-sub').text(d => d.ip);
    node.select('.node-image').attr('href', d => ICONS[d.type] || defaultIcon);

    renderLinkLabels();
    renderBundleBadges();
    lagLayer.selectAll('g.topo-bundle-mark').selectAll('title').remove();
    lagLayer.selectAll('g.topo-bundle-mark').append('title')
      .text(d => d.isLag
        ? `链路聚合 ${(d.sample.aggregation || {}).group || 'LAG'}（${d.count} 条成员链路）`
        : `${d.count} 条物理链路（未做 LAG）`);

    const neighborMap = buildNeighborMap(mergedLinks);

    node
      .on('mouseenter', function (e, d) {
        if (boxSelected.size > 0) return;
        const related = new Set(neighborMap.get(d.id) || []);
        related.add(d.id);
        node.classed('dimmed', n => !related.has(n.id)).classed('hovered', n => n.id === d.id);
        link.classed('dimmed', l => l.source.id !== d.id && l.target.id !== d.id).classed('highlighted', l => l.source.id === d.id || l.target.id === d.id);
      })
      .on('mouseleave', function () {
        if (searchKeyword) applySearch(); else node.classed('dimmed', false);
        node.classed('hovered', false);
        link.classed('dimmed', false).classed('highlighted', false);
      });

    node.on('click', function (e, d) {
      e.stopPropagation();
      if (_justDragged) return;
      if (e.shiftKey) {
        if (boxSelected.has(d.id)) boxSelected.delete(d.id); else boxSelected.add(d.id);
        applySelection();
        return;
      }
      node.classed('selected', n => n.id === d.id);
      link.classed('selected', false); linkHit.classed('selected', false);
      openPanel(d, topoNodes, topoLinks);
    });

    node.on('dblclick', function (e, d) {
      e.stopPropagation();
      if (_justDragged) return;
      openDetailCard(d.id);
    });

    linkHit
      .on('mouseenter', function (e, d) {
        link.filter(l => l === d).classed('hovered', true); d3.select(this).classed('hovered', true);
      })
      .on('mouseleave', function (e, d) {
        link.filter(l => l === d).classed('hovered', false); d3.select(this).classed('hovered', false);
      })
      .on('click', function (e, d) {
        e.stopPropagation();
        node.classed('selected', false); link.classed('selected', l => l === d); linkHit.classed('selected', h => h === d);
        openLinkPanel(d, nodeMap);
      })
      .on('contextmenu', function (e, d) {
        e.preventDefault(); e.stopPropagation(); openLinkContextMenu(e, d);
      });

    svg.on('click', () => {
      if (_justDragged) return;
      node.classed('selected', false); link.classed('selected', false); linkHit.classed('selected', false);
      boxSelected.clear(); applySelection(); closePanel(); closeContextMenu();
    });

    function isOccupied(x, y, excludeIds) {
      return topoNodes.some(n => !excludeIds.has(n.id) && n.fx === x && n.fy === y);
    }

    let dragStartPos = null;
    let dragMoves = [];

    node.call(d3.drag()
      .on('start', function (e, d) {
        if (e.sourceEvent) e.sourceEvent.stopPropagation();
        d3.select(this).classed('dragging', true);
        if (boxSelected.has(d.id)) {
          dragStartPos = { x: d.fx, y: d.fy };
          dragMoves = topoNodes.filter(n => boxSelected.has(n.id)).map(n => ({ node: n, fromX: n.fx, fromY: n.fy }));
        } else {
          dragStartPos = { x: d.fx, y: d.fy };
          dragMoves = [{ node: d, fromX: d.fx, fromY: d.fy }];
        }
      })
      .on('drag', function (e, d) {
        const nx = snap(e.x), ny = snap(e.y);
        const dx = nx - dragStartPos.x, dy = ny - dragStartPos.y;
        const movingIds = new Set(dragMoves.map(m => m.node.id));

        let occupied = false;
        dragMoves.forEach(m => { if (isOccupied(m.fromX + dx, m.fromY + dy, movingIds)) occupied = true; });
        if (occupied) return;

        dragMoves.forEach(m => {
          m.node.fx = m.fromX + dx; m.node.fy = m.fromY + dy; m.node.x = m.node.fx; m.node.y = m.node.fy;
        });

        nodeLayer.selectAll('g.topo-node').filter(n => movingIds.has(n.id)).attr('transform', n => `translate(${n.fx},${n.fy})`);
        const relLinks = new Set();
        dragMoves.forEach(m => (nodeIndex.get(m.node.id) || []).forEach(l => relLinks.add(l)));
        linkLayer.selectAll('path.topo-link').filter(l => relLinks.has(l)).attr('d', l => buildLinkPath(l));
        hitLayer.selectAll('path.topo-link-hit').filter(l => relLinks.has(l)).attr('d', l => buildLinkPath(l));
        buildBundleBadges(mergedLinks);
        layoutLinkLabels(mergedLinks);
        renderLinkLabels();
        renderBundleBadges();
      })
      .on('end', function (e, d) {
        d3.select(this).classed('dragging', false);
        savePositions(dragMoves.map(m => m.node));
        _justDragged = true; setTimeout(() => { _justDragged = false; }, 100);
        dragStartPos = null; dragMoves = [];
      })
    );

    node.on('contextmenu', function (e, d) { e.preventDefault(); e.stopPropagation(); openNodeContextMenu(e, d); });
    svg.on('contextmenu', function (e) { e.preventDefault(); openStageContextMenu(e); });

    initSubnetFilter();
    applySearch();
    applyFilter();
    updateStats();
    updateLabelLevel();

    if (opts.hint) setSub(opts.hint, opts.hintType || 'success');
    else if (!opts.silent) setLoadedHint(nodes.length, validLinks.length, applied, false);

    ensureFitOnce();
  }

  function applySelection() {
    nodeLayer.selectAll('.topo-node').classed('selected', n => boxSelected.has(n.id));
    if (boxSelected.size > 0) setSub(`已选中 ${boxSelected.size} 台设备（拖动任一可整体移动，Esc 取消）`, 'info');
  }

  function fitView() {
    const nodes = topoNodes;
    if (!nodes.length) return;
    const xs = nodes.map(n => n.fx), ys = nodes.map(n => n.fy);
    const minX = Math.min(...xs), maxX = Math.max(...xs), minY = Math.min(...ys), maxY = Math.max(...ys);
    const w = svgEl.clientWidth, h = svgEl.clientHeight;
    if (!w || !h) return;
    const pad = 100, graphW = (maxX - minX) + pad * 2, graphH = (maxY - minY) + pad * 2;
    const scale = Math.min(w / graphW, h / graphH, 1.4);
    const tx = w / 2 - scale * (minX + maxX) / 2, ty = h / 2 - scale * (minY + maxY) / 2;
    svg.transition().duration(500).call(zoomBehavior.transform, d3.zoomIdentity.translate(tx, ty).scale(scale));
  }

  function ensureFitOnce(retries) {
    retries = retries == null ? 20 : retries;
    const w = svgEl.clientWidth, h = svgEl.clientHeight;
    if (!w || !h) { if (retries > 0) setTimeout(() => ensureFitOnce(retries - 1), 100); return; }
    setTimeout(fitView, 100);
  }

  function focusNode(n) {
    const w = svgEl.clientWidth, h = svgEl.clientHeight, scale = 1.2;
    const tx = w / 2 - scale * (n.fx != null ? n.fx : n.x), ty = h / 2 - scale * (n.fy != null ? n.fy : n.y);
    svg.transition().duration(400).call(zoomBehavior.transform, d3.zoomIdentity.translate(tx, ty).scale(scale));
  }

  function openPanel(nodeData, nodes, links) {
    const nodeMap = new Map(nodes.map(n => [n.id, n]));
    const deviceNeighbors = DATA.device_neighbors || {};
    const entries = deviceNeighbors[nodeData.id] || [];
    const plainNeighbors = [];
    const aggGroups = new Map();

    entries.forEach(e => {
      const agg = e.aggregation || {};
      const other = nodeMap.get(e.peer_ip) || { id: e.peer_ip, name: e.peer_name };
      if (agg.isAggregated && agg.group) {
        const key = `${e.peer_ip}|${agg.group}`;
        if (!aggGroups.has(key)) aggGroups.set(key, { other, group: agg.group, memberCount: agg.memberCount || 1, ports: [] });
        aggGroups.get(key).ports.push({ local: e.local_port, remote: e.remote_port });
      } else {
        plainNeighbors.push({ other, local: e.local_port, remote: e.remote_port });
      }
    });

    const aggList = Array.from(aggGroups.values());
    const [sText, sCls] = STATUS_MAP[nodeData.status] || ['未知', 'warn'];

    panelTitle.textContent = nodeData.name;
    panelBody.innerHTML = `
      <div class="panel-device">
        <img src="${ICONS[nodeData.type] || defaultIcon}" alt="">
        <div><div class="pd-name">${esc(nodeData.name)}</div><div class="pd-sub">${esc(nodeData.vendor)} · ${esc(nodeData.model)}</div></div>
      </div>
      <dl class="panel-field">
        <dt>管理 IP</dt><dd class="mono">${esc(nodeData.ip)}</dd>
        <dt>类型</dt><dd>${esc(TYPE_LABEL[nodeData.type] || nodeData.type)}</dd>
        <dt>厂商</dt><dd>${esc(nodeData.vendor)}</dd>
        <dt>型号</dt><dd>${esc(nodeData.model)}</dd>
        <dt>状态</dt><dd><span class="badge ${sCls}">${sText}</span></dd>
      </dl>
      <div class="panel-neighbors-title">LLDP邻居 (${plainNeighbors.length})</div>
      <div class="panel-neighbors">
        ${plainNeighbors.length === 0 ? '<div style="color:#9ca3af;font-size:12.5px;">无邻居</div>' : plainNeighbors.map(nb => `
          <div class="panel-neighbor" data-id="${esc(nb.other ? nb.other.id : '')}">
            <div class="pn-name">${esc(nb.other ? nb.other.name : '未知设备')}</div>
            <div class="pn-ports">${esc(prettyPort(nb.local))} ↔ ${esc(prettyPort(nb.remote))}</div>
          </div>`).join('')}
      </div>
      ${aggList.length > 0 ? `
        <div class="panel-neighbors-title" style="margin-top:16px;">聚合端口 (${aggList.length})</div>
        <div class="panel-neighbors">
          ${aggList.map(g => `
            <div class="panel-neighbor panel-neighbor-lag" data-id="${esc(g.other ? g.other.id : '')}">
              <div class="pn-name"><span class="lag-badge">${esc(g.group)}</span> ${esc(g.other ? g.other.name : '未知设备')}</div>
              <div class="pn-ports">${g.ports.map(p => `${esc(prettyPort(p.local))} ↔ ${esc(prettyPort(p.remote))}`).join(' · ')}</div>
            </div>`).join('')}
        </div>` : ''}
    `;

    panelBody.querySelectorAll('.panel-neighbor').forEach(el => {
      el.addEventListener('click', () => {
        const id = el.dataset.id;
        if (!id) return;
        const target = topoNodes.find(n => n.id === id);
        if (!target) return;
        nodeLayer.selectAll('.topo-node').classed('selected', n => n.id === id);
        focusNode(target); openPanel(target, topoNodes, topoLinks);
      });
    });
    panel.style.setProperty('display', 'flex', 'important');
  }

  function ensureDetailCard() {
    let el = document.getElementById('topoDetailModal');
    if (el) return el;
    el = document.createElement('div');
    el.id = 'topoDetailModal';
    el.className = 'topo-detail-modal';
    el.innerHTML = `
      <div class="topo-detail-box">
        <div class="topo-detail-head">
          <img id="topoDetailIcon" src="" alt="">
          <div class="topo-detail-head-info"><h3 id="topoDetailTitle">—</h3><div class="sub" id="topoDetailSub">—</div></div>
          <button class="el-button el-button--small is-circle close-btn" id="topoDetailClose" title="关闭">×</button>
        </div>
        <div class="topo-detail-body" id="topoDetailBody"><div style="padding:40px;text-align:center;color:#94a3b8;">正在加载…</div></div>
      </div>`;
    document.body.appendChild(el);
    el.addEventListener('click', e => { if (e.target === el) closeDetailCard(); });
    el.querySelector('#topoDetailClose').addEventListener('click', closeDetailCard);
    return el;
  }

  function closeDetailCard() { const el = document.getElementById('topoDetailModal'); if (el) el.classList.remove('show'); }

  async function openDetailCard(deviceId) {
    const el = ensureDetailCard();
    el.classList.add('show');
    const iconEl = el.querySelector('#topoDetailIcon'), titleEl = el.querySelector('#topoDetailTitle'), subEl_ = el.querySelector('#topoDetailSub'), bodyEl = el.querySelector('#topoDetailBody');
    const cached = topoNodes.find(n => n.id === deviceId);
    if (cached) {
      iconEl.src = ICONS[cached.type] || defaultIcon; titleEl.textContent = cached.name; subEl_.textContent = `${cached.ip || ''} · ${cached.vendor || ''} ${cached.model || ''}`;
    }
    bodyEl.innerHTML = '<div style="padding:40px;text-align:center;color:#94a3b8;">正在加载…</div>';
    try {
      const res = await apiFetch(API_BASE + `/api/devices/${deviceId}/detail/`);
      const json = await res.json();
      if (!json.ok) throw new Error(json.error || '加载失败');
      renderDetailCard(el, json);
    } catch (e) {
      bodyEl.innerHTML = `<div style="padding:40px;text-align:center;color:#dc2626;">加载失败：${esc(e.message)}</div>`;
    }
  }

  function statusBadge(status) {
    const map = { online: ['在线', 'ok'], alarm: ['告警', 'warn'], offline: ['离线', 'err'] };
    const [label, cls] = map[status] || ['未知', 'muted'];
    return `<span class="td-badge ${cls}"><i></i>${label}</span>`;
  }

  function renderDetailCard(el, data) {
    const d = data.device, m = data.metrics;
    const ps = data.portStats || { total: (data.ports || []).length, up: 0, down: 0 };
    el.querySelector('#topoDetailIcon').src = ICONS[d.type] || defaultIcon;
    el.querySelector('#topoDetailTitle').textContent = d.name;
    el.querySelector('#topoDetailSub').textContent = `${d.ip || ''} · ${d.vendor || '—'} ${d.model || ''}`;

    function metricCard(label, value, unit, warnAt, errAt) {
      if (value == null || value === '') return `<div class="td-metric"><div class="td-metric-label">${label}</div><div class="td-metric-val">—</div></div>`;
      const v = Number(value);
      let cls = '';
      if (errAt && v >= errAt) cls = 'err'; else if (warnAt && v >= warnAt) cls = 'warn';
      return `<div class="td-metric ${cls}"><div class="td-metric-label">${label}</div><div class="td-metric-val">${v}<small>${unit}</small></div><div class="td-metric-bar"><i style="width:${Math.min(100, Math.max(0, v))}%"></i></div></div>`;
    }
    function hwState(label, value) {
      const ok = value && value !== 'err' && value !== 'normal' ? value : (value === 'err' ? '异常' : (value ? '正常' : '—'));
      const cls = value === 'err' ? 'err' : (value ? 'ok' : 'muted');
      return `<div class="td-hw"><span>${label}</span><b class="${cls}">${esc(ok)}</b></div>`;
    }

    const portsHtml = data.ports && data.ports.length > 0 ? data.ports.map(p => `
      <div class="td-row">
        <span class="td-row-name" title="${esc(p.name)}">${esc(p.name)}</span>
        <span class="td-chip ${p.status === 'up' ? 'ok' : p.status === 'down' ? 'err' : ''}">${esc(p.statusLabel || p.status || '未知')}</span>
        ${p.portType ? `<span class="td-chip">${esc(p.portType)}</span>` : ''}
        ${p.speed ? `<span class="td-chip">${esc(p.speed)}</span>` : ''}
        <span class="td-row-extra">${p.peerDeviceName ? '→ ' + esc(p.peerDeviceName) + (p.peerPort ? ' ' + esc(prettyPort(p.peerPort)) : '') : (p.description ? esc(p.description) : '')}</span>
      </div>`).join('') : '<div class="td-empty">暂无端口数据</div>';

    const neighborsHtml = data.neighbors && data.neighbors.length > 0 ? data.neighbors.map(n => `
      <div class="td-row" data-neighbor="${esc(n.peerDeviceId)}">
        ${statusBadge(n.peerStatus)}
        <span class="td-row-name" title="${esc(n.peerDeviceName)}">${esc(n.peerDeviceName)}</span>
        <span class="td-chip">${esc(n.peerDeviceIp)}</span>
        <span class="td-row-extra mono">${esc(prettyPort(n.localPort))} ↔ ${esc(prettyPort(n.remotePort))}</span>
      </div>`).join('') : '<div class="td-empty">暂无邻居数据</div>';

    const body = el.querySelector('#topoDetailBody');
    body.innerHTML = `
      <div class="td-section">
        <div class="td-section-head">
          <span>基本信息</span>
          <div class="td-actions">
            <button class="el-button el-button--small td-action" data-act="terminal">打开 SSH 终端</button>
            <button class="el-button el-button--small td-action" data-act="copy-ip">复制 IP</button>
          </div>
        </div>
        <div class="td-status-line">${statusBadge(d.status)}<span>${esc(d.statusReason || '')}</span></div>
        <dl class="td-grid">
          <dt>设备类型</dt><dd>${esc(TYPE_LABEL[d.type] || d.type || '—')}</dd>
          <dt>管理 IP</dt><dd class="mono">${esc(d.ip)} : ${esc(d.port || 22)}</dd>
          <dt>厂商</dt><dd>${esc(d.vendor || '—')}</dd>
          <dt>型号</dt><dd>${esc(d.model || '—')}</dd>
          <dt>序列号</dt><dd class="mono">${esc(d.serial || '—')}</dd>
          <dt>系统版本</dt><dd>${esc([d.os, d.version].filter(Boolean).join(' ') || '—')}</dd>
          <dt>运行时间</dt><dd>${esc(d.uptime || '—')}</dd>
          <dt>最近心跳</dt><dd class="mono">${esc(d.monitor_updated || '—')}</dd>
        </dl>
      </div>
      <div class="td-section">
        <div class="td-section-head"><span>当前指标</span><span class="td-sub">超过阈值自动标色</span></div>
        <div class="td-metrics">${metricCard('CPU', m.cpu, '%', 60, 80)}${metricCard('内存', m.mem, '%', 70, 90)}${metricCard('温度', m.temp, '°C', 55, 70)}</div>
        <div class="td-hw-row">${hwState('风扇', m.fan)}${hwState('电源', m.power)}</div>
      </div>
      <div class="td-section">
        <div class="td-section-head"><span>端口概览</span><span class="td-sub">共 ${ps.total} 个 · Up ${ps.up} · Down ${ps.down}${ps.other ? ' · 其他 ' + ps.other : ''}${ps.total > (data.ports || []).length ? '（显示前 ' + (data.ports || []).length + ' 个）' : ''}</span></div>
        <div class="td-list">${portsHtml}</div>
      </div>
      <div class="td-section">
        <div class="td-section-head"><span>LLDP 邻居</span><span class="td-sub">${(data.neighbors || []).length} 台</span></div>
        <div class="td-list">${neighborsHtml}</div>
      </div>`;

    body.querySelector('[data-act="copy-ip"]')?.addEventListener('click', () => {
      navigator.clipboard?.writeText(d.ip || '').then(() => setSub(`已复制 ${d.ip}`, 'success'), () => setSub('复制失败', 'error'));
    });
    body.querySelector('[data-act="terminal"]')?.addEventListener('click', () => {
      closeDetailCard();
      onOpenTerminal({ id: d.id, ip: d.ip, name: d.name, vendor: d.vendor, type: d.type, port: d.port });
    });
    body.querySelectorAll('[data-neighbor]').forEach(row => {
      row.style.cursor = 'pointer';
      row.addEventListener('click', () => {
        const target = topoNodes.find(n => String(n.id) === String(row.dataset.neighbor));
        if (target) {
          closeDetailCard();
          nodeLayer.selectAll('.topo-node').classed('selected', n => n.id === target.id);
          focusNode(target);
          openDetailCard(target.id);
        }
      });
    });
  }

  function utilTone(u) {
    return (u || 0) >= 80 ? 'err' : (u || 0) >= 50 ? 'warn' : 'ok';
  }

  function utilText(u, status) {
    const st = ({ up: 'Up', down: 'Down', admin_down: '管理关闭', unknown: '未知' })[status] || '未知';
    return `<span class="td-util ${utilTone(u)}">${u != null ? u + '%' : '—'}</span><span class="td-sub">${st}</span>`;
  }

  function openLinkPanel(linkData, nodeMap) {
    const s = typeof linkData.source === 'object' ? linkData.source : nodeMap.get(linkData.source);
    const t = typeof linkData.target === 'object' ? linkData.target : nodeMap.get(linkData.target);
    if (!s || !t) return;
    const util = linkData.util || 0;
    const agg = linkData.aggregation || {};
    const isBundle = !!linkData._isBundle && linkData._memberCount > 1;
    const isLagBundle = isBundle && agg.isAggregated;
    const isMultiPhys = isBundle && !isLagBundle && Array.isArray(linkData._members) && linkData._members.length > 0;
    const linkKind = agg.isAggregated ? '链路聚合（LAG）' : (isMultiPhys ? '多物理链路' : '单条物理链路');
    const health = util >= 80 ? ['拥塞', 'err'] : (util >= 50 ? ['高负载', 'warn'] : ['正常', 'ok']);

    let localPortHtml = '', remotePortHtml = '', localUtilHtml = '', remoteUtilHtml = '';
    if (isMultiPhys) {
      localPortHtml = linkData._members.map((m, i) => `<div class="td-port-line" title="${esc(prettyPort(m.localPort))}"><span class="td-idx">${i + 1}</span>${esc(prettyPort(m.localPort))}</div>`).join('');
      remotePortHtml = linkData._members.map((m, i) => `<div class="td-port-line" title="${esc(prettyPort(m.remotePort))}"><span class="td-idx">${i + 1}</span>${esc(prettyPort(m.remotePort))}</div>`).join('');
      localUtilHtml = linkData._members.map((m, i) => `<div class="td-port-line"><span class="td-idx">${i + 1}</span>${utilText(m.localUtil, m.localStatus)}</div>`).join('');
      remoteUtilHtml = linkData._members.map((m, i) => `<div class="td-port-line"><span class="td-idx">${i + 1}</span>${utilText(m.remoteUtil, m.remoteStatus)}</div>`).join('');
    } else {
      const lp = isLagBundle ? (agg.localGroup || agg.group || 'LAG') : (prettyPort(linkData.localPort) || '—');
      const rp = isLagBundle ? (agg.remoteGroup || agg.group || 'LAG') : (prettyPort(linkData.remotePort) || '—');
      const suffix = isLagBundle && linkData._memberCount > 1 ? `<span class="td-sub">（${linkData._memberCount} 成员）</span>` : (linkData.localSpeed ? `<span class="td-sub">${esc(linkData.localSpeed)}</span>` : '');
      localPortHtml = `<span class="mono" title="${esc(lp)}">${esc(lp)}</span>${suffix}`;
      const rsuffix = isLagBundle && linkData._memberCount > 1 ? `<span class="td-sub">（${linkData._memberCount} 成员）</span>` : (linkData.remoteSpeed ? `<span class="td-sub">${esc(linkData.remoteSpeed)}</span>` : '');
      remotePortHtml = `<span class="mono" title="${esc(rp)}">${esc(rp)}</span>${rsuffix}`;
      const li = linkData.localInUtil != null ? `入 ${linkData.localInUtil}% / 出 ${linkData.localOutUtil}%` : '';
      const ri = linkData.remoteInUtil != null ? `入 ${linkData.remoteInUtil}% / 出 ${linkData.remoteOutUtil}%` : '';
      localUtilHtml = `${utilText(linkData.localUtil, linkData.localStatus)}${li ? `<div class="td-sub">${li}</div>` : ''}`;
      remoteUtilHtml = `${utilText(linkData.remoteUtil, linkData.remoteStatus)}${ri ? `<div class="td-sub">${ri}</div>` : ''}`;
    }

    let membersHtml = '';
    if (isBundle && Array.isArray(linkData._members)) {
      const memberRows = linkData._members.map((m, i) => `
        <div class="td-row">
          <span class="td-idx">${i + 1}</span>
          <span class="td-row-name mono" title="${esc(prettyPort(m.localPort))}">${esc(prettyPort(m.localPort))}</span>
          <span class="td-sub">↔</span>
          <span class="td-row-name mono" title="${esc(prettyPort(m.remotePort))}">${esc(prettyPort(m.remotePort))}</span>
          <span class="td-util ${utilTone(m.util)}">${m.util != null ? m.util + '%' : '—'}</span>
          ${(m.aggregation || {}).isAggregated ? `<span class="td-chip">${esc(m.aggregation.group || 'LAG')}</span>` : ''}
        </div>`).join('');
      membersHtml = `<div class="td-section"><div class="td-section-head"><span>成员链路</span><span class="td-sub">${linkData._memberCount} 条</span></div><div class="td-list td-list-tall">${memberRows}</div></div>`;
    }

    panelTitle.textContent = isBundle ? '链路束详情' : '链路详情';
    panelBody.innerHTML = `
      <div class="td-section">
        <div class="td-section-head"><span>${esc(linkKind)}</span><span class="td-badge ${health[1]}"><i></i>${health[0]}</span></div>
        <div class="td-endpoints">
          <div class="td-endpoint" data-goto="${esc(s.id)}"><img src="${ICONS[s.type] || defaultIcon}" alt=""><div><b>${esc(s.name)}</b><span class="mono">${esc(s.ip)}</span></div></div>
          <span class="td-arrow">↔</span>
          <div class="td-endpoint" data-goto="${esc(t.id)}"><img src="${ICONS[t.type] || defaultIcon}" alt=""><div><b>${esc(t.name)}</b><span class="mono">${esc(t.ip)}</span></div></div>
        </div>
      </div>
      <div class="td-section">
        <div class="td-section-head"><span>两端端口与带宽</span></div>
        <dl class="td-link-grid">
          <dt>${esc(s.name)} 端口</dt><dd class="mono">${localPortHtml}</dd>
          <dt>${esc(s.name)} 利用率</dt><dd>${localUtilHtml}</dd>
          <dt>${esc(t.name)} 端口</dt><dd class="mono">${remotePortHtml}</dd>
          <dt>${esc(t.name)} 利用率</dt><dd>${remoteUtilHtml}</dd>
          <dt>聚合组</dt><dd>${agg.isAggregated ? `<span class="td-chip">${esc(agg.group || 'LAG')}</span>${agg.memberCount > 1 ? `<span class="td-sub">（${agg.memberCount} 成员）</span>` : ''}` : '<span class="td-sub">未聚合</span>'}</dd>
          <dt>峰值利用率</dt><dd><span class="td-util ${utilTone(util)}">${util}%</span></dd>
          ${isBundle ? `<dt>物理链路</dt><dd><span class="td-chip">${linkData._memberCount} 条</span></dd>` : ''}
        </dl>
      </div>
      ${membersHtml}
      <div class="td-actions td-actions-bottom">
        <button class="el-button el-button--small el-button--primary td-action" data-act="goto-s">查看本端设备</button>
        <button class="el-button el-button--small td-action" data-act="goto-t">查看对端设备</button>
        <button class="el-button el-button--small td-action" data-act="copy-ports">复制端口对</button>
      </div>`;

    const goto = (n) => { nodeLayer.selectAll('.topo-node').classed('selected', d => d.id === n.id); focusNode(n); openPanel(n, topoNodes, topoLinks); };
    panelBody.querySelectorAll('[data-goto]').forEach(el => el.addEventListener('click', () => {
      const target = topoNodes.find(n => n.id === el.dataset.goto);
      if (target) goto(target);
    }));
    panelBody.querySelector('[data-act="goto-s"]')?.addEventListener('click', () => goto(s));
    panelBody.querySelector('[data-act="goto-t"]')?.addEventListener('click', () => goto(t));
    panelBody.querySelector('[data-act="copy-ports"]')?.addEventListener('click', () => {
      const txt = isBundle && Array.isArray(linkData._members)
        ? linkData._members.map(m => `${prettyPort(m.localPort)} ↔ ${prettyPort(m.remotePort)}`).join('\n')
        : `${prettyPort(linkData.localPort)} ↔ ${prettyPort(linkData.remotePort)}`;
      navigator.clipboard?.writeText(txt).then(() => setSub('已复制端口对', 'success'), () => setSub('复制失败', 'error'));
    });
    panel.style.setProperty('display', 'flex', 'important');
  }

  function closePanel() { panel.style.setProperty('display', 'none', 'important'); }
  function closeContextMenu() { ctxEl.hidden = true; ctxEl.innerHTML = ''; }

  function showContextMenu(x, y, items) {
    ctxEl.innerHTML = items.map((item, i) => {
      if (item === '-') return '<div class="ctx-sep"></div>';
      return `<div class="ctx-item${item.danger ? ' is-danger' : ''}" data-idx="${i}">${item.label}</div>`;
    }).join('');
    ctxEl.hidden = false;
    const rect = stage.getBoundingClientRect();
    const maxX = rect.width - ctxEl.offsetWidth - 4, maxY = rect.height - ctxEl.offsetHeight - 4;
    ctxEl.style.left = Math.max(4, Math.min(x, maxX)) + 'px'; ctxEl.style.top = Math.max(4, Math.min(y, maxY)) + 'px';
    ctxEl.querySelectorAll('.ctx-item').forEach(el => {
      el.addEventListener('click', () => { const idx = Number(el.dataset.idx); if (items[idx] && typeof items[idx].action === 'function') items[idx].action(); closeContextMenu(); });
    });
  }

  function openNodeContextMenu(evt, nodeData) {
    const rect = stage.getBoundingClientRect(), x = evt.clientX - rect.left, y = evt.clientY - rect.top;
    showContextMenu(x, y, [
      { label: '打开 SSH 终端', action: () => onOpenTerminal({ id: nodeData.id, ip: nodeData.ip, name: nodeData.name, vendor: nodeData.vendor, type: nodeData.type, port: nodeData.port }) },
      '-',
      { label: '查看详情', action: () => { nodeLayer.selectAll('.topo-node').classed('selected', n => n.id === nodeData.id); openPanel(nodeData, topoNodes, topoLinks); } },
      { label: '聚焦到此设备', action: () => focusNode(nodeData) },
      '-',
      { label: '复制 IP', action: () => { navigator.clipboard?.writeText(nodeData.ip || '').then(() => setSub(`已复制 ${nodeData.ip}`, 'success'), () => setSub('复制失败', 'error')); } },
      { label: '复制设备名', action: () => { navigator.clipboard?.writeText(nodeData.name || '').then(() => setSub(`已复制 ${nodeData.name}`, 'success'), () => setSub('复制失败', 'error')); } },
      '-',
      { label: '在此设备上搜索', action: () => { setSearch(nodeData.name); onSearchText(nodeData.name); focusFirstHit(); } },
    ]);
  }

  function openLinkContextMenu(evt, linkData) {
    const rect = stage.getBoundingClientRect(), x = evt.clientX - rect.left, y = evt.clientY - rect.top;
    const s = linkData.source, t = linkData.target, agg = linkData.aggregation || {}, isBundle = !!linkData._isBundle && linkData._memberCount > 1;
    const items = [
      { label: '查看链路详情', action: () => { const nodeMap = new Map(topoNodes.map(n => [n.id, n])); linkLayer.selectAll('.topo-link').classed('selected', l => l === linkData); hitLayer.selectAll('.topo-link-hit').classed('selected', h => h === linkData); openLinkPanel(linkData, nodeMap); } },
      { label: '查看本端设备', action: () => { nodeLayer.selectAll('.topo-node').classed('selected', n => n.id === s.id); focusNode(s); openPanel(s, topoNodes, topoLinks); } },
      { label: '查看对端设备', action: () => { nodeLayer.selectAll('.topo-node').classed('selected', n => n.id === t.id); focusNode(t); openPanel(t, topoNodes, topoLinks); } },
      '-',
      {
        label: isBundle ? `复制端口对（${linkData._memberCount} 条）` : '复制端口对', action: () => {
          let txt = isBundle && Array.isArray(linkData._members) ? linkData._members.map(m => `${prettyPort(m.localPort)} ↔ ${prettyPort(m.remotePort)}`).join('\n') : `${prettyPort(linkData.localPort)} ↔ ${prettyPort(linkData.remotePort)}`;
          navigator.clipboard?.writeText(txt).then(() => setSub(`已复制 ${isBundle ? linkData._memberCount + ' 条端口对' : '端口对'}`, 'success'), () => setSub('复制失败', 'error'));
        }
      },
    ];
    if (agg.isAggregated) { items.push('-'); items.push({ label: `聚焦聚合组 ${agg.group || 'LAG'}`, action: () => setSub(`聚合组 ${agg.group || 'LAG'}（${agg.memberCount || 1} 成员）`, 'info') }); }
    showContextMenu(x, y, items);
  }

  function openStageContextMenu(evt) {
    const rect = stage.getBoundingClientRect(), x = evt.clientX - rect.left, y = evt.clientY - rect.top;
    showContextMenu(x, y, [
      { label: '适应视图', action: fitView }, { label: '重置布局', action: resetLayout },
      { label: '显示全部标签', action: showAllLabels },
      { label: '显示 / 隐藏网格', action: () => { gridLayer.style.display = gridLayer.style.display === 'none' ? 'block' : 'none'; } },
      { label: '清除位置记忆', action: resetLayout },
    ]);
  }

  function initBoxSelect() {
    let dragging = false, startX = 0, startY = 0, moved = false;
    stage.addEventListener('mousedown', e => {
      if (e.button !== 0 || e.target.closest('.topo-node') || e.target.closest('.topo-link') || e.target.closest('.topo-link-hit') || e.target.closest('.topo-panel, .topo-legend, .topo-context')) return;
      dragging = true; moved = false;
      const rect = stage.getBoundingClientRect();
      startX = e.clientX - rect.left; startY = e.clientY - rect.top; boxSelEl.hidden = true;
    });
    stage.addEventListener('mousemove', e => {
      if (!dragging) return;
      const rect = stage.getBoundingClientRect(), curX = e.clientX - rect.left, curY = e.clientY - rect.top;
      if (Math.abs(curX - startX) < 4 && Math.abs(curY - startY) < 4) return;
      moved = true; boxSelEl.hidden = false;
      const left = Math.min(startX, curX), top = Math.min(startY, curY), w = Math.abs(curX - startX), h = Math.abs(curY - startY);
      boxSelEl.style.left = left + 'px'; boxSelEl.style.top = top + 'px'; boxSelEl.style.width = w + 'px'; boxSelEl.style.height = h + 'px';
    });
    stage.addEventListener('mouseup', e => {
      if (!dragging) return; dragging = false;
      if (!moved) { boxSelEl.hidden = true; return; }
      const rect = stage.getBoundingClientRect(), curX = e.clientX - rect.left, curY = e.clientY - rect.top;
      const left = Math.min(startX, curX), top = Math.min(startY, curY), w = Math.abs(curX - startX), h = Math.abs(curY - startY);
      const transform = d3.zoomTransform(svgEl);
      const x1 = transform.invertX(left), y1 = transform.invertY(top), x2 = transform.invertX(left + w), y2 = transform.invertY(top + h);
      boxSelected.clear();
      topoNodes.forEach(n => { const nx = n.fx != null ? n.fx : n.x, ny = n.fy != null ? n.fy : n.y; if (nx >= x1 && nx <= x2 && ny >= y1 && ny <= y2) boxSelected.add(n.id); });
      boxSelEl.hidden = true; applySelection();
      _justDragged = true; setTimeout(() => { _justDragged = false; }, 100);
    });
    stage.addEventListener('mouseleave', () => { if (dragging) { dragging = false; boxSelEl.hidden = true; } });
  }

  function resetLayout() {
    clearSavedPositions(); build({ silent: true }); setTimeout(fitView, 200); setSub('已重置为自动布局', 'success');
  }

  function setSearch(keyword) {
    searchKeyword = String(keyword || '').trim().toLowerCase();
    applySearch();
    return searchKeyword;
  }

  function showAllLabels() {
    showLabels = true;
    stage.classList.remove('topo-labels-hidden');
    options.onLabelsChange?.(true);
  }

  function setLinkLabelMode(mode) {
    linkLabelMode = ['port', 'util', 'off'].includes(mode) ? mode : 'off';
    layoutLinkLabels(topoLinks);
    applyFilter();
  }

  function toggleLabels() {
    showLabels = !showLabels;
    stage.classList.toggle('topo-labels-hidden', !showLabels);
    options.onLabelsChange?.(showLabels);
    return showLabels;
  }

  function setFilter(key, active) {
    if (key === 'lag') filters.lagOnly = !!active;
    else if (key in filters) filters[key] = !!active;
    applyFilter();
  }

  async function fetchTopology() {
    onLoading('fetch', true);
    closePanel();
    let startedAt = Date.now(), progressTimer = null;
    function updateProgress() { const sec = Math.floor((Date.now() - startedAt) / 1000); setSub(`正在通过 SSH 探测全网设备连通性，已耗时 ${sec} 秒…`, 'loading'); }
    progressTimer = setInterval(updateProgress, 1000); updateProgress();
    try {
      const startRes = await apiFetch(API_BASE + '/api/lldp/topology/?force=1');
      const startJson = await startRes.json();
      if (!startJson.ok || !startJson.task_id) { setSub('启动采集失败：' + (startJson.error || '未知错误'), 'error'); return { ok: false }; }
      const taskId = startJson.task_id;
      if (startJson.started) startedAt = startJson.started * 1000;
      let result = null;
      while (true) {
        if (_destroyed) return { ok: false };
        await new Promise(r => setTimeout(r, 1500));
        const statusRes = await apiFetch(API_BASE + '/api/lldp/topology/status/?task_id=' + encodeURIComponent(taskId));
        const statusJson = await statusRes.json();
        if (!statusJson.ok) { setSub('查询任务失败：' + (statusJson.error || '未知错误'), 'error'); return { ok: false }; }
        if (statusJson.status === 'running') continue;
        if (statusJson.status === 'error') { setSub('采集失败：' + (statusJson.error || '未知错误'), 'error'); return { ok: false }; }
        result = statusJson; break;
      }
      if (!result.nodes || result.nodes.length === 0) {
        if (DATA.nodes && DATA.nodes.length > 0) setSub('全网探测完成，但未发现新的连接关系（已保留上次视图）。', 'warning');
        else setSub('未发现任何设备互联，请确认设备是否已开启 LLDP 协议。', 'warning');
        return { ok: true, empty: true };
      }
      DATA = { nodes: result.nodes, links: result.links, device_neighbors: result.device_neighbors || {} };
      build({ hint: `全网探测完成，共发现 ${DATA.nodes.length} 台设备、${DATA.links.length} 条链路（耗时 ${result.elapsed || 0} 秒）`, hintType: 'success' });
      return { ok: true };
    } catch (e) {
      setSub('采集异常：' + (e.message || '请稍后重试'), 'error');
      return { ok: false };
    } finally { clearInterval(progressTimer); onLoading('fetch', false); }
  }

  async function refresh() {
    onLoading('refresh', true);
    closePanel(); setSub('正在同步最新设备状态…', 'loading');
    try {
      const r = await loadData(false, false);
      if (!r.ok) { setSub('刷新失败，请检查网络连接或后台服务。', 'error'); return { ok: false }; }
      if (r.empty) { setSub(DATA.nodes.length > 0 ? '服务端暂无新数据，已为您保留当前视图。' : '暂无可用拓扑数据：请点击「获取拓扑信息」进行采集。', 'warning'); return { ok: true, empty: true }; }
      await syncDeviceInfo();
      build({ hint: `拓扑数据已同步（${DATA.nodes.length} 台设备 / ${DATA.links.length} 条链路）。`, hintType: 'success' });
      return { ok: true };
    } catch (e) { setSub('网络连接异常，拓扑刷新失败。请稍后重试。', 'error'); return { ok: false }; }
    finally { onLoading('refresh', false); }
  }

  let resizeTimer = null;
  const onResize = () => { clearTimeout(resizeTimer); resizeTimer = setTimeout(fitView, 200); };
  if (typeof ResizeObserver !== 'undefined') {
    _resizeObserver = new ResizeObserver(onResize);
    _resizeObserver.observe(svgEl);
  } else {
    window.addEventListener('resize', onResize);
  }

  const onHashChange = () => { if (location.hash.includes('topology') && topoNodes.length) setTimeout(fitView, 150); };
  window.addEventListener('hashchange', onHashChange);

  const onKeyDown = e => {
    if (_destroyed) return;
    const tag = (document.activeElement || {}).tagName || '';
    if (tag === 'INPUT' || tag === 'TEXTAREA') { if (e.key === 'Escape') document.activeElement.blur(); return; }
    switch (e.key) {
      case 'Escape': boxSelected.clear(); applySelection(); closePanel(); closeContextMenu(); closeDetailCard(); break;
      case '0': fitView(); break;
      case 'a': case 'A': if (e.ctrlKey || e.metaKey) { e.preventDefault(); boxSelected.clear(); topoNodes.forEach(n => boxSelected.add(n.id)); applySelection(); } break;
    }
  };
  document.addEventListener('keydown', onKeyDown);

  const onMouseDown = e => { if (!ctxEl.hidden && !ctxEl.contains(e.target)) closeContextMenu(); };
  document.addEventListener('mousedown', onMouseDown);
  const onBeforeUnload = () => { if (_resizeObserver) try { _resizeObserver.disconnect(); } catch (e) { } };
  window.addEventListener('beforeunload', onBeforeUnload);

  initBoxSelect();

  (async function init() {
    const cached = loadCachedData();
    let showedFromCache = false, cacheAgeMs = 0;

    if (cached) {
      DATA = cached.data; cacheAgeMs = Date.now() - cached.ts; showedFromCache = true;
      build({ silent: true });
      setLoadedHint(cached.data.nodes.length, (cached.data.links || []).length, 0, true, cacheAgeMs);
    }

    try {
      const r = await loadData(false);
      if (!r.ok) {
        if (!showedFromCache) setSub('加载拓扑失败，请检查网络或点击「刷新」重试。', 'error');
        return;
      }
      if (r.empty) {
        if (showedFromCache) return;
        setSub('尚未获取到拓扑数据：请到「设备列表」添加设备，然后点击「获取拓扑信息」进行采集。', 'warning');
        return;
      }

      await syncDeviceInfo();

      if (showedFromCache) {
        build({ silent: true });
        setSub(`拓扑已更新为最新状态（${DATA.nodes.length} 台设备 · ${DATA.links.length} 条链路）`, 'success');
        setTimeout(() => { if (subEl.innerHTML.includes('拓扑已更新')) setSub('', ''); }, 3000);
      } else {
        build({ silent: true });
        setSub('');
      }
    } catch (e) {
      console.warn('[topo] 后台更新失败:', e);
      if (!showedFromCache) setSub('加载拓扑失败（可点击「刷新」重试）', 'error');
    }
  })();

  const onDevicesChanged = () => { syncDeviceInfo().then(() => build({ silent: true })); };
  window.addEventListener('devices:changed', onDevicesChanged);

  async function pollTopoStatus() {
    if (document.hidden || !topoNodes || topoNodes.length === 0) return;
    try {
      const res = await apiFetch(API_BASE + '/api/devices/?fast=1');
      const data = await res.json();
      if (!data.ok) return;
      const statusMap = new Map(data.devices.map(d => [d.ip, d.status]));
      let changed = false;
      topoNodes.forEach(n => { const newStatus = statusMap.get(n.ip); if (newStatus && n.status !== newStatus) { n.status = newStatus; changed = true; } });
      if (changed) {
        nodeLayer.selectAll('.topo-node').each(function (d) {
          const newStatus = statusMap.get(d.ip);
          if (!newStatus) return;
          d3.select(this)
            .classed('status-online', newStatus === 'online')
            .classed('status-alarm', newStatus === 'alarm')
            .classed('status-offline', newStatus === 'offline');
        });
        updateStats();
      }
    } catch (err) { }
  }

  topoStatusTimer = setInterval(pollTopoStatus, 20000);

  return {
    destroy() {
      _destroyed = true;
      if (topoStatusTimer) clearInterval(topoStatusTimer);
      if (_resizeObserver) try { _resizeObserver.disconnect(); } catch (_) {}
      window.removeEventListener('resize', onResize);
      window.removeEventListener('beforeunload', onBeforeUnload);
      window.removeEventListener('hashchange', onHashChange);
      window.removeEventListener('devices:changed', onDevicesChanged);
      document.removeEventListener('keydown', onKeyDown);
      document.removeEventListener('mousedown', onMouseDown);
      gridLayer.remove();
      ctxEl.hidden = true;
      ctxEl.innerHTML = '';
      panel.style.setProperty('display', 'none', 'important');
      document.getElementById('topoDetailModal')?.remove();
    },
    setSubnetFilter,
    setSearch,
    focusFirstHit,
    setFilter,
    toggleLabels,
    setLinkLabelMode,
    showAllLabels,
    fitView,
    resetLayout,
    closePanel,
    closeDetailCard,
    refresh,
    fetchTopology,
  };
}
