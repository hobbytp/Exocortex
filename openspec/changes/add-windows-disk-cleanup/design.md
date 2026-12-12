# Design

## Context

[提案](proposal.md)对应的批处理来自用户消息，仓库没有同名工具。当前 `tools/run_tool.py` 的文件类命令要求输入和输出路径。经验类命令已有返回结构化数据、`output=null` 的先例。安装启动器按 `tools/exo/release.py` 的技能映射寻找独立环境，复核安装摘要和工具摘要。现有 Claude 调用后检查对受限结果使用了照片排版措辞。

用户已选定权限边界。Agent 只预览，实际清理由本人在本地双击确认。下文对照[行为规范](specs/windows-disk-cleanup/spec.md)说明实现和验证方式。

## Goals / Non-Goals

- 扫描规则只有一份。用户可离线使用双击入口或命令行，技能仅复用只读能力。只读调用链无需导入本地执行模块。
- 仅支持当前 Windows 11 账户在本机 C 盘的明确范围。不能证明范围、文件身份或授权时保留文件。
- 不引入常驻服务、远程维护、清理计划、清理历史、永久提权或自定义路径。技能约束仅覆盖本工具公开的调用方式，不能限制拥有独立系统权限的其他程序。

## Decisions

### 1. 按使用方式划分入口

| 形式 | 用户如何使用 | 权限与维护成本 | 本期选择 |
| --- | --- | --- | --- |
| 独立脚本 | 资源管理器双击，先看后选 | 适合本地确认，单独使用无法给工具箱稳定的结构化预览 | 保留为唯一本地操作入口 |
| CLI + Skill | 在终端查看，或直接问 Agent | 复用现有发布、标识、状态和核验流程，无需新增服务 | 用于只读预览 |
| MCP + Skill | 由支持 MCP 的客户端发现和调用 | 需额外维护服务进程、客户端配置与身份边界，当前没有独立的协议消费者 | 暂缓。以后只需适配只读结果，无需暴露执行能力 |

`tools/windows_disk_cleanup/` 使用 64 位 Python 3.11 和标准库，通过 uv 准备一次独立环境。采用项目已有的 Python 和 Windows 原生接口，避免让批处理解析文件名、拼接提权命令或变更 PowerShell 执行策略。代价是双击时需要已准备好的工具目录，单独复制 BAT 不可用。

| 调用方 | 入口 | 允许的行为 |
| --- | --- | --- |
| 终端用户 | 工具环境中的 `python -IB -X utf8 preview.py` | 输出中文只读汇总，拒绝其他参数 |
| 工具箱与已发布技能 | `tools/run_tool.py windows-disk-cleanup --run-id <UUID4>` | 只读扫描，返回单个 UTF-8 JSON 对象 |
| 本机用户 | `cleanup.bat` 定位自身目录和固定解释器，进入独立交互模块 | 重新扫描，按本轮选择和独立确认执行，不接收预填参数 |

两条预览路径只依赖扫描器及其汇总函数。交互模块依赖扫描器和 Windows 操作模块。技能不启动 BAT、不自行模拟用户按键，也不提供能切换到执行模式的选项。禁用 Python 字节码缓存和用户导入路径。缺少环境时给出本地准备方法，不自动下载安装或从当前目录查找同名脚本。

### 2. 把候选范围固定在用户已知目录

通过 Windows [已知文件夹接口](https://learn.microsoft.com/en-us/windows/win32/api/shlobj_core/nf-shlobj_core-shgetknownfolderpath)取得当前用户配置和本地应用数据目录，核对 C 盘、标准相对位置及各级目录。拒绝 UNC、其他卷和重解析点。环境变量 `TEMP`、`TMP`、`LOCALAPPDATA` 不提供删除根。仅枚举下列子树，按层检查后才进入下一层。

| 类别 | 相对本地应用数据目录的位置 | 资格 |
| --- | --- | --- |
| 临时文件 | `Temp` | 后缀为 `.tmp` 或 `.temp`，创建与最后写入均早于或等于本轮 UTC 时间减 168 小时 |
| Edge | `Microsoft\Edge\User Data` | 无 `msedge.exe` 进程，配置及缓存路径符合 W2 |
| Chrome | `Google\Chrome\User Data` | 无 `chrome.exe` 进程，配置及缓存路径符合 W2 |

只检查元数据。跳过目录链接、只读、系统、离线和多硬链接文件。目录不存在视为可确认的空范围。访问受阻、发现不可信目录、浏览器运行或无法核实进程时标出受影响的类别。缺少有效的用户根或平台不支持时失败。任何生产入口都不接受测试目录或伪造进程状态。

### 3. 只处理本次确认的对象

本地清单仅在进程内保留。显示分类、文件数量和逻辑字节数，提供明细查看，默认退出。选定范围后再次列出影响并要求明确输入确认词。检查本机交互控制台，重定向、空输入和中断均不能授权。普通清理不携带管理员权限运行。

Windows 伪终端也能通过控制台检查。为防止仅凭终端输入执行不可逆操作，普通删除、清空回收站和 DISM 在确认词匹配后还要调用 [MessageBoxW](https://learn.microsoft.com/zh-cn/windows/win32/api/winuser/nf-winuser-messageboxw)。弹窗重复本轮范围和影响，默认焦点在取消，只有明确选择确定才继续。取消或关闭时退出，无法显示或返回值异常时报错并停止，不回退到纯终端确认。DISM 的 UAC 仍在桌面确认之后。只读预览和打开系统清理选择界面不增加弹窗。此措施不能阻止有权控制桌面或修改代码的其他程序。

执行前重新检查浏览器进程和候选资格，不重新扩充清单。对候选使用不跟随末级重解析点的 Windows 文件句柄，拒绝与已有读写冲突的打开方式。按句柄核对[最终路径](https://learn.microsoft.com/en-us/windows/win32/api/fileapi/nf-fileapi-getfinalpathnamebyhandlew)、卷及文件标识、链接数、属性、大小和时间，确认与本次预览一致后在[同一句柄上请求删除](https://learn.microsoft.com/en-us/windows/win32/api/fileapi/nf-fileapi-setfileinformationbyhandle)。关闭并核实结果。失败时不降级为路径递归删除。逐类汇总成功、跳过与错误，单列可测的 C 盘可用空间前后差值。

### 4. 单独处理回收站和系统维护

- **回收站**　向用户说明将永久清空操作时的全部 C 盘回收站内容。仅在独立确认后调用 [SHEmptyRecycleBinW](https://learn.microsoft.com/zh-cn/windows/win32/api/shellapi/nf-shellapi-shemptyrecyclebinw)，根参数固定为 `C:\`。查询结果、取消和失败分开处理，绝不退回空盘符。
- **系统文件**　按用户选择从系统目录启动 [cleanmgr.exe /d C](https://learn.microsoft.com/zh-cn/windows-server/administration/windows-commands/cleanmgr)。用户在系统界面核对实际可选项，提示留意回收站及个人文件。只报告能否打开，禁用自动执行配置。
- **组件维护**　验证本机 Windows 和系统目录位于 C 盘。明确提示 [DISM 会跳过旧组件的常规等待期](https://learn.microsoft.com/zh-cn/windows-hardware/manufacture/desktop/clean-up-the-winsxs-folder?view=windows-11)。独立确认后只对系统目录下的 `Dism.exe /Online /Cleanup-Image /StartComponentCleanup /NoRestart` 请求 UAC，使用固定工作目录与参数，不提权运行脚本。等待进程并读取退出码，区分 0、[3010 需重启](https://learn.microsoft.com/en-us/windows/win32/debug/system-error-codes--1700-3999-)、其他错误及 UAC 取消。无法核实时不报成功。

### 5. 只读预览采用无文件结果

在通用文件参数解析前单独分派预览，沿用 `EXOCORTEX_HOME`、对应环境、调用前生成的 UUID4、安装前后复核与 `0/3/1` 约定。在 `tools/exo/protocol.py` 按工具名核对这一类响应，不放松 PDF 和图片的产物检查。

- `effective_args` 记录工具、只读操作、C 盘和 7 天时限。`output` 固定为空，`applied_records` 为空数组。
- `checks` 记录只读标志、零删除数、固定三类计数、逻辑字节数、原因代码和合计。只允许约定字段及脱敏原因。校验非负整数、逐类求和、状态与限制的一致性。异常响应交给现有核验失败路径。
- `ok/0` 表示扫描完整，允许零候选。`limited/3` 给出已覆盖的部分与限制。`failed/1` 给出阶段与原因。Claude 回调及技能文案区分估算和交付文件，不能把扫描完成说成清理完成。

## Risks / Trade-offs

- **旧临时文件仍可能有用** → 采用后缀和双时间条件，用户可以看明细并取消。跳过不能证明安全的目标会减少可清理量。
- **确认后文件或应用状态变化** → 缩短核对与操作的间隔，按句柄复核，遇到冲突停止处理受影响项。浏览器可能随时启动，不能保证整个批次原子执行。
- **估算存在偏差** → 压缩、稀疏文件、后台写入和权限差异都会影响结果。标明执行账户范围，Agent 结果不传给本地执行器。
- **真实系统维护不可逆** → 自动化验收使用临时文件、合成进程状态和系统调用替身。真实回收站、DISM、UAC 与宿主实测单列，未验证不能标记通过。

## Migration Plan

1. 添加工具环境、共享技能源、工具箱登记和说明。在隔离目录运行预览、模拟发布、核验和撤销，保留原有工具回归。真实安装不随本变更自动更新。
2. `run_tool.py` 和 `tools/exo/` 参与所有技能的版本摘要。按[发布与撤销手册](../../../adapters/README.md)重新预览受影响安装，仅在单独获准后发布。技能未安装时，本地 CLI 和双击入口仍独立可用。
3. 回退时先按原发布清单核对及撤销获准的安装，再恢复配套工具和共享代码版本，复核原技能。保留手改和冲突现场。没有数据库迁移。程序回退无法恢复已删文件或被清理的旧组件。
