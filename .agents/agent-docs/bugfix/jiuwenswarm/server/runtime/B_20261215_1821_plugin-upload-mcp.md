---
id: B_20261215_1821_plugin-upload-mcp
title: 上传已有插件时误报 MCP 声明
type: B
author: yansuqing
author_email: yansuqing@huawei.com
modules:
  - jiuwenswarm/common
  - jiuwenswarm/server/runtime/marketplace
files:
  - jiuwenswarm/common/plugin_mcp.py
  - jiuwenswarm/server/runtime/marketplace/linggan_plugin_publish.py
  - jiuwenswarm/resources/agent/workspace/skills/workswarm-builtin/references/capabilities/plugin-creator/scripts/validate_plugin.py
  - jiuwenswarm/resources/agent/workspace/skills/workswarm-builtin/references/capabilities/plugin-creator/scripts/validate_plugin_hot_load_worker.py
  - jiuwenswarm/resources/agent/workspace/skills/workswarm-builtin/references/capabilities/plugin-uploader/SKILL.md
  - jiuwenswarm/resources/agent/workspace/skills/workswarm-builtin/references/capabilities/plugin-creator/SKILL.md
  - jiuwenswarm/resources/agent/workspace/skills/workswarm-builtin/references/capabilities/plugin-creator/references/fill-package.md
  - jiuwenswarm/resources/agent/workspace/skills/workswarm-builtin/references/capabilities/plugin-creator/references/manifest-spec.md
  - docs/zh/desktop-sso.md
  - docs/en/desktop-sso.md
  - tests/unit_tests/server/marketplace/test_linggan_plugin_publish.py
designs: []
design_note: 修正上传流程误用插件创建约束的问题，沿用现有插件格式和发布协议。
---

# 上传已有插件时误报 MCP 声明

## 触发条件和影响

在 release-linggan 的 776a7718b 上，已有插件的 manifest.json 包含非空 mcps 时，按 plugin-uploader 的指令运行默认创建校验，L1 会要求移除 mcps 和相关目录。即使插件此前已经在本机正常使用，首次上传、制作副本后上传和更新版本都会遇到这条建议。校验器只输出提示。若执行者据此改包，再发布的插件就可能缺少原有工具。

## 评审复现与修复

!23 的首版 6b10c861f 仅给上传增加了离线解析。制作副本后运行创建校验，仍在注册前失败。独立测试包还复现了两个问题。其一，热加载临时副本移除了 MCP，漏掉了 ToolCard 与服务的重名冲突。其二，Harness 在解析前会忽略非对象服务或丢弃错误类型的 args。只检查归一化后的列表无法判断原声明是否完整。

依据[插件市场契约](../../../../specs/jiuwenswarm/server/runtime/S_01_plugin-marketplace.md)，各入口共用原始字段检查和离线解析。保留无歧义的引用说明，使用运行时的服务名回退规则。`--for-upload` 只改变下一步提示。L2 在临时副本加载本地组件后核对实际绑定名。预览和发布从原插件构建归档，复查打包结果。若同时声明本地工具和 MCP 服务，子进程只检查绑定和卸载，不调用工具。工具模块仍会被导入和实例化。临时副本不会成为上传源。

## 验证

Windows、Python 3.11、agent-core 405f4208。执行 `python -m pytest -p no:cacheprovider -o "addopts=" --asyncio-mode=auto -q -rs`，范围为 `tests/unit_tests/server/marketplace/` 下的 test_linggan_plugin_publish.py、test_plugin_encoding.py、test_plugin_editing.py、test_linggan_publish_auth.py、test_npm_plugin_source.py。

修复前在 6b10c861f 上重现副本被拒、绑定冲突漏报和 file / dir 引用中部分无效服务被忽略。修复后五个文件合计 201 项通过，1 项因 Windows 无法创建符号链接而跳过。

在临时目录准备他人插件副本，按创建流程校验、注册、预览和模拟发布。在独立接收端工作区导入 npm 归档内的 workswarm.zip 并安装，检查声明、引用文件字节及 Harness 解析的服务数。另测原地修改、单次升版、首发与更新、重名、错误字段及部分损坏的引用。校验不连接远端 MCP，不启动 stdio 服务。没有线上发布。已经缺少声明的历史版本仍需使用原始完整插件重新发布。

## 第二轮复审

在 c3ceb5cc2 上，顶层 `args` 通过检查后仍可能被 `params.args` 中的字符串覆盖。JSON 或 YAML 引用中同一映射内的两个 `report` 服务在构造字典时只留下最后一个，加载后再检查数量无法发现丢失的声明。

共用校验先检查两处参数类型，并在解析引用时拒绝重复键。新增 8 项测试，修复前 6 项失败、2 项通过，修复后全部通过。重复键和错误参数在离线校验、预览与模拟发布中均被拒绝，模拟仓库未收到调用。有效参数覆盖使用真实客户端参数类验证，未启动子进程。上面五组回归共 209 项通过，1 项因 Windows 符号链接不可用跳过。

agent-core 405f4208 在参数缺省或为空数组时可能向 stdio 客户端传递 None。此问题需在运行时修复，当前变更不修改锁定依赖或插件声明。

## 合入后补充修复

在 `9383139a7` 上，Harness 优先使用的 `params.command`、`params.env`、`params.cwd` 仍可携带客户端无法接受的类型。顶层和嵌套启动字段现在共用校验逻辑，允许客户端支持的 `params.env: null` 和 `params.cwd: null`。错误信息仅指出字段路径和类型要求。

PyYAML 展开 `<<` 时会直接合并源映射，部分节点会跳过 `construct_mapping`。将显式键检查提前到 `compose_mapping_node` 后，单个合并块与合并列表中的重复服务名都能被发现，显式字段仍可覆盖继承的默认值。

Linux、Python 3.12.3、PyYAML 6.0.4、agent-core `405f4208` 下，修复前复现 9 项失败，修复后上述五组测试共 221 项通过。测试覆盖内联和引用配置、客户端参数构造、YAML 默认值覆盖，以及无效配置在预览与模拟发布申请临时权限或调用 npm 之前被拦截。未连接真实 MCP 服务或发布到正式广场。
