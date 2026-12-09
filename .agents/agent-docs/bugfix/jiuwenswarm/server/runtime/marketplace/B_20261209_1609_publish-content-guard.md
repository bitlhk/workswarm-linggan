---
id: B_20261209_1609_publish-content-guard
title: 上传期间能力文件变更不能标记为已发布基线
type: B
author: EagleZhou
author_email: zhousai5@huawei.com
designs: []
design_note: PR #14 评审发现并复现的实现缺陷，修复以符合既有上传并发保护约定，无独立设计。
modules:
  - jiuwenswarm/server/runtime/marketplace
files:
  - jiuwenswarm/server/runtime/marketplace/linggan_plugin_publish.py
  - tests/unit_tests/server/marketplace/test_linggan_plugin_publish.py
---

# 现象、根因与决定

候选 1d9773cbb 的上传流程只比较 manifest 防止并发覆盖。评审中在模拟远端成功提交后仅修改 Skill 文件，得到 published、localMetadataUpdated=true，但远端内容与本地内容不一致；本地 origin 的新 fingerprint 会错误地把未上传修改认作已发布基线。修改、增加、删除能力文件及预检期间修改的 4 个新用例在修复前均失败。

沿用安全归档的文件筛选和抗单文件变动摘要能力，对未改作者名的上传快照取摘要；真正发送前比较当前可发布材料，变化就停止发送。远端成功复核后再比较当前文件集合及内容，变化则返回 published、localMetadataUpdated=false，保留本地元数据与 origin，不自动重试发布。原有 manifest 保护继续保留。

不只检查 mtime 或 manifest，不使用已变化本地目录的最新 fingerprint 代替发布时的内容事实。摘要沿用上传排除策略，不因排除的 .env 或缓存变化把它们加入上传；校验只在独立上传流程执行，不进入模型或工具热路径。

# 验证与边界

修复后上传、编辑准备、npm 导入/目录三组 70 passed，包含真实 npm offline dry-run；4 个原失败场景通过。测试使用隔离数据目录和模拟 registry，没有真实发布、覆盖用户插件或访问业务 MCP。

这是对异步授权、查询与上传等待窗口的乐观一致性检查，不声称为外部编辑器提供跨进程文件锁。沿用上游安全归档与现有本地来源持久化接口，不改存储层原子替换实现。
