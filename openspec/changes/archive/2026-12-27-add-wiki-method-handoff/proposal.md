# Proposal

**第三阶段 · 在项目间交接一条 Wiki 方法**　待评审。首轮申请范围仅为隔离的合成试点。

## Why

项目 A 排查出「提交超时后要先查受理状态」，项目 B 遇到相似现象时，如何判断这条经验是否适用，甚至应该反过来做？现有[本地笔记](../../../adapters/memory.md)可以跨客户端查回，但另存的副本独立修订，无法证明 Wiki 的当前版本或原证据仍然有效。

## What Changes

- **在 A 提炼一条判断。** 由用户选定事件，先写清哪条证据改变了决定、什么条件下应做相反选择。原始材料留在 A，只有不暴露来源且仍能独立使用的候选才能提交审核。
- **在 Wiki 维护一页。** 维护者按目标库原有规则查重、审阅和修订。保留一个现行版本。索引只帮助定位。每次交接前人工核对原依据、状态、版本和接收范围。
- **在 B 先判断再读页。** 用户在新会话明确选交一页。先记录只看 B 时的打算，再用 B 的证据检验方法。允许维持原判断、改变决定、拒用或暂缓。结果留在 B。
- **先试用，再决定是否接入技能。** 用虚构项目和临时 Wiki 比较无页、普通清单、人工选页三种做法。记录误用、实际增益及维护成本。没有额外价值就停止扩展。

## Capabilities

### New Capabilities

- `wiki-method-handoff` 覆盖[脱敏候选、人工单页交接、版本失效和新项目复核](specs/wiki-method-handoff/spec.md)。

### Modified Capabilities

无。沿用已归档的 [workspace-knowledge](../../specs/workspace-knowledge/spec.md) 和在途的 [experience-reuse](../add-cross-agent-tool-workflow/specs/experience-reuse/spec.md) 约束。

## Impact

- 首轮只在 `evals/` 组织合成输入、手工操作说明和脱敏结果。用同一份模板在 Codex CLI 与 Claude Code 试用。复用原有笔记时，照旧经获准的 `exo-learn`、`exo-recall` 处理。Wiki 内容由人交接。
- 无破坏性变更。保持命令、安装包、目录绑定、记录格式和三个笔记范围不变。不开通 WSL 文件访问，不接入 GBrain，不采集会话，不改 Web UI，不增加数据库、同步任务或自动注入。
- 通过合成试点仅说明值得继续评估。真实资料、真实 Wiki、个人安装及调整技能均不在本轮授权内。后续选择和停止条件见[设计与评审记录](design.md)，实施顺序见[任务清单](tasks.md)。
