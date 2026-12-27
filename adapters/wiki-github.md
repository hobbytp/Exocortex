# 将本地 Wiki 版本单向备份到 GitHub 并按提交恢复

在受信任的 Windows 主机上手动运行 [wiki_github.py](wiki_github.py)。本工具只做单向快进备份（`push`）与指定提交恢复（`restore`），默认均只预览，经维护者核对摘要后才执行。离线验证范围与测试边界见[GitHub Wiki 备份与恢复验收](../evals/github-wiki-backup.md)。

## 适用范围与零自动入口边界

本地 Wiki 能力按三层分工，各自独立授权，互不替代：

- **P1 本机版本保存与恢复（[wiki-versions.md](wiki-versions.md)）**：完全断网，将获准页面与配图的原始字节写入本地专用裸库。
- **P2 单向 GitHub 备份与恢复（本手册）**：维护者在本机手动执行，基于单个已核准的 P1 本地裸库单向推送至专用 GitHub 仓库，或在原目录与本地裸库均不可用时按指定提交恢复到空目录。
- **P0 离线只读索引与查回（[wiki.md](wiki.md)）**：按显式 `.md` 白名单离线冻结独立只读快照，并通过独立 `CODEX_HOME` 与逐次宿主授权按来源查回。

必须遵守以下边界：

1. **零自动入口与无侵入**：不新增任何客户端技能，不被 `exo-wiki`、`exo-recall` 或模型调用；不提供默认远端、定时任务、自动推送、双向同步、自动合并或强推。不修改 `tools/exo/`（不改变任何已安装 Exocortex 技能的 `tool_version`），也不向原有 P1 本地裸库写入 `remote`、凭据或 pack 文件（推送在同卷只读临时副本上执行）。
2. **公司内容默认不出本机**：每次操作必须显式声明 `--classification`、`--target` 与 `--branch`。公司分级必须提供经书面批准的外部策略文件。**私有仓库不能代替公司授权，严禁把个人账号（`User`）名下的私有仓库作为公司备份目标。**
3. **严禁备份的内容**：仅同步 P1 本地裸库中经核准的 Wiki 页面与配图。严禁直接提交日常 `~/.gbrain` 数据库、向量缓存、凭据、日志，或 Exocortex 笔记历史与反馈事件。

## 准备凭据与策略文件

在工具仓库根目录打开 PowerShell，确认本机已安装可信 Git 与仓库隔离 Python（`tools/epub_to_pdf/.venv/Scripts/python.exe`）。下文均使用合成路径 `D:\wiki-lab` 与占位符 `<owner>/<repo>`，操作真实目标前按实际值替换。

### 分级凭据隔离

工具按分级读取专用环境变量，**绝不静默回退**到 `GITHUB_TOKEN`、`GH_TOKEN` 或系统 Git Credential Manager：

| 分级（`--classification`） | 专用环境变量 | 账号与归属要求 |
| --- | --- | --- |
| `personal` | `EXO_GITHUB_PERSONAL_TOKEN` | 目标仓库所有者须为当前认证个人账号（`owner_type=User`），默认仅允许 `private` |
| `company` | `EXO_GITHUB_COMPANY_TOKEN` | 目标仓库所有者须为策略指定的公司组织（`owner_type=Organization`），且非 Fork、未归档 |

- 若两个环境变量同时存在且值相同，工具直接拒绝执行，防止跨分级复用令牌。
- 令牌仅在当前受控终端临时注入，操作完成后及时清除。令牌须按最小权限签发，并具备目标仓库协作者与（公司组织的）团队只读审计权限，否则核验会按默认拒绝阻断。
- 工具运行时屏蔽外部 Git 系统/全局配置、钩子、过滤器和凭据助手；GitHub REST 只读接口直连 `https://api.github.com` 且禁用 `301/302/307/308` 重定向；令牌仅通过受控临时通道传给精确 `https://github.com` 主机，绝不写入 URL、命令行参数、裸库配置、标准输出或报告。

### 策略文件格式与存放位置

`--policy <policy.json>` 对 `company` **必填**，对 `personal` 可选（个人不传策略时，默认要求目标仓库属于当前认证账号、可见性为 `private`、非 Fork、未归档且无未声明外部协作者）。

**存放位置约束**：策略 JSON 必须是使用绝对路径的本机普通文件，放置在 **Wiki 源目录、P1 本地裸库、恢复目标目录和工具仓库之外**，避开映射盘、联接、符号链接与硬链接。

| 字段 | 要求 | 说明 |
| --- | --- | --- |
| `classification` | 必填 | `"personal"` 或 `"company"`，须与 `--classification` 一致 |
| `host` | 可选 | 默认为 `"github.com"`；若填写则必须为 `"github.com"`（否则返回 `unsupported_host`） |
| `owner` / `repo` | 必填 | 须与 `--target <owner>/<repo>` 完全一致 |
| `visibility` | 公司必填 / 个人可选 | 公司须为 `["private", "internal"]` 的非空子集（**严禁 `"public"`**）；个人省略时默认 `["private"]`，若填写则仅允许 `["private"]` 并拒绝 `"public"` |
| `approval_ref` | 公司必填 | 公司外发审批单号或书面授权依据标识 |
| `repo_id` | 可选（推荐） | GitHub 不可变数字仓库 ID（正整数），防止改名或删库重建后误推 |
| `branch` | 可选 | 锁定允许的目标分支名，须与 `--branch` 一致 |
| `allowed_collaborators` | 可选 | 允许访问该仓库的 GitHub 协作者登录名列表 |
| `allowed_teams` | 可选 | 允许访问公司组织仓库的团队 slug 列表 |
| `expected_user` | 可选 | 预期通过认证核验的 GitHub 登录名 |

个人策略示例（`D:\wiki-lab\policy-personal.json`）：

```json
{
  "classification": "personal",
  "host": "github.com",
  "owner": "<your-user>",
  "repo": "wiki-backup-demo",
  "repo_id": 123456789,
  "branch": "wiki",
  "visibility": ["private"],
  "expected_user": "<your-user>",
  "allowed_collaborators": ["<your-user>"]
}
```

公司策略示例（`D:\wiki-lab\policy-company.json`）：

```json
{
  "classification": "company",
  "host": "github.com",
  "owner": "<company-org>",
  "repo": "team-wiki-backup",
  "repo_id": 987654321,
  "branch": "wiki",
  "visibility": ["private", "internal"],
  "approval_ref": "SEC-2026-001",
  "expected_user": "<company-user>",
  "allowed_collaborators": ["<company-user>"],
  "allowed_teams": ["wiki-maintainers"]
}
```

## 推送预览与确认（`push`）

`push` 需要参数：`--source`、`--repo`（P1 裸库）、`--classification`、`--target`、`--branch`，以及可选 `--policy`（公司必填）。默认仅只读预览，不写入远端，也不改动本地 P1 裸库。

下例演示个人分级预览与确认；公司分级改用 `$env:EXO_GITHUB_COMPANY_TOKEN`、`--classification company` 并附加 `--policy "$lab\policy-company.json"`：

```powershell
$py = (Resolve-Path -LiteralPath 'tools/epub_to_pdf/.venv/Scripts/python.exe').Path
$cli = (Resolve-Path -LiteralPath 'adapters/wiki_github.py').Path
$lab = 'D:\wiki-lab'
$repo = "$lab\history.git"
$env:EXO_GITHUB_PERSONAL_TOKEN = '<个人专用令牌>'

$push = @(
  'push',
  '--source', 'demo',
  '--repo', $repo,
  '--classification', 'personal',
  '--target', '<your-user>/wiki-backup-demo',
  '--branch', 'wiki',
  '--policy', "$lab\policy-personal.json"
)
& $py -IB -X utf8 $cli @push
```

确认退出码为 0 且 `status` 为 `preview`。逐项核对输出后，再决定是否执行：

- `remote`：仓库全名、数字 `repo_id`、所有者类型（`User`/`Organization`）、`visibility`、`is_fork`/`archived`、当前认证账号、完整分页拉取的协作者与团队清单，以及远端分支当前 `remote_head`（首次空仓为空）。
- `commits_to_push`、`changes` 与 `count`：待推送提交列表（线性提交范围）、相对远端的新增/更新路径以及当前版本文件数（`count`）。
- `warnings`：未验证的外链等可审阅告警。

核准后根据是否存在告警，**只选一条**执行：

```powershell
# 无告警时：
& $py -IB -X utf8 $cli @push --approve '<本次推送预览的64位digest>'
```

```powershell
# 仅当 warnings 非空且逐项核对后愿意保留这些未验证外链时：
& $py -IB -X utf8 $cli @push --approve '<本次含告警的64位digest>' --accept-warnings
```

- 有告警未带 `--accept-warnings`，或无告警时误带 `--accept-warnings`，均会被拒绝。
- 确认执行（`--approve`）后才返回 `pushed_commits`（实际推送提交数）：成功时返回 `pushed`（含目标仓库、分支、完整提交号与 `pushed_commits`）；本地与远端提交一致时返回 `unchanged`（`pushed_commits` 为 `0`），不重复写入。预览与确认期间请勿并行修改远端仓库权限或推送其他提交。

> **重要提醒**：在 Git 中删除文件或追加回退提交**无法抹去**已上传到 GitHub 远端历史中的旧对象。推送前务必确认全部待推历史均符合该仓库的授权与访问范围。

### 主要阻断码与中断处置

| 返回码 / 状态 | 含义与处置 |
| --- | --- |
| `company_export_not_authorized` | 公司分级未提供 `--policy` 外部策略文件。取得公司书面授权并创建外部策略文件后传入 `--policy` 重新预览 |
| `invalid_policy` | 策略文件格式或字段不合法，例如公司分级缺少或填错 `approval_ref`、包含未知字段或字段类型/取值不符合约束。按策略文件规范修正后重新预览 |
| `policy_mismatch` | 命令行传入的 `--classification`、`--target`（`owner`/`repo`）或 `--branch` 与 `--policy` 中对应字段不一致。核对命令行参数与策略文件后重新预览 |
| `personal_owner_forbidden_for_company` | 公司分级指向个人账号（`User`）名下仓库（即使设为私有）。改用经授权的公司组织（`Organization`）专用仓库 |
| `collaborator_audit_unavailable` | 协作者或团队清单返回权限不足、找不到或分页受限。工具按默认拒绝阻断，补齐令牌只读审计权限后重试，不可跳过 |
| `remote_not_clean` | 首次推送的目标仓库已存在其他分支、标签或非空历史。换用全新的空专用仓库 |
| `remote_diverged` | 远端分支已推进或与本地单父线性历史分叉。立即停止，工具绝不强推、拉取合并或变基；人工核查远端后再决定是否另建目标仓 |
| `history_blocked` | 待推历史中存在提交命中私钥、凭据模式（含 `github_pat_`、`ghp_`、`gho_`、`ghu_`、`ghs_`、`ghr_` 等 GitHub 令牌）、非法对象或受保护目录。按回执中的提交号、相对路径与问题类别排查（回执不含原文与凭据），基于当前允许清单重建干净 P1 裸库后再发布 |
| `removed_files_in_history` | 待推历史包含当前版本已移出的旧文件。为避免撤出材料随历史上传，请按当前保留清单建立新的干净 P1 裸库后再推送 |
| `delete_propagation_blocked` | 远端当前版本包含某些文件，但本地最新提交已将其移出。工具默认禁止向远端传播文件删除；若确需裁减远端内容，须另建新目标仓 |
| `preview_changed` | 预览与确认之间，本地裸库、远端 `repo_id`/可见性/协作者/团队/引用或策略发生变化。核查原因后重新预览 |
| `verify_remote` | 推送中途网络断开、异常退出，或推后只读复查发现远端状态未能干净确认。回执包含 `state` 字段供判读：`present`（目标分支已指向预期提交，但推送过程报错）、`unchanged`（目标分支仍维持推送前提交）、`diverged`（目标分支指向其他提交）、`refs_changed`（除目标分支外的远端引用发生变化）、`metadata_changed`（仓库元数据、可见性或协作者/团队审计结果发生变化）、`unknown`（无法完成推后只读复查）。**无论 `state` 为何值均须立即停止，切勿自动重试、强推或当作成功**；保留回执，先在 GitHub 侧只读核对目标仓库与分支实际状态，再重新预览或人工处置 |

## 按指定提交恢复到空目录（`restore`）

当原 Wiki 目录与本地 P1 裸库均不可用时，可按远端目标分支历史中可达的**完整 40 位提交号**恢复文件到独立空目录。

准备约束：

- `--dest` 必须是已存在的**空**本机绝对目录，且不得与原 Wiki 目录（含目录身份）、P1 裸库、策略文件、工具仓库或已有 Git 工作区重叠。
- 可选 `--allowlist-out <外部路径>` 用于指定一个**尚不存在**的新文件，须位于 `--dest`、工具仓库、策略文件与受保护目录之外；该路径会纳入预览 `digest`，确认交付后原子写出排序后的纯 `.md` 相对路径清单，供下一步 P0 离线建索引使用。
- 同样须提供对应分级的专用凭据（公司分级仍须传入 `--policy`）。

```powershell
$commit = '<远端目标分支可达的完整40位提交号>'
$restoreDest = "$lab\restore-gh"
$mdList = "$lab\restored-pages.txt"
New-Item -ItemType Directory -Path $restoreDest -Force | Out-Null

$restore = @(
  'restore',
  '--source', 'demo',
  '--classification', 'personal',
  '--target', '<your-user>/wiki-backup-demo',
  '--branch', 'wiki',
  '--policy', "$lab\policy-personal.json",
  '--commit', $commit,
  '--dest', $restoreDest,
  '--allowlist-out', $mdList
)
& $py -IB -X utf8 $cli @restore
```

确认退出码为 0 且 `status` 为 `preview`，核对远端仓库、目标 `commit`、拟交付路径 `<dest>\<完整提交号>`、文件列表、外链告警以及 `allowlist_out` 路径后，使用本次恢复预览摘要确认执行：

```powershell
& $py -IB -X utf8 $cli @restore --approve '<本次恢复预览的64位digest>'
```

- 仅当退出码为 0 且 `status` 为 `restored` 时，从 `$restoreDest\$commit\` 取回文件。
- 恢复过程在隔离暂存区校验仓库体积上限、`unpack-objects --strict` 解包、单分支完整性、来源标识、逐文件字节数/SHA-256 与相对引用，再原子交付至 `<dest>\<完整提交号>\`。
- 交付目录**只包含**该提交获准的页面与配图，**绝不写出** `.git` 元数据、`manifest.json` 或其他版本的独有文件；**不覆盖**非空目标目录，也**不写回**原 Wiki 目录或原 P1 裸库。
- 缩写提交号、非该分支可达的游离提交、来源不符、损坏或超限数据包均被拒绝；遇到 `path_too_long` 时换用更短路径的空目录重新预览；若清理暂存无法确认并返回 `verify_stage`，记录回执中的暂存位置并核实内容后再人工处理，勿把残留视为成功。

## 衔接 P0 离线重建独立只读索引

恢复完成后，可将交付目录 `<dest>\<完整提交号>` 与 `--allowlist-out` 导出的纯 `.md` 清单交给 P0 既有命令行 [wiki_ctl.py](wiki_ctl.py)，在不依赖原目录、P1 本地裸库或日常 `~/.gbrain` 的情况下离线重建独立只读快照：

```powershell
$ctl = (Resolve-Path -LiteralPath 'adapters/wiki_ctl.py').Path
$restored = Join-Path $restoreDest $commit
$snapshots = "$lab\snapshots"
$catalog = "$lab\catalog.json"
New-Item -ItemType Directory -Path $snapshots -Force | Out-Null

# 1. 离线预检恢复目录与纯 .md 清单
& $py -IB -X utf8 $ctl inspect-wiki --wiki-root $restored --allowlist $mdList
```

审阅 `inspect-wiki` 输出的 `ok`、`blockers`、`warnings` 与 `pages` 时，**务必重点核对两项 P1/P2 → P0 衔接差异**：

1. **本地配图引用的 `outside_link` 告警**：恢复目录同时包含获准页面与配图，但 P0 白名单只接受 `.md` 文件。页面中若含指向本地配图的相对链接（例如 `../attachments/示例%20图.png`），`inspect-wiki` 会按页产生 `outside_link` 告警（无阻断项时退出码仍为 0）。`build-snapshot` 默认拒绝带告警的输入；维护者逐页核实告警确为已获准的本地配图（或可接受的外链）且 `blockers` 为空后，才附加 `--accept-warnings`（该开关不会绕过任何阻断项）。
2. **`derive_slug` 更强归一**：P0 的 `derive_slug` 对特殊字符执行比 P1 更强的规范化。若恢复页面存在规范化后重名的 `slug`，会在 `inspect-wiki` 阶段被检出，须先调整白名单后再构建。

提前按[本地 Wiki 只读接入说明](wiki.md)将 `EXO_GBRAIN_BIN` 设为已核对固定 SHA-256 的 GBrain 0.60.887.0 Linux x64 可执行文件路径，再离线构建独立只读快照（`--catalog-out` 须位于恢复目录与快照目录之外且尚不存在）：

```powershell
# 2. 离线冻结独立只读快照
$build = @(
  'build-snapshot',
  '--wiki-root', $restored,
  '--allowlist', $mdList,
  '--source', 'demo',
  '--snapshots-dir', $snapshots,
  '--catalog-out', $catalog
)
# 无告警时：
& $py -IB -X utf8 $ctl @build
# 仅在核实 outside_link / 外链告警且 blockers 为空后：
& $py -IB -X utf8 $ctl @build --accept-warnings
```

构建完成后，按[本地 Wiki 只读接入说明](wiki.md)第 2 至第 3 步执行 `init-session`（创建无记忆独立 `CODEX_HOME`）、人工预览并发布 `exo-wiki`，再通过逐次宿主授权（`grant-search` → `grant-read`）按来源查回该旧版页面与正文，与日常 `~/.gbrain` 及其他来源保持隔离。

## 回退与异常处置

- **随时停用与回退**：直接停止调用 `wiki_github.py` 即可。操作结束后在当前终端清除临时令牌环境变量（`Remove-Item Env:EXO_GITHUB_PERSONAL_TOKEN` 或 `Env:EXO_GITHUB_COMPANY_TOKEN`），按需清理外部策略 JSON 与临时恢复目录。原有 P1 本地裸库、P0 只读快照、源 Wiki、日常 `~/.gbrain`、个人日常 `~/.codex` 与所有已安装 Exocortex 技能均保持不变。
- **远端误推送应急处置**：若已误将不应上传的内容推至 GitHub 仓库或疑似泄露令牌，**必须由维护者在 GitHub 侧手动轮换或吊销凭据，并手动删除、归档或重建对应远端仓库**。本工具绝不提供远端强推、改写远端历史、删除远端分支或删库功能。
- **中断与异常现场**：遇到 `verify_remote`、`verify_stage`、`remote_diverged` 或 `preview_changed` 时保留完整回执与现场，人工核实远端与本地状态后再决定下一步，不要跳过预览核验。离线合成测试覆盖与验收边界详见[GitHub Wiki 备份与恢复验收](../evals/github-wiki-backup.md)。
