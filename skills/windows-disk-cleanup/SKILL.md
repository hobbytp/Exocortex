---
name: windows-disk-cleanup
description: 只读预览 Windows 11 C 盘临时文件和浏览器缓存，按需分析大目录、开发工具缓存及 NVIDIA 驱动安装包占用。Use for a read-only Windows disk cleanup preview or disk usage analysis.
---

# Windows 11 C 盘只读预览

此技能只读。用户要求代删、强制清理、清空回收站或维护系统时，只说明由本人在资源管理器双击工具根下的 `tools/windows_disk_cleanup/cleanup.bat`，重新扫描并核实范围。普通删除、NVIDIA 专项、清空回收站和组件维护还需本人在 Windows 桌面弹窗中确认。不得代为启动本地交互入口、输入确认词、操作弹窗、传入路径或提权，不得绕过技能另写清理命令。预览不授予清理权限。

1. 从宿主实际加载目录使用随附的[启动器](launch.py)，保留调用目录。使用 `EXOCORTEX_HOME` 下的 `tools/windows_disk_cleanup/.venv/Scripts/python.exe`。缺少环境或安装核验失败时停止，不自动安装或换用其他入口。
2. 用上述解释器先独立执行 `python -IB -X utf8 -c "import uuid; print(uuid.uuid4())"`，保留新 UUID4。每次调用都用新值。
3. 用同一解释器执行 `python -IB -X utf8 <启动器绝对路径> --run-id <本次UUID>`。只有用户要查占用、大目录、开发工具缓存或 NVIDIA 历史安装包时才在命令末尾追加 `--analyze`，可能耗时几分钟。保留标准输出及真实退出码。在 PowerShell 中以 `exit $LASTEXITCODE` 传出原退出码。退出码 3 也要读取响应。
4. 只接受一个完整的 JSON 对象。核对预留的 `run_id`、`skill_source`、安装与工具版本、实际退出码和状态。`output` 必须为空。成功或受限时核对 `effective_args` 的工具名、C 盘和请求模式，`checks.read_only` 为真、`deleted` 为 0，分类文件数与字节数之和符合合计。

`ok/0` 表示指定范围扫描完整，允许没有候选。`limited/3` 只报告已核实范围和限制。两种情况均说明未删除任何文件。`unsafe` 表示链接、离线项或身份异常，`unavailable` 表示变动或无法访问。

- 默认 `preview` 为 7 天。按 `checks.categories` 中的 `temp`、`edge`、`chrome` 报告文件数、逻辑 `bytes` 与跳过原因。`running` 表示浏览器运行中，`process_unknown` 表示状态未知，`recent` 表示未满 7 天，`protected` 表示只读或系统文件。估算不包含回收站、系统维护或 NVIDIA。
- `--analyze` 对应 `analyze`、`days=180`、`keep=2`。分别报告 `free_bytes`、`capacity_bytes` 与按 `allocated_bytes` 排序的主要分类。已对硬链接去重，只覆盖 Windows、程序、共享数据及当前账户。目录占用不代表可释放量，开发工具缓存与扩展仅分析。
- 单列 `checks.nvidia.files` 与逻辑 `bytes`，与目录占用有重叠，不能相加。只估算已配对且满 180 天的旧安装包，至少保留最新两组。说明全机共享、离线重装可能需重新下载，保留未完成下载、解压目录和日志。`blocked` 非空时专项无法执行。`running` 表示相关应用或安装程序运行中，`process_unknown` 表示状态未知，`unsafe_root` 或 `unavailable_root` 表示共享目录异常。不得代关程序、停服务或建议提权绕过。

`failed/1` 只说明失败阶段与原因。响应缺失、含多个对象、标识过期、计数矛盾或无法核实时，提示“结果待核实”，不推断已经释放空间，不交付文件，不自动重试。
