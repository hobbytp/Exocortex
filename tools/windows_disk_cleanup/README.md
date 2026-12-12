# Windows 11 C 盘清理

用当前用户的普通权限运行。终端命令和 Exocortex 技能提供只读预览与占用分析。只有你在双击入口明确确认后，工具才会尝试永久删除。请先保存工作。

| 你想了解什么 | 双击 [cleanup.bat](cleanup.bat) 后 | 命令行 |
| --- | --- | --- |
| 临时文件、Edge 和 Chrome 缓存有多大 | 启动时自动预览，`L` 看明细 | `preview.py` |
| C 盘主要目录和开发工具占多少空间 | `I` 只读分析，完成后回到普通预览 | `preview.py --analyze` |
| 有哪些 NVIDIA 旧驱动安装包 | 主菜单 `N` 独立扫描，不需要先分析大目录 | `preview.py --analyze` 只给汇总 |

## 首次准备

需要 Windows 11、64 位 Python 3.11 和 uv。工具仅用 Python 标准库。在仓库根目录运行一次即可。

```powershell
uv sync --directory tools/windows_disk_cleanup --python 3.11 --locked
```

已安装对应解释器时可附加 `--offline --no-python-downloads`。运行时使用本工具的 `.venv`，无需激活环境或启动其他服务。移动仓库后请在新位置重新准备环境。

## 快速预览普通清理

在仓库根目录运行。

```powershell
tools/windows_disk_cleanup/.venv/Scripts/python.exe -IB -X utf8 tools/windows_disk_cleanup/preview.py
```

| 类别 | 会统计哪些文件 |
| --- | --- |
| 临时文件 | 当前用户标准 `AppData\Local\Temp` 中创建和最后修改均满 168 小时的 `.tmp`、`.temp` 文件 |
| Edge 和 Chrome | 浏览器已退出时，标准用户数据目录中 `Default` 和 `Profile 数字` 配置下的 `Cache\Cache_Data` 与 `Code Cache` 文件 |

只统计 C 盘，不读取文件内容。文件逻辑大小与实际能释放的空间可能不同。更新清理、系统临时文件和回收站未计入。浏览器可能在后台运行，工具会跳过并说明。请自行保存工作、完全退出相应浏览器后再预览。

预览退出码 `0` 表示指定范围扫描完成，`3` 表示部分范围未覆盖或专项受限，`1` 表示失败。没有候选也可能是完整的扫描结果。普通清理跳过联接、链接、多硬链接、只读、系统和离线文件。若沙箱账户、用户配置和本地应用数据目录不一致，或目录重定向到其他位置，工具会停止或跳过相关范围。请在本机普通账户的终端操作，无需提升权限。

## 分析 C 盘主要目录

普通预览估算很小、C 盘却接近满载时，可另选只读分析。文件较多时可能需要数分钟。可用 Ctrl+C 中止。

```powershell
tools/windows_disk_cleanup/.venv/Scripts/python.exe -IB -X utf8 tools/windows_disk_cleanup/preview.py --analyze
```

| 读数 | 如何理解 |
| --- | --- |
| C 盘容量和可用空间 | Windows 在扫描结束时返回的读数，会随其他程序读写变化 |
| 分类占用 | 统计 Windows、Program Files（含 x86）、ProgramData 和当前用户目录中文件的分配字节。同一卷的相同文件标识只计入首次遇到的分类。目录项、其他用户配置、其他根目录、离线项、联接及无法核实的内容不计入，合计无法覆盖整个分区 |
| NVIDIA 旧安装包 | 另按逻辑大小估算。与 GRD 下载和解压目录的占用有重叠，不能相加。未尝试取得删除权限，实际处理量可能更少 |

分析单列 uv、pip、Playwright、VS Code 和 Cursor 扩展安装缓存、VS Code 已安装扩展、Electron 构建缓存以及 NVIDIA 下载与历史日志。**占用不代表可释放空间。** 已安装扩展、浏览器运行时和缓存可能仍被项目使用。工具不会清理这些开发目录。扫描只看元数据，不输出个人路径或文件名，不生成清单。

## 双击清理

1. 在资源管理器里双击本目录的 [cleanup.bat](cleanup.bat)，请勿选择“以管理员身份运行”。批处理须和工具目录、独立环境配套使用。
2. 每次启动都重新扫描。输入 `L` 在本机查看候选明细，`N` 翻页。关闭浏览器后输入 `R` 重新扫描。直接回车退出。
3. 选择 `1` 临时文件、`2` Edge 或 `3` Chrome。选 `A` 只包含这三类中本轮列出的文件，**不含 NVIDIA 专项、回收站或系统维护**。
4. 核对类别、数量和大小。输入大写 `CLEAN`，在 Windows 桌面弹窗中再次核对，选择“确定”后才会尝试永久删除。文件不会进入回收站。一次只执行一项操作，想尝试另一项时请重新启动。

**弹窗默认选择“取消”。** 输入其他文字、关闭弹窗或按 Esc 都会取消。无法显示或核实弹窗时停止，不退回仅凭文字确认的方式。操作结束后窗口保留结果，按任意键关闭。若启动失败，请留意错误和退出码。

本地入口拒绝传参和重定向确认。部分伪终端也能通过控制台检查，因此普通删除、NVIDIA 专项、清空回收站和组件维护都需要独立的桌面确认。只确认自己刚刚发起且范围一致的请求。桌面弹窗无法防止有权操控桌面或修改本地代码的其他程序。程序不自动关闭应用，不读取之前的预览记录。

确认后只尝试处理这份清单。工具会重新核对用户目录、文件路径、身份、链接数、属性、大小及时间。单个文件不再符合条件时跳过该文件，浏览器重新启动时跳过该浏览器的剩余缓存。删除过程中请勿重新启动浏览器。所有目录均保留。遇到部分失败会按类别列出原因并返回非零状态。清理无法整体撤销。

扫描和删除后核验均支持 Windows 扩展长度路径，无需改注册表。文件仍在等待删除或路径无法核实时，不计入已删除数量和逻辑大小。结果分开显示已删除文件的逻辑大小与 C 盘可用空间的变化。后者也包含其他程序的读写影响，可能为负数。

## NVIDIA 共享安装包

主菜单选 `N` 重新扫描 **全机用户共享** 的 NVIDIA App 历史驱动下载。请等下载和安装结束，确认其他用户也不需要这些离线安装包。检测到 NVIDIA 应用、覆盖层、相关更新程序或 `setup.exe`，或无法判断进程状态时，工具只给出估算并停止。请在自己的应用中处理未完成的工作，勿强杀进程或停服务。

1. 固定下载根为 `C:\ProgramData\NVIDIA Corporation\NVIDIA app\UpdateFramework\ota-artifacts\grd`。只识别 32 位十六进制子目录中单独存放、非空且命名符合规则的驱动安装包。跳过带[临时或稀疏属性](https://learn.microsoft.com/en-us/windows/win32/fileio/file-attribute-constants)的文件。同标识的 `post-processing\<标识>\Display.Driver\DisplayDriver.nvi` 必须是非空、可核验的普通文件。配对只看元数据，不运行安装包，不校验数字签名，也不能证明当前驱动或其他用户已不再需要它。
2. 同时保留最高的两个版本和最近下载的两个版本，含同版本副本。两组列表可能重叠。其余安装包须创建与修改均满 180 天。未配对、有附属文件、受保护或无法核验的对象均保留。
3. 核对本轮明细、数量及大小。仅在确定要永久删除时，输入大写 `NVIDIA`，再在默认取消的桌面弹窗中确定。不会进回收站。日后离线重装这些版本可能需要重新下载。
4. 每个文件处理前复核配对、最新保留范围、身份、进程与占用状态。权限不足时跳过，不会提权。**所有目录、解压内容、未完成下载和日志均保留**。一轮处理只限这份本地确认清单。已执行的操作不可撤销。

## 其他单独操作

| 选择 | 确认方式 | 实际影响 |
| --- | --- | --- |
| `B` 回收站 | `EMPTY C`，再确认桌面弹窗 | 永久清空当前用户在操作当时的整个 C 盘回收站，包含刚放入的文件。先在资源管理器中检查，其他盘不在范围内。确认后若复查已空，不发出清空请求 |
| `S` 系统文件 | `OPEN` | 打开 [Windows 磁盘清理](https://learn.microsoft.com/zh-cn/windows-server/administration/windows-commands/cleanmgr) 的 C 盘选择界面。按需选择“清理系统文件”，逐项核对可用的更新清理、临时文件、缩略图等选项。打开窗口不代表完成清理 |
| `D` 组件维护 | `DISM`，确认桌面弹窗，再确认系统授权 | 只为位于 C 盘的 Windows 调用 [DISM 组件清理](https://learn.microsoft.com/zh-cn/windows-hardware/manufacture/desktop/clean-up-the-winsxs-folder?view=windows-11)，立即处理已被取代的组件，不等待常规保留期。可能耗时较长 |

若近期还在排查更新问题，可以先不做组件维护。程序不会直接删除 Prefetch、更新目录、图标库或 WinSxS，不停服务，不使用 `/ResetBase`，不自动重启。DISM 返回 `3010` 时会提醒你手动重启。遇到错误时检查屏幕上的退出码或系统日志，无法确认的操作请先核实再决定是否重试。

## 通过 Exocortex 开发入口查看

在仓库根目录执行下列 PowerShell。该命令只读，不能追加路径、批准值、执行或提权开关。

```powershell
$env:EXOCORTEX_HOME = (Get-Location).Path
$python = 'tools/windows_disk_cleanup/.venv/Scripts/python.exe'
$runId = (New-Guid).ToString()
& $python -IB -X utf8 tools/run_tool.py windows-disk-cleanup --run-id $runId
$actualExit = $LASTEXITCODE
```

如需占用分析，在同一 PowerShell 会话另用一个新标识。

```powershell
$runId = (New-Guid).ToString()
& $python -IB -X utf8 tools/run_tool.py windows-disk-cleanup --run-id $runId --analyze
$actualExit = $LASTEXITCODE
```

核对这次的 `run_id`、真实退出码和单个 JSON 对象。成功或受限时，`checks.read_only` 为真，`checks.deleted` 为 0。`effective_args.action` 应与请求一致。`preview` 的 `checks.categories` 按 `temp`、`edge`、`chrome` 列出文件数量、逻辑字节数和跳过原因。`analyze` 按分类给出 `allocated_bytes`，`checks.nvidia` 单列旧安装包估算，`blocked` 非空表示专项暂不可执行。失败时查看 `checks.stage` 和 `reason`。所有状态的 `output` 都为空。开发入口没有安装证据，不能用来证明某个宿主已加载技能。

使用 Agent 前按[发布手册](../../adapters/README.md#windows-11-c-盘只读预览)预览、核对并部署 `windows-disk-cleanup`。本地双击和只读命令不依赖技能发布。[验收记录](../../evals/windows-disk-cleanup.md)列出了隔离测试的范围和限制。
