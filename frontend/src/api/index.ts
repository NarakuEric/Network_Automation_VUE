import axios, { type AxiosRequestConfig } from 'axios';
import { ElMessage } from 'element-plus';

const API_BASE = window.naop?.apiBase || '';
const WS_BASE = window.naop?.wsBase || `${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}`;
const API_TOKEN = window.naop?.apiToken || '';

export const http = axios.create({
  baseURL: API_BASE,
  timeout: 180000,
  headers: API_TOKEN ? { 'X-NAOP-Token': API_TOKEN } : {},
});

export function reportFrontend(level: string, message: string, url = ''): void {
  try {
    http.post('/api/logs/frontend/', { level, message, url }, { silent: true } as AxiosRequestConfig).catch(() => {});
  } catch { /* 忽略上报失败 */ }
}

http.interceptors.response.use(
  (resp) => {
    const data = resp.data;
    if (data && typeof data === 'object' && 'ok' in data && data.ok === false) {
      return Promise.reject(new Error(data.error || '请求失败') as never);
    }
    return data as never;
  },
  (err) => {
    const msg = err?.response?.data?.error || err?.message || '网络请求失败';
    const url = String(err?.config?.url || '').slice(0, 120);
    if (!err?.config?.url?.includes('/api/logs/frontend/')) reportFrontend('ERROR', msg, url);
    if (!err?.config?.silent) ElMessage.error(msg);
    return Promise.reject(err);
  },
);

function withToken(url: string): string {
  if (!API_TOKEN) return url;
  const sep = url.includes('?') ? '&' : '?';
  return `${url}${sep}token=${encodeURIComponent(API_TOKEN)}`;
}

async function fetchJson<T = any>(url: string, options: RequestInit = {}): Promise<T> {
  const headers: Record<string, string> = { ...(options.headers as Record<string, string> || {}) };
  if (API_TOKEN) headers['X-NAOP-Token'] = API_TOKEN;
  const res = await fetch(url.startsWith('/api/') ? `${API_BASE}${url}` : url, { ...options, headers });
  let json: any;
  try {
    json = await res.json();
  } catch {
    throw new Error(`HTTP ${res.status}`);
  }
  if (!res.ok || json?.ok === false) {
    throw new Error(json?.error || `HTTP ${res.status}`);
  }
  return json as T;
}

export const api = {
  get: <T = any>(url: string, params?: Record<string, unknown>, config?: AxiosRequestConfig): Promise<T> =>
    http.get(url, { ...config, params }) as unknown as Promise<T>,
  post: <T = any>(url: string, data?: unknown, config?: AxiosRequestConfig): Promise<T> =>
    http.post(url, data, config) as unknown as Promise<T>,
  fetch: fetchJson,
  wsUrl: (path: string) => withToken(`${WS_BASE}${path}`),
  mediaUrl: (path: string) => withToken(`${API_BASE}${path}`),
};

export function okMessage(msg = '操作成功'): void {
  ElMessage.success(msg);
}
