import { createApp } from 'vue';
import { createPinia } from 'pinia';
import ElementPlus from 'element-plus';
import zhCn from 'element-plus/es/locale/lang/zh-cn';
import * as ElementPlusIconsVue from '@element-plus/icons-vue';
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
for (const [key, component] of Object.entries(ElementPlusIconsVue)) {
  app.component(key, component);
}
useAppStore().applyTheme();
app.mount('#app');
