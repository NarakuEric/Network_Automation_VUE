# Network Automation

网络自动化运维平台：Vue 3 + TypeScript + Element Plus + ECharts + SCSS + D3 拓扑 + Electron 桌面壳，内嵌 Django 6 + Channels 本机服务，**纯 EXE、无浏览器入口**，仅监听 `127.0.0.1` 随机端口。

> 免费公开源码 · 禁止商用 · 许可 **CC BY-NC-SA 4.0**，详见 [LICENSE](LICENSE) 与 [NOTICE](NOTICE)。

## 官方渠道

- 原作者：**Caigou**（QQ 1603642770）
- 官方仓库：https://github.com/NarakuEric/Network_Automation_VUE
- 官方论坛：https://www.emulatedlab.com/forum.php
- 安装包只在官方仓库 Releases 发布；更新清单由原作者 Ed25519 私钥签名（`caigou-2026-12`），公钥内置于应用。商用须另行取得书面许可。

## 快速开始

直接下载官方 Releases 中的 `Network Automation Setup <版本>.exe` 安装运行即可，无需单独安装 Python / Node。

源码开发：

```bash
# 后端依赖
cd backend && python -m venv .venv && .venv/Scripts/pip install -r requirements.txt
cd ..
# 前端依赖
npm install
# 开发运行（Electron + Vite + 内嵌 Django）
npm run dev
# 仅构建前端（含静态守卫）
npm run build:web
# TypeScript 类型检查（vue-tsc）
npm run typecheck
# 回归测试（API 契约 + 后端 pytest）
npm test
# 构建安装版 EXE
npm run dist
# 统一发版（递增版本 + 构建 + 签名清单 + 清理旧包；NAOP_PUBLISH=1 同时上传 GitHub Release）
npm run release
```

## 目录结构

```text
backend/                 Django 6 项目（模型、迁移、多厂商解析 utils.py、按业务域拆分的 views/、tests/）
frontend/                Vue 3 + TypeScript + Vite 前端（页面、拓扑组件/引擎、路由、Pinia、SCSS 样式）
electron/                Electron 桌面壳（main.cjs / preload.cjs / updater.cjs / build.cjs）
scripts/                 签名清单、发版、GitHub 发布、API 契约 / UI / 文案 / 后端守卫、清理脚本
signing/public-key.json  内置 Ed25519 公钥
build/                   图标与 NSIS 安装器脚本（installer.nsh）
updates/latest.json      Ed25519 签名的官方更新清单
release/                 构建产物（只保留当前版本安装版 EXE）
```

## 功能一览

| 分组 | 页面 |
| --- | --- |
| 概览 | 仪表盘、网络拓扑（LLDP 自动发现） |
| 设备管理 | 设备列表、设备监控、批量配置下发 |
| 备份中心 | 设备备份、信息备份、备份历史（含差异对比） |
| 数据管理 | 信息数据管理（命令模板 / OID 字典库 / 采集事件）、IP 地址管理、端口管理 |
| 诊断工具 | SNMP 测试、网络连通性测试（Ping / TCP / Traceroute / SSH / Telnet）、日志中心（操作审计 / 运行日志） |

详细操作见 [USER-GUIDE.md](USER-GUIDE.md)，版本变更见 [CHANGELOG.md](CHANGELOG.md)。

## 数据、安全与更新

- 运行数据库、Fernet 加密密钥、known_hosts 与配置备份均保存在 `%APPDATA%\Network Automation\`，不随安装包分发；覆盖升级不会丢失设备与配置数据，安装器在覆盖前也会把旧版安装目录中的数据库和备份迁移过去。
- 首次运行按机器生成 Django SECRET_KEY 与设备密码加密密钥，并自动把旧版固定密钥加密的密码迁移到新密钥；升级前同步备份数据库、密钥与备份目录。
- 内嵌服务关闭 DEBUG、不挂载 `/media/` 静态路由，仅接受桌面壳随机 token 与白名单来源（Origin/Host）的请求；SSH 终端持久化主机密钥指纹（首次信任、变更拒绝）。
- 应用顶栏版本号打开**更新中心**：启动后自动静默检查并缓存结果，可在线一键升级、打开官方 Release 页面，或「选择本地安装包」按官方签名清单校验文件名、大小与 SHA-512（兼容 SHA-256）后升级。
- NSIS 安装向导会区分全新安装 / 升级 / 同版本重装 / 降级，并显示原作者与官方渠道。
- 顶栏「关于」查看原作者、许可、官方渠道与防伪说明。

## 质量守卫

`npm run build:web` 自动执行 `npm run check && npm run typecheck`；`npm test` 执行契约与单元测试：

- `scripts/check-ui-style.cjs`：前端 UI 全部使用 Element Plus，禁止 HTML 原生按钮/输入框/选择框/表格/标签与原生弹窗（拓扑卡片、侧栏与右键菜单均已 Vue 组件化，无例外）；
- `scripts/check-copy.cjs`：禁止已删除模块与过时文案残留；
- `scripts/check-backend.cjs`：后端 pyflakes 静态检查；
- `npm run typecheck`：`vue-tsc --noEmit` 全量 Vue 3 + TypeScript 类型检查；
- `scripts/check-api-contract.cjs`：前端 60 个 API 路径与后端路由一一匹配；
- `backend/tests/`：pytest 回归测试（安全鉴权、密钥迁移、时区、数据校验、SNMP BER、API 契约与冒烟）。

以上守卫均会在每次 `npm run release` 构建前自动执行。
