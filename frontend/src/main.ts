import { createApp } from 'vue';
import { createPinia } from 'pinia';
import ElementPlus from 'element-plus';
import zhCn from 'element-plus/es/locale/lang/zh-cn';
import {
  Aim, Clock, Coin, Collection, Connection, Cpu, DataBoard, Document, DocumentCopy, Download,
  Expand, Fold, FolderOpened, FullScreen, Grid, Link, List, Loading, Minus, Monitor, Moon,
  Odometer, Plus, Refresh, Search, Share, Sunny, Tickets, Tools, TrendCharts, Upload, UploadFilled,
} from '@element-plus/icons-vue';
import 'element-plus/dist/index.css';
import 'element-plus/theme-chalk/dark/css-vars.css';
import '@xterm/xterm/css/xterm.css';
import './styles/main.scss';
import App from './App.vue';
import router from './router';
import { useAppStore } from './store/app';
import { reportFrontend } from './api';

window.addEventListener('error', (e: ErrorEvent) => {
  reportFrontend('ERROR', String(e.message || '脚本错误').slice(0, 300), String(e.filename || '').slice(0, 120));
});
window.addEventListener('unhandledrejection', (e: PromiseRejectionEvent) => {
  const reason = e.reason as { message?: string } | string | undefined;
  const msg = typeof reason === 'object' && reason !== null ? reason.message : reason;
  reportFrontend('WARNING', String(msg || '未处理的 Promise 异常').slice(0, 300), '');
});

const app = createApp(App);
const pinia = createPinia();
app.use(pinia);
app.use(router);
app.use(ElementPlus, { locale: zhCn });
// 仅按需注册实际用到的图标，保留 tree-shaking（路由 meta / 菜单分组 / 动态切换共 32 个）
const GLOBAL_ICONS = {
  Aim, Clock, Coin, Collection, Connection, Cpu, DataBoard, Document, DocumentCopy, Download,
  Expand, Fold, FolderOpened, FullScreen, Grid, Link, List, Loading, Minus, Monitor, Moon,
  Odometer, Plus, Refresh, Search, Share, Sunny, Tickets, Tools, TrendCharts, Upload, UploadFilled,
};
for (const [key, component] of Object.entries(GLOBAL_ICONS)) {
  app.component(key, component);
}
useAppStore().applyTheme();
app.mount('#app');
