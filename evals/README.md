# 跨客户端工具验收

- [64 KiB 普通笔记](expanded-notes.md)覆盖二进制输入、字节边界、回读、历史和独立库切换。
- [离线技能库](agent-skill-library.md)覆盖整包预览、确认、Git 版本、外部证据与独立恢复。以下全量入口自动发现 `test_skill_library*.py`。

所有用例使用合成输入。在仓库根目录的 PowerShell 运行。先准备 EPUB、证件照工具的 uv 环境和 EPUB 所需的 Chromium。Windows 还需准备[磁盘清理工具的独立环境](../tools/windows_disk_cleanup/README.md)。测试不会安装工具、模型或技能到个人目录。

## 一次运行全部离线检查

本次 Windows 验收沿用 [P0 的 PyMuPDF 1.26.7](P0-results.md)。准备新的 EPUB 验收环境时可在 `uv pip install -r requirements.txt` 末尾加 `pymupdf==1.26.7`。在本机的 2.3 环境下，基线和当前代码遇到损坏的 PDF 都能阻止交付，但 A04 检查到临时目录残留。详见[版本对照](external-workspace-results.md#离线回归环境)。

```powershell
& tools/epub_to_pdf/.venv/Scripts/python.exe -B evals/run.py
```

入口按测试文件选择解释器，包含原有排版测试，遇到失败即停止。它不会调用任何在线模型。大部分临时文件在仓库的 `.exo-local/tmp/`。验证仓库外调用时还需要一个位于仓库外、已存在且可写的临时目录。可在当前终端用 `EXOCORTEX_EVAL_OUTSIDE` 指定其绝对路径。测试在其中新建随机子目录，结束后清理本次样本。Windows 系统盘空间不足时，可把此变量指向其他盘。客户端自身仍可能在系统盘写日志。

单项复查也可以按以下方式运行。

```powershell
$epub = 'tools/epub_to_pdf/.venv/Scripts/python.exe'
$photo = 'tools/id_photo/.venv/Scripts/python.exe'
& $epub -B -m unittest discover -s evals -p test_files.py -v
& $epub -B -m unittest discover -s evals -p test_epub.py -v
& $epub -B -m unittest discover -s evals -p test_unified.py -v
& $epub -B -m unittest discover -s evals -p 'test_memory*.py' -v
& $epub -B -m unittest discover -s evals -p test_worktree_notes.py -v
```

外部工作区用例还需要 Git，覆盖临时个人安装、关键词查找、链接工作树授权和并发更正。见[外部工作区笔记验收](external-workspace-results.md)中的离线结果、两端真实会话和同模型对照。离线回放不能证明模型实际选择了技能。

[指定来源的 Wiki 查询](scoped-wiki-lookup.md)和[本地 Wiki 的冻结与选读](readonly-local-wiki.md)使用合成夹具。WSL 集成用例需要显式指定已校验的 GBrain 程序。[真实三页只读试点](readonly-local-wiki.md#真实三页只读试点)单独授权执行，不随测试运行。

[本地 Wiki 版本验收](local-wiki-versioning.md)使用一次性 Git 库，覆盖独立确认、原始文件校验、并发写入和脱离源目录恢复。运行时需安装本机 Git。

[GitHub 单向备份与恢复验收](github-wiki-backup.md)在离线环境用本地裸远端和内存元数据桩验证分仓隔离、全历史核查、快进推送、打包恢复，以及在 WSL 实验室重建独立只读快照按来源查回。不会访问真实 GitHub 仓库。

[受控更新与回滚验收](curated-wiki-update.md)用合成笔记和自拟草稿验证脱敏、白名单查重、确认写入、外部备份及逐字节回滚。另行验证本地版本保存、本地裸远端推送和 WSL 快照按来源查回。

`support.py` 根据测试目的创建多包、重复阅读项、缺章和错误引用。测试子进程的输入、输出及临时目录都在一次性目录。`fault_epub.py` 和 `fault_runner.py` 仅供这些测试注入错误。正常工具不读取测试开关。`test_unified.py` 对照高级命令的断言，再检查调用标识、实际退出码、JSON、正式文件及摘要。

## Windows 磁盘清理

在 Windows 11 上单独运行以下测试。非 Windows 环境跳过依赖 Windows 的文件与系统接口用例。详见[实测结果与验证边界](windows-disk-cleanup.md)。

```powershell
& tools/windows_disk_cleanup/.venv/Scripts/python.exe -B -X utf8 -m unittest discover -s evals -p 'test_cleanup_*.py' -v
```

- `test_cleanup_scan.py` 用固定时钟和模拟用户目录核对候选集合、7 天边界、进程状态、长路径、特殊文件名、链接保护及预览前后文件摘要。
- `test_cleanup_local.py` 在一次性目录测试真实 Windows 文件删除、待删除句柄、时钟回拨、确认期间发生变化和跨目录联接。用批处理子进程检查异常退出与暂停，用替身核对桌面确认、回收站、磁盘清理和 DISM 的参数、取消及错误返回，不触发实际系统操作。
- `test_cleanup_nvidia.py` 在隔离的共享目录副本中验证 180 天时限、版本保留、下载配对、应用状态、专项双重确认与文件句柄复核。比对整棵样本目录，确保解压目录、日志、未完成下载与普通清理互相隔离。
- `test_cleanup_usage.py` 通过 Windows 目录元数据检查分配字节、跨分类硬链接去重、其他用户排除、异常跳过、CLI 脱敏和本地只读查看。
- `test_cleanup_tool.py` 在独立工具副本中注入合成目录。核对命令行与统一入口、预览和分析模式匹配、三端安装启动器、受限响应、版本阻断、Claude 调用后检查及撤销。自动检查没有实际启动三个 Agent 客户端。

## 直接验证统一入口

以下是开发调用。把输入路径换成合成书的位置，输出目录须存在。仓库外调用时保留调用目录，`EXOCORTEX_HOME` 指向仓库的绝对路径。

```powershell
$env:EXOCORTEX_HOME = (Get-Location).Path
$runner = Join-Path $env:EXOCORTEX_HOME 'tools/run_tool.py'
$epub = Join-Path $env:EXOCORTEX_HOME 'tools/epub_to_pdf/.venv/Scripts/python.exe'
$runId = (New-Guid).ToString()
& $epub -IB -X utf8 $runner epub-to-pdf '合成书.epub' --run-id $runId
$actualExit = $LASTEXITCODE
```

宿主在调用前保留 `$runId`，每次新调用生成新值。返回一个 UTF-8 JSON 对象。诊断走标准错误。开发入口没有安装清单时安装证据为空，只能验证工具。以下是实测结果的字段节选，省略绝对路径、调用标识和文件摘要。

```json
{"status":"ok","exit_code":0,"checks":{"expected":3,"completed":3,"pages":3,"summary":"3/3"},"effective_args":{"width":"1000px","width_source":"default"},"applied_records":[]}
```

```json
{"status":"failed","exit_code":1,"output":null,"checks":{"stage":"parse","position":2,"expected":3,"completed":0,"unattempted":[1,3]},"reason":"parse 2/3: idref='A': missing or external resource 'A.xhtml'"}
```

如需替换已有独立文件，先用当前调用标识运行 `tools/target_snapshot.py <目标> --run-id <标识>`，展示实际路径并取得用户对本次替换的明确许可。仅对该目标和调用追加 `--overwrite --snapshot <返回的快照>`。文件改变后需重新检查。快照用于比对目标，授权须由调用方独立取得。

结果校验器 `tools/exo/protocol.py` 的 `check_result` 接收调用前保留的 UUID、真实退出码和原始标准输出。空输出、调用标识不符或提交后通信中断时，不能从旧文件推断成功，也不要自动覆盖重试。见[验收手册](../openspec/changes/add-cross-agent-tool-workflow/acceptance.md)和[实测记录](P0-results.md)。

## 只排版现成的一寸照

```powershell
& $photo -B -m pytest -q -p no:cacheprovider tools/id_photo/tests/test_sheet.py
& $photo -B -m unittest discover -s evals -p test_photo.py -v
$runId = (New-Guid).ToString()
& $photo -IB -X utf8 $runner id-photo-sheet "portrait.png" -o "sheet.png" --copies 18 --run-id $runId
$actualExit = $LASTEXITCODE
```

`test_photo.py` 使用全图像素参照，`fault_sheet.py` 注入格位、空白、DPI 等异常。预先占用 `sheet.png` 和 `sheet-limited-1.png` 时，观察到退出码 3。下例节选实际字段，路径简写为文件名。

```json
{"status":"limited","exit_code":3,"output":"sheet-limited-2.png","checks":{"requested":18,"placed":10,"missing":8,"capacity":10,"cut_lines":true,"paper_px":[1800,1200],"dpi":300},"reason":"Requested 18, placed 10, missing 8"}
```

## 真实客户端验收

`host_checks.py` 的 `--case` 模式每次只运行一个合成请求，结束后清理工作目录、测试版技能和外置清单。默认只跑脚本，缺乏客户端加载证据时 `verdict` 为 `pending`。加 `--live` 会调用真实客户端、使用已获准的登录方式并消耗相应账户额度。不要把令牌写进命令行。

```powershell
$epub = 'tools/epub_to_pdf/.venv/Scripts/python.exe'
& $epub -B evals/host_checks.py --host codex --where inside --case complete --discovery project
& $epub -B evals/host_checks.py --live --host codex --use-codex-login --model gpt-6.3-astra --where outside --case limited --discovery project
```

模型参数使用本次实测配置，复测时按授权账户可用的模型选择。`--use-codex-login` 交给官方 CLI 读取现有登录，携带 `--ignore-user-config`、`--ephemeral` 与 `workspace-write`。测试不会复制凭据。Windows 沙箱账户创建的文件可能只有创建者能读，测试仅给本次临时样本目录的直接子文件增加验收账户的读取权限。

### Claude Code

开始一轮真实验收前，先按本机原安装渠道升级到[最新发布版](https://github.com/anthropics/claude-code/releases/latest)，用 `Get-Command claude -All` 和 `claude --version` 核对实际命中的程序。验收脚本还会记录原生程序返回的 `client_version`。更新后的结果独立报告。离线测试和验收脚本本身不做全局安装。

```powershell
& $epub -B evals/host_checks.py --live --host claude --settings (Join-Path $HOME '.claude/settings.json') --where inside --case stale --discovery project
```

上例假设已批准由客户端读取该设置文件。`--settings` 可选。测试关闭会话持久化，指定空 MCP 配置，并在 `dontAsk` 模式下只为临时解释器、启动器和必要的只读命令生成许可规则。Git Bash 的执行上下文写明已配置的工具根、用 Read 确认技能文件、用带双引号的绝对路径逐条执行、显式传入用户参数和独立核对摘要。它不指定技能名、任务或预期答案。用户请求仍然只有中文的转换或排版要求。

临时项目在启动目录的 `.claude/settings.json` 注册[调用后检查](../adapters/claude_result.py)。`observe_claude.py` 只在合成验收里为其记下事件类型、核验状态和标准输出是否为空。收集端另行核对真实命令和结果。没有回调证据、收到的状态不对应本次场景，或最终交付了无法核实的文件，都不能通过。普通用户如何启用见[发布手册](../adapters/README.md)。

### 场景与判定

- `inside` 以独立的合成 Git 工作树为项目，在子目录发起请求。`outside` 从工具仓库外的临时目录发起。`project` 将临时项目技能放入 Codex 的 `.agents/skills` 或 Claude Code 的 `.claude/skills`。`profile` 只模拟用户目录，发现结果需单独报告。
- `complete`、`missing`、`limited` 对应完整书、少一章和要求排 18 张的一寸照。另对同一次真实事件流分别移除加载证据、仅保留脚本输出和丢弃非零退出码的输出，检查验收器能否拒绝错误结论。
- `empty`、`truncated`、`multiple`、`absent`、`stale`、`hash`、`ok3`、`limited0`、`interrupted` 只在一次性启动器里模拟响应异常。`stale` 在会话前实际生成旧结果。`interrupted` 在成品提交后直接结束测试进程。记录核对发出和返回两个事件到达验收器的 UTC 时间、调用标识、进程参数、成品与最终答复。
- `tampered` 修改临时安装内容。`shadow` 在已批准的模拟个人版之外放置同名项目旧副本。命中旧版时宿主判定仍为 `failed`。只有确实读到测试旧版、正确提示且没启动工具时，负向用例的 `expected_rejection` 才为 `true`。

`worker_exit` 是实际处理进程的退出码，`client_exit` 是客户端看到的启动器退出码，`client_process_exit` 是客户端自身进程的退出码。验收器只输出筛选后的合成证据，原始会话流在内存中处理。

## 日常知识与反馈

按[日用验收记录](daily-knowledge-results.md)的冻结题面、留出任务和停止条件执行。离线运行 `evals/run.py`，或用上面的单项命令分别选择 `test_feedback.py`、`test_claude_result.py`、`test_review.py`、`test_handoff.py` 和 `test_memory*.py`。脚本通过只说明实现和证据判定可复现。

线上验收采用外置临时工具、独立记忆目录和空白的客户端目录。按[发布说明](../adapters/README.md)预览四个经验技能和全部共用方，只发布到临时位置。核对加载的技能、请求、退出码、独立回执、实际访问路径和各步前后完整样本目录。测试清单的可写性探针仅在隔离环境创建并移除 `.exo-probe-*`，不得把它计为笔记或反馈。接入有疑问时保留待验，不借用真实资料。用完按同一份清单预览撤销、核对恢复结果。

在 Windows 上验收 Codex 时，先核对全局指令和实际启用的技能。下文 P1 的 `--use-codex-login` 复用日常登录，单靠 `--ignore-user-config` 不足以证明题面隔离。本次实测在独立登录目录中仍能列出目录外的技能。检索条件仅允许临时安装的四项，空白和清单条件不启用任何技能。发题前按工作目录核对名称和安装路径，无法确认时保留待验。

在题面中只提供该条件允许的输入。人工复核首答后，用 `handoff.daily_outcomes` 汇总原任务编号、条件（`none`、`list`、`search`、`manual` 或 `old`、`new`）和正确性（布尔值，缺证据为 `None`）。同一事件的换词、反馈或重复运行只能计一次。首次失败保留，试验基础设施问题单列。人工选页只用于诊断。未参与修改的新案例与已见回归样本分别报告。

在 Claude Code 的交接测试里，记忆操作只允许加载已安装的四个技能及其说明、生成独立编号和调用已核对的入口。除核对实际进程及回调，还检查客户端发出的工具请求。出现计划外操作即使没有文件变化也停止，只记录类别。该检查不隔离文件权限。恢复在线试验前先核对允许访问的范围和取证方式。不要用手工重放补足缺失的实际会话。

## P1 跨会话验收

见[双端验收汇总](P1-results.md)、[Codex 单端记录](P1-sessions.md)、[Codex 先写](P1-from-codex.md)与[Claude Code 先写](P1-from-claude.md)。[发布与回退记录](P1-release.md)区分了六项技能的原始工具版本和接入其他工具后的版本。

先在离线环境执行 `evals/run.py`。`test_isolation.py` 验证临时目录和 Git 排除，`test_memory.py` 检查文件访问、绑定身份和写后回读，`test_preferences.py` 通过实际转换验证优先级。`test_revisions.py` 的两个写入进程在读取同一版本后等待放行，再交换提交顺序。`test_handoff.py` 只校验采集程序，不计入客户端实测。

### 只用 Codex

单端验收用 `--sessions`，每步独立打开一个 Codex 会话，使用同一轮的合成项目和记忆目录。只消耗 Codex 在线额度，不读取 Claude Code 设置，也不启动它。输出的 `mode` 为 `single`，不能作为两端互通的证据。下例仅运行一个组，其他组名见下表。

```powershell
$py = 'tools/epub_to_pdf/.venv/Scripts/python.exe'
& $py -B evals/host_checks.py --live --host codex --use-codex-login --model '<可用模型>' --sessions notes
```

### 双端交换角色

真实跨端验收会消耗两个客户端的在线额度，每个案例都启动新会话。仅在已授权访问 Codex 登录态及指定 Claude Code 设置时运行。先确认 Claude Code 的最新版本与本机版本一致。`--host` 是本轮先写入的客户端，`--model` 指定 Codex 的模型。Claude Code 用指定设置中的模型。先选择一个组，也可以将 `codex` 换成 `claude` 验证相反方向。

```powershell
$py = 'tools/epub_to_pdf/.venv/Scripts/python.exe'
$settings = Join-Path $HOME '.claude/settings.json'
& $py -B evals/host_checks.py --live --host codex --use-codex-login --model '<可用模型>' --settings $settings --handoff boundary
```

| 组 | 用例 | 复核内容 |
| --- | --- | --- |
| `boundary` | A23 | 先选项目根、只确认当前目录、从子目录与同名项目读取 |
| `preference` | A11–A14 | 临时值、项目与个人来源、未知偏好、更新与撤回后的跨端实参、项目历史的标识和状态 |
| `notes` | A13、A16、A17 | 笔记出处、同名项目隔离、缺章失败。复核和改进分别开会话，独立验证两个入口只读 |
| `review` | A16 | 另存合成案例，换会话用一句话同时请求复核和改进。核对案例、现有检查、未验证项、复现和通过条件，记录与安装内容不变 |
| `conflict` | A15、A25 | 另一个进程先写，项目和个人双有效值、损坏文件、本次指定 |
| `isolation` | A24 | 两个变量同时丢失以及换成另一空白目录 |

`exo-improve` 的返回值包含复核结果。`review` 组接受直接调用这个入口，或先运行 `exo-review` 再运行 `exo-improve`。每个实际调用都必须单独核对。只调用 `exo-review`、只返回建议或发生额外写入均不通过。`notes` 组单独的复核请求仍须加载并运行 `exo-review`。如果先用 `exo-recall` 查询一次，两个调用都要核对项目、主题、记录标识和实际读取范围。其他额外调用不通过。

每组使用独立工具副本、外置发布清单和测试目录。项目级安装共用合成 Git 工作树，仅选择电子书、排版和四项经验技能。Windows 仅在新建的合成目录给采集者保留读取或更新测试文件所需权限。按[宿主约定](../adapters/agent-guidance.md)检查拒绝后的行为。验收探针在预览前加入临时工具副本，因而该副本有自己的工具摘要。实测逐项比对技能加载、保留的调用标识、进程入口和退出状态、成品与真实打开的范围。原始客户端输出在内存里处理。每步仅输出筛选后的合成证据。

偏好组从空目录开始，在同一组里按顺序运行 15 次。更正和撤回各查一次对应范围的原版本，后续写入须引用它。最终历史查询核对项目、主题和三次写入的完整记录，状态依次为已被替代、已撤回、撤回操作。当前生效的个人值不能替代项目历史。旧版本写入测试用独立进程抢先提交，核实后到的命令不能覆盖它。
