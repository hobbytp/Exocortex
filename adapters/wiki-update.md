# 把选定的经验写入本地 Wiki 并回滚

维护者在受信任的 Windows 主机上手动运行 [wiki_update.py](wiki_update.py)。`draft` 默认只核验草稿，**加上 `--out` 就会创建文件**。`write` 和 `rollback` 默认只预览，核对后分别用本次的 `--approve` 摘要确认。退出码非 0 或 `ok=false` 时停止，按回执处理。

工具使用 Python 标准库，不联网、不启动子进程、不调用模型。查询和学习技能不会自动写入 Wiki。写入或回滚也不会保存 Git 版本、刷新只读快照或推送 GitHub。真实笔记、Wiki 和下游操作均需单独授权。

## 准备离线演练目录

在工具仓库根目录打开 PowerShell 7，使用仓库的隔离 Python。以下命令在 D 盘新建随机目录。演练用自拟正文，跳过可选的笔记导出。每次演练使用新目录，不覆盖旧文件。

```powershell
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$py = (Resolve-Path -LiteralPath 'tools/epub_to_pdf/.venv/Scripts/python.exe').Path
$cli = (Resolve-Path -LiteralPath 'adapters/wiki_update.py').Path
$lab = Join-Path 'D:\temp' ("wiki-lab-" + [guid]::NewGuid().ToString('N'))
$wikiRoot = "$lab\source"
$backupDir = "$lab\backups"
New-Item -ItemType Directory -Path $lab, $wikiRoot, "$lab\drafts", $backupDir | Out-Null
$lab
```

- 使用绝对路径。源 Wiki、输入草稿与清单可在本地盘或本机 Ubuntu 原生目录，例如 `\\wsl.localhost\Ubuntu\tmp` 或 `\\wsl$\Ubuntu\tmp`。两种写法指向同一位置。不要通过 `/mnt` 绕回 Windows。
- Wiki、草稿、清单、备份目录、工具仓库和日用存储须相互隔离。避开网络盘、符号链接、联接、硬链接和受保护目录。`--out` 和 `--allowlist-out` 要求文件尚不存在且父目录已存在。输出与备份须在 Windows 本地盘上，位于 Git 工作区和裸库之外。
- 敏感内容检查只会报告和阻断匹配项。提交前人工删去业务代号、内部地址和其他不宜共享的内容。草稿、备份和回执均留在受控目录。

## 受控单行 YAML Frontmatter 规范

每份经 `draft` 产出或交付给 `write` 的 Markdown 草稿页首必须包含受控单行 YAML Frontmatter（由首尾 `---` 包裹）。解析器仅接受单行键值对子集，拒绝重复键、YAML 锚点/标签注入与多行任意结构。

| 字段 | 要求 | 取值与格式约束 |
| --- | --- | --- |
| `title` | 必填 | 非空，最多 160 个可打印字符。禁止反斜杠及本地路径前缀 |
| `source_kind` | 必填 | `exocortex_note` 表示当前有效笔记导出，`maintainer_draft` 表示维护者自拟草稿 |
| `source_basis` | 必填 | 脱敏后的出处依据说明，不得含敏感路径、内部标识或凭据 |
| `revision_rationale` | 必填 | 本次新建或修订的修改依据 |
| `limitations` | 必填 | 适用前提、范围边界与未覆盖局限 |
| `reviewed_at` | 必填 | 复核日期 `YYYY-MM-DD` 或带显式时区的 ISO 8601 时间，如 `2026-12-27T08:30:00+08:00` |
| `revision` | 必填 | 正整数。新建必须为 `1`，更新时必须严格大于已有修订号 |
| `source_scope` | 仅笔记导出时必填 | `project`、`personal` 或 `shared` |
| `export_scope_note` | 仅笔记导出时必填 | 保留导出时生成的完整声明，改写会导致 `invalid_provenance` |
| `tags` | 可选 | 单行 JSON 字符串数组，最多 10 项（例如 `["wsl", "wiki"]`） |

下面是笔记导出示例。自拟草稿禁止包含 `source_scope` 和 `export_scope_note`。

```markdown
---
title: "WSL2 离线冻结与白名单核验约定"
source_kind: "exocortex_note"
source_basis: "选定项目当前有效排障经验摘要"
revision_rationale: "沉淀离线查验步骤并补充路径隔离边界"
limitations: "仅适用于本机受控工作流，不包含历史演进与反馈记录"
reviewed_at: "2026-12-27"
revision: 1
source_scope: "project"
export_scope_note: "仅导出用户选定的当前有效笔记，不包含已替代或撤回历史、工具偏好、项目绑定与反馈事件，无法从本导出恢复完整修订与反馈历史。"
tags: ["wiki", "offline"]
---

先核对允许清单。

出处：选定项目当前有效排障经验摘要
```

## 第 1 步　准备草稿

### 用自拟正文演练两次修订

`draft --from-file` 接受 UTF-8 正文，也可读取带受控页头的 `maintainer_draft` 文件。命令行参数可补齐或覆盖对应字段。`source_kind` 默认为 `maintainer_draft`，不接受笔记专属字段。P0 查回正文时不包含页头，想在选读结果中看到出处，需在自拟正文内也写明脱敏出处。

```powershell
$basis = '维护者离线核验记录'
$first = "先核对允许清单。`n`n出处：$basis`n"
$second = "先核对允许清单，再核对回滚后的文件摘要。`n`n出处：$basis`n"
[IO.File]::WriteAllText("$lab\drafts\first.md", $first)
[IO.File]::WriteAllText("$lab\drafts\second.md", $second)
$meta = @('--title', '离线冻结与白名单核验约定', '--source-basis', $basis,
          '--limitations', '仅适用于本机单库维护', '--reviewed-at', '2026-12-27',
          '--tags', 'wiki,offline')
$v1 = @('draft', '--from-file', "$lab\drafts\first.md", '--revision', '1',
        '--revision-rationale', '记录清单核验步骤') + $meta
$v2 = @('draft', '--from-file', "$lab\drafts\second.md", '--revision', '2',
        '--revision-rationale', '补充回滚校验步骤') + $meta
& $py -IB -X utf8 $cli @v1
& $py -IB -X utf8 $cli @v2
```

分别核对两份 `preview` 回执和原文。确认后写出新文件，检查两次均返回 `drafted`，并核对 `draft_sha256` 与预览一致。

```powershell
& $py -IB -X utf8 $cli @v1 --out "$lab\drafts\wiki-ops-v1.md"
& $py -IB -X utf8 $cli @v2 --out "$lab\drafts\wiki-ops-v2.md"
```

### 可选　从当前有效笔记导出

只在获准读取指定笔记时执行以下示例。先从已确认的回执取得当前记录标识 `$recordId` 和对应的项目根目录 `$projectRoot`。`project`、`shared` 必须传 `--project-root`，`personal` 必须省略。`shared` 还会复核工作树是否仍为成员。一次只选一个范围，不创建绑定。

```powershell
$draftNote = @('draft', '--from-note', '--scope', 'project', '--project-root', $projectRoot,
               '--topic', 'wiki-ops', '--record-id', $recordId,
               '--title', '离线冻结与白名单核验约定', '--source-basis', '项目维护复盘摘要',
               '--revision-rationale', '记录清单核验步骤', '--limitations', '仅适用于本机维护',
               '--reviewed-at', '2026-12-27', '--revision', '1')
& $py -IB -X utf8 $cli @draftNote
# 核对记录、出处和告警后再写出，使用独立文件名。
# & $py -IB -X utf8 $cli @draftNote --out "$lab\drafts\from-note.md"
```

- `draft` 只导出选中的当前有效正文，并在正文末尾附上脱敏出处。草稿不包含旧修订、撤回记录、工具偏好、绑定、记录标识、项目路径或反馈事件。导出不读取反馈目录。冲突或失效的记录会被拒绝。
- `origin_audit` 含原记录和项目标识，回执仅供本机核对。草稿的 `export_scope_note` 和回执的 `export_limitations` 均说明无法据此恢复完整修订与反馈历史。
- 采用这份导出新建页面时，直接把下方 `--draft` 指向 `"$lab\drafts\from-note.md"`。不再用 `draft --from-file` 处理笔记导出。
- `draft` 与 `write` 均检查私钥、凭据、带凭据的网址、敏感路径、内部标记、原始 HTML、双链和嵌入语法。`blocked` 只列位置、类别和数量。写入前还会复核最终清单里保留的旧页，包括自定义页头字段。

## 第 2 步　预览查重结果并确认写入

```text
write --source <id> --wiki-root <dir> --draft <file> --target-path <rel_md> --mode {create,update} (--allowlist <file> | --new-wiki) [--images <file>] [--backup-dir <outside_dir>] [--allowlist-out <outside_file>] [--approve <64-hex>] [--accept-warnings]
```

- `--source` 用小写字母或数字开头，后续可加 `_` 和 `-`，不得使用 `default`。`--target-path` 用 `/` 分隔，逐级匹配目录大小写，扩展名用 `.md`。
- 仅在新库首篇使用 `--new-wiki`。已有库必须提供 `--allowlist`。工具不枚举目录，无法替你判断清单是否完整。核对每个获准页面，不要选取 `raw/`、`.git/`、`.gbrain/` 或 `.obsidian/` 中的内容。
- 清单用 UTF-8，每行一个相对路径，也可用非空 JSON 字符串数组。Markdown 最多 100 页，单页 512 KiB，合计 10 MiB。相对引用需在清单内。图片单列在 `--images` 清单，最多 100 张 PNG 或 JPEG，单张 10 MiB，合计 50 MiB。工具检查文件头签名，仍需人工检查画面和元数据。
- 成功写入时，`--allowlist-out` 另存排序后的 Markdown 路径 JSON 数组。原清单不变。更新只替换目标页的完整内容，旧页自定义字段不会自动合并。

### 核对每一次预览

先确认 `status=preview`。核对 `source`、`mode`、`target_path`、`revision`、`previous_sha256` 和 `draft_sha256`，并打开草稿核实正文。`dedup_candidates` 列出候选路径、slug、标题、命中原因和分数。查重比较规范化标题、H1 至 H3、正文词项和出处。新建时标题完全相同会被阻断，词项相似度达到 0.55 会产生 `high_similarity`。同义改写仍可能漏报。

- `warnings` 为空时只传 `--approve`。误加 `--accept-warnings` 会返回 `remove_accept_warnings`。
- 遇到 `external_url` 或 `generic_local_path`，逐一核对未访问的外链和路径示例。遇到 `high_similarity`，先判断是否应更新原页。确认保留全部告警后，才在相应确认命令末尾加 `--accept-warnings`，否则返回 `accept_warnings_required`。
- `--accept-warnings` 不能单独使用，也不能绕过阻断。输入或预览变化后重新核对。以下演练预期无告警，按块执行，每次预览与确认分开。

### 新建页面

```powershell
$target = '文档/离线冻结约定.md'
$page = Join-Path $wikiRoot $target
$pages = "$lab\pages-v2.txt"
$create = @('write', '--source', 'demo', '--wiki-root', $wikiRoot,
            '--draft', "$lab\drafts\wiki-ops-v1.md", '--target-path', $target,
            '--mode', 'create', '--new-wiki', '--allowlist-out', $pages)
$createPlan = & $py -IB -X utf8 $cli @create | ConvertFrom-Json
$createPlan
```

首篇的 `previous_sha256` 为空。向已有库新增时，把 `'--new-wiki'` 换成 `'--allowlist', "$lab\pages.txt"`，并使用新的输出文件名。核准后执行下面一块，检查 `status=written` 和新清单。

```powershell
& $py -IB -X utf8 $cli @create --approve $createPlan.digest
Get-Content -LiteralPath $pages -Encoding utf8
$firstHash = (Get-FileHash -LiteralPath $page -Algorithm SHA256).Hash
if ($firstHash -ne $createPlan.draft_sha256) { throw '首版摘要不符' }
```

### 更新清单内页面

`--mode update` 必须指定已存在的独立外部目录 `--backup-dir`。确认更新时，工具先写入并核验 `previous.md` 和 `rollback.json`，再原子替换目标页并回读。备份保留旧页原始字节，按原资料的敏感级别保管。

```powershell
$update = @('write', '--source', 'demo', '--wiki-root', $wikiRoot,
            '--draft', "$lab\drafts\wiki-ops-v2.md", '--target-path', $target,
            '--mode', 'update', '--allowlist', $pages, '--backup-dir', $backupDir)
$updatePlan = & $py -IB -X utf8 $cli @update | ConvertFrom-Json
$updatePlan
```

核对 `previous_sha256` 等于 `$firstHash`，修订号为 2。确认后保存 `backup_snapshot` 完整路径，核对备份和新页。

```powershell
$written = & $py -IB -X utf8 $cli @update --approve $updatePlan.digest | ConvertFrom-Json
$written
if ($written.status -ne 'written') { throw '更新未确认，先检查回执' }
$snapshot = $written.backup_snapshot
if ((Get-FileHash -LiteralPath "$snapshot\previous.md").Hash -ne $firstHash) { throw '备份摘要不符' }
if ((Get-FileHash -LiteralPath $page).Hash -ne $updatePlan.draft_sha256) { throw '新版摘要不符' }
```

### 主要阻断码与异常处置

| 返回码 / 错误 | 含义与处置 |
| --- | --- |
| `blocked` | 草稿或清单中保留的旧页命中敏感内容、违规标题或不支持的语法。按位置、类别与数量核对，包括旧页的自定义字段。经授权修正后重新预览 |
| `missing_provenance` | 缺少必填受控 Frontmatter 字段（`title`、`source_kind`、`source_basis`、`revision_rationale`、`limitations`、`reviewed_at`、`revision`，或 `exocortex_note` 缺少 `source_scope`/`export_scope_note`）。补齐字段后重新核验 |
| `invalid_provenance` | 受控 Frontmatter 格式不合法、存在重复键/非法 YAML 结构、字段枚举或时间格式错误、`maintainer_draft` 误含笔记专属字段、`tags` 超出 10 项，或 `create` 的 `revision` 不为 `1` / `update` 未严格递增既有 `revision`。按规范修正后重新预览 |
| `note_not_active_or_changed` | `--from-note` 指定的记录不存在、已被替代（`superseded`）或撤回（`withdrawn`），或与该主题当前最新有效 `record_id` 不符。核实当前有效记录标识后重试 |
| `note_conflict` | 目标范围与主题存在活跃冲突记录，拒绝导出。先在 Exocortex 常规流程中解决冲突并形成单一有效记录后再导出 |
| `tool_preference_forbidden` | 尝试导出工具偏好记录（如 `epub-to-pdf.width_px`）。工具偏好严禁进入 Wiki，改选有效经验笔记 |
| `target_exists` | `--mode create` 指定的 `--target-path` 已存在文件或已在白名单中。若确需修改该页，改用 `--mode update` 并提供外部 `--backup-dir` |
| `duplicate_title` | `--mode create` 的页面标题与现有白名单中某页的规范化标题精确重复。核对既有页面，改为 `--mode update` 合并修订或区分标题 |
| `path_collision` | 目标路径与现有白名单存在大小写折叠或 Unicode NFC 规范化冲突（不兼容 P1）。更换无冲突路径后重新预览 |
| `path_alias` / `overlap` | 核对已有父目录的实际大小写和各输入输出路径。切换 WSL 入口不能解除路径重叠 |
| `slug_collision` | 目标路径经 P0 `derive_slug` 归一化后与现有白名单页面产生 `slug` 冲突（不兼容 P0）。调整文件名后再预览 |
| `unapproved_link` | 草稿中的相对链接指向白名单或 `--images` 之外的文件、缺失目标或越界路径。将获准目标列入清单或修正相对链接后重新预览 |
| `invalid_backup` | 核对快照子目录、来源和原 Wiki 身份。保留两份备份文件，不要编辑清单来强行恢复 |
| `preview_changed` | 预览与 `--approve` 之间，草稿、目标页、白名单、配图清单、备份目录或回滚目标发生变更（含并发进程先一步完成写入）。核实最新状态后重新预览 |
| `accept_warnings_required` | 预览存在 `external_url`、`generic_local_path` 或 `high_similarity` 告警，但确认命令未提供 `--accept-warnings`。逐项审阅告警后按需附加开关重试 |
| `remove_accept_warnings` | 当前预览无任何可审阅告警，但确认命令多余地传入了 `--accept-warnings`。去掉 `--accept-warnings` 后重新执行 |
| `write_failed_previous_preserved` | 原子替换中途发生文件系统异常，但工具已复查确认目标页仍保持上一版本原始字节，且外部 `backup_snapshot` 已落盘校验。排查占用或权限问题后重新预览，勿删除外部备份 |
| `verify_target` | 停止写入，保留回执。新建时若清单发布失败，工具只清理能核实身份与摘要的文件。若无法核实清单，可能同时保留页面和清单。按 `target_path` 与 `allowlist_out` 核对两处。更新时若另存清单失败，页面可能已经替换，须同时检查 `backup_snapshot`，不要直接重试 |
| `verify_stage` | 暂存文件清理未能确认完成。记录回执中的暂存位置，核实文件身份与内容后再人工清理，勿将残留视为成功 |

## 第 3 步　预览并回滚上一版

只有更新会生成可用的回滚快照。使用 `written` 回执的 `backup_snapshot` 子目录。工具会核对来源、Wiki 目录身份、备份完整性和当前页摘要。目标页在更新后又被编辑时，预览就会被拒绝。保留当前页与备份，人工核对差异。

```powershell
$rollback = @('rollback', '--source', 'demo', '--wiki-root', $wikiRoot,
              '--backup-snapshot', $snapshot)
$rollbackPlan = & $py -IB -X utf8 $cli @rollback | ConvertFrom-Json
$rollbackPlan
```

核对 `status=preview`、`target_path`、`current_sha256` 和待恢复的 `previous_sha256`。确认后用本次回滚摘要执行。预览后若页面再变，`preview_changed` 会阻止覆盖。

```powershell
$restored = & $py -IB -X utf8 $cli @rollback --approve $rollbackPlan.digest | ConvertFrom-Json
$restored
if ($restored.status -ne 'rolled_back' -or (Get-FileHash -LiteralPath $page).Hash -ne $firstHash) {
    throw '回滚未确认，先核对目标和备份'
}
```

回滚只恢复这一页，外部备份仍在。现在磁盘上是首版。若要用第二版验证后续步骤，重新执行上面的更新预览和确认，勿复用旧摘要。

## 第 4 步　按需分别授权下游操作

`next_steps` 列出可选命令。先核实磁盘上要保留的版本，再决定要执行哪些操作。P3 的确认摘要不能用于其他流程。

### P1　保存本地版本

按[本地版本手册](wiki-versions.md)确认页面和配图。首次保存时，`history.git` 尚不存在。先预览，检查文件摘要和告警，再用 P1 自己的摘要确认。

```powershell
$versionsCli = (Resolve-Path -LiteralPath 'adapters/wiki_versions.py').Path
$save = @('save', '--source', 'demo', '--wiki-root', $wikiRoot,
          '--allowlist', $pages, '--repo', "$lab\history.git")
$savePlan = & $py -IB -X utf8 $versionsCli @save | ConvertFrom-Json
$savePlan
# 无告警且已核准时执行下一行
# & $py -IB -X utf8 $versionsCli @save --approve $savePlan.digest
```

### P0　刷新只读快照

按[只读接入手册](wiki.md)准备 WSL 2 和已核验的 `EXO_GBRAIN_BIN`。先检查 `blockers` 和 `warnings`。预检通过后再单独决定是否冻结。目录文件 `catalog-v2.json` 必须尚不存在。

```powershell
$ctl = (Resolve-Path -LiteralPath 'adapters/wiki_ctl.py').Path
& $py -IB -X utf8 $ctl inspect-wiki --wiki-root $wikiRoot --allowlist $pages
# 无告警且已核准时执行下面两条命令
# New-Item -ItemType Directory -Path "$lab\snapshots" | Out-Null
# & $py -IB -X utf8 $ctl build-snapshot --wiki-root $wikiRoot --allowlist $pages `
#     --source demo --snapshots-dir "$lab\snapshots" --catalog-out "$lab\catalog-v2.json"
```

### P2　单向备份

**离线演练到此结束。** 真实 P2 预览会访问 GitHub。只有在 P1 已保存且另获联网和目标仓库授权后，才按[备份手册](wiki-github.md)准备对应分级的专用令牌、策略和目标。以下仅为个人资料的预览模板。公司资料禁止推到个人仓库。推送需要单独核准 P2 摘要。

```powershell
# & $py -IB -X utf8 adapters/wiki_github.py push --source demo --repo "$lab\history.git" `
#     --classification personal --target '<your-user>/wiki-backup-demo' `
#     --branch wiki --policy "$lab\policy-personal.json"
```

停用时停止调用 `wiki_update.py`，保留仍需审计或回滚的备份。离线复测命令和覆盖范围见[受控更新与回滚验收](../evals/curated-wiki-update.md)。
