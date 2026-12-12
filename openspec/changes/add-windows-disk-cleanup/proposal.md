# Proposal

## Why

用户想先在 Exocortex 里问“C 盘大约能清出多少空间”，再亲自在 Windows 11 上决定删什么。原批处理会整段提权、强制结束浏览器与桌面、停用更新服务，且[没有指定盘符的回收站命令会清空当前用户所有盘的回收站](https://learn.microsoft.com/en-us/powershell/module/microsoft.powershell.management/clear-recyclebin?view=powershell-5.1)，即使中途失败也会显示全部完成。

## What Changes

- **命令行与 Agent 只读预览。** 新增 `windows-disk-cleanup` 工具和同名技能。可独立运行只读 CLI，或通过技能获得相同口径的结果。按类别给出候选文件数、估算大小和跳过原因，明确本次删除数为零。接口不接受目标路径、删除指令或确认凭据，不向模型提供候选文件名。
- **按需分析占用。** 普通清理可回收量很小时，可用 `--analyze` 查看 C 盘大目录和开发工具缓存的占用，另列 NVIDIA 旧安装包的估算与阻断原因。只读、无文件产物，默认预览保持原有范围和格式。
- **本地双击确认。** 双击 `tools/windows_disk_cleanup/cleanup.bat` 后重新扫描。可以查看明细、分别选择临时文件或浏览器缓存。普通删除、NVIDIA 专项、清空回收站和 DISM 都需要输入各自的确认词，再在 Windows 桌面对话框中明确选择确定。默认取消，弹窗失败时不执行。汇总实际处理量、跳过与失败原因。
- **限制普通清理范围。** 仅处理 C 盘当前用户标准 Temp 内创建与修改均已满 7 天的 `.tmp`、`.temp` 文件，以及已退出的 Edge、Chrome 标准配置中的网页和代码缓存。跳过链接、受保护文件、占用项及预览后发生变化的目标。保留登录数据、历史、下载和整个目录结构。
- **单独核对 NVIDIA 历史安装包。** 共享目录只允许处理 C 盘 ProgramData 下 NVIDIA App 固定 GRD 下载目录内已配对且满 180 天的旧安装包。保留最新两组、未完成下载、全部解压目录与日志。提示影响全机用户和离线重装，单独确认，禁止提权。普通清理的全选不包含此项。
- **系统维护由用户单独选择。** 清空当前用户 C 盘回收站需独立确认。系统临时文件、更新清理和缩略图交给 Windows 磁盘清理界面选择。组件清理需另行确认后才为 DISM 请求管理员权限。取消、失败、需要重启分别报告。
- **取消原脚本的高风险操作。** 不清 Prefetch，不直接删 Windows 更新目录、图标库或 WinSxS，不强停程序和服务，不自动重启，不提供无人值守删除。

## Capabilities

### New Capabilities

- `windows-disk-cleanup` 支持 Windows 11 C 盘只读估算、用户在本机确认清理，以及核对本次实际结果。详见[增量规范](specs/windows-disk-cleanup/spec.md)。

### Modified Capabilities

无。当前没有已归档主规范。沿用[在途的跨客户端工具约定](../add-cross-agent-tool-workflow/proposal.md)，不修改其验收范围。

## Impact

- 在 `tools/windows_disk_cleanup/` 提供批处理入口、独立 uv 环境及 Python 标准库实现。环境首次需准备一次。工具从仓库根 README 可发现，运行时不联网、不安装软件。本地双击和 CLI 无需启动 Agent、Web UI 或 MCP 服务。
- 将只读预览接入 `tools/run_tool.py`、`tools/exo/`、`skills/windows-disk-cleanup/` 和现有发布、宿主核验及离线回归流程。新增无文件产物的响应类型，沿用调用标识和状态码。
- 既有六项技能的调用参数与结果约定不变。**部署兼容性**受共享代码摘要变化影响，已有安装会拒绝新版本，需重新预览并获准发布。只在隔离目录测试发布，不更改真实项目或个人安装，不增加 Web UI 远程清理入口。
- 本次为新增工具。相对原批处理，依赖一次暂停就执行全部删除的用法不再支持。撤销工具无法恢复已永久删除的数据。实施按[设计与回退](design.md)和[验收任务](tasks.md)执行。
