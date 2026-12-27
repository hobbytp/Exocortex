# Proposal

## Why

用户在 LLM Wiki 维护公司知识，用 GBrain 查找，又在多个代码库中使用 Codex。希望在当前任务中按需查阅指定 Wiki，保留来源，让日常项目经验和领域资料各自维护。

## What Changes

- 提议新增独立、默认关闭的 Wiki 只读入口。用户指定一个已核准的来源和检索词，先看候选，再决定是否交给当前客户端阅读。
- 首轮只在断网环境用合成库验证 GBrain 来源隔离、版本变化和结果过滤。查不到与查询失败分开报告。
- 保留现有本地笔记操作。禁止自动扩查、导入、补索引、采集对话、回写 Wiki 或上传 GitHub。
- [后续开发计划](design.md#后续开发计划)单列 Markdown 的 GitHub 存储与恢复。目标仓库、数据范围和传输均需另行确认。

## Capabilities

### New Capabilities

- `scoped-wiki-lookup` 在一个获准的 Wiki 来源内列出候选，按用户选择复核页面并说明依据。

### Modified Capabilities

无。现有项目、个人和共享笔记的命令及默认范围保持不变。

## Impact

- 计划影响 Codex 技能、临时安装校验、工具调用及隔离测试。沿用已有 GBrain 安装，核对本机版本和运行环境，不升级或迁移原库。无破坏性变更。
- [原合成试点](../2026-12-27-add-wiki-method-handoff/proposal.md)只验证人工选页。[日常知识循环](../../add-daily-knowledge-loop/proposal.md)继续独立运行。此次不重启已暂停的客户端试验或改题名候选。
- 真实库接入、远程推送、常驻服务和 Web UI 均在本次范围外。
