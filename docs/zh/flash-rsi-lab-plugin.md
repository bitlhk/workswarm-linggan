# FlashRSI 应用插件集成与升级迭代指南

FlashRSI 以 **WorkSwarm 0.2.9 自包含原生 Application Plugin** 形态集成，桌面端个人版与企业版侧边栏统一展示为 **FlashRSI**，开箱即用且不依赖 Node.js 或外部仓库源码。后续版本可通过标准 `.tar.gz` 插件包或仓库插件目录独立安装、原地升级与回滚。

## 1. 自包含插件架构与数据隔离

- **内置种子目录（仓库源）**：`<WORKSWARM_REPO>/jiuwenswarm/resources/application_plugins/flash-rsi-lab/`
- **用户运行副本目录**：`~/.jiuwenswarm/application_plugins/flash-rsi-lab/`（首次启动或版本递增时由宿主 `_ensure_bundled_application_plugins()` 自动同步，且绝不降级手工升级的新版本）
  - `extension.yaml` / `manifest.json`：插件清单（`id: flash-rsi-lab`、`title: FlashRSI`、`nav_key: app:flash-rsi-lab`、`render_mode: iframe`）
  - `extension.py`：`ApplicationPluginExtension` 后端入口，注册 `local_only=True` RPC `plugin.flash_rsi_lab.meta` 与 `plugin.flash_rsi_lab.http`，内置默认 `lab_data_root` / 3 级运行态自动推导与灵感账号 SSO 模型支持（`workswarm:login:<model_name>`）
  - `frontend/dist/`：预构建确定性静态工作台（含离线皮肤与字体、纯 SVG 决策树、Electron/PyWebView 双壳导出；零 `innerHTML`、零外网 CDN）
  - `tools/`：21 条 Lab HTTP API 路由、材料冻结、评测标准解析、共享 3 槽 Beam Search 监控与就地插件升级桥接
  - `runner/workswarm_rsi_flash/`：内嵌自包含 Python 优化引擎（GEPA / OPRO / ACE 多算子分支演化与评测）
  - `flashrsi_vendor/flashrsi/`：内嵌自包含纯 Python `JiuwenSwarm` Process CLI `0.2` 适配层
  - `runtime/`：跨平台文件锁与安全原语（`platform_fs.py`）、跨平台进程树与 UTF-8/代理原语（`platform_proc.py`）、冻结态自调度入口（`bootstrap_entry.py`）与健康诊断器（`doctor.py`）
  - `vendor_host_helpers/`：Stage A 兼容兜底模块（`rsi_capture_export_policy.py`、`skill_snapshot_poc.py`）
  - `upstream/co-rsi-lab/`：上游开源归属与许可证文件
  - `plugin-package.json`：全量静态资产 SHA-256 校验清单
- **实验历史独立存储**：所有冻结材料、实验运行记录、评测产物与升级备份均保存在 `<JIUWENSWARM_DATA_DIR>/flash-rsi-lab/`（默认 `~/.jiuwenswarm/flash-rsi-lab/`），与插件代码目录彻底解耦，升级或回滚均不丢失历史数据。
- **备份目录**：每次 `install` / `upgrade` 均先将旧版本原子备份到 `<PLUGINS_DIR>/.flash-rsi-lab-backups/<UTC时间戳>/`。

## 2. 常用运维命令

### 检查安装状态、健康度与 Gateway 注册

```bash
python scripts/install_flash_rsi_plugin.py status
```

### 打包标准 `.tar.gz` 插件分发包（含 4 重门禁校验）

```bash
python scripts/install_flash_rsi_plugin.py package \
  --output dist/plugins/flash-rsi-lab-0.2.0.tar.gz
```

### 隔离预检（绝不触碰 `~/.jiuwenswarm`）

```bash
# 仅在临时目录执行 4 重门禁预检（零写入目标目录）
python scripts/install_flash_rsi_plugin.py install --dry-run

# 安装到隔离目录联调
python scripts/install_flash_rsi_plugin.py install \
  --install-isolated /tmp/workswarm-flashrsi-staging
```

### 安装或原地升级到正式 WorkSwarm 桌面端

```bash
# 首次安装（必须显式传入 --confirm-live-host，否则以退出码 2 拒绝写入）
python scripts/install_flash_rsi_plugin.py install --confirm-live-host

# 从版本化 .tar.gz 原地升级
python scripts/install_flash_rsi_plugin.py upgrade \
  --source dist/plugins/flash-rsi-lab-0.2.0.tar.gz \
  --confirm-live-host
```

### 一键回滚到上一版本

```bash
python scripts/install_flash_rsi_plugin.py rollback --confirm-live-host
```

## 3. 生效规则（Reload Rules）

1. **仅前端静态资源改动**（`frontend/dist/*`）：同步插件目录后，在桌面端刷新页面或切换侧边栏重新进入 **FlashRSI** 即可生效，无需重启 Gateway。
2. **Runner / 适配层改动**（`runner/workswarm_rsi_flash/*`、`flashrsi_vendor/flashrsi/*`）：每次预检与实验均以独立子进程启动，下一次实验点击即刻生效，无需重启宿主。
3. **插件宿主入口或清单改动**（`extension.py`、`extension.yaml`、`tools/*`、`runtime/*`）：需重启 WorkSwarm Gateway 或重启桌面端，由 `ExtensionLoader` 重新加载新模块。
4. **被优化的业务技能插件原地升级**（如 `cmb-corporate-profile` 从 `1.0.0` 升级至 `1.0.1`）：在 FlashRSI P5 执行「一键升级」后，新发起的对话会话（`/chat/new`）即刻热加载新版插件并写入 `plugin-load-receipts/<plugin_id>.json`，**无需重启 WorkSwarm**。

## 4. 四重门禁与跨平台说明（Windows & macOS）

每次 `package` / `install` / `upgrade` 均强制通过以下 4 重门禁：
1. **安全扫描**：零硬编码密钥/Token（`sk-*`、`ghp_*`、`AKIA*`、`Bearer`）、零个人绝对路径、零 `.env*`/`*.log` 残留、零旧 `plugin.rsi_lab.*` 或 `co-rsi-backend`/`127.0.0.1:8000` 残留。
2. **前端产物校验**：验证 `frontend/dist/index.html`、`frontend/dist/build.json` 存在，`.gitignore` 白名单放行 `frontend/dist/`，且产物零 `innerHTML`/`outerHTML`/外网 CDN。
3. **自包含运行态诊断**：验证 `runtime/doctor.py --json` 返回 `status == "READY"`，以及内嵌 `workswarm_rsi_flash` 量表解析与 `flashrsi` 版本校验冒烟通过。
4. **宿主加载器实测**：调用真实 `agent_gateway.extensions.loader.ExtensionLoader` 加载插件，确认 `plugin_id == "flash-rsi-lab"`、`title == "FlashRSI"`、`nav_key == "app:flash-rsi-lab"`，且两条 RPC 均为 `local_only=True`。

Windows 环境特别说明：
- 所有跨进程锁均走 `portalocker` / `filelock`（Win32 `LockFileEx`），目录替换与清理内置 `5 × 50~400ms` 退避与只读位清除以应对杀软/SQLite 句柄锁。
- 单次原生隔离运行目录自动映射至短路径 `%TEMP%\frsi\<id>` 规避 260 字符 `MAX_PATH`，结束后自动回拷回执与事件轨迹。
- 文本快照与补丁强制 UTF-8 + LF（`newline="\n"`），保证 Windows 与 macOS 的补丁匹配和 SHA-256 完全一致。
