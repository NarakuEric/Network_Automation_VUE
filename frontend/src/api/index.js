import axios from 'axios';
import { ElMessage } from 'element-plus';

const API_BASE = window.naop?.apiBase || '';
const WS_BASE = window.naop?.wsBase || `${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}`;
const API_TOKEN = window.naop?.apiToken || '';

export const http = axios.create({
  baseURL: API_BASE,
  timeout: 180000,
  headers: API_TOKEN ? { 'X-NAOP-Token': API_TOKEN } : {},
});

export function reportFrontend(level, message, url = '') {
  try {
    http.post('/api/logs/frontend/', { level, message, url }, { silent: true }).catch(() => {});
  } catch { /* 忽略上报失败 */ }
}

http.interceptors.response.use(
  (resp) => {
    const data = resp.data;
    if (data && typeof data === 'object' && 'ok' in data && data.ok === false) {
      return Promise.reject(new Error(data.error || '请求失败'));
    }
    return data;
  },
  (err) => {
    const msg = err?.response?.data?.error || err?.message || '网络请求失败';
    const url = String(err?.config?.url || '').slice(0, 120);
    if (!err?.config?.url?.includes('/api/logs/frontend/')) reportFrontend('ERROR', msg, url);
    if (!err?.config?.silent) ElMessage.error(msg);
    return Promise.reject(err);
  },
);

function withToken(url) {
  if (!API_TOKEN) return url;
  const sep = url.includes('?') ? '&' : '?';
  return `${url}${sep}token=${encodeURIComponent(API_TOKEN)}`;
}

export const api = {
  get: (url, params) => http.get(url, { params }),
  post: (url, data, config) => http.post(url, data, config),
  wsUrl: (path) => withToken(`${WS_BASE}${path}`),
  mediaUrl: (path) => withToken(`${API_BASE}${path}`),
};

export function okMessage(msg = '操作成功') {
  ElMessage.success(msg);
}
