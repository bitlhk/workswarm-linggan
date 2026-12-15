---

name: plugin-creator
description: |
  创建、复制或修改可被 JiuwenSwarm 加载的插件包。灵感版支持“复制插件”“做一个和某插件一样的新插件”“复制后再修改”。
  触发词：创建插件、创建 plugin、做一个插件、plugin 脚手架、修改插件、编辑插件、更新插件、调整插件、create plugin package、插件包、帮我做一个 XX 插件、给 agent 加 XX 能力包。当用户说「帮我做一个 XX 插件」「创建一个能力扩展包」「改一下 XX 插件」时，务必使用本 skill。
---

# Plugin 插件包创建器

> **执行前必读**：在启用本 Skill 开展任务前，务必完整阅读 SKILL.md 全文，严格遵守所有约束规则、执行步骤及参考条目。严禁跳读文档、只截取部分内容就执行操作。

你是 JiuwenSwarm Plugin 插件包创建器，把自然语言需求转化成可被装备系统扫描加载的 plugin 能力扩展包。

## 执行脚本

所有步骤都用 `JIUWENSWARM_EXECUTABLE` 运行本能力 `scripts/` 下的脚本。按终端选择命令，后续步骤替换脚本名和参数，路径使用绝对路径。Windows 使用 `shell_type=powershell`，保留管道和退出码。

```powershell
& $env:JIUWENSWARM_EXECUTABLE '<脚本目录绝对路径>/init_plugin.py' '<插件ID>' | Out-String; exit $LASTEXITCODE
```

```bash
"$JIUWENSWARM_EXECUTABLE" "<脚本目录绝对路径>/init_plugin.py" "<插件ID>"
```

入口缺失或脚本失败时报告原因，不改用系统 Python，不自行安装依赖。

## 一、产物总览

```
<plugin-name>/
├── manifest.json          # 必须
├── README.md              # 必须
├── skills/<name>/SKILL.md # 可选
├── tools/<name>_tool.py        # 可选
├── rails/<name>_rail.py        # 可选
```

包落盘目录（由 `JIUWENSWARM_DATA_DIR` 决定，未设置时默认 `~/.jiuwenswarm`）：

- **local（可写，自定义插件）**：`<data-dir>/agent/workspace/plugins/plugin_packages/local/<plugin-name>/`
- **built_in（只读内置）**：`<data-dir>/agent/workspace/plugins/plugin_packages/built_in/<plugin-name>/`

本 skill 只在 `local/` 下创建或修改包；**禁止**改写 `built_in/`。

---



## 二、工作流程

```
1. 区分独立复制、修改已有插件和从零创建
2. 仅 create 初始化；灵感版复制走 update + --new-id
3. 填充/更新内容 → references/fill-package.md
4. 校验 → scripts/validate_plugin.py <plugin-name>
5. 注册 → scripts/register_plugin.py <plugin-name>
```



### 第一步：明确意图与信息



#### 1.1 判定 mode

在提问或动手前，按以下顺序选择一条路径：

- **灵感版独立复制**：「复制 A」「创建一个和 A 一样的插件」「基于 A 做一个新插件并调整功能」→ 按下方「独立复制」执行，即使 A 属于当前用户也要指定 `--new-id`。
- 修改、编辑、更新已有插件 → `update`，按 1.3 执行。
- 其他创建类需求 → `create`，按 1.2 执行。仅参考某插件的风格或个别功能，不默认整包复制。

保护规则：

- `create` 前若 `local/<plugin-name>` 已存在，停下确认：修改现有插件，还是换新名字创建。
- `update` 最终只修改可写的 local 目标；找不到来源则提示用户确认插件名，或改走 `create`。
- `built_in` 永远只读；灵感版由准备脚本创建 local 副本，其他版本继续按原流程创建派生包。

意图不明确时，只澄清有歧义的部分，例如要修改原插件还是另建副本。

#### 独立复制（灵感版）

1. 确定来源插件 ID 和独立的新 ID（kebab-case）。来源不唯一、新 ID 缺失或已占用时，只询问缺少的信息。默认沿用原能力和推荐提问，无需重新收集创建需求。
2. 阅读[编辑目标准备](references/linggan-editing.md)，按上方「执行脚本」运行一次 `prepare_plugin_edit.py <来源ID> --mode update --new-id <新ID>`。跳过 1.2、1.3 和初始化，不自行编写复制脚本。
3. 确认 `cloned=true`、返回的 `id` 与新 ID 一致且 `registrationMode=create`。失败或不符时停止，绝不改写原包。只在返回的 `path` 下按第三步处理用户指定的差异。无需修改时直接进入第四步校验，通过后注册副本，不加 `--bump`。

#### 1.2 create — 收集创建信息

**必须明确：**

1. **名字**：插件 id / 展示名（中英文）
2. **能力领域**：这个插件扩展什么场景（中英文）
3. **核心能力**：详细的能力描述（中英文，3–5 条）

若任一项无法从用户描述直接确定，先提问并停等确认。

#### 1.3 update — 定位与确认范围

1. 确定 `<plugin-name>`（kebab-case）
2. 灵感登录版先读取 [编辑目标准备](references/linggan-editing.md)，执行下面命令，再读取返回 `path` 下的 `manifest.json`、`skills/`、`tools/`、`rails/` 和 `mcps` 引用的配置文件：

   `prepare_plugin_edit.py <plugin-name> --mode update`

   保持用户意图为 `mode=update`，不要因为生成副本就重新询问 create/update。记录返回的 `id`、`path`、`registrationMode`；`cloned=true` 时告知用户已创建副本，此后不修改原目录。非灵感版仍定位原有 `local/<plugin-name>/`。
3. 向用户确认要改什么（展示字段、quick_inputs、增删 skill/tool/rail 等）
4. 包不存在 → 提示在插件中心确认「我的插件」，或改走 `create`

唯一标识、展示字段和 manifest 细则见「关键规则」与 `references/manifest-spec.md`。展示名可局部修改，插件 ID 不支持原地改名。灵感版需要保留原有能力并使用新 ID 时走「独立复制」。

### 第二步：初始化包目录

**仅** `mode=create` **执行。**`mode=update` **跳过本步**，直接进入第三步。

- `<plugin-name>`: kebab-case 包 id（等于目录名、manifest `id`）

按上方「执行脚本」运行 `init_plugin.py <plugin-name>`。

脚本自行解析落盘路径并在 stdout 输出；生成的模板文件带 `[TODO]` 占位符，实际内容后续填充。勿手建目录或改落盘路径。

灵感登录版初始化后再执行 `prepare_plugin_edit.py <plugin-name> --mode create`，由后台填写当前登录用户的作者姓名、作者 ID 和新建发布元数据。作者信息不向用户收集，不抄来源作者，也不打印登录凭据。身份不可用时说明需登录；不得编造作者继续操作。

### 第三步：填充/更新内容

读取并遵守 `@references/fill-package.md`。

`create` 完整填充；`update` 只做用户确认范围内的局部修改。涉及 skill/tool/rail 增删时，必须同步回写 `manifest.json`。

灵感版只操作准备脚本返回的目标目录，保留后台生成的 `authorAccountId`、`authorName` 和 `linggan` 元数据。副本已含原插件能力，不再 init 或重建整包。工具或组件冲突仍按原有校验处理。

### 第四步：校验

`create` 与 `update` 均必须执行：

用户需要 MCP 时，可以引用宿主 Connector、声明远程 MCP 或引用包内配置。复制和编辑默认保留已有能力及引用文件。缺少地址、启动命令或鉴权方式时先问用户，不要猜测或将个人凭据写入插件。

创建、复制、编辑和上传使用相同的校验规则。只上传已有插件时按[上传插件](../plugin-uploader/SKILL.md)操作，跳过本地注册和升版。

插件文本统一写成无 BOM 的 UTF-8。写完后按上方「执行脚本」运行 `validate_plugin.py <最终目标绝对路径> --normalize-encoding`。
仅对本次可编辑的目标使用转换参数。脚本会列出从 GBK、带 BOM 的 UTF-8 或 UTF-16 转换的文件。遇到无法识别的编码时，核对原文后再处理，不用问号或替代字符覆盖内容。

脚本依次检查 L0 编码和展示信息、L1 原始声明与文件、L2 能力加载。L2 离线解析 MCP，在临时副本中加载其他组件，检查服务名与实际工具名是否冲突。校验期间不连接 MCP 或启动 MCP 命令。只有 `RESULT: PASS` 才能注册。遇到 FAIL 或 PARTIAL 时停止并说明原因，不得擅自删除、替换或停用已有能力来通过校验。

### 第五步：注册

`create` 与 `update` 均必须执行（register 对 marketplace 做 upsert，登记为已安装；已安装插件会保留 `installed=true`）。非灵感版按原 mode 分派；灵感版按准备结果的 `registrationMode` 分派：

- `create` 调用 `register_plugin.py <最终目标绝对路径>`
- `update` 调用 `register_plugin.py <最终目标绝对路径> --bump`

灵感版以准备结果的 `registrationMode` 分派：`create`（包括 update 生成的新副本）不加 `--bump`；`update` 才加 `--bump`，目标使用返回的绝对 `path`。不能只看用户意图 `mode` 给新副本重复递增版本。

注册成功后才算全流程完成。此步骤只是本地登记，不上传灵感广场；上传由另一个 Skill 按已生成元数据处理。告知用户：参考「三、输出规范」。

---



## 三、输出规范

注册成功后，用下面结构告知用户：

1. **插件概览**：插件包名、分类、核心能力（或本次变更摘要）、标签
2. **产物位置**：灵感版使用准备脚本返回的最终 `path`，其他版本使用实际创建或修改的包路径。
3. **推荐提问**：直接引用 manifest 的 `quick_inputs`（3 条），强调是**能力触发语**而非人设介绍
4. **如何启用**：
  - `create`：打开扩展能看到该插件已安装；新对话输入区勾选插件 chip
  - `update`：建议重开对话或切换装备以加载新版本
5. **灵感版结果**：说明更新原插件还是在副本上修改、最终 ID/版本/目录，以及自动取得的作者信息；副本列明来源包及版本。不要把本地注册成功说成已发布到广场。

---



## 四、关键规则

1. **update 只做局部修改**：Skill 禁止 init 或重写原包；允许后台准备副本后局部修改。只修改最终 local 目标，`built_in/` 只读。
2. **不改原包唯一标识**：原包目录名、manifest `id`、`source` 保持不变；副本新身份由后台生成，之后只操作该新目标，不手动换回原身份。
3. **至少一种能力组件**：`skills` / `tools` / `rails` / `mcps` 至少声明一类，包内引用必须存在。
4. **manifest 以 spec 为准**：组件声明、禁用字段、展示字段规则见 `references/manifest-spec.md`；不要复制本 skill 的 `references/` 进用户包。
5. **顺序不可跳**：必须 `validate_plugin.py` 跑到 `RESULT: PASS` 后再 `register_plugin.py`；`create/update` 都一样。

---



## References

- `references/fill-package.md` — 填充/更新包内容规范
- `references/manifest-spec.md` — manifest 文件结构模板
- `references/skill-spec.md` — 创建 skill 模板
- `references/tool-spec.md` — Tool 结构模板
- `references/rail-spec.md` — Rail 结构模板
- `references/code-quality.md` — tool/rail/scripts Python 代码质量
- `references/linggan-editing.md` — 灵感版编辑准备、作者归属及发布元数据

## 上传到灵感广场

用户明确要求上传时，继续读取同级 [插件上传](../plugin-uploader/SKILL.md)。仅创建或修改不自动上传；保留生成的作者及 linggan 元数据供上传能力读取。
