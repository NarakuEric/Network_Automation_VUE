import { defineStore } from 'pinia';
import { ref } from 'vue';

export const useAppStore = defineStore('app', () => {
  const theme = ref(localStorage.getItem('naop-theme') || 'light');
  const collapsed = ref(localStorage.getItem('naop-collapsed') === '1');
  const devices = ref([]);
  const terminal = ref({ visible: false, device: null });
  const refreshKey = ref(0);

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

  function openTerminal(device) {
    terminal.value = { visible: true, device };
  }

  function closeTerminal() {
    terminal.value = { visible: false, device: null };
  }

  function bump() {
    refreshKey.value += 1;
  }

  return { theme, collapsed, devices, terminal, refreshKey, toggleTheme, applyTheme, toggleCollapsed, openTerminal, closeTerminal, bump };
});
