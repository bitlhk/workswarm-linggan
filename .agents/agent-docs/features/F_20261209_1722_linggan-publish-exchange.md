---
id: F_20261209_1722_linggan-publish-exchange
title: 复用灵感桌面登录自动兑换目标包发布凭据
type: F
author: EagleZhou
author_email: zhousai5@huawei.com
designs: []
design_note: 用户提供新增 exchange 接口，并确认请求包含 purpose=npm-publish 和目标 package；按明确接口需求实施。
modules:
  - jiuwenswarm/server/runtime/marketplace
  - jiuwenswarm/resources/agent/workspace/skills/workswarm-builtin/references/capabilities/plugin-uploader
files:
  - jiuwenswarm/server/runtime/marketplace/linggan_publish_auth.py
  - jiuwenswarm/server/runtime/marketplace/linggan_plugin_publish.py
  - jiuwenswarm/resources/agent/workspace/skills/workswarm-builtin/references/capabilities/plugin-uploader/SKILL.md
  - jiuwenswarm/resources/agent/workspace/skills/workswarm-builtin/references/capabilities/plugin-uploader/references/publishing-login.md
  - tests/unit_tests/server/marketplace/test_linggan_publish_auth.py
  - tests/unit_tests/server/marketplace/test_linggan_plugin_publish.py
---

# 决策与实现

本决定替代 F_20261209_1441 中“未有经确认兑换端点、复用用户 npmrc”的发布身份方案，其历史联调事实保留；不更改插件身份、版本、快照和远端成功复核约定。用户提供新的固定 exchange 端点，空对象/无 body 的真实调用均返回 REQUEST_INVALID，确认 JSON purpose/package 后成功。

新增独立发布授权模块，当前桌面原始身份仅用于 POST exchange。服务返回当前账号的 npm-login 临时用户名/密码、准确 package 范围、固定 registry/loginUrl、900 秒有效期。模块校验后 PUT 固定 npm 登录地址取得 Token，再复核桌面账号，为本次上传创建私有临时 npmrc；whoami 与 publish 显式使用同一个文件。正常、失败、取消均清理，多个上传不共享配置，不修改用户全局文件。

不把完整 registry 加入通用身份透传白名单，不向 npm 登录或其他域发送原始身份，不跟随授权重定向，不输出响应中的密码或 Token。拒绝错误账号、扩大包范围、外部登录地址、无效/过期授权和注入型 Token。明确上传仍不二次确认；预览不兑换，只有桌面登录失效才需要重新登录，兑换失败不回退另一份旧 npmrc。平台仍负责实际发布权限，不根据作者名推断授权。

# 验证与交付

首轮授权与上传 44 项测试通过，覆盖实际请求形态、账号/范围/目标/有效期校验、HTTP 错误与重定向、取消清理、并发配置隔离、与既有来源及并发保护的兼容，含真实 npm offline dry-run。

真实后台联调：从当前桌面的受保护 bridge 读取凭据，兑换仅用于测试包名的 grant、换 Token，用真实 npm whoami 确认账号匹配，退出后确认临时配置及目录已删除。没有点击界面、请求额外授权或发布任何真实包；凭据未写入日志、聊天或仓库。结果保存在系统 Temp 的无凭据测试输出中。

最终授权、上传、编辑准备、npm 导入/目录及桌面身份读取定向回归 124 passed。随后将 npm cwd/cache 也固定到临时授权目录、关闭 npm 磁盘日志，再次真实执行兑换到 whoami、验证临时目录清理，通过。发布子进程不读取插件项目的 npmrc 或写入用户全局缓存。

没有更改全局 npmrc、用户插件或依赖；没有重启桌面。未运行格式化、静态检查、完整测试集或前端构建，代码未提交或推送。
