---
id: B_20261202_0917_gateway-release-updater
title: 灵感更新器未接入网关真实请求链路
type: B
author: EagleZhou
author_email: zhousai5@huawei.com
designs:
  - D-20261201-0957-linggan-desktop-release
modules:
  - jiuwenswarm/server
  - jiuwenswarm/channels/desktop
  - jiuwenswarm/common
files:
  - jiuwenswarm/server/gateway_entry.py
  - jiuwenswarm/channels/desktop/electron/main.cjs
  - jiuwenswarm/channels/desktop/desktop_app.py
  - jiuwenswarm/app.py
  - scripts/jiuwenswarm_exe_entry.py
  - pyproject.toml
  - tests/unit_tests/scripts/test_linggan_release.py
---

# 现象与根因

2026-12-02 重启后仍出现当前 0.2.8、主线 0.2.9 安装包及 openJiuwen 更新地址。此前只验证应用侧更新器及设置版本；实际 updater.* 在独立依赖 agent_gateway 注册，其 app_gateway 实例化依赖内的 UpdaterService，未使用本仓修改。重复重启不能解决装配遗漏。

# 修复决定

新增 server.gateway_entry 组合入口。先导入共享网关以保留 dotenv 顺序，再仅在灵感 edition 将其 UpdaterService 工厂绑定到应用实现。依赖 0.1.0 未提供显式工厂注入，兼容适配集中于组合入口，不修改 site-packages。非灵感版保持原工厂。源码 Electron、pywebview、统一 app、CLI 与冻结 dispatch 统一指向该入口；同步受管命令识别。未重新打包。

# 验证与结果

发行及桌面契约合计 81 项通过。新增回归实例化组合后的网关服务，注册真实 updater.get_status/get_conf/download/upgrade handler，确认灵感身份、浏览器模式、目标地址及没有下载 URL；另覆盖非灵感版保持原工厂。

仅结束已验证隶属于 launcher 23136 的桌面进程树，未停止 finance-skill-eval 服务。新 launcher 40680、网关 30000，实际命令为 python -m jiuwenswarm.server.gateway_entry。真实本机 WebSocket 查询状态与配置均返回 linggan、0.2.9-linggan-0.0.1、browser 及目标 GitCode Release 地址。首次诊断因环境代理握手超时，使用 proxy=None 后成功，未改变全局代理。

真实桌面无障碍树及截图确认灵感来源、组合版本、请到 GitCode 查看、登录查看按钮与冷却；没有旧主线下载按钮。窗口留在正确更新页。本次重启复用了加密登录缓存，无需输入密码。

候选为 a8a260418 加本地未提交修改；未提交、下载安装或发布。以后升级网关或更改启动路径，需重验注册 handler 及真实响应，不能用应用侧单测代替消费链路验证。GitCode 自动读取失败的中性手动引导继续适用。
