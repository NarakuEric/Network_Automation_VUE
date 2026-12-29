import { defineStore } from 'pinia';
import { reactive, ref } from 'vue';

export const useAppStore = defineStore('app', () => {
  const theme = ref(localStorage.getItem('naop-theme') || 'light');
  const collapsed = ref(localStorage.getItem('naop-collapsed') === '1');
  const devices = ref([]);
  const refreshKey = ref(0);

  /** 全局终端：会话跨页面常驻，最小化后以右下角胶囊存在 */
  const terminal = reactive({
    visible: false,
    minimized: false,
    fullscreen: false,
    sessions: [],
    activeId: null,
    theme: localStorage.getItem('naop-term-theme') || 'auto',
    fontSize: Number(localStorage.getItem('naop-term-font')) || 13,
  });

  function toggleTheme() {
    theme.value = theme.value === 'dark' ? 'light' : 'dark';
    localStorage.setItem('naop-theme', theme.value);
    applyTheme();
  }

  function applyTheme() {
    document.documentElement.classList.toggle('dark', theme.value === 'dark');
  }

  function toggleCollapsed() {
    collapsed.value = !collapsed.value;
    localStorage.setItem('naop-collapsed', collapsed.value ? '1' : '0');
  }

  function setTerminalTheme(val) {
    terminal.theme = val || 'auto';
    localStorage.setItem('naop-term-theme', terminal.theme);
  }

  function setTerminalFontSize(val) {
    terminal.fontSize = Math.min(24, Math.max(10, Number(val) || 13));
    localStorage.setItem('naop-term-font', String(terminal.fontSize));
  }

  function openTerminal(device) {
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

  function setActiveSession(id) {
    terminal.activeId = id;
  }

  function minimizeTerminal() {
    terminal.minimized = true;
    terminal.visible = false;
    terminal.fullscreen = false;
  }

  function restoreTerminal() {
    terminal.minimized = false;
    terminal.visible = true;
  }

  function closeSession(id) {
    const idx = terminal.sessions.findIndex((s) => s.id === id);
    if (idx === -1) return;
    terminal.sessions.splice(idx, 1);
    if (terminal.activeId === id) {
      terminal.activeId = terminal.sessions.length ? terminal.sessions[terminal.sessions.length - 1].id : null;
    }
    if (!terminal.sessions.length) closeTerminal();
  }

  function closeTerminal() {
    terminal.visible = false;
    terminal.minimized = false;
    terminal.fullscreen = false;
    terminal.sessions.splice(0);
    terminal.activeId = null;
  }

  function bump() {
    refreshKey.value += 1;
  }

  return {
    theme, collapsed, devices, terminal, refreshKey,
    toggleTheme, applyTheme, toggleCollapsed,
    openTerminal, setActiveSession, minimizeTerminal, restoreTerminal,
    closeSession, closeTerminal, setTerminalTheme, setTerminalFontSize, bump,
  };
});
