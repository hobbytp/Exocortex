# 跨客户端技能的本地发布与撤销

共享源位于 `skills/`。工具技能包括 `epub-to-pdf`、`id-photo-sheet` 和 [Windows 11 C 盘只读预览](../tools/windows_disk_cleanup/README.md) `windows-disk-cleanup`，另有[保存、查回、复核与建议](memory.md)四个经验技能。每个目录仅包含 `SKILL.md` 与 `launch.py`。Claude Code 的 EPUB 包另带原项目版审核过的 `allowed-tools`。仅维护共享源，安装目录都是部署副本。客户端实际是否加载需按[验收手册](../openspec/changes/add-cross-agent-tool-workflow/acceptance.md)核对。

Windows 预览技能只调用扫描器，不发布交互删除入口。实际清理由本人在本机双击确认。加入新技能时共享入口和核验模块的摘要发生变化，原有安装也需重新预览并在获准后发布。可以只选需要的技能，未重新发布的旧版本会拒绝运行。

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

## 发布、核验与撤销

建议先审阅[宿主调用约定](agent-guidance.md)，再合并到工作项目实际生效的 `AGENTS.md`。保留项目原有内容。仓库外的独立工作目录也需要这份约定。Codex 的目录发现规则见[官方 AGENTS.md 指南](https://developers.openai.com/codex/guides/agents-md/)。Claude Code 通过下文的会话参数加载同一份说明。安装命令不会改写这些文件。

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
