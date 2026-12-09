---
name: plugin-uploader
description: 将已创建的 WorkSwarm 插件上传到灵感广场，核对当前作者身份、发布元数据、包名和不可覆盖的版本，并回写成功发布的来源记录。
---

# 上传插件到灵感广场

本能力与 `plugin-creator` 同属 `workswarm-builtin`，不是另一个需要安装的技能。只处理上传；需要创建、修改或从他人插件制作副本时，先读取 [插件创建](../plugin-creator/SKILL.md)。

## 选择目标与发布方式

1. 确定用户指定的本地插件 ID。不根据当前目录随意选择包。
2. 读取 `manifest.json` 的 `authorAccountId`、`authorName`、`linggan`，按 [元数据约定](../plugin-creator/references/linggan-editing.md) 使用已有 create/update 发布意图。缺少准备信息时调用创建能力的准备脚本；不手改作者归属，不把更新失败自动变成新建。
3. 作者 ID 和姓名来自当前桌面灵感登录，不要求用户填写。另一作者的插件应先通过创建能力制作副本，不能冒用来源包。
4. 使用创建能力的 `scripts/validate_plugin.py <目标绝对路径>` 完成校验及真实加载；失败或 PARTIAL 不能宣称插件已可用。不要为了上传再次运行会 bump 版本的注册命令。

## 上传

在 WorkSwarm Python 环境运行本目录的脚本：

```text
python scripts/upload_plugin.py <插件ID>
python scripts/upload_plugin.py <插件ID> --publish
```

默认只预览包名、准确版本、作者、文件清单、排除项和摘要，不上传、不改本地元数据。用户明确要求上传某插件时，预览用于自己核对即可，随后执行 `--publish`，无需再次询问确认。只有创建/修改意图时不自行上传。

新包使用 `@lg-当前账号ID/插件ID`；更新使用准备元数据中的准确包名。上传不自动递增版本，不覆盖已发布版本。遇到同名、版本冲突、作者不符时说明具体原因，让创建能力处理正确的新版本或副本。

## 发布身份

复用官方发布工具保存在 `~/.config/linggan-registry/npmrc` 的短期凭据；有效时无需再次登录或确认。脚本通过 registry `whoami` 核对发布账号与当前桌面账号一致。

当前官方公开接口未提供已验证的桌面凭据直接换取发布凭据流程。缺失或过期时，按 [发布登录](references/publishing-login.md) 处理；不尝试把桌面凭据当作 npm Token，不读取或展示 npmrc 内容。登录授权和上传确认不是一件事。

## 结果

- `preview`：仅预览。
- `published`：远端准确版本的完整性摘要与本次上传一致。返回包名、版本及本地来源回写结果；提示广场目录可能需要刷新。
- `unknown`：请求可能已经提交但无法核实。先检查远端版本，禁止自动重传或自动 bump；不能称为上传失败或成功。
- 发布成功后才回写本地 `linggan.packageName/publishMode` 和 marketplace origin，保留安装状态。若发布期间本地发生修改，返回 `localMetadataUpdated=false`，说明远端已发布但本地需要核对。

下载是公开的。预览排除项后核对插件不包含不应发布的数据；不要展示凭据、客户数据、npm 原始错误输出。脚本打包沿用宿主的安全归档能力，上传关闭 npm 生命周期脚本，不修改全局 npm 配置。
