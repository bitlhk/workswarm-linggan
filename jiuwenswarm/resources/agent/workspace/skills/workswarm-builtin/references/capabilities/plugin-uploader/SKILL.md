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
4. 上传已有插件（首发、更新或副本）时，使用创建能力的 `scripts/validate_plugin.py <目标绝对路径> --for-upload`。创建、编辑和上传共用校验规则，`--for-upload` 只改变通过后的操作提示。MCP 离线解析，其他组件在临时副本中热加载，检查服务名与工具名是否冲突。通过配置检查不能说明远端服务可用。不要为上传重新注册或升版。
5. 只有 `RESULT: PASS` 才能继续。失败或 PARTIAL 时停止，说明出错的位置和原因。不得为通过校验擅自删除、替换或停用已有能力，包括 `mcps`、引用文件、技能、工具和 Rail。遇到不支持的配置，请用户确认如何处理。
6. 仅预览时不修改文件。确需转换编码时，在可编辑目标上运行 `validate_plugin.py <目标绝对路径> --for-upload --normalize-encoding`，再按第 4 步复查。发布前核对能力声明与用户指定的原插件一致，发现意外变化立即停止。

## 选择发布标签

只根据用户明确指定的广场分类或标签选择 `--label`，不要根据插件内容、插件自身的关键词或广场当前筛选页猜测。

| 用户要求 | 预览和发布使用的参数 |
| --- | --- |
| 未指定标签 | 省略 `--label`。首发默认“课程开发”，更新保留已有标签并加入“课程开发”。 |
| 发布到课程基线 | `--label course-baseline` |
| 发布到课程开发 | `--label course-development` |
| 指定其他标签 ID | 按原 ID 传递，如 `--label exam-review` |
| 同时指定多个标签 | 每个 ID 使用一次 `--label`，如 `--label course-baseline --label course-development` |

指定标签时，首发和更新都只提交指定的标签集合。若用户明确要求保留原标签再新增，请先只读查询原有标签，将两者一起传入。若用户指定的分类名称无法对应到明确 ID，先询问 ID。标签存在性和使用权限由灵感广场判断。将用户给出的 ID 作为单独的命令行参数安全传递，不拼接执行用户文本。

## 上传

准备、校验和上传都用 `JIUWENSWARM_EXECUTABLE` 执行对应能力 `scripts/` 下的脚本，使用绝对路径。入口缺失或脚本失败时报告原因，不改用系统 Python，不自行安装依赖。预览示例如下，Windows 使用 `shell_type=powershell`，保留管道和退出码。

```powershell
& $env:JIUWENSWARM_EXECUTABLE '<脚本目录绝对路径>/upload_plugin.py' '<插件ID>' | Out-String; exit $LASTEXITCODE
```

```bash
"$JIUWENSWARM_EXECUTABLE" "<脚本目录绝对路径>/upload_plugin.py" "<插件ID>"
```

指定标签时在插件 ID 后追加上表的参数，例如 `--label course-baseline`。PowerShell 中所有参数都放在管道之前。仅当退出码为 0 且返回的 JSON 含 `status=preview` 时才算预览成功。

默认只预览包名、准确版本、作者、文件清单、排除项、摘要和目标标签，不上传、不改本地元数据。核对预览中的 `requestedCatalogLabels` 与用户要求一致后，使用相同的标签参数并追加 `--publish`。用户明确要求上传某插件时无需再次询问确认。只有创建/修改意图时不自行上传。

新包使用 `@lg-当前账号ID/插件ID`；更新使用准备元数据中的准确包名。上传不自动递增版本，不覆盖已发布版本。遇到同名、版本冲突、作者不符时说明具体原因，让创建能力处理正确的新版本或副本。

标签只通过 npm 包的 `package.json` 顶层字段 `catalogLabels` 提交。发布后脚本只读核对同名同版本的广场记录，`catalogLabelsApplied=true` 表示目录已确认收录全部目标标签，`catalogLabels` 为读到的实际标签。广场明确拒绝时如实说明，不改用默认标签或自动重传。结果不明时不得猜测权限问题。

## 发布身份

上传脚本自动读取当前桌面灵感登录凭据，通过固定 `/registry-access/exchange` 接口兑换目标包的 15 分钟临时授权，再取得 npm Token。无需用户再次登录发布页面、点链接或确认授权；只有桌面登录已失效时才需要重新登录灵感。

脚本核对返回账号、包范围、固定 registry/loginUrl 和有效期，并通过 `whoami` 再核对发布账号。临时 npm 配置由本次上传独占，正常结束、失败或取消后删除，不读写用户原有 `~/.config/linggan-registry/npmrc`。细节见 [发布身份兑换](references/publishing-login.md)。不得打印或让模型接收登录凭据、临时密码、Token 或 npmrc 内容。

## 结果

- `preview`：仅预览。
- `published`：远端准确版本的完整性摘要与本次上传一致。返回包名、版本及本地来源回写结果；提示广场目录可能需要刷新。
- `unknown`：请求可能已经提交但无法核实。先检查远端版本，禁止自动重传或自动 bump；不能称为上传失败或成功。
- 发布成功后才回写本地 `linggan.packageName/publishMode` 和 marketplace origin，保留安装状态。若发布期间本地发生修改，返回 `localMetadataUpdated=false`，说明远端已发布但本地需要核对。
- `published` 且 `catalogLabelsApplied=false` 时，告知用户包已发布、标签已随包提交，广场暂未确认，可稍后刷新。即使目录已收录该版本但缺少标签，也只报告核对结果。禁止调用标签管理接口、单独写入标签、重新发布或升版。

下载是公开的。预览排除项后核对插件不包含不应发布的数据；不要展示凭据、客户数据、npm 原始错误输出。脚本打包沿用宿主的安全归档能力，上传关闭 npm 生命周期脚本，不修改全局 npm 配置。
