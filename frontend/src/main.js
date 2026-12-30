import { createApp } from 'vue';
import { createPinia } from 'pinia';
import ElementPlus from 'element-plus';
import zhCn from 'element-plus/es/locale/lang/zh-cn';
import * as ElementPlusIconsVue from '@element-plus/icons-vue';
import 'element-plus/dist/index.css';
import 'element-plus/theme-chalk/dark/css-vars.css';
import '@xterm/xterm/css/xterm.css';
import './styles/main.css';
import App from './App.vue';
import router from './router';
import { useAppStore } from './store/app';
import { reportFrontend } from './api';

window.addEventListener('error', (e) => {
  reportFrontend('ERROR', String(e.message || '脚本错误').slice(0, 300), String(e.filename || '').slice(0, 120));
});
window.addEventListener('unhandledrejection', (e) => {
  reportFrontend('WARNING', String(e.reason?.message || e.reason || '未处理的 Promise 异常').slice(0, 300), '');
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
