# Proposal

## Why

维护者要在改版前保存自己选定的 Wiki 页面和配图，并能在原库不可用时取回旧版。现有[只读快照](../../specs/readonly-local-wiki/spec.md)供检索使用，无法据此证明源文件、中文目录、相对链接和图片能按原样恢复。

## What Changes

- 依照[已归档的后续计划](../archive/2026-12-26-add-scoped-wiki-lookup/design.md#后续开发计划)，为单个本地 Wiki 提供保存与恢复两个操作，默认都只预览。维护者逐项选择 Markdown 和本地 PNG、JPEG，核对变更、引用和风险。预览不初始化仓库。
- 经维护者另行确认后，将选定文件以原始字节保存到专用本地 Git 库。旧路径只有明确列为“移出本版”才可从新版本省略，旧版与源文件全部保留。禁止跨库混用、隐式删除和更改原库的 Git 状态。
- 原库不可用时，可从完整本地版本库选择旧版恢复。核对通过后，交付到另选的空目录下以完整提交号命名的新子目录。逐文件比对路径、字节和相对引用，报告缺失、损坏或无法核实的项目。先用合成库完整演练。
- 本次只立项。提案获批、接触真实资料、写入本地版本和执行恢复是不同的授权。P1 不接入 GitHub、不推送或同步、不更新源 Wiki、不调用模型或重建 GBrain 索引。同盘历史无法应对整盘损毁。

## Capabilities

### New Capabilities

- `local-wiki-versioning` 覆盖[单库预览、本地版本保存和可验证恢复](specs/local-wiki-versioning/spec.md)。

### Modified Capabilities

## Impact

拟新增维护者手动运行的宿主命令、操作说明和离线测试，依赖本机 Git 与现有隔离 Python 环境。首期面向 Windows 本地盘和本机 Ubuntu 原生只读输入。版本库及恢复目录使用独立的本地盘路径。

沿用现有路径、白名单和敏感内容检查。图片仅进入获准的本地版本，不放宽查询白名单。保持 `readonly-local-wiki` 和 `scoped-wiki-lookup` 的接口及验收条件不变，不注册客户端技能，无破坏性变更或历史数据迁移。
