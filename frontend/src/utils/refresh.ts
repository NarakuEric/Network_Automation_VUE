import { onBeforeUnmount } from 'vue';
import { useAppStore } from '@/store/app';

/**
 * 订阅顶栏「刷新页面数据」事件：只重新加载当前页数据，不销毁/重建路由组件，
 * 从而保留筛选条件、表单与分页状态。
 */
export function useRefresh(handler: () => unknown): void {
  const store = useAppStore();
  let last = store.refreshKey;
  const onRefresh = () => {
    if (store.refreshKey === last) return;
    last = store.refreshKey;
    handler();
  };
  window.addEventListener('naop:refresh', onRefresh);
  onBeforeUnmount(() => window.removeEventListener('naop:refresh', onRefresh));
}
