<template>
  <el-dialog
    v-model="visible"
    width="600px"
    class="about-dialog"
    :show-close="false"
    align-center
    destroy-on-close
  >
    <template #header>
      <div class="ab-header">
        <div class="ab-logo">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
            <circle cx="12" cy="12" r="9" /><path d="M12 11v5M12 8h.01" />
          </svg>
        </div>
        <div class="ab-head-text">
          <div class="ab-title">关于 Network Automation</div>
          <div class="ab-sub">免费公开源码 · 禁止商用 · 原作者与官方渠道信息</div>
        </div>
        <button class="ab-close" type="button" title="关闭" @click="visible = false">
          <el-icon :size="16"><Close /></el-icon>
        </button>
      </div>
    </template>

    <div class="ab-body">
      <div class="ab-author">
        <div class="ab-author-label">原作者 / Author</div>
        <div class="ab-author-name">Caigou</div>
        <div class="ab-author-desc">
          本软件由 Caigou 原创并免费公开源码，采用 CC BY-NC-SA 4.0 许可。允许非商业性的复制、修改与分发，但禁止任何商业用途；须保留原作者署名与许可声明、以相同许可共享，第三方 fork 不得声称为官方发布版。商用须另行取得书面许可。
        </div>
      </div>

      <div class="ab-card">
        <div class="ab-row"><span>GitHub 官方账号</span><strong>NarakuEric</strong></div>
        <div class="ab-row">
          <span>官方仓库</span>
          <a class="ab-link" href="https://github.com/NarakuEric/Network_Automation_VUE" @click.prevent="open('https://github.com/NarakuEric/Network_Automation_VUE')">
            NarakuEric/Network_Automation_VUE
          </a>
        </div>
        <div class="ab-row">
          <span>官方论坛</span>
          <a class="ab-link" href="https://www.emulatedlab.com/forum.php" @click.prevent="open('https://www.emulatedlab.com/forum.php')">
            EmulatedLab官方论坛
          </a>
        </div>
        <div class="ab-row"><span>联系 QQ</span><strong>1603642770</strong></div>
      </div>

      <div class="ab-card">
        <div class="ab-row"><span>当前版本</span><strong class="ab-mono">v{{ info.version }}</strong></div>
        <div class="ab-row"><span>构建号</span><strong class="ab-mono">{{ info.buildId }}</strong></div>
        <div class="ab-row"><span>许可协议</span><strong>CC BY-NC-SA 4.0</strong></div>
        <div class="ab-row"><span>版权</span><strong>Copyright (c) 2026 Caigou</strong></div>
      </div>

      <div class="ab-official">
        <div class="ab-official-title">如何识别官方发布版</div>
        <ul>
          <li>安装包只在上方官方仓库的 Releases 页面发布；EXE 文件属性含原作者信息。</li>
          <li>官方更新源在编译期固化，第三方改配置无法伪装成官方源。</li>
          <li>更新清单由原作者 Ed25519 私钥签名（caigou-2026-12），公钥内置于应用；验签不通过不会自动安装。</li>
        </ul>
      </div>
    </div>

    <template #footer>
      <div class="ab-footer">
        <span class="ab-copy">Copyright (c) 2026 Caigou · CC BY-NC-SA 4.0</span>
        <el-button @click="visible = false">关闭</el-button>
      </div>
    </template>
  </el-dialog>
</template>

<script setup>
import { onMounted, ref, watch } from 'vue';
import { Close } from '@element-plus/icons-vue';

const props = defineProps({ modelValue: Boolean });
const emit = defineEmits(['update:modelValue']);
const visible = ref(props.modelValue);
watch(() => props.modelValue, (v) => { visible.value = v; });
watch(visible, (v) => emit('update:modelValue', v));

const meta = typeof __NAOP_BUILD_META__ !== 'undefined' ? __NAOP_BUILD_META__ : { version: '', buildId: '' };
const info = ref({ version: meta.version, buildId: meta.buildId });

onMounted(async () => {
  try {
    if (window.naop?.update) info.value = await window.naop.update.info();
  } catch { /* 开发模式回退到构建元信息 */ }
});

function open(url) {
  if (window.naop?.openExternal) window.naop.openExternal(url);
  else window.open(url, '_blank', 'noopener');
}
</script>

<style scoped>
.about-dialog {
  --ab-surface: #f8fafc;
  --ab-card: #ffffff;
  --ab-border: #e2e8f0;
  --ab-text: #0f172a;
  --ab-muted: #64748b;
  --ab-primary: #2563eb;
  --ab-primary-soft: #eff6ff;
  --ab-grad: linear-gradient(135deg, #eff6ff 0%, #ffffff 100%);
  --ab-ok-soft: #ecfdf5;
  --ab-ok-border: #a7f3d0;
  --ab-ok-text: #065f46;
  --el-dialog-bg-color: var(--ab-card);
  --el-dialog-border-radius: 14px;
  --el-dialog-padding-primary: 0;
  border: 1px solid var(--ab-border);
  border-radius: 14px;
  overflow: hidden;
  box-shadow: 0 24px 64px rgba(15, 23, 42, 0.22);
  color: var(--ab-text);
}
html.dark .about-dialog {
  --ab-surface: #111827;
  --ab-card: #1e293b;
  --ab-border: #334155;
  --ab-text: #e2e8f0;
  --ab-muted: #94a3b8;
  --ab-primary: #60a5fa;
  --ab-primary-soft: rgba(37, 99, 235, 0.18);
  --ab-grad: linear-gradient(135deg, rgba(37, 99, 235, 0.2) 0%, rgba(30, 41, 59, 0.9) 100%);
  --ab-ok-soft: rgba(16, 185, 129, 0.12);
  --ab-ok-border: rgba(16, 185, 129, 0.3);
  --ab-ok-text: #a7f3d0;
}
.ab-mono { font-family: 'Consolas', 'Courier New', monospace; }

.ab-header {
  display: flex; align-items: center; gap: 12px;
  padding: 18px 22px; background: var(--ab-surface);
  border-bottom: 1px solid var(--ab-border);
}
.ab-logo {
  width: 38px; height: 38px; border-radius: 11px; flex-shrink: 0;
  background: var(--ab-primary-soft); color: var(--ab-primary);
  display: flex; align-items: center; justify-content: center;
}
.ab-logo svg { width: 21px; height: 21px; }
.ab-head-text { flex: 1; min-width: 0; }
.ab-title { font-size: 15px; font-weight: 700; }
.ab-sub { font-size: 11px; color: var(--ab-muted); margin-top: 3px; }
.ab-close {
  border: 0; background: transparent; color: var(--ab-muted);
  width: 28px; height: 28px; border-radius: 8px; cursor: pointer;
  display: flex; align-items: center; justify-content: center;
}
.ab-close:hover { background: var(--ab-border); color: var(--ab-text); }

.ab-body { padding: 18px 22px; display: flex; flex-direction: column; gap: 12px; }
.ab-author {
  background: var(--ab-grad); border: 1px solid var(--ab-border);
  border-radius: 10px; padding: 14px 16px;
}
.ab-author-label { font-size: 11px; font-weight: 600; color: var(--ab-primary); }
.ab-author-name { font-size: 20px; font-weight: 700; margin-top: 4px; }
.ab-author-desc { font-size: 12px; color: var(--ab-muted); line-height: 1.7; margin-top: 8px; }

.ab-card { border: 1px solid var(--ab-border); border-radius: 10px; padding: 6px 16px; }
.ab-row {
  display: flex; align-items: center; justify-content: space-between; gap: 16px;
  padding: 7px 0; font-size: 12px;
}
.ab-row > span { color: var(--ab-muted); flex-shrink: 0; }
.ab-row > strong { font-weight: 600; text-align: right; word-break: break-all; }
.ab-link { color: var(--ab-primary); text-decoration: none; text-align: right; word-break: break-all; }
.ab-link:hover { text-decoration: underline; }

.ab-official {
  background: var(--ab-ok-soft); border: 1px solid var(--ab-ok-border);
  border-radius: 10px; padding: 12px 16px; color: var(--ab-ok-text);
}
.ab-official-title { font-size: 12px; font-weight: 600; }
.ab-official ul { margin: 8px 0 0; padding-left: 18px; font-size: 11px; line-height: 1.75; }

.ab-footer {
  display: flex; align-items: center; justify-content: space-between; gap: 10px;
  padding: 12px 22px; background: var(--ab-surface);
  border-top: 1px solid var(--ab-border);
}
.ab-copy { font-size: 11px; color: var(--ab-muted); }
</style>
