import axios from 'axios';
import { ElMessage } from 'element-plus';

const API_BASE = window.naop?.apiBase || '';
const WS_BASE = window.naop?.wsBase || `${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}`;

export const http = axios.create({
  baseURL: API_BASE,
  timeout: 180000,
});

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
    if (!err?.config?.silent) ElMessage.error(msg);
    return Promise.reject(err);
  },
);

export const api = {
  get: (url, params) => http.get(url, { params }),
  post: (url, data, config) => http.post(url, data, config),
  wsUrl: (path) => `${WS_BASE}${path}`,
  mediaUrl: (path) => `${API_BASE}${path}`,
};

export function okMessage(msg = '操作成功') {
  ElMessage.success(msg);
}
