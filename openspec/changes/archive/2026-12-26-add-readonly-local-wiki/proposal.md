# Proposal

## Why

[add-scoped-wiki-lookup](../2026-12-26-add-scoped-wiki-lookup/proposal.md) 已完成断网合成库和临时 Codex 实验室的全部验收（7/7），但当前 `exo-wiki` 仍硬编码 `synthetic: true`、`%TEMP%` 临时目录布局、禁止 `EXOCORTEX_MEMORY_DIR` 共存、标题禁止 `/`、正文路径正则会误拒含技术路径或反斜杠的真实文档，且缺少面向真实本地 Markdown Wiki 的离线快照构建与宿主授权 CLI。需要补齐真实本地 Wiki 的离线冻结、真实模式授权与独立 `CODEX_HOME` 接入能力，为 `~/wiki-sd-wan` 的小范围逐页只读试点做好工程与安全边界准备。

## What Changes

- **新增离线只读快照构建能力**：在 `tools/exo/wiki_snapshot.py`、`tools/exo/wiki_runtime.py` 与 `tools/exo/wiki_guest.py` 中新增生产级 `build` 模式。按用户显式提供的相对路径白名单只读读取本地 Markdown，拒绝符号链接、Windows 联接、硬链接、越界路径、非 `.md` 文件与 `raw/` 等非发布目录，执行离线敏感信息与路径预检，在断网隔离命名空间内使用固定哈希的 GBrain 0.60.887.0 生成单源冻结 PGlite 快照归档、SHA-256 及逐页 `body_sha256`。
- **扩展 `exo-wiki` 真实模式与 Codex 独占绑定**：在 `tools/exo/wiki.py` 与 `adapters/publish.py` 中保留全部既有合成模式（`synthetic: true`）行为不变；新增 `synthetic: false` 清单与逐页 `body_sha256` 校验（真实模式下以离线预检 + 双端正文哈希替代正文路径正则），支持技术标题中的 `/`（仍拒绝反斜杠与路径前缀），支持真实 Codex 独占技能目录（`<CODEX_HOME>/skills`、`<home>/.codex/skills` 或 `<project>/.codex/skills`，继续禁止共享 `.agents/skills`），允许真实模式下与不重叠的 `EXOCORTEX_MEMORY_DIR` 共存（禁止隐式联动，并拒绝 `EXOCORTEX_TEST_MODE`）。
- **新增本机宿主操作 CLI**：新增无第三方依赖的 `adapters/wiki_ctl.py`，覆盖白名单离线预检、冻结快照构建、独立 `CODEX_HOME` 会话初始化（明确配置关闭 Codex 内置记忆，避免 Wiki 正文写入客户端长期记忆）、逐次签发 `--query` / `--select` 授权、状态核对与撤销后会话清理。
- **更新技能、指导文档与 Windows 稳定性修复**：更新 `skills/exo-wiki/SKILL.md`、`adapters/agent-guidance.md`、`adapters/README.md`、`.gitignore` 并新增 `adapters/wiki.md` 接入与回退手册；同时在 `adapters/publish.py:_swap()` 中为 Windows 目录重命名增加仅限 `WinError 5/32` 的有界短重试，消除既有启动测试偶发重命名拒绝。
- **保持真实数据逐项确认边界**：真实 `~/wiki-sd-wan` 的具体白名单页面列表、接收端模型/独立 `CODEX_HOME` 配置与最终发布均须用户另行确认，不在代码实施阶段自动读取或发布真实公司 Wiki 页面。

## Capabilities

### New Capabilities

- `readonly-local-wiki`: 从用户显式白名单离线冻结本地 Markdown Wiki 单源快照，并通过独立 Codex 独占目录与逐次宿主授权只读查询真实页面。

### Modified Capabilities

无。主规范目录 `openspec/specs/` 当前为空；本变更沿用并完全兼容在途的 [scoped-wiki-lookup](../2026-12-26-add-scoped-wiki-lookup/specs/scoped-wiki-lookup/spec.md) 合成验收要求与既有本地笔记、工具及发布规范。

## Impact

- **受影响文件与接口**：`tools/exo/wiki.py`、`tools/exo/wiki_runtime.py`、`tools/exo/wiki_guest.py`、新增 `tools/exo/wiki_snapshot.py`、`adapters/publish.py`、新增 `adapters/wiki_ctl.py`、`skills/exo-wiki/SKILL.md`、`adapters/agent-guidance.md`、`adapters/README.md`、新增 `adapters/wiki.md`、`.gitignore` 及 `evals/test_wiki_*.py`。
- **兼容性与版本影响**：无破坏性变更。既有合成模式（`synthetic: true`）、全部现有工具和本地笔记命令保持原行为与测试全绿。因新增/修改 `tools/exo/` 下模块，共享 `tools/exo/` 的技能包 `tool_version` 会随之更新；经只读核查，当前本机个人目录未安装任何 Exocortex 技能，如已有其他位置安装则在升级前按既定流程重新预览发布。
- **明确范围外**：不修改日常 `~/.gbrain` 数据库或向量配置，不向 `~/wiki-sd-wan` 写入任何文件，不自动安装到日常 `~/.codex/skills` 或 `.agents/skills`，不接入 Claude Code/DSH，不触发 `exo-recall` 自动扩查，不上传 GitHub，不改动 Web UI。
