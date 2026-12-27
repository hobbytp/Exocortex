# Proposal

## Why

[本地只读 Wiki](../../../specs/readonly-local-wiki/spec.md)、[本地 Wiki 版本保存与恢复](../../../specs/local-wiki-versioning/spec.md)与[GitHub 单向备份与恢复](../../../specs/github-wiki-backup/spec.md)已先后闭环了只读检索、本地版本留痕与远端备份恢复，但日常沉淀在 [Exocortex 本地笔记](../../../specs/workspace-knowledge/spec.md)中的有效经验仍缺少一条受控、可审计的“沉淀进 Wiki”路径。直接手工复制容易漏脱敏、夹带已更正或撤回旧文、制造同名或 `slug` 冲突，或在覆盖写入失败时破坏上一版本。维护者需要一条显式、可查重、分权授权的 Wiki 更新流程，将选定经验整理成带出处与修改依据的脱敏 Markdown 草稿，经维护者核准后再原子写入本地 Wiki。

## What Changes

- 依照[已归档的后续开发计划](../2026-12-26-add-scoped-wiki-lookup/design.md#后续开发计划)，新增维护者手动执行的本机宿主 CLI（`draft` / `write` / `rollback`），全部写操作默认只预览，仅在核对 `--approve <预览摘要>`（及匹配的告警确认）后执行。
- **受控草稿准备（`draft`）**：支持从用户显式选定的单一范围当前有效 Exocortex 笔记受控导出脱敏 Markdown 草稿，或核验维护者自拟草稿。导出严格排除已替代/撤回历史、工具偏好、项目绑定与反馈事件，并在回执和草稿元数据中明示无法从本导出恢复完整修订与反馈历史；草稿强制附带受控出处与修改依据元数据，并执行全量本地脱敏与敏感信息阻断检查。
- **白名单内查重与原子写入（`write`）**：默认只读扫描目标单个本地 Wiki 中显式获准的白名单页面（绝不探测 `raw/`、`.git/`、`.gbrain/` 或未列明文件），显式区分新建（`create`）与更新（`update`），完成 P0 `derive_slug` 冲突、P1 大小写与 Unicode NFC 路径冲突、容量上限、相对引用与获准图片核对及查重候选分析。更新前先在源 Wiki 之外的独立备份目录落盘并核验原文件字节与回滚清单，再经同目录暂存原子替换，失败保留上一版本且不在源 Wiki 留下 `.bak` 或临时文件。
- **独立回滚与严格分权（`rollback`）**：提供凭外部预写备份预览并原子回滚至上一版本的能力；Wiki 写入与回滚绝不自动触发 P1 本地版本保存、P0 只读快照重建或 P2 GitHub 推送，由维护者依据衔接输出分别独立预览与授权。
- 本次只立项，不立即实施代码，不接触真实 Wiki、真实 Exocortex 日用记忆库或真实 GitHub 仓库。

## Capabilities

### New Capabilities

- `curated-wiki-update`: 从选定当前有效经验或维护者草稿生成带出处与修改依据的脱敏 Markdown，经目标单库白名单查重与核准后原子写入并保全上一版本，保持写入、索引刷新与远端推送分权独立。

### Modified Capabilities

## Impact

- **受影响的工具与文件**：拟在 `adapters/` 下新增 `wiki_update.py`、`wiki_update_draft.py` 与操作手册 `wiki-update.md`，更新 `adapters/README.md` 与 `evals/README.md`，在 `evals/` 下新增 `test_wiki_update.py`、`test_wiki_update_integration.py` 与验收记录 `curated-wiki-update.md`。
- **兼容性与无破坏性变更**：零改动 `tools/exo/*.py` 与 `skills/`，全部 8 个既有技能包的 `tool_version` 摘要保持不变；不修改 `workspace-knowledge`、`worktree-notes`、`scoped-wiki-lookup`、`readonly-local-wiki`、`local-wiki-versioning`、`github-wiki-backup` 既有契约；不注册客户端写入技能，无数据迁移。
- **范围外**：不自动采集会话或自动写入 Wiki，不导出 Exocortex 完整修订历史或反馈事件，不原地修改已有白名单文件或源 Wiki 的 Git 暂存区，不隐式触发 GBrain 重建、P1 本地保存或 P2 GitHub 推送，不引入模型调用或网络请求。
