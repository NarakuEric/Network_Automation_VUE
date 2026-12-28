# 更新日志

`package.json` 版本号每次 `npm run release` 自动递增 patch 位，避免安装版覆盖时被当成同版本跳过；构建号形如 `1.3.0+YYYYMMDD-HHMM`（UTC+8），同时写入 `release/build-info.json` 和前端顶栏。需要指定版本时用 `NAOP_VERSION=2.0.0 npm run release`。

每次发版产出安装版与免安装便携版两个 exe，同时生成 Ed25519 签名的 `updates/latest.json`（含双包 SHA-256/SHA-512），自动清掉上一版安装包。顶栏版本号可打开更新中心，支持在线 GitHub Release 与本地离线包两种升级通道，升级前自动备份数据库，便携版可回滚。配置 `update-source.json` 的 `githubRepo` 后，`NAOP_PUBLISH=1 npm run release` 或 `npm run publish:github` 会直接上传 Release。

## [1.3.3] — 2026-12-29 命名对齐、图标焕新与代码体检

**变更**
- exe 命名对齐 EVE-NG Lab Exam：`Network Automation <版本>.exe`（免安装便携版）与 `Network Automation Setup <版本>.exe`（安装版）。
- 更换应用图标：深蓝渐变圆角底 + 青色网络拓扑与终端提示符，同步用于安装包、窗口、任务栏与界面品牌区。
- 推送源码到 `NarakuEric/Network_Automation_VUE`，在线更新源接通 GitHub Release，验签与哈希校验流程与 EVE-NG Lab Exam 一致。

**修复**
- 设备下拉框筛选纳管设备时字段不匹配导致列表为空；设备字典补充 `port`/`is_managed`，编辑设备回显真实 SSH 端口。
- 端口按设备筛选参数前后端不一致；端口采集结果提示由固定 0 改为显示实际新增/更新数量。
- OID 字典「通用」筛选与「全部厂商」冲突；SNMP v3 补齐认证/加密协议与加密密码输入框。
- 网络连通性测试输出改为可读文本；「批量配置」更名为「批量采集」，与实际 show 命令采集行为一致。
- 侧边栏服务状态灯改为根据 `/api/health/` 实时检测；Web SSH 终端标题与连接地址统一使用 `ip` 字段。
- 在线更新检测改用 Electron `net.fetch`，跟随系统代理；兼容 GitHub Release 自动将文件名空格转成点号的资产命名。

## [1.3.0] — 2026-12-29 模块精简与自动更新

**变更**
- 删除「机房管理」与「设备台账」两个模块，侧边栏与功能搜索同步移除。
- OID 字典库回到「信息数据管理」，与命令模板、采集事件放在一起；SNMP 测试页只负责探测，可从字典直接选 OID。
- 删除「BPF表达式生成器」页面与入口。
- 侧边栏改为可折叠分组并支持功能搜索，顶栏显示面包屑、版本号与更新中心。
- 每次发布同时提供免安装便携版与 NSIS 安装版，旧的 exe 自动删除，只保留最新一版。

**兼容性**
- 设备、监控、配置、备份、IPAM、端口、SNMP、连通性测试等原有功能与数据结构不变。
