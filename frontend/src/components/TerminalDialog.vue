<template>
  <!-- 全局 SSH 终端：跨页面常驻，最小化后收为右下角悬浮胶囊 -->
  <div v-show="store.terminal.visible" class="term-mask" :class="{ 'shell-light': !shellDark }" @click.self="store.minimizeTerminal()">
    <div class="term-modal" :class="{ fullscreen: store.terminal.fullscreen }">
      <div class="term-header">
        <div class="term-tabs">
          <div v-for="s in store.terminal.sessions" :key="s.id"
            class="term-tab" :class="{ active: s.id === store.terminal.activeId }"
            @click="store.setActiveSession(s.id)">
            <span class="term-tab-dot" />
            <span class="term-tab-name">{{ s.device.name || s.device.ip || s.device.ip_address || s.key }}</span>
            <el-button text circle size="small" class="term-tab-close" title="关闭会话" @click.stop="closeSession(s.id)">
              <el-icon><Close /></el-icon>
            </el-button>
          </div>
        </div>
        <div class="term-header-right">
          <el-button text circle size="small" class="term-icon-btn" :class="{ on: sidebarOpen }" title="快捷命令" @click="toggleSidebar">
            <el-icon :size="15"><Collection /></el-icon>
          </el-button>
          <el-button text circle size="small" class="term-icon-btn" :class="{ on: searchOpen }" title="搜索输出" @click="searchOpen = !searchOpen">
            <el-icon :size="15"><Search /></el-icon>
          </el-button>
          <el-button text circle size="small" class="term-icon-btn" :class="{ on: settingsOpen }" title="终端设置" @click="settingsOpen = !settingsOpen">
            <el-icon :size="15"><Setting /></el-icon>
          </el-button>
          <el-button text circle size="small" class="term-icon-btn" title="最小化到胶囊" @click="store.minimizeTerminal()">
            <el-icon :size="15"><Minus /></el-icon>
          </el-button>
          <el-button text circle size="small" class="term-icon-btn" :title="store.terminal.fullscreen ? '退出全屏' : '全屏'"
            @click="store.terminal.fullscreen = !store.terminal.fullscreen">
            <el-icon :size="15"><component :is="store.terminal.fullscreen ? 'Aim' : 'FullScreen'" /></el-icon>
          </el-button>
          <el-button text circle size="small" class="term-icon-btn danger" title="关闭全部终端" @click="store.closeTerminal()">
            <el-icon :size="15"><Close /></el-icon>
          </el-button>
        </div>
      </div>

      <div v-if="searchOpen" class="term-search-bar">
        <el-input v-model="searchText" size="small" clearable placeholder="在输出中查找…"
          style="width:260px" @input="doSearch" @keyup.enter="findNext">
          <template #prefix><el-icon><Search /></el-icon></template>
        </el-input>
        <el-button size="small" @click="findPrev">上一个</el-button>
        <el-button size="small" @click="findNext">下一个</el-button>
        <el-button size="small" text @click="clearSearch">关闭</el-button>
      </div>

      <div v-if="settingsOpen" class="term-settings">
        <div class="ts-row">
          <span>配色主题</span>
          <el-select v-model="store.terminal.theme" size="small" style="width:160px" @change="applyAppearance">
            <el-option label="跟随系统" value="auto" />
            <el-option v-for="(t, k) in THEMES" :key="k" :label="t.label" :value="k" />
          </el-select>
        </div>
        <div class="ts-row">
          <span>字号大小</span>
          <el-slider v-model="store.terminal.fontSize" :min="10" :max="24" style="width:180px" @change="applyAppearance" />
          <b class="ts-size">{{ store.terminal.fontSize }}px</b>
        </div>
      </div>

      <div class="term-body">
        <div class="term-stage" ref="stageEl">
          <div v-for="s in store.terminal.sessions" :key="s.id"
            v-show="s.id === store.terminal.activeId"
            :ref="(el) => setContainer(s.id, el)"
            class="term-instance" />
        </div>
        <aside v-if="sidebarOpen" class="term-sidebar">
          <div class="term-sidebar-head">
            <span>快捷命令</span>
            <el-button text size="small" @click="loadCommands(true)">刷新</el-button>
          </div>
          <div class="term-sidebar-status">
            <el-tag :type="activeReady ? 'success' : 'warning'" size="small" effect="dark">
              {{ activeReady ? '已连接' : '连接中…' }}
            </el-tag>
            <span class="ts-hint">点击立即执行</span>
          </div>
          <div class="term-sidebar-list">
            <el-empty v-if="!snippets.length" description="暂无适用命令" :image-size="48" />
            <el-button v-for="c in snippets" :key="c.id || c.name" size="small" class="term-snippet"
              :title="`${c.command}\n${c.description || '点击立即执行'}`"
              @click.stop="runSnippet(c.command)">
              {{ c.name }}
            </el-button>
          </div>
        </aside>
      </div>

      <!-- 终端右键菜单：左键拖选，右键弹出 复制 / 粘贴 / 全选（对齐 EVE-NG Lab Exam） -->
      <div v-if="ctxMenu" class="term-ctx" :style="{ left: ctxMenu.x + 'px', top: ctxMenu.y + 'px' }"
        @mousedown.stop @contextmenu.prevent.stop>
        <el-menu class="term-ctx-menu" @select="onCtxSelect">
          <el-menu-item index="copy" :disabled="!ctxMenu.hasSelection">复制选中</el-menu-item>
          <el-menu-item index="paste">粘贴</el-menu-item>
          <el-menu-item index="selectAll">全选</el-menu-item>
        </el-menu>
        <div class="term-ctx-tip">左键拖选文本 · Ctrl+V 亦可粘贴</div>
      </div>
    </div>
  </div>

  <!-- 右下角悬浮胶囊：终端缩小化的体现，切到任何页面都存在 -->
  <div v-if="store.terminal.sessions.length && !store.terminal.visible" class="term-floating-pill"
    title="点击恢复 SSH 终端" @click="store.restoreTerminal()">
    <span class="pill-icon"><el-icon :size="14"><Monitor /></el-icon></span>
    <span class="pill-text">SSH · {{ activeDeviceName }}</span>
    <span class="pill-badge">{{ store.terminal.sessions.length }}</span>
    <el-button text circle size="small" class="pill-close" title="关闭全部终端" @click.stop="store.closeTerminal()">
      <el-icon><Close /></el-icon>
    </el-button>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import { ElMessage, ElMessageBox } from 'element-plus';
import { Close, Collection, Monitor, Search, Setting } from '@element-plus/icons-vue';
import { Terminal } from '@xterm/xterm';
import { FitAddon } from '@xterm/addon-fit';
import { SearchAddon } from '@xterm/addon-search';
import { api } from '@/api';
import { useAppStore } from '@/store/app';

const store = useAppStore();
const THEMES = {
  dark: { label: 'Dark', bg: '#020617', fg: '#cbd5e1', cursor: '#4ade80', selection: '#334155', red: '#f87171', green: '#4ade80', yellow: '#fbbf24', blue: '#60a5fa', magenta: '#c084fc', cyan: '#22d3ee' },
  light: { label: 'Light', bg: '#ffffff', fg: '#1e293b', cursor: '#000000', selection: '#b3d4fc', red: '#dc2626', green: '#16a34a', yellow: '#d97706', blue: '#2563eb', magenta: '#9333ea', cyan: '#0891b2' },
  solarized: { label: 'Solarized', bg: '#002b36', fg: '#839496', cursor: '#93a1a1', selection: '#073642', red: '#dc322f', green: '#859900', yellow: '#b58900', blue: '#268bd2', magenta: '#d33682', cyan: '#2aa198' },
  matrix: { label: 'Matrix', bg: '#000000', fg: '#00ff00', cursor: '#00ff00', selection: '#003300', red: '#ff5555', green: '#55ff55', yellow: '#ffff55', blue: '#5555ff', magenta: '#ff55ff', cyan: '#55ffff' },
  dracula: { label: 'Dracula', bg: '#282a36', fg: '#f8f8f2', cursor: '#f8f8f2', selection: '#44475a', red: '#ff5555', green: '#50fa7b', yellow: '#f1fa8c', blue: '#bd93f9', magenta: '#ff79c6', cyan: '#8be9fd' },
  monokai: { label: 'Monokai', bg: '#272822', fg: '#f8f8f2', cursor: '#f8f8f0', selection: '#49483e', red: '#f92672', green: '#a6e22e', yellow: '#e6db74', blue: '#66d9ef', magenta: '#ae81ff', cyan: '#66d9ef' },
  nord: { label: 'Nord', bg: '#2e3440', fg: '#d8dee9', cursor: '#d8dee9', selection: '#4c566a', red: '#bf616a', green: '#a3be8c', yellow: '#ebcb8b', blue: '#81a1c1', magenta: '#b48ead', cyan: '#8fbcbb' },
  github: { label: 'GitHub Light', bg: '#ffffff', fg: '#24292e', cursor: '#24292e', selection: '#0366d625', red: '#d73a49', green: '#28a745', yellow: '#b08800', blue: '#0366d6', magenta: '#6f42c1', cyan: '#005cc5' },
};
const ANSI = { red: '\x1b[31m', green: '\x1b[32m', yellow: '\x1b[33m', blue: '\x1b[34m', magenta: '\x1b[35m', cyan: '\x1b[36m', bold: '\x1b[1m', reset: '\x1b[0m' };
const DANGER_CMDS = ['reload', 'reboot', 'erase', 'format', 'delete', 'reset saved-configuration', 'undo startup'];

const stageEl = ref(null);
const sidebarOpen = ref(true);
const settingsOpen = ref(false);
const searchOpen = ref(false);
const searchText = ref('');
const allCommands = ref([]);
const commandsLoaded = ref(false);
const activeReady = ref(false);
const ctxMenu = ref(null);

const containers = new Map();
const instances = new Map();

const activeDeviceName = computed(() => {
  const s = store.terminal.sessions.find((x) => x.id === store.terminal.activeId) || store.terminal.sessions[0];
  return s?.device?.name || s?.device?.ip || s?.device?.ip_address || 'SSH 终端';
});
const snippets = computed(() => {
  const s = store.terminal.sessions.find((x) => x.id === store.terminal.activeId);
  const vendor = String(s?.device?.vendor || '').toLowerCase().trim();
  const usable = allCommands.value.filter((c) => c.enabled !== false && String(c.command || '').trim());
  if (!vendor) return usable;
  const matched = usable.filter((c) => !c.vendor || String(c.vendor).toLowerCase().trim() === vendor);
  return matched.length ? matched : usable;
});

function effectiveTheme() {
  if (store.terminal.theme === 'auto') return store.theme === 'dark' ? THEMES.dark : THEMES.light;
  return THEMES[store.terminal.theme] || THEMES.dark;
}
function isDarkColor(hex) {
  const m = String(hex || '').trim().replace('#', '');
  if (m.length !== 6) return true;
  const r = parseInt(m.slice(0, 2), 16);
  const g = parseInt(m.slice(2, 4), 16);
  const b = parseInt(m.slice(4, 6), 16);
  return (0.299 * r + 0.587 * g + 0.114 * b) < 140;
}
// 终端外壳跟随终端内容明暗（跟随系统时即跟随系统主题）
const shellDark = computed(() => isDarkColor(effectiveTheme().bg));
function themeOptions() {
  const t = effectiveTheme();
  return {
    background: t.bg, foreground: t.fg, cursor: t.cursor,
    selectionBackground: t.selection, red: t.red, green: t.green,
    yellow: t.yellow, blue: t.blue, magenta: t.magenta, cyan: t.cyan,
  };
}

const HIGHLIGHT_MAX_CHARS = 8192;

function highlightOutput(text) {
  if (!text) return '';
  const str = String(text);
  // 大段回显（show tech-support / 整份配置）跳过正则着色，避免主线程卡顿
  if (str.length > HIGHLIGHT_MAX_CHARS) return str;
  const tokens = [];
  let html = str.replace(/\x1b\[[0-9;]*m/g, (m) => { tokens.push(m); return `@@T${tokens.length - 1}@@`; });
  const mark = (re, ansi) => {
    html = html.replace(re, (m) => { tokens.push(ansi + m + ANSI.reset); return `@@T${tokens.length - 1}@@`; });
  };
  mark(/(<[^>\r\n]+>|\[[^\]\r\n]+\])/g, ANSI.bold + ANSI.cyan);
  mark(/\b((?:\d{1,3}\.){3}\d{1,3}(?:\/\d{1,2})?)\b/g, ANSI.green);
  mark(/\b((?:GigabitEthernet|GE|XGE|TenGigabitEthernet|Te|TwentyFiveGigE|FortyGigabitEthernet|Fo|HundredGigE|Hu|FastEthernet|Fa|Ethernet|Eth|Vlanif|Vlan|Loopback|Lo|Port-channel|Po|Eth-Trunk|Tunnel|Tu|Vbdif|MEth|M-Ethernet|MgmtEth|Cell)[0-9\/\.\-:]*)\b/gi, ANSI.yellow);
  mark(/\b(display|show|configure terminal|configure|interface|ip address|sysname|undo|no|shutdown|quit|exit|save|commit|ping|tracert|traceroute)\b/gi, ANSI.magenta + ANSI.bold);
  mark(/\b(OSPF|BGP|EIGRP|RIP|IS-IS|ISIS|TCP|UDP|ICMP|VRRP|LACP|STP|RSTP|MSTP|LLDP|SNMP|SSH|Telnet|DHCP|DNS|ARP)\b/g, ANSI.blue);
  mark(/\b(Error|Failed|Fail|Timeout|Unrecognized|invalid|Incomplete|Ambiguous|deny|denied|ERR|down|DOWN)\b/g, ANSI.red + ANSI.bold);
  return html.replace(/@@T(\d+)@@/g, (_, idx) => tokens[Number(idx)]);
}

function setContainer(id, el) {
  if (el) containers.set(id, el);
  else containers.delete(id);
}

// 右键菜单：左键只负责拖选，右键才弹出复制/粘贴/全选
function closeCtxMenu() {
  ctxMenu.value = null;
}
function openCtxMenu(e, inst) {
  if (!inst || inst.destroyed) return;
  e.preventDefault();
  e.stopPropagation();
  const hasSelection = !!inst.term.getSelection();
  ctxMenu.value = {
    x: Math.min(e.clientX, window.innerWidth - 176),
    y: Math.min(e.clientY, window.innerHeight - 148),
    hasSelection,
    inst,
  };
}
function sanitizePaste(text) {
  return String(text || '')
    .replace(/\r\n/g, '\n')
    .replace(/\n/g, '\r')
    // 过滤终端鼠标报告序列，避免粘贴把鼠标追踪编码喂给设备
    .replace(/\x1b\[<\d+;\d+;\d+[Mm]/g, '')
    .replace(/\x1b\[M[\s\S]{3}/g, '');
}
async function copySelection(inst) {
  const text = inst?.term?.getSelection() || '';
  closeCtxMenu();
  if (!text) return;
  try {
    await navigator.clipboard.writeText(text);
  } catch {
    const ta = document.createElement('textarea');
    ta.value = text;
    ta.style.cssText = 'position:fixed;opacity:0;pointer-events:none';
    document.body.appendChild(ta);
    ta.select();
    try { document.execCommand('copy'); } catch { /* ignore */ }
    ta.remove();
  }
  inst?.term?.focus();
}
async function pasteFromClipboard(inst) {
  closeCtxMenu();
  if (!inst?.ready || inst.ws?.readyState !== WebSocket.OPEN) {
    return ElMessage.warning('终端尚未连接，暂不能粘贴');
  }
  let text = '';
  try {
    text = await navigator.clipboard.readText();
  } catch {
    return ElMessage.info('剪贴板读取受限，请使用 Ctrl+V 粘贴');
  }
  const clean = sanitizePaste(text);
  if (clean) instSend(inst, clean);
  inst.term.focus();
}
function selectAllText(inst) {
  closeCtxMenu();
  inst?.term?.selectAll();
  inst?.term?.focus();
}
function onCtxSelect(index) {
  const inst = ctxMenu.value?.inst;
  if (index === 'copy') copySelection(inst);
  else if (index === 'paste') pasteFromClipboard(inst);
  else if (index === 'selectAll') selectAllText(inst);
}
function onEscClose(e) {
  if (e.key === 'Escape') closeCtxMenu();
}

function getActiveInst() {
  return instances.get(store.terminal.activeId) || Array.from(instances.values())[0] || null;
}
function updateReady() {
  activeReady.value = !!getActiveInst()?.ready;
}

function instSend(inst, data) {
  if (!inst || inst.destroyed || !inst.ready || inst.ws?.readyState !== WebSocket.OPEN) return false;
  try { inst.ws.send(String(data)); return true; } catch { return false; }
}
function sendResize(inst, cols, rows) {
  instSend(inst, JSON.stringify({ type: 'resize', cols: cols || 120, rows: rows || 30 }));
}
function flushPending(inst) {
  if (!inst?.ready) return;
  while (inst.pending.length) {
    const cmd = inst.pending.shift();
    if (!instSend(inst, cmd)) { inst.pending.unshift(cmd); break; }
  }
}
function execCommand(inst, cmd) {
  const clean = String(cmd || '').trim();
  if (!clean || !inst || inst.destroyed) return;
  // 命令先入队：即使 WebSocket 尚未建好，onopen 后也会自动执行，杜绝「第一次打开点不了」
  inst.pending.push(clean + '\r');
  flushPending(inst);
}

function connectWs(inst) {
  if (!inst || inst.destroyed) return;
  if (inst.ws && (inst.ws.readyState === WebSocket.OPEN || inst.ws.readyState === WebSocket.CONNECTING)) return;
  let url;
  try {
    url = api.wsUrl(`/ws/ssh/${encodeURIComponent(inst.session.key)}/`);
  } catch {
    const proto = location.protocol === 'https:' ? 'wss' : 'ws';
    url = `${proto}://${location.host}/ws/ssh/${encodeURIComponent(inst.session.key)}/`;
  }
  const ws = new WebSocket(url);
  inst.ws = ws;
  inst.ready = false;
  updateReady();

  ws.onopen = () => {
    if (inst.destroyed) { ws.close(); return; }
    inst.ready = true;
    inst.reconnect = 0;
    sendResize(inst, inst.term.cols, inst.term.rows);
    flushPending(inst);
    updateReady();
  };
  ws.onmessage = (e) => {
    const text = String(e.data || '');
    if (text.includes('认证失败') || text.includes('连接失败')) inst.authFailed = true;
    inst.term.write(highlightOutput(text));
  };
  ws.onclose = (e) => {
    inst.ready = false;
    updateReady();
    if (inst.destroyed) return;
    if (inst.authFailed || e.code === 4001 || e.code === 4002 || e.code === 4003) return;
    if (inst.reconnect < 3) {
      inst.reconnect += 1;
      inst.term.write(`\r\n\x1b[33m[网络波动，正在重连... 第 ${inst.reconnect}/3 次]\x1b[0m\r\n`);
      setTimeout(() => connectWs(inst), 1500 * inst.reconnect);
    } else {
      inst.term.write('\r\n\x1b[31m[连接已断开，请重新打开终端]\x1b[0m\r\n');
    }
  };
}

function createInstance(session) {
  const el = containers.get(session.id);
  if (!el || instances.has(session.id)) return;
  const term = new Terminal({
    cursorBlink: true,
    fontSize: store.terminal.fontSize,
    fontFamily: 'ui-monospace, Menlo, Consolas, monospace',
    scrollback: 5000,
    convertEol: true,
    rightClickSelectsWord: false,
    theme: themeOptions(),
  });
  const fitAddon = new FitAddon();
  const searchAddon = new SearchAddon();
  term.loadAddon(fitAddon);
  term.loadAddon(searchAddon);
  term.open(el);

  const inst = {
    session, term, fitAddon, searchAddon, ws: null,
    destroyed: false, ready: false, reconnect: 0,
    authFailed: false, lineBuffer: '', pending: [],
  };
  instances.set(session.id, inst);

  // 左键拖选交给 xterm 自身处理，不再自动复制；右键弹出 Element Plus 菜单
  el.addEventListener('contextmenu', (e) => openCtxMenu(e, inst));

  term.onData(async (data) => {
    if (data === '\r') {
      if (DANGER_CMDS.some((d) => inst.lineBuffer.toLowerCase().includes(d))) {
        try {
          await ElMessageBox.confirm(`即将执行高风险命令「${inst.lineBuffer.trim()}」，确定继续吗？`, '危险命令确认', {
            confirmButtonText: '确认执行', cancelButtonText: '取消', type: 'warning',
          });
          instSend(inst, data);
        } catch {
          instSend(inst, '\x7f'.repeat(inst.lineBuffer.length));
        }
        inst.lineBuffer = '';
        return;
      }
      inst.lineBuffer = '';
    } else if (data === '\x7f') {
      inst.lineBuffer = inst.lineBuffer.slice(0, -1);
    } else if (data.length === 1 && data >= ' ') {
      inst.lineBuffer += data;
    }
    instSend(inst, data);
  });
  term.onResize(({ cols, rows }) => sendResize(inst, cols, rows));

  connectWs(inst);
  setTimeout(() => safeFit(inst), 80);
}

function disposeInstance(id) {
  const inst = instances.get(id);
  if (!inst) return;
  inst.destroyed = true;
  inst.ready = false;
  try { inst.ws?.close(); } catch (_) {}
  inst.term.dispose();
  instances.delete(id);
  updateReady();
}

function closeSession(id) {
  disposeInstance(id);
  store.closeSession(id);
}

function safeFit(inst) {
  try { inst?.fitAddon.fit(); } catch (_) {}
}
function fit() {
  nextTick(() => {
    const inst = getActiveInst();
    safeFit(inst);
    try { inst?.term.focus(); } catch (_) {}
  });
}

// 统一同步实例与 DOM：最小化仅隐藏 DOM（v-show），保留 SSH 会话、xterm 与 scrollback；
// 只有会话真正关闭（从 store 移除）时才销毁实例。
function syncInstances() {
  const alive = new Set(store.terminal.sessions.map((s) => s.id));
  for (const id of Array.from(instances.keys())) {
    if (!alive.has(id)) disposeInstance(id);
  }
  if (!store.terminal.visible) return;
  for (const s of store.terminal.sessions) createInstance(s);
  updateReady();
  fit();
}
watch(() => [store.terminal.visible, store.terminal.sessions.map((s) => s.id).join(',')].join('|'),
  () => syncInstances(), { flush: 'post' });
watch(() => store.terminal.activeId, () => { updateReady(); fit(); });
watch(() => store.terminal.fullscreen, () => fit());
watch(() => [store.terminal.theme, store.terminal.fontSize], applyAppearance);
watch(() => store.theme, () => { if (store.terminal.theme === 'auto') applyAppearance(); });

function applyAppearance() {
  for (const inst of instances.values()) {
    inst.term.options.theme = themeOptions();
    inst.term.options.fontSize = store.terminal.fontSize;
  }
  fit();
}

function doSearch() {
  const inst = getActiveInst();
  if (!inst || !searchText.value) return;
  inst.searchAddon.findNext(searchText.value);
}
function findNext() {
  const inst = getActiveInst();
  if (inst && searchText.value) inst.searchAddon.findNext(searchText.value);
}
function findPrev() {
  const inst = getActiveInst();
  if (inst && searchText.value) inst.searchAddon.findPrevious(searchText.value);
}
function clearSearch() {
  searchOpen.value = false;
  searchText.value = '';
  getActiveInst()?.searchAddon.clearDecorations();
}

async function loadCommands(force = false) {
  if (commandsLoaded.value && !force) return;
  try {
    const res = await api.get('/api/commands/');
    allCommands.value = res?.commands || [];
    commandsLoaded.value = true;
  } catch { allCommands.value = []; }
}
function toggleSidebar() {
  sidebarOpen.value = !sidebarOpen.value;
  if (sidebarOpen.value) loadCommands();
}
async function runSnippet(cmd) {
  const inst = getActiveInst();
  if (!inst || inst.destroyed) return ElMessage.warning('终端尚未就绪，请稍候重试');
  if (DANGER_CMDS.some((d) => new RegExp(`(?:^|\\s)${d.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}\\b`, 'i').test(cmd))) {
    try {
      await ElMessageBox.confirm(`即将执行高风险命令「${cmd}」，确定继续吗？`, '危险命令确认', {
        confirmButtonText: '确认执行', cancelButtonText: '取消', type: 'warning',
      });
    } catch { return; }
  }
  execCommand(inst, cmd);
}

const onWinResize = () => fit();
onMounted(() => {
  loadCommands();
  window.addEventListener('resize', onWinResize);
  window.addEventListener('mousedown', closeCtxMenu);
  window.addEventListener('blur', closeCtxMenu);
  window.addEventListener('resize', closeCtxMenu);
  window.addEventListener('keydown', onEscClose);
});
onBeforeUnmount(() => {
  window.removeEventListener('resize', onWinResize);
  window.removeEventListener('mousedown', closeCtxMenu);
  window.removeEventListener('blur', closeCtxMenu);
  window.removeEventListener('resize', closeCtxMenu);
  window.removeEventListener('keydown', onEscClose);
  for (const id of Array.from(instances.keys())) disposeInstance(id);
});
</script>

<style scoped lang="scss">
.term-mask {
  position: fixed; inset: 0; z-index: 2001;
  display: flex; align-items: center; justify-content: center;
  --sh-bg: #020617;
  --sh-header: #1e293b;
  --sh-border: #0f172a;
  --sh-surface: #0f172a;
  --sh-surface-hover: #1e293b;
  --sh-border-btn: #334155;
  --sh-text: #e2e8f0;
  --sh-text-muted: #94a3b8;
  --sh-text-strong: #ffffff;
  --sh-danger: #f87171;
  --sh-mask: rgba(15, 23, 42, .55);
  --sh-shadow: 0 24px 70px rgba(0, 0, 0, .5);
  background: var(--sh-mask);
}
.term-mask.shell-light {
  --sh-bg: #f8fafc;
  --sh-header: #eef2f7;
  --sh-border: #dbe2ea;
  --sh-surface: #ffffff;
  --sh-surface-hover: #e2e8f0;
  --sh-border-btn: #cbd5e1;
  --sh-text: #1e293b;
  --sh-text-muted: #64748b;
  --sh-text-strong: #0f172a;
  --sh-danger: #dc2626;
  --sh-mask: rgba(15, 23, 42, .35);
  --sh-shadow: 0 24px 70px rgba(15, 23, 42, .18);
}
.term-modal {
  width: min(1100px, 86vw); height: min(720px, 80vh);
  min-width: 620px; min-height: 420px;
  display: flex; flex-direction: column;
  background: var(--sh-bg); border: 1px solid var(--sh-border-btn);
  border-radius: 10px; overflow: hidden;
  box-shadow: var(--sh-shadow);
}
.term-modal.fullscreen { width: 100vw; height: 100vh; max-width: none; max-height: none; border-radius: 0; }
.term-header {
  display: flex; align-items: center; justify-content: space-between; gap: 8px;
  height: 44px; padding: 0 10px; flex: none;
  background: var(--sh-header); border-bottom: 1px solid var(--sh-border);
}
.term-tabs { display: flex; align-items: center; gap: 5px; flex: 1; min-width: 0; overflow-x: auto; }
.term-tab {
  display: flex; align-items: center; gap: 7px; height: 30px; padding: 0 9px;
  border-radius: 6px; color: var(--sh-text-muted); font-size: 12px; cursor: pointer; white-space: nowrap;
}
.term-tab:hover { background: var(--sh-surface-hover); color: var(--sh-text); }
.term-tab.active { background: var(--sh-surface); color: var(--sh-text-strong); }
.term-tab-dot { width: 6px; height: 6px; border-radius: 50%; background: #22c55e; }
.term-tab-name { max-width: 160px; overflow: hidden; text-overflow: ellipsis; }
.term-tab-close { color: var(--sh-text-muted); }
.term-tab-close:hover { color: var(--sh-danger); }
.term-header-right { display: flex; align-items: center; gap: 2px; flex: none; }
.term-icon-btn { width: 30px; height: 30px; color: var(--sh-text-muted); }
.term-icon-btn:hover, .term-icon-btn.on { background: var(--sh-surface-hover); color: var(--sh-text-strong); }
.term-icon-btn.danger:hover { background: rgba(239, 68, 68, .12); color: var(--sh-danger); }

.term-search-bar, .term-settings {
  display: flex; align-items: center; gap: 8px; flex: none;
  padding: 8px 12px; background: var(--sh-header); border-bottom: 1px solid var(--sh-border);
}
.ts-row { display: flex; align-items: center; gap: 10px; font-size: 12px; color: var(--sh-text); margin-right: 20px; }
.ts-size { font-size: 12px; color: var(--sh-text-muted); }
.term-body { display: flex; flex: 1; min-height: 0; }
.term-stage { flex: 1; min-width: 0; display: flex; position: relative; }
.term-instance { flex: 1; min-width: 0; height: 100%; padding: 6px; }
.term-instance :deep(.xterm) { height: 100%; }
.term-sidebar {
  width: 220px; flex: none; display: flex; flex-direction: column;
  background: var(--sh-header); border-left: 1px solid var(--sh-border);
  --el-button-bg-color: var(--sh-surface);
  --el-button-border-color: var(--sh-border-btn);
  --el-button-text-color: var(--sh-text);
  --el-button-hover-bg-color: var(--sh-surface-hover);
  --el-button-hover-text-color: var(--sh-text-strong);
  --el-button-hover-border-color: var(--sh-border-btn);
  --el-button-active-bg-color: var(--sh-surface);
  --el-button-active-text-color: var(--sh-text-strong);
  --el-button-active-border-color: var(--sh-border-btn);
  --el-text-color-regular: var(--sh-text);
  --el-fill-color-blank: var(--sh-surface);
}
.term-sidebar-head {
  display: flex; align-items: center; justify-content: space-between;
  padding: 9px 12px; font-size: 12.5px; font-weight: 600; color: var(--sh-text);
  border-bottom: 1px solid var(--sh-border);
}
.term-sidebar-status {
  display: flex; align-items: center; gap: 8px;
  padding: 7px 10px; border-bottom: 1px solid var(--sh-border);
}
.ts-hint { font-size: 11px; color: var(--sh-text-muted); }
.term-sidebar-list { flex: 1; overflow-y: auto; padding: 8px; display: flex; flex-direction: column; gap: 5px; }
.term-sidebar-list :deep(.el-button + .el-button) { margin-left: 0 !important; }
.term-snippet {
  width: 100%; margin-left: 0 !important;
  display: inline-flex; justify-content: flex-start;
  background: var(--sh-surface); border-color: var(--sh-border-btn); color: var(--sh-text);
  font-size: 12px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
}
.term-snippet:hover { background: var(--sh-surface-hover); color: var(--sh-text-strong); border-color: var(--sh-border-btn); }

.term-ctx {
  position: fixed; z-index: 2100; width: 168px;
  border: 1px solid var(--sh-border-btn); border-radius: 8px; overflow: hidden;
  background: var(--sh-surface); box-shadow: var(--sh-shadow);
}
.term-ctx-menu {
  border-right: none;
  background: var(--sh-surface);
  --el-menu-bg-color: var(--sh-surface);
  --el-menu-text-color: var(--sh-text);
  --el-menu-hover-bg-color: var(--sh-surface-hover);
  --el-menu-active-color: var(--sh-text-strong);
}
.term-ctx-menu :deep(.el-menu-item) { height: 32px; line-height: 32px; font-size: 12px; }
.term-ctx-tip {
  padding: 5px 10px; font-size: 10px; color: var(--sh-text-muted);
  border-top: 1px solid var(--sh-border);
}

.term-floating-pill {
  position: fixed; right: 24px; bottom: 24px; z-index: 1999;
  display: flex; align-items: center; gap: 9px;
  padding: 8px 12px 8px 9px; border-radius: 999px;
  background: var(--naop-panel, #fff); border: 1px solid var(--naop-border, #e5e7eb);
  box-shadow: 0 10px 28px rgba(15, 23, 42, .18);
  cursor: pointer; font-size: 12.5px; color: var(--naop-text, #1f2937);
  transition: transform .18s, border-color .18s, box-shadow .18s;
}
.term-floating-pill:hover { transform: translateY(-3px); border-color: #409eff; box-shadow: 0 12px 30px rgba(64, 158, 255, .25); }
.pill-icon {
  width: 26px; height: 26px; border-radius: 50%; display: grid; place-items: center;
  background: #409eff; color: #fff; flex: none;
}
.pill-text { max-width: 180px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.pill-badge {
  min-width: 18px; height: 18px; padding: 0 5px; border-radius: 9px;
  display: grid; place-items: center; background: #409eff; color: #fff; font-size: 11px;
}
.pill-close { color: var(--naop-muted, #6b7280); }
.pill-close:hover { color: #ef4444; }
</style>
