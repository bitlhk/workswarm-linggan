---
id: B_20261214_1144_plugin-text-encoding
title: 插件文本编码不一致导致校验和上传失败
type: B
author: EagleZhou
author_email: zhousai5@huawei.com
modules:
  - jiuwenswarm/common
  - jiuwenswarm/server/runtime
  - jiuwenswarm/resources/agent/workspace/skills/workswarm-builtin/references/capabilities/plugin-creator
  - jiuwenswarm/resources/agent/workspace/skills/workswarm-builtin/references/capabilities/plugin-uploader
files:
  - jiuwenswarm/common/plugin_encoding.py
  - jiuwenswarm/server/runtime/extension_package_manager.py
  - jiuwenswarm/server/runtime/marketplace/plugin_editing.py
  - jiuwenswarm/server/runtime/marketplace/linggan_plugin_publish.py
  - jiuwenswarm/resources/agent/workspace/skills/workswarm-builtin/references/capabilities/plugin-creator/SKILL.md
  - jiuwenswarm/resources/agent/workspace/skills/workswarm-builtin/references/capabilities/plugin-creator/scripts/validate_plugin.py
  - jiuwenswarm/resources/agent/workspace/skills/workswarm-builtin/references/capabilities/plugin-uploader/SKILL.md
  - tests/unit_tests/server/marketplace/test_plugin_encoding.py
  - tests/unit_tests/server/marketplace/test_plugin_editing.py
  - tests/unit_tests/server/marketplace/test_linggan_plugin_publish.py
designs: []
design_note: 按用户确认的准备阶段自动转码、上传预览只检查方案修复现有插件流程。
---

# 插件文本编码不一致导致校验和上传失败

## 现象与根因

中文 Windows 上的 PowerShell 5.1 在默认代码页 936 下使用 Set-Content 写入 GBK，重定向会生成带 BOM 的 UTF-16，指定 UTF8 会产生 UTF-8 BOM。控制台和 Python 环境变量不能统一这些文件写入行为。原有校验在解析清单、Skill 或 Python 代码时分别发现问题，README 和其他文本文件有机会直接进入归档。

## 修复决策与契约

依据 S_01_plugin-marketplace，编辑准备阶段允许只读解码旧清单，常规安装和加载仍按原规则读取。验证作者及来源后，仅转换最终可编辑目录，复制插件时先转换副本再追加来源说明。创建能力写完文件后再运行带 `--normalize-encoding` 的校验，覆盖准备后新写入的内容。默认校验和上传过程只检查编码，拒绝不符合规范的文件并报告相对路径。

编码模块复用安全归档的路径与文件过滤规则，识别常用文本扩展名及文件名。GBK 要求严格解码、字节回转一致及足够的中文字节证据。对明显混合编码、信息不足的短样本和无法解码的文本停止转换。所有待转文件完成解码后才逐个替换。原有中文、换行和二进制资源应保持不变，Python 文件的 GBK 编码声明同步更新。未调整系统 Shell 设置。

## 回归与适用范围

Windows 上使用合成 GBK 清单、README、Skill 和 Python 文件验证原始字节、转换结果和重复运行。真实执行创建校验脚本与热加载。针对转换前的目录、转换后的包及打包期间的修改，使用模拟身份、HTTP MockTransport 和模拟 npm 仓库检查预览不改写、发送前阻断及归档解包后的文本和图片。未向正式广场上传。

额外覆盖 UTF-8 BOM、UTF-16 LE/BE、GB2312、非法或混合编码、链接、错误目录和副本来源保护。独立复跑 HEAD 的安全归档用例，Windows 上原有的换行及 POSIX 权限断言仍有三项失败。操作说明同步到 docs/zh/desktop-sso.md 与 docs/en/desktop-sso.md。

## 限制

缺少编码标识时，字节本身无法唯一确定所有字符集。转换无法恢复写入前已被替换成问号的字符。未识别为常见文本的资源保持原始字节。未执行 macOS 或 Linux 实机验收。
