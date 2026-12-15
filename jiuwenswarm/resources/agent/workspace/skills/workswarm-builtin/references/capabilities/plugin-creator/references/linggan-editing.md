# 灵感版：准备最终编辑目标

create/update 表示用户的制作意图。准备脚本调用 WorkSwarm 后台模块，决定原地更新还是复制后修改；Skill 不自行比较姓名、复制目录或改作者身份。

## 调用和决策

在 WorkSwarm Python 环境执行 `scripts/prepare_plugin_edit.py <插件ID> --mode create|update`。
create 在原 init 完成后执行，update 在任何文件修改前执行。普通非灵感版沿用主 Skill 原流程，不要求额外登录。

| 情况 | 准备结果 |
| --- | --- |
| create：刚初始化的 local 包 | 返回原目录，填入当前登录作者，`registrationMode=create` |
| update：显式指定 `--new-id`（优先于下列归属规则） | 创建独立副本，即使作者是本人也保留原包，`registrationMode=create` |
| update：已关联灵感广场且作者账号等于当前账号 | 返回原目录，保留包身份，`registrationMode=update` |
| update：来源作者不同 | 复制到新 local 目录，`registrationMode=create`，原包不变 |
| update：内置只读包 | 复制到新 local 目录，`registrationMode=create` |
| update：本地作者 ID 与当前账号不同 | 复制后修改，`registrationMode=create` |
| update：没有广场来源及其他作者标识的本地包 | 沿用本地更新，`registrationMode=update`；尚未发布的包仍保留新建发布意图 |

当前登录身份不可用，或广场来源存在但作者无法可靠确认时，脚本失败且不改原文件。不得用空作者、用户手填 ID、包名前缀推断归属。

## 独立复制示例

用户要把 `course-v0-frc-report` 复制为 `frc-report`，按主 Skill 的脚本执行方式调用：

`prepare_plugin_edit.py course-v0-frc-report --mode update --new-id frc-report`

第一个参数是来源 ID，`--new-id` 指定尚未占用的目标 ID。不要先初始化目标目录，也不要在失败后去掉 `--new-id` 重试。副本默认展示名带“（副本）”后缀，用户指定展示名时只在副本中调整。保留内部组件名和引用，若校验报告冲突，再针对冲突项处理。

## 返回值与后续操作

成功返回 JSON：`ok`、`mode`、`registrationMode`、`cloned`、`id`、`path`、`version`、`authorAccountId`、`authorName`、`publication`。

- 读取并修改返回的 `path`，用该路径校验和注册。`cloned=true` 时提示“已创建副本，将在副本上修改”，无需再次改变用户的 update 意图。
- 注册方式由 `registrationMode` 决定：create 不 bump，update bump 一次。校验、注册的成功标准沿用主 Skill，不跳过真实加载验证。
- 副本保留能力文件和内部相对路径，使用新目录名和 manifest ID、版本 1.0.0，默认关闭自动启用；不复制 Git、运行状态、Python 缓存和 `.env`。新包能否与原包同时启用仍取决于已有组件冲突校验。

## 与上传 Skill 的元数据约定

元数据写在目标 `manifest.json`，不另建发布文件：

- `authorAccountId`：当前登录灵感账号 ID。
- `authorName`：与桌面账号入口相同的登录显示名；登录接口未给姓名时为空，不编造名字。
- `linggan.publishMode`：`create` 或 `update`，指平台发布方式，与本地注册方式分开。
- `linggan.packageName`：更新原平台包时保留来源的完整 npm 包名；新插件留空，由上传流程分配新平台包名，不能沿用原作者的包身份。
- `linggan.derivedFrom`：副本的来源插件 ID、准确版本，以及有平台来源时的 registry/packageName。它只记录血缘，不代表运行依赖或原包更新权限。

原包的 marketplace `origin` 是导入来源，update 注册时保留；副本不自动注册为原包的另一个安装记录。上传 Skill 不重新决定新建或更新；上传时仍须由平台验证账号权限，账号变化或元数据不一致不能悄悄改为另一种发布方式。创建 Skill 不执行上传。
