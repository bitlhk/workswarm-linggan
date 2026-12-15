---
id: B_20261215_1311_plugin-control-characters
title: 插件编码校验误拒脚本中的控制字符
type: B
author: EagleZhou
author_email: zhousai5@huawei.com
modules:
  - jiuwenswarm/common
  - jiuwenswarm/server/runtime/marketplace
files:
  - jiuwenswarm/common/plugin_encoding.py
  - tests/unit_tests/server/marketplace/test_plugin_encoding.py
  - tests/unit_tests/server/marketplace/test_linggan_plugin_publish.py
designs: []
design_note: 修正现有插件编码校验误判，沿用原有准备、预览与发布流程。
---

# 插件编码校验误拒脚本中的控制字符

金融报告起步版的 `engine/bridge.mjs` 内嵌 YAML 解析器，用 U+0002、U+0018、U+001F 表示三个标记。文件能严格解码为 UTF-8，但旧校验在解码成功后又拒绝了这些字符，提示无法可靠识别编码。将字符转义能绕开报错，却会改写原始脚本。

按[插件市场契约](../../../../specs/jiuwenswarm/server/runtime/S_01_plugin-marketplace.md)在解码后单独检查 NUL，报错包含文件名和原因。其他控制字符交由文件自身的格式校验处理。BOM、GBK 和 UTF-16 转换规则不变。

Windows 上用原版插件复现了旧错误。修复后整包编码检查通过，原清单的首个工具另有双语描述格式错误。将原始脚本放入清单合规的隔离副本后，开启转码的创建校验 L0、L1 均通过，脚本 583388 字节及 SHA-256 保持不变。回归覆盖含控制字符的脚本与 GBK 文件混合准备、模拟发布后解包逐字节比较、只读与转码模式下拦截 NUL。未向正式广场发布。

首次运行时 Conda 环境缺少 SDK 的 `execution_environment` 模块，两个热加载用例无法导入。使用与仓库锁定版本一致的灵感版虚拟环境对当前源码复跑，插件编码、编辑、发布和授权四组共 120 项通过。
