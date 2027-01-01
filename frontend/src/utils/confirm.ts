import { ElMessageBox } from 'element-plus';

/**
 * 统一确认框：用户点击取消时返回 false，不抛出未处理的 Promise rejection
 * （避免被 main.ts 全局 unhandledrejection 当作前端异常上报日志）。
 */
export async function confirmBox(
  message: string,
  title = '提示',
  options: Record<string, unknown> = {},
): Promise<boolean> {
  try {
    await ElMessageBox.confirm(message, title, { type: 'warning', ...options });
    return true;
  } catch {
    return false;
  }
}
