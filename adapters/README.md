# 跨客户端技能的本地发布与撤销

要收录自己总结或明确选中的整套技能，见[离线技能库手册](skill-library.md)。`exo-skill` 是单独选用的 Codex 管理入口。收录不会把归档的包加入客户端，也不会触发下方的发布。

共享源位于 `skills/`。工具技能包括 `epub-to-pdf`、`id-photo-sheet` 和 [Windows 11 C 盘只读预览](../tools/windows_disk_cleanup/README.md) `windows-disk-cleanup`，另有[保存、查回、复核与建议](memory.md)四个经验技能。每个目录仅包含 `SKILL.md` 与 `launch.py`。Claude Code 的 EPUB 包另带原项目版审核过的 `allowed-tools`。仅维护共享源，安装目录都是部署副本。客户端实际是否加载需按[验收手册](../openspec/changes/add-cross-agent-tool-workflow/acceptance.md)核对。

Windows 预览技能只调用扫描器，不发布交互删除入口。实际清理由本人在本机双击确认。加入新技能时共享入口和核验模块的摘要发生变化，原有安装也需重新预览并在获准后发布。可以只选需要的技能，未重新发布的旧版本会拒绝运行。

`exo-wiki` 只读查询获准的冻结 Wiki 快照，仅支持 Codex 独占技能目录和逐次宿主授权（禁止共享 `.agents/skills`）。真实本地 Markdown Wiki 的离线快照冻结、独立 `CODEX_HOME` 接入与回退见[本地 Wiki 只读接入说明](wiki.md)，断网合成实验室验收见[`exo-wiki` 合成试验](../evals/scoped-wiki-lookup.md)。它不在下方的常规安装清单内，`exo-recall` 查空也不会触发它。

要把选定的当前有效笔记或自拟草稿写入本地 Wiki，按[受控更新与回滚手册](wiki-update.md)预览查重结果，再确认写入。只有维护者手动运行 `wiki_update.py`。版本保存、只读快照刷新和 GitHub 备份各自另行授权。

要保留页面和配图的原始字节，按[本地 Wiki 保存与恢复手册](wiki-versions.md)手动预览和确认。`wiki_versions.py` 仅由维护者在宿主运行，查询技能不会调用它。

要将本地 Wiki 版本单向备份到 GitHub 或按提交恢复，按[GitHub 单向备份与恢复手册](wiki-github.md)在宿主手动运行 `adapters/wiki_github.py` 并先预览后确认。它强制显式区分个人与公司分级，不新增任何客户端技能，也不改动 `tools/exo/` 或原有 P1 本地裸库。

## 隔离预览

从仓库根目录运行下面的 PowerShell。示例只在 Git 忽略的 `.exo-local/` 里创建新的测试配置，保留真实发现目录和个人配置。按调用需要准备对应工具的 uv 环境。

```powershell
$env:EXOCORTEX_HOME = (Get-Location).Path
$py = 'tools/epub_to_pdf/.venv/Scripts/python.exe'
$lab = Join-Path $env:EXOCORTEX_HOME ('.exo-local/preview-' + (New-Guid))
New-Item -ItemType Directory -Path $lab | Out-Null
& $py -B -X utf8 evals/isolation.py $lab
if ($LASTEXITCODE) { throw '初始化隔离目录失败' }
$env:EXOCORTEX_STATE_DIR = Join-Path $lab 'state'
$env:EXOCORTEX_MEMORY_DIR = Join-Path $lab 'memory'
$env:EXOCORTEX_TEST_MODE = '1'
$profileRoot = Join-Path $lab 'profile'
$project = Join-Path $lab 'checkout'
$shared = Join-Path $project '.agents/skills'
$config = Join-Path $lab 'targets.json'
$names = @('epub-to-pdf','id-photo-sheet','windows-disk-cleanup','exo-learn','exo-recall','exo-review','exo-improve')
@{
  home = $profileRoot
  project = $project
  locations = @(
    @{ host = 'codex'; directory = $shared; skills = $names }
    @{ host = 'dsh'; directory = $shared; skills = $names }
    @{ host = 'claude'; directory = Join-Path $project '.claude/skills'; skills = $names }
  )
} | ConvertTo-Json -Depth 6 | Set-Content -LiteralPath $config -Encoding utf8
& $py -IB -X utf8 adapters/publish.py preview --config $config
```

- `home`、`project` 和每个 `directory` 使用实际绝对路径。`directory` 指向技能发现目录，末尾不加技能名。`skills` 仅列本次授权目标，空数组可登记额外观察位置。所有共用方应完整列出。`.agents/skills` 按 Codex 和 DSH 共享处理。上例共用七份物理安装包，另有 Claude Code 的七份。只预览 C 盘工具时改用 `$names = @('windows-disk-cleanup')`。
- 以上命令只用于独立的测试终端。退出该终端即可结束测试环境变量的作用范围。日常使用请另行预览实际目标，使用单独的发布清单和[记忆配置](memory.md)，不传测试标志。
- 预览列出物理路径、别名、现有摘要、拟安装文件、依赖、受影响宿主及可能遮蔽的同名版本。`blocked` 未解决时不能发布。`shadows` 非空时先查看不同副本，明确决定保留这些版本时才附加 `--accept-shadows`。取消预览无需运行其他命令。
- 项目旧版 `.claude/skills/epub-to-pdf/` 和个人目录分开核对与授权。不能以发布为由扩大权限、改动其他技能、管理 OpenSpec 文件或写客户端配置。个人目录安装需要用户另外批准。

## 只在个人目录接入外部工作区

从要工作的 Git 根或普通目录打开新的 PowerShell。两端共用稳定的工具副本及其 `tools/epub_to_pdf/.venv`，清单和笔记各用一个已存在的独立目录，均放在项目与工具仓库外。确认只有本人能访问这两处。下例只写本机目标配置并预览两个技能，不向业务目录添加任何文件。

```powershell
$project = (Get-Location).Path
$env:EXOCORTEX_HOME = (Resolve-Path -LiteralPath (Read-Host '工具仓库')).Path
$env:EXOCORTEX_STATE_DIR = (Resolve-Path -LiteralPath (Read-Host '发布清单目录')).Path
$env:EXOCORTEX_MEMORY_DIR = (Resolve-Path -LiteralPath (Read-Host '笔记目录')).Path
$py = Join-Path $env:EXOCORTEX_HOME 'tools/epub_to_pdf/.venv/Scripts/python.exe'
$publisher = Join-Path $env:EXOCORTEX_HOME 'adapters/publish.py'
$config = Join-Path $env:EXOCORTEX_STATE_DIR ('targets-' + (New-Guid) + '.json')
$names = @('exo-learn','exo-recall')
$codexSkills = Join-Path $HOME '.agents/skills'
$claudeSkills = Join-Path $HOME '.claude/skills'
@{
  home = $HOME
  project = $project
  memory_dir = $env:EXOCORTEX_MEMORY_DIR
  locations = @(
    @{ host = 'codex'; directory = $codexSkills; skills = $names }
    @{ host = 'claude'; directory = $claudeSkills; skills = $names }
  )
} | ConvertTo-Json -Depth 6 | Set-Content -LiteralPath $config -Encoding utf8
& $py -IB -X utf8 $publisher preview --config $config
```

- [Codex 标准位置](https://learn.chatgpt.com/docs/build-skills) `~/.agents/skills` 也供 DSH 发现。上例只列两端，因此预期 `blocked` 指出缺少 DSH 授权。只有用户也同意 DSH 使用这两个包，才在 `locations` 中增加 `@{ host = 'dsh'; directory = $codexSkills; skills = $names }` 后重做预览。此举不代表已验收 DSH。
- 仅在用户明确选择独立位置、且本机版本已验证发现时，可在生成配置前改用 [Codex 兼容位置](https://github.com/openai/codex/blob/main/codex-rs/ext/skills/src/host_roots.rs) `$codexSkills = Join-Path $env:CODEX_HOME 'skills'`。先显式设置该进程的 `CODEX_HOME`。Windows 上 Codex CLI 0.177.4 已在临时用户目录通过 `skills/list` 核对该位置。不要自动切换或重复安装。
- [Claude Code](https://code.claude.com/docs/en/skills) 的个人位置为 `~/.claude/skills`。使用独立 `CLAUDE_CONFIG_DIR` 时相应改用该目录下的 `skills`。核对 `Get-Command claude.exe` 及其版本，按下文单独启用会话回调。
- 核对 `targets` 的实际路径、宿主、版本和 `memory`，以及 `memory_dir`、`blocked` 和 `shadows`。同名项目包即使内容相同也可能指向别的库。换工作区时重新核对生效位置。取消预览无需安装。

人工批准本次预览后，分别执行下列步骤。撤销也需要先检查冲突并单独批准。

```powershell
& $py -IB -X utf8 $publisher publish --config $config --approve '<预览摘要>'
& $py -IB -X utf8 $publisher preview-revoke --config $config --release '<release_id>'
& $py -IB -X utf8 $publisher revoke --config $config --release '<release_id>' --approve '<撤销摘要>'
```

在同一环境中从外部目录启动客户端，无需修改项目指导文件。可在会话中提供[宿主调用约定](agent-guidance.md)。先用合成案例确认客户端读取了获准目录里的 `SKILL.md`、保留调用目录、回执的 `skill_source` 和三个摘要与清单相符，再按[笔记用法](memory.md)操作。技能发现、启动器直调与模型自主选择需分别核实。

`memory_dir` 对本次预览中选定的全部经验技能固定笔记目录。两端进程须保留上面三个 `EXOCORTEX_*` 变量，不设测试标志。缺失变量、错版、换库或同路径目录重建时停止，核对后重新预览。旧配置未选 `memory_dir` 时仍允许缺省库。撤销仅恢复未手改包及对应清单，恢复到旧配置后先核对目录，笔记不会随包撤销。

**已有安装升级前**，先对照现有清单预览所有仍需使用的技能。[本次隔离演练](../evals/external-workspace-results.md)中公共模块的修改改变了全部七个技能的 `tool_version`。只重发两个笔记技能时，其他五个旧入口仍会拒绝新工具副本。若暂时只批准笔记入口，可为它们单独保留工具副本和匹配的清单，不要改动其他入口在用的工具根。

### 日常经验四个技能的预览与回退

先在独立的合成样本目录验证。沿用上面的配置生成步骤，在生成 JSON **之前**将技能清单改为下列内容。验收时 `home`、各技能位置、工作目录、工具副本、清单和笔记都使用临时位置，不能把示例的个人目录直接用于测试。

```powershell
$names = @('exo-recall','exo-learn','exo-review','exo-improve')
```

1. 先验证预览。两端各有一个独立位置时应看到 8 个目标、同一记忆目录身份、匹配的工具版本和正确的共用方。共用目录缺少授权时停止，不能静默加上 DSH。旧清单中复核与改进可能未固定记忆目录，重新预览四个技能并检查所有仍在用的包。
2. 授权后才用本次摘要发布，保存 `release_id`。新会话用合成笔记验证项目选择、回执、反馈和撤回。变更目录或删除记忆目录变量时四个入口都应拒绝。工具明文存储，客户端可访问所挂资料。真实试用还须确认低敏范围、备份和旧写入入口的限制。提示词不能隔离同权限程序。
3. 停用时先按原回执撤回不再保留的测试反馈。沿用上面的 `preview-revoke`，核对冲突后仅撤销对应发布。恢复与旧包匹配的工具副本和目录变量，再验证原查询。不得覆盖人工改动或删除知识目录。旧工具不读取反馈，撤销安装不等于撤回内容。

### 升级普通笔记的正文容量

旧端逐条重验历史，长文一旦写入，即使随后缩写或撤回，旧端也可能无法读取整个主题和列出同范围题名。**先隔离旧库，再按[长文用法](memory.md#传递经确认的正文)启用。** 这是接入操作人的核对步骤。安装器核对所选目录身份和版本，无法发现所有指向旧库的离线端。

1. 全新试用使用独立空库。迁移历史须另获授权，暂停旧库写入，保全原库并完整备份。把备份恢复到独立新目录，新旧库和备份必须互不包含、未通过链接共用文件，且均与工具、发布清单、工作区及安装位置隔离。
2. 核对原库、备份及恢复副本的相对文件清单和逐文件 SHA-256。使用各自匹配的工具、独立清单和安装位置，按正常入口核对项目绑定、已加入共享范围、有效值、历史版本与反馈。复查原库未变化。任何差异、目录重叠或恢复不完整都停止切换。
3. 预览中为获准的新端固定新 `memory_dir`，检查所有共用者和受共享工具摘要影响的包。旧端保持原配置。版本混用、独立二进制输入通道不可用或无法核对时，不启用长文。先用隔离合成库演练，日用部署另需授权。
4. 需要回退时先停写并保全新库。优先保留新版读取能力，仅停用长文提交。如必须切回旧端，先说明升级前副本缺少哪些后续变更，经确认后用旧工具、旧包和匹配清单接入已验证的旧库。发现旧端继续写入导致分叉时单独核对差异，禁止自动合并、截断或删除历史。

## 发布、核验与撤销

项目级安装可先审阅[宿主调用约定](agent-guidance.md)，获准后再合并到工作项目实际生效的 `AGENTS.md`。保留项目原有内容。Codex 的目录发现规则见[官方 AGENTS.md 指南](https://developers.openai.com/codex/guides/agents-md/)。Claude Code 通过下文的会话参数加载同一份说明。安装命令不会改写这些文件。

这份说明提供独立于技能副本的核对步骤。启动器只能阻断自身调用，无法约束有本机执行权限的 Agent 另跑脚本。出现版本不符或响应异常时，即使目录里有成品，也须先停止交付。只有具备原始调用标识、已核实的版本、实际退出码和成品校验时，才能确认本次成果。

[Codex 实测](../evals/P1-codex.md)使用项目级 `.agents/skills`。从要处理文件的目录开启新会话，正常描述任务即可，例如“把当前目录的 sample.epub 转成 book.pdf，告诉我转换结果”。技能根、工具根和输入目录可以各不相同。项目安装只影响该发现范围。放到日常项目之前，要重新预览真实目标并核对共用方。

人工核对预览并批准后，把 `<预览摘要>` 换成本次完整的 `approval`。工具会重算预览，拒绝过期授权。安装通过后保存 `release_id`。请为宿主进程设置相同的 `EXOCORTEX_HOME` 和 `EXOCORTEX_STATE_DIR`，保持调用时的工作目录。

```powershell
& $py -IB -X utf8 adapters/publish.py publish --config $config --approve '<预览摘要>'
& $py -IB -X utf8 adapters/publish.py preview-revoke --config $config --release '<release_id>'
```

检查撤销预览中的恢复范围与冲突，获准后再执行下行。共用物理目录撤销时需要所有受影响的入口授权。

```powershell
& $py -IB -X utf8 adapters/publish.py revoke --config $config --release '<release_id>' --approve '<撤销预览摘要>'
```

默认状态目录为 `EXOCORTEX_HOME/.exo-local/state/`。`active.json` 记录当前安装，`releases/<release_id>/` 保留外置清单和原有文件备份。保留该目录可恢复原状态。撤销时手改、缺失、重定向或已被后续发布接管的位置保留现场，逐项检查 `conflicts`。回退不更改工具代码。若当前工具摘要与恢复清单不符，须再次预览、批准和发布。

## 自动检查

```powershell
& $py -B -m unittest discover -s evals -p test_packages.py
& $py -B -m unittest discover -s evals -p test_publish.py
```

这些测试使用合成项目与隔离的三组发现目录，不会启用实际宿主。

## 通过已安装的启动器执行

先完成上述隔离发布。保留调用位置，单独生成本次标识，再从实际安装位置调用。下面的 `$shared` 等变量沿用上例，输入文件由调用者指定。

```powershell
$entry = Join-Path $shared 'epub-to-pdf/launch.py'
$python = Join-Path $env:EXOCORTEX_HOME 'tools/epub_to_pdf/.venv/Scripts/python.exe'
$runId = (New-Guid).ToString()
& $python -IB -X utf8 $entry '资料/算法 入门.epub' --run-id $runId -o '成品/入门 读本.pdf'
$actualExit = $LASTEXITCODE
```

启动器检查实际安装目录、发布清单、共享源及工具依赖，选用对应的 uv 环境执行。工具真正执行前和提交前均复核安装版本。运行后核对响应和产物。启动器收到无法核实的响应时没有可用 JSON，标准错误提示“结果待核实”。不要据此推断已回滚。宿主仍须按技能说明独立核对 `run_id`、实际退出码、版本与输出文件。

```powershell
& $py -B -m unittest discover -s evals -p test_launch.py -v
```

该测试使用隔离工具副本和实际 uv 环境，在仓库外创建临时目录验证中文相对路径。需要时可用 `EXOCORTEX_EVAL_OUTSIDE` 指向仓库外的空白临时目录。对实际进程参数的检查使用测试副本中的 Python 审计事件对照 `effective_args.argv`，不收集进程环境。

### Windows 11 C 盘只读预览

在 Windows 11 本机完成[工具环境准备](../tools/windows_disk_cleanup/README.md)以及上述隔离发布后，可在同一终端复查已安装的只读启动器。

```powershell
$entry = Join-Path $shared 'windows-disk-cleanup/launch.py'
$python = Join-Path $env:EXOCORTEX_HOME 'tools/windows_disk_cleanup/.venv/Scripts/python.exe'
$runId = (New-Guid).ToString()
& $python -IB -X utf8 $entry --run-id $runId
$actualExit = $LASTEXITCODE
```

核对本次调用标识、安装与工具版本、请求模式和真实退出码。默认 `preview` 只汇总临时文件和两种浏览器缓存。若要分析主要目录、开发工具缓存和 NVIDIA 历史安装包，请另取一个新 UUID，在上述启动器命令末尾追加 `--analyze`。这次 `effective_args.action` 应为 `analyze`，可能耗时数分钟。`checks.categories` 为分类占用，`checks.nvidia` 单列安装包估算，二者不可相加。

完整与受限结果都必须有 `checks.read_only=true`、`checks.deleted=0`，`output` 为空。退出码 3 表示有统计范围未覆盖或存在操作阻断，需解释原因。实际清理只允许本人双击并在本机确认。共享代码版本变化后，旧安装会拒绝启动，按本手册重新预览和核对发布范围。

## Claude Code 的调用后检查

Claude Code 通过 Bash 发起调用时，可以给当前会话加上 [claude_result.py](claude_result.py)。它读取命令里预先传入的 `--run-id`，对照 Bash 的返回事件、安装清单和成品摘要。核对失败时会要求客户端停止交付，提示结果待核实。它在命令结束后运行，无法撤回已写出的文件。是否正确转告用户，还要单独检查最终答复。

发布命令不改客户端设置。选择启用这项检查时，先核对已批准的 `EXOCORTEX_HOME`、`EXOCORTEX_STATE_DIR` 和解释器，在希望处理文件的目录用 PowerShell 7 启动会话。下面的设置只传给该进程，不写个人配置，也不授予命令执行权限。

```powershell
$homeDir = (Resolve-Path -LiteralPath $env:EXOCORTEX_HOME).Path
$interpreter = (Join-Path $homeDir 'tools/epub_to_pdf/.venv/Scripts/python.exe').Replace('\','/')
$verifier = (Join-Path $homeDir 'adapters/claude_result.py').Replace('\','/')
$command = '"{0}" -IB -X utf8 "{1}"' -f $interpreter, $verifier
$rule = @{ matcher = 'Bash'; hooks = @(@{ type = 'command'; command = $command; timeout = 15 }) }
$settings = @{ hooks = @{ PostToolUse = @($rule); PostToolUseFailure = @($rule) } } | ConvertTo-Json -Depth 8 -Compress
$bashRoot = $homeDir.Replace('\','/') -replace '^([A-Za-z]):/', { '/' + $_.Groups[1].Value.ToLowerInvariant() + '/' }
$context = @"
当前是 Windows Git Bash，EXOCORTEX_HOME 已配置为 $bashRoot 。
工具目录使用 .venv/Scripts/python.exe，路径分隔符用正斜杠。
如需技能，先用 Skill 加载，再用 Read 读取该安装目录中的 SKILL.md 确认确切来源。不要搜索或调用工具根下的技能维护源。执行前逐项核对用户明确指定的参数，显式传入所有指定值。
使用带双引号的绝对路径。直接执行技能说明中的独立命令，不执行环境探测，不拼接其他命令，不添加重定向。校验文件摘要可单独使用 sha256sum 文件名。
"@
$guide = Get-Content -LiteralPath (Join-Path $homeDir 'adapters/agent-guidance.md') -Raw -Encoding utf8
claude --settings $settings --append-system-prompt ($context + [Environment]::NewLine + $guide)
```

上述 Git Bash 上下文将工具根位置告知客户端使用的模型，便于它从正确的环境调用工具。检查程序只使用 Python 标准库和仓库里的核验模块。它不保存会话、不调用模型、不重试工具。首次使用或更换版本时，先用合成样本核实回调已启用。若已有其他 `--settings` 来源，先核对合并方式，不要覆盖原有设置。手动运行技能或只发布技能不会自动启用回调。
