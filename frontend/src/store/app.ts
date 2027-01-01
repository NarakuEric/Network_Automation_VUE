import { defineStore } from 'pinia';
import { reactive, ref } from 'vue';
import type { DeviceBrief, TerminalSession } from '@/types';

export interface TerminalState {
  visible: boolean;
  minimized: boolean;
  fullscreen: boolean;
  sessions: TerminalSession[];
  activeId: string | null;
  theme: string;
  fontSize: number;
}

export const useAppStore = defineStore('app', () => {
  // 未手动指定主题时跟随操作系统 prefers-color-scheme
  let systemThemeBound = false;
  const hasManualTheme = !!localStorage.getItem('naop-theme');
  const theme = ref<string>(hasManualTheme
    ? localStorage.getItem('naop-theme') || 'light'
    : (window.matchMedia?.('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'));
  const collapsed = ref(localStorage.getItem('naop-collapsed') === '1');
  const devices = ref<DeviceBrief[]>([]);
  const refreshKey = ref(0);

  /** 全局终端：会话跨页面常驻，最小化后以右下角胶囊存在 */
  const terminal = reactive<TerminalState>({
    visible: false,
    minimized: false,
    fullscreen: false,
    sessions: [],
    activeId: null,
    theme: localStorage.getItem('naop-term-theme') || 'auto',
    fontSize: Number(localStorage.getItem('naop-term-font')) || 13,
  });

  function toggleTheme(): void {
    theme.value = theme.value === 'dark' ? 'light' : 'dark';
    localStorage.setItem('naop-theme', theme.value);
    applyTheme();
  }

  function applyTheme(): void {
    document.documentElement.classList.toggle('dark', theme.value === 'dark');
    if (!window.matchMedia || systemThemeBound) return;
    systemThemeBound = true;
    const mq = window.matchMedia('(prefers-color-scheme: dark)');
    const onChange = (e: MediaQueryListEvent) => {
      if (localStorage.getItem('naop-theme')) return; // 用户手动切换后不再跟随系统
      theme.value = e.matches ? 'dark' : 'light';
      document.documentElement.classList.toggle('dark', theme.value === 'dark');
    };
    mq.addEventListener?.('change', onChange);
  }

  function toggleCollapsed(): void {
    collapsed.value = !collapsed.value;
    localStorage.setItem('naop-collapsed', collapsed.value ? '1' : '0');
  }

  function setTerminalTheme(val: string): void {
    terminal.theme = val || 'auto';
    localStorage.setItem('naop-term-theme', terminal.theme);
  }

  function setTerminalFontSize(val: number | string): void {
    terminal.fontSize = Math.min(24, Math.max(10, Number(val) || 13));
    localStorage.setItem('naop-term-font', String(terminal.fontSize));
  }

  function openTerminal(device: DeviceBrief): void {
    if (!device) return;
    const key = String(device.ip || device.ip_address || device.id || '');
    if (!key) return;
    let session = terminal.sessions.find((s) => s.key === key);
    if (!session) {
      session = { id: `sess_${Date.now()}_${Math.random().toString(36).slice(2, 6)}`, key, device: { ...device } };
      terminal.sessions.push(session);
    }
    terminal.activeId = session.id;
    terminal.minimized = false;
    terminal.visible = true;
  }

  function setActiveSession(id: string | null): void {
    terminal.activeId = id;
  }

  function minimizeTerminal(): void {
    terminal.minimized = true;
    terminal.visible = false;
    terminal.fullscreen = false;
  }

  function restoreTerminal(): void {
    terminal.minimized = false;
    terminal.visible = true;
  }

  function closeSession(id: string): void {
    const idx = terminal.sessions.findIndex((s) => s.id === id);
    if (idx === -1) return;
    terminal.sessions.splice(idx, 1);
    if (terminal.activeId === id) {
      terminal.activeId = terminal.sessions.length ? terminal.sessions[terminal.sessions.length - 1].id : null;
    }
    if (!terminal.sessions.length) closeTerminal();
  }

  function closeTerminal(): void {
    terminal.visible = false;
    terminal.minimized = false;
    terminal.fullscreen = false;
    terminal.sessions.splice(0);
    terminal.activeId = null;
  }

  function bump(): void {
    refreshKey.value += 1;
    // 通知当前页面原地刷新数据，不销毁路由组件，保留筛选条件与滚动位置
    window.dispatchEvent(new Event('naop:refresh'));
  }

  return {
    theme, collapsed, devices, terminal, refreshKey,
    toggleTheme, applyTheme, toggleCollapsed,
    openTerminal, setActiveSession, minimizeTerminal, restoreTerminal,
    closeSession, closeTerminal, setTerminalTheme, setTerminalFontSize, bump,
  };
});
