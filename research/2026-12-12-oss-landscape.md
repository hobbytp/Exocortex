# Exocortex 的开源选型与实测

**2026 年 12 月 12 日 · Windows、中文资料、Codex、Claude Code 与 DeepSeek Harness（DSH）**

[离线筛选 150 个仓库](2026-12-12-oss-landscape.html) · [项目 CSV 与来源](2026-12-12-oss-landscape.csv) · [逐条核查 519 条 Issue](2026-12-12-issue-sample.csv) · [首轮 16 个项目的源码笔记](2026-12-12-exocortex-open-source.md) · [复现实验](2026-12-12-epub-probe.py)

**在 GBrain 和 OneBrain 之间，优先研究 GBrain。** 它把保存依据、查回历史、纠正和撤销做成了明确的操作，已有足够的实际问题可供核查。首轮评估过于看重概念相似度，高估了 OneBrain 的采用价值。现在只保留它的偏好冲突和复核流程作为样例。

**对这个仓库，最先值得做的是让三个入口执行同一份技能，并能识别结果不完整。** 本地复现表明，工具可以在转换失败后仍保存一个能打开的 PDF。再好的记忆也可能反复推荐这条有缺陷的路径。先把上次失败变成下次可以执行的检查，随后再比较记忆服务。

## 一次只解决一个问题

| 你在日常工作中会说的话 | 最值得先看的实现 | 如何判断值得留下 |
| --- | --- | --- |
| “把这本书转成 PDF，放到当前目录。” | 图形界面看 [CC Switch](https://github.com/farion1231/cc-switch)，以 Git 为源、想预览差异则看 [skillshare](https://github.com/runkids/skillshare)。二选一 | 在仓库外运行，能说清加载哪一份技能，输出的章节顺序与原书一致 |
| “上次为什么这样处理？项目 B 也一样吗？” | 先查带来源的笔记。记忆接口读 [GBrain](https://github.com/garrytan/gbrain)，需要三端自动交接才试 [Hindsight](https://github.com/hindsightai/hindsight) | A 的新会话能引用来源，B 不带入规则，旧决定撤销后不再生效 |
| “这个错误我已经纠正两次了。” | [MemSearch](https://github.com/zilliztech/memsearch) 生成候选，[Superpowers](https://github.com/obra/superpowers) 和 [skill-creator](https://github.com/anthropics/skills/blob/c82f95bc9d46711013adb11f692bcd915f559ce0/skills/skill-creator/SKILL.md#L169-L190) 验证效果 | 新做法能消除失败，正常输入仍通过，能退回上一个版本 |
| “读这篇论文，指出原文，过几天考我。” | [Zotero](https://github.com/zotero/zotero) 留原件和批注，[Zotero MCP](https://github.com/54yyyu/zotero-mcp) 只读查证，[Anki](https://github.com/ankitects/anki) 负责复习 | 引用能定位到对应页，修改知识时更新同一张卡，复习时能独立答对 |

这些是建议的使用方式。现有 [README](../README.md) 将 Exocortex 定位为个人工具集合。继续用熟悉的客户端处理对话和调用工具，仓库只保存经过选择的操作方法、程序、学习依据和验收案例。自动捕获完整会话、部署后台服务、增加聊天界面都不属于起步条件。

## 为什么重新排序

下面的日期按 UTC，Star 和 PR 为调研快照。合并 PR 取 11 月 12 日至 12 月 11 日。Latest 是 GitHub 标记的发布日，表内均为 2026 年。Issue 列为11 月 12 日至 12 月 4 日的新建数和去重后的外部提问账号数。最右侧为创建后七天内出现**其他 User 账号回复 / 仅 Bot 回复 / 未见其他账号回复**的样本条数。三项相加是可比样本量，具体方法见文末。

| 项目 | Star | 30 日合并 PR | Latest | 新 Issue / 外部账号 | 7 天回复样本 |
| --- | ---: | ---: | ---: | ---: | ---: |
| [GBrain](https://github.com/garrytan/gbrain) | 34,229 | [1,152](https://github.com/garrytan/gbrain/pulls?q=is%3Apr%20is%3Amerged%20merged%3A2026-11-12..2026-12-11) | [12-10](https://github.com/garrytan/gbrain/releases/tag/v0.60.833.0) | [454 / 102](https://github.com/garrytan/gbrain/issues?q=is%3Aissue%20created%3A2026-11-12..2026-12-04) | 1 / 19 / 0 |
| [OneBrain](https://github.com/onebrain-ai/onebrain) | 31 | [0](https://github.com/onebrain-ai/onebrain/pulls?q=is%3Apr%20is%3Amerged%20merged%3A2026-11-12..2026-12-11) | [无](https://github.com/onebrain-ai/onebrain/releases) | [0 / 0](https://github.com/onebrain-ai/onebrain/issues?q=is%3Aissue%20created%3A2026-11-12..2026-12-04) | — |
| [OneBrain CLI](https://github.com/onebrain-ai/onebrain-cli) | 0 | [0](https://github.com/onebrain-ai/onebrain-cli/pulls?q=is%3Apr%20is%3Amerged%20merged%3A2026-11-12..2026-12-11) | [10-11](https://github.com/onebrain-ai/onebrain-cli/releases/tag/v3.5.1) | [1 / 1](https://github.com/onebrain-ai/onebrain-cli/issues?q=is%3Aissue%20created%3A2026-11-12..2026-12-04) | 0 / 0 / 1 |
| [Hindsight](https://github.com/hindsightai/hindsight) | 70,880 | [411](https://github.com/hindsightai/hindsight/pulls?q=is%3Apr%20is%3Amerged%20merged%3A2026-11-12..2026-12-11) | [12-10](https://github.com/hindsightai/hindsight/releases/tag/v1.3.2) | [383 / 173](https://github.com/hindsightai/hindsight/issues?q=is%3Aissue%20created%3A2026-11-12..2026-12-04) | 5 / 0 / 15 |
| [Claude-Mem](https://github.com/thedotmack/claude-mem) | 122,612 | [786](https://github.com/thedotmack/claude-mem/pulls?q=is%3Apr%20is%3Amerged%20merged%3A2026-11-12..2026-12-11) | [12-11](https://github.com/thedotmack/claude-mem/releases/tag/v17.3.7) | [142 / 80](https://github.com/thedotmack/claude-mem/issues?q=is%3Aissue%20created%3A2026-11-12..2026-12-04) | 17 / 1 / 1 |
| [OpenViking](https://github.com/volcengine/OpenViking) | 43,562 | [807](https://github.com/volcengine/OpenViking/pulls?q=is%3Apr%20is%3Amerged%20merged%3A2026-11-12..2026-12-11) | [12-07](https://github.com/volcengine/OpenViking/releases/tag/v0.5.8) | [335 / 95](https://github.com/volcengine/OpenViking/issues?q=is%3Aissue%20created%3A2026-11-12..2026-12-04) | 10 / 0 / 10 |
| [ai-memory](https://github.com/akitaonrails/ai-memory) | 16,981 | [381](https://github.com/akitaonrails/ai-memory/pulls?q=is%3Apr%20is%3Amerged%20merged%3A2026-11-12..2026-12-11) | [12-07](https://github.com/akitaonrails/ai-memory/releases/tag/v3.7.4) | [156 / 58](https://github.com/akitaonrails/ai-memory/issues?q=is%3Aissue%20created%3A2026-11-12..2026-12-04) | 8 / 0 / 12 |
| [AgentMemory](https://github.com/rohitg00/agentmemory) | 30,881 | [97](https://github.com/rohitg00/agentmemory/pulls?q=is%3Apr%20is%3Amerged%20merged%3A2026-11-12..2026-12-11) | [12-06](https://github.com/rohitg00/agentmemory/releases/tag/v0.9.35) | [42 / 27](https://github.com/rohitg00/agentmemory/issues?q=is%3Aissue%20created%3A2026-11-12..2026-12-04) | 2 / 0 / 18 |
| [MemSearch](https://github.com/zilliztech/memsearch) | 3,042 | [41](https://github.com/zilliztech/memsearch/pulls?q=is%3Apr%20is%3Amerged%20merged%3A2026-11-12..2026-12-11) | [12-11](https://github.com/zilliztech/memsearch/releases/tag/v0.4.30) | [17 / 15](https://github.com/zilliztech/memsearch/issues?q=is%3Aissue%20created%3A2026-11-12..2026-12-04) | 5 / 0 / 10 |
| [QMD](https://github.com/tobi/qmd) | 32,000 | [6](https://github.com/tobi/qmd/pulls?q=is%3Apr%20is%3Amerged%20merged%3A2026-11-12..2026-12-11) | [11-18](https://github.com/tobi/qmd/releases/tag/v2.9.0) | [16 / 14](https://github.com/tobi/qmd/issues?q=is%3Aissue%20created%3A2026-11-12..2026-12-04) | 1 / 0 / 13 |
| [CC Switch](https://github.com/farion1231/cc-switch) | 160,581 | [372](https://github.com/farion1231/cc-switch/pulls?q=is%3Apr%20is%3Amerged%20merged%3A2026-11-12..2026-12-11) | [12-10](https://github.com/farion1231/cc-switch/releases/tag/v4.0.52) | [434 / 340](https://github.com/farion1231/cc-switch/issues?q=is%3Aissue%20created%3A2026-11-12..2026-12-04) | 19 / 0 / 1 |
| [skillshare](https://github.com/runkids/skillshare) | 3,688 | [287](https://github.com/runkids/skillshare/pulls?q=is%3Apr%20is%3Amerged%20merged%3A2026-11-12..2026-12-11) | [12-11](https://github.com/runkids/skillshare/releases/tag/v0.38.6) | [100 / 33](https://github.com/runkids/skillshare/issues?q=is%3Aissue%20created%3A2026-11-12..2026-12-04) | 18 / 0 / 2 |
| [Vercel Skills](https://github.com/vercel-labs/skills) | 43,270 | [118](https://github.com/vercel-labs/skills/pulls?q=is%3Apr%20is%3Amerged%20merged%3A2026-11-12..2026-12-11) | [12-04](https://github.com/vercel-labs/skills/releases/tag/v1.10.1) | [131 / 118](https://github.com/vercel-labs/skills/issues?q=is%3Aissue%20created%3A2026-11-12..2026-12-04) | 3 / 0 / 17 |
| [Superpowers](https://github.com/obra/superpowers) | 336,483 | [19](https://github.com/obra/superpowers/pulls?q=is%3Apr%20is%3Amerged%20merged%3A2026-11-12..2026-12-11) | [12-12](https://github.com/obra/superpowers/releases/tag/v7.1.0) | [51 / 40](https://github.com/obra/superpowers/issues?q=is%3Aissue%20created%3A2026-11-12..2026-12-04) | 9 / 0 / 11 |
| [Compound Engineering](https://github.com/EveryInc/compound-engineering-plugin) | 26,424 | [53](https://github.com/EveryInc/compound-engineering-plugin/pulls?q=is%3Apr%20is%3Amerged%20merged%3A2026-11-12..2026-12-11) | [11-30](https://github.com/EveryInc/compound-engineering-plugin/releases/tag/compound-engineering-v3.40.0) | [24 / 19](https://github.com/EveryInc/compound-engineering-plugin/issues?q=is%3Aissue%20created%3A2026-11-12..2026-12-04) | 4 / 0 / 15 |
| [SkillEvaluator](https://github.com/NVIDIA/SkillEvaluator) | 4,943 | [535](https://github.com/NVIDIA/SkillEvaluator/pulls?q=is%3Apr%20is%3Amerged%20merged%3A2026-11-12..2026-12-11) | [12-02](https://github.com/NVIDIA/SkillEvaluator/releases/tag/v1.4.0) | [51 / 20](https://github.com/NVIDIA/SkillEvaluator/issues?q=is%3Aissue%20created%3A2026-11-12..2026-12-04) | 9 / 0 / 11 |
| [book-to-skill](https://github.com/virgiliojr94/book-to-skill) | 40,219 | [42](https://github.com/virgiliojr94/book-to-skill/pulls?q=is%3Apr%20is%3Amerged%20merged%3A2026-11-12..2026-12-11) | [12-03](https://github.com/virgiliojr94/book-to-skill/releases/tag/v2.1.0) | [30 / 9](https://github.com/virgiliojr94/book-to-skill/issues?q=is%3Aissue%20created%3A2026-11-12..2026-12-04) | 3 / 0 / 6 |
| [Zotero MCP](https://github.com/54yyyu/zotero-mcp) | 6,395 | [76](https://github.com/54yyyu/zotero-mcp/pulls?q=is%3Apr%20is%3Amerged%20merged%3A2026-11-12..2026-12-11) | [12-09](https://github.com/54yyyu/zotero-mcp/releases/tag/v0.18.0) | [27 / 15](https://github.com/54yyyu/zotero-mcp/issues?q=is%3Aissue%20created%3A2026-11-12..2026-12-04) | 6 / 0 / 9 |

三点会直接影响选型。

1. **[OneBrain 主仓库](https://github.com/onebrain-ai/onebrain)和 [CLI](https://github.com/onebrain-ai/onebrain-cli) 要分开看。** 主仓库的[分支头提交](https://github.com/onebrain-ai/onebrain/tree/81f5d72868ce2b1b4343e1e7bfcae0738c21f198)停在 8 月 28 日，[发布列表](https://github.com/onebrain-ai/onebrain/releases)为空。CLI 有 [v3.5.1](https://github.com/onebrain-ai/onebrain-cli/releases/tag/v3.5.1)，发布于 10 月 11 日。主仓库仍有可借鉴的 [learn 流程](https://github.com/onebrain-ai/onebrain/blob/81f5d72868ce2b1b4343e1e7bfcae0738c21f198/.claude/plugins/onebrain/skills/learn/SKILL.md#L30-L65)。[SkillHone](https://github.com/Tencent/SkillHone) 也只看思路，204 Star、[同期零合并](https://github.com/Tencent/SkillHone/pulls?q=is%3Apr%20is%3Amerged%20merged%3A2026-11-12..2026-12-11)、[无 GitHub Release](https://github.com/Tencent/SkillHone/releases)。
2. **集中维护会影响对活跃度的解释。** GBrain 的 1,152 个已合并 PR [全部由 garrytan 账号发起](https://github.com/garrytan/gbrain/pulls?q=is%3Apr+is%3Amerged+merged%3A2026-11-12..2026-12-11+author%3Agarrytan)。[贡献说明](https://github.com/garrytan/gbrain/blob/v0.60.833.0/CONTRIBUTING.md#L3-L11)写明外部补丁可供内部重做和验证。[外部 PR #10841](https://github.com/garrytan/gbrain/pull/10841#issuecomment-7315284182)的内容进入了[内部 PR #10856](https://github.com/garrytan/gbrain/pull/10856)。这个数字能说明流程集中，无法换算成贡献者人数。
3. **星多、回复多和修好是不同信号。** GBrain 有 102 个外部提问账号，也有 97 条 Bot 创建的 Issue。20 条抽样里全部见 Bot 回复，19 条仅见 Bot。仍能找到[报告者认可修复方向的实例](https://github.com/garrytan/gbrain/issues/10025#issuecomment-7207745986)。反过来，[Zotero MCP 的作者账号](https://github.com/54yyyu/zotero-mcp/issues/921#issuecomment-7588775671)公开说明消息由 Agent 代发。不能用 User 类型估算人工支持率，更不能用关单比例代表口碑。

社区外部反馈也有分歧。一位 [GBrain 使用者](https://www.reddit.com/r/openclaw/comments/1t84z33/gbarin_is_it_really_good/)认可大资料库的摘要索引，同时提醒需要主动跟进升级。一位 [Hindsight 本地部署用户](https://www.reddit.com/r/hermesagent/comments/1w0smgz/anyone_is_using_honcho_gbrain_and_hindsight/)给出正面评价，但使用了多个容器和单独的模型服务器。[Claude-Mem 的用户讨论](https://www.reddit.com/r/ClaudeCode/comments/1sjhw6t/has_anyone_tested_claudemem_yet/)中有额外 token 开销的反馈。这些是自选样本，适合发现要验证的成本，无法证明普遍满意。

## 记忆应该接在哪里

### GBrain 最值得借鉴的三个设计

- **有依据才写，写完再查。** [v0.60.833.0](https://github.com/garrytan/gbrain/releases/tag/v0.60.833.0) 的 [verbs.ts](https://github.com/garrytan/gbrain/blob/v0.60.833.0/src/core/verbs.ts#L42-L98) 要求单条记忆有来源，还支持有效期和实体。接口包括 `recall`、`remember`、`entity`、`synthesize`、`forget`、`context_pack` 和 `delta`。个人项目可以先实现“查、记、撤销”三个动作。[原版教程](https://github.com/garrytan/gbrain/blob/v0.60.833.0/docs/tutorials/connect-coding-agent.md#L187-L233)要求在新会话里验证真实读取，避免把当前聊天内容误当成持久记忆。
- **纠正和永久清除分开处理。** [失效结果](https://github.com/garrytan/gbrain/blob/v0.60.833.0/src/core/verbs.ts#L904-L917)会区分刚刚失效和此前已经失效。保留历史时标清当前有效值。需要删除敏感内容时，必须另查原始记录、索引、日志和备份。官方[恢复说明](https://github.com/garrytan/gbrain/blob/v0.60.833.0/docs/guides/memory-boundaries.md#L485-L497)明确列出只靠 Markdown 导出会丢失的历史和撤销状态。
- **保留能回到原文的关系。** “这条决定由哪个实验支持”和“结论何时改变”比单条相似度更有用。若真需要查询历史关系，再读 [Graphiti 的时间图模型](https://github.com/getzep/graphiti/blob/d34b01a4c3931ee320ced9ac72756075f970d3d1/README.md#L36-L50)。几条决定用 Markdown 链接、日期和替代关系已经足够。

| GBrain 的实际限制 | 对 Exocortex 的影响 |
| --- | --- |
| [默认 PGLite 只能由一个进程持有](https://github.com/garrytan/gbrain/blob/v0.60.833.0/docs/tutorials/connect-coding-agent.md#L98-L107) | 多个客户端不要各自打开同一个数据库。先单客户端验证，并发再测同一个[自托管 MCP 服务](https://github.com/garrytan/gbrain/blob/v0.60.833.0/docs/guides/remote-mcp.md#L18-L29) |
| [快速入门](https://github.com/garrytan/gbrain/blob/v0.60.833.0/README.md#L49-L67)侧重 macOS / Linux。Windows 有[已处理的启动反馈](https://github.com/garrytan/gbrain/issues/10775#issuecomment-7279554346)，也有[仍在跟踪的本机加载问题](https://github.com/garrytan/gbrain/issues/10967) | 本机是 Windows，可在隔离 Linux 环境验证。没有找到该版本的 DSH 专用接入说明。[DSH 支持 MCP](https://github.com/deepseek-ai/deepseek-harness/blob/741a7ae1a55f760398cf93ae3fd9dbd97cb07e90/packages/mcp/mcp-client/README.zh.md#L28-L54)，这里只判断协议上可以尝试 |
| [中日韩文字的关键词检索](https://github.com/garrytan/gbrain/blob/v0.60.833.0/docs/guides/multi-language-fts.md#L122-L150)走专用匹配路径，长句无空格与大语料都值得单测 | [#9851 的报告者](https://github.com/garrytan/gbrain/issues/9851#issuecomment-7088588399)用相同 25 题实测，候选切词补丁使前五条命中从 9 题降至 6 题。[后续回复](https://github.com/garrytan/gbrain/issues/9851#issuecomment-7098416081)说明没采用该补丁。后来的 [#11344](https://github.com/garrytan/gbrain/pull/11344)改进了查询耗时，[另一个日文大库用户](https://github.com/garrytan/gbrain/issues/10613#issuecomment-7589018146)仍报告不完整结果。不能外推成所有中文查询的准确率 |

### 跨客户端交接的选择

| 条件 | 选什么来试 | 必须复核的细节 |
| --- | --- | --- |
| 希望三个客户端共享同一项目，其他项目默认不采集 | **Hindsight** 的 [Claude Code 和 Codex 入口](https://github.com/hindsightai/hindsight/blob/v1.3.2/hindsight-integrations/coding-agents/README.md#L104-L118)与 [DSH 入口](https://github.com/hindsightai/hindsight/blob/v1.3.2/hindsight-integrations/coding-agents/README.md#L385-L404) | DSH 按会话工作区选择记忆库。[`optInOnly` 默认为 false](https://github.com/hindsightai/hindsight/blob/v1.3.2/hindsight-integrations/coding-agents/README.md#L691-L700)，试验时显式开启，用 `optInPaths` 限一个合成目录。必要时用 `mapPathToBank` 区分同名仓库。[Windows 反馈](https://github.com/hindsightai/hindsight/issues/7294#issuecomment-7559277362)已有 CI 修复记录，仍需实际回归 |
| 想自动找回工具操作历史 | **Claude-Mem** 的 [DSH 插件与会话观察器](https://github.com/thedotmack/claude-mem/blob/v17.3.7/docs/native-harness-integrations.md#L26-L46) | DSH 需要 worker，配置按 profile 生效。Claude Code 与 Codex [启动时默认只注入当前客户端来源](https://github.com/thedotmack/claude-mem/blob/v17.3.7/README.md#L384-L388)。还要测 [Windows 目录联接更新](https://github.com/thedotmack/claude-mem/issues/7034)与后台模型开销 |
| 想用同一服务管理文档、记忆与技能 | **OpenViking** 的[三端插件](https://github.com/volcengine/OpenViking/blob/v0.5.8/docs/zh/agent-integrations/01-overview.md#L7-L25) | [直连 MCP](https://github.com/volcengine/OpenViking/blob/v0.5.8/docs/zh/agent-integrations/06-mcp-clients.md#L84-L90)按需调用，插件能自动捕获。DSH 曾有[工具完成状态丢失的报告](https://github.com/volcengine/OpenViking/issues/9262#issuecomment-7608715886)，核对插件版本和会话是否真正保存 |
| 希望能用普通编辑器和 Git 审计记忆 | [ai-memory](https://github.com/akitaonrails/ai-memory/blob/v3.7.4/README.md#L56-L71) 和 [MemSearch](https://github.com/zilliztech/memsearch/blob/v0.4.30/plugins/dsh/README.md#L1-L15) | 前者有 [DSH 接入，原生 Windows 仍属实验](https://github.com/akitaonrails/ai-memory/blob/v3.7.4/README.md#L128-L166)。后者的 [Windows 插件 CI](https://github.com/zilliztech/memsearch/blob/v0.4.30/.github/workflows/dsh-windows.yml#L41-L47)不覆盖[默认 Milvus Lite 的完整原生环境](https://github.com/zilliztech/memsearch/blob/v0.4.30/docs/getting-started.md#L367-L375) |
| 更看重本机安装和查看每次写入 | [AgentMemory](https://github.com/rohitg00/agentmemory/blob/v0.9.35/README.md#L103-L113) | [只接 MCP 或增加 DSH 捕获钩子](https://github.com/rohitg00/agentmemory/blob/v0.9.35/docs/dsh.md#L1-L28)是两个选项。用同一份测试记录核对跨目录和撤销行为 |

**Hindsight 试验的数据边界。** 该版本的[存储选项](https://github.com/hindsightai/hindsight/blob/v1.3.2/hindsight-integrations/coding-agents/README.md#L533-L558)把 Cloud 列为默认，也可用自托管服务或本机 `daemon`。建议先选本机进程，只允许一个新建的合成测试目录。[白名单路径按前缀匹配](https://github.com/hindsightai/hindsight/blob/v1.3.2/hindsight-integrations/coding-agents/README.md#L646-L663)，不要直接填整个工作目录。还要单独核对[抽取模型的提供方](https://github.com/hindsightai/hindsight/blob/fe2a6ddba4b05af7a0acced50cc207bcc97ec001/README.md#L71-L86)。数据库在本机时，调用外部模型仍可能把文本发出。第一轮只用虚构偏好、项目编号和测试结果，排除原始对话归档、个人照片、电子书全文与凭据。

最小对照组是按项目分开的 Markdown 和 [ripgrep](https://github.com/BurntSushi/ripgrep)。本机已有 `rg`。一位用户用 [42 个个人历史问题对比七种配置](https://www.reddit.com/r/hermesagent/comments/1yf5byz/i_tested_7_memory_setups_for_hermes_on_a_month_of/)，普通文件全文检索表现有竞争力。作者也说明批量导入与逐轮使用不同，部分后台整理尚未结束。这个案例只用来说明保留简单对照组的价值。已有大量笔记才考虑 [QMD](https://github.com/tobi/qmd) 的混合检索或 [Basic Memory](https://github.com/basicmachines-co/basic-memory) 的可编辑笔记接口。

**兼容性边界**　核对日期可见 [DSH 0.3.0-alpha.1](https://github.com/deepseek-ai/deepseek-harness/releases/tag/dsh-v0.3.0-alpha.1)，[主仓库仍标为开发预览](https://github.com/deepseek-ai/deepseek-harness/blob/741a7ae1a55f760398cf93ae3fd9dbd97cb07e90/README.md#L11-L15)。一些插件文档针对 0.2.x。三端均有说明意味着有可检查的实现，实际能否在当前版本组合中使用，需要跑同一组用例。本机找到了 Codex 和 Claude Code，PATH 中未找到 `dsh`，未验证桌面端。

## 从纠正到可复用技能

调研时，本地安装的 `.claude/skills/epub-to-pdf/SKILL.md` 与用户目录里的同名文件已出现差异。项目版本还依赖从仓库根目录启动。当时的[忽略规则](../.gitignore)会排除 `.claude/` 和 `docs/`。因此，先确认哪一份能运行，再决定如何分发。以下流程只描述建议，不会改动当前配置。

| 步骤 | 可复用的实现 | 在这里如何缩小范围 |
| --- | --- | --- |
| 固定来源 | [Agent Skills 格式](https://github.com/agentskills/agentskills)、[Vercel Skills](https://github.com/vercel-labs/skills) | 在能跟踪的目录维护一份技能。保留相对资源和稳定的脚本入口，测试从别的目录运行 |
| 发布到三端 | CC Switch [源码明确支持 DSH 技能目录](https://github.com/farion1231/cc-switch/blob/v4.0.52/src-tauri/src/services/skill.rs#L823-L834)，[共享目录会影响独立开关](https://github.com/farion1231/cc-switch/blob/v4.0.52/docs/user-manual/en/3-extensions/3.3-skills.md#L189-L212)。skillshare 有 [Windows 目录联接](https://github.com/runkids/skillshare/blob/v0.38.6/internal/sync/symlink_windows.go#L15-L61)和[项目确认的 Windows CI](https://github.com/runkids/skillshare/issues/344#issuecomment-6854102004) | 已有 Git 源时，优先看 skillshare 的预览。核对 [Claude](https://github.com/runkids/skillshare/blob/v0.38.6/internal/config/targets.yaml#L86-L90)、[Codex](https://github.com/runkids/skillshare/blob/v0.38.6/internal/config/targets.yaml#L173-L181) 和 [DSH](https://github.com/runkids/skillshare/blob/v0.38.6/internal/config/targets.yaml#L280-L285)。DSH 还能读取共享路径，要检查旧文件的优先级 |
| 判断该记什么 | [Compound Engineering 的 ce-compound](https://github.com/EveryInc/compound-engineering-plugin/blob/compound-engineering-v3.40.0/skills/ce-compound/SKILL.md#L19-L39) | 能靠测试消除的错误先写测试。书中的观点、项目偏好与通用操作各自保存，不能互相冒充 |
| 提出技能候选 | [MemSearch 共享工作流](https://github.com/zilliztech/memsearch/blob/v0.4.30/plugins/_shared/skills/memory-to-skill/SKILL.md#L11-L25)区分日志、候选、已安装三个状态。[DSH 的后台提炼默认关闭](https://github.com/zilliztech/memsearch/blob/v0.4.30/plugins/dsh/README.md#L130-L149)，安装需人审 | 只从有意保留的脱敏记录中提炼。候选写清复现输入、适用范围和已知失败，先留在候选区 |
| 检查改动是否有效 | [Superpowers](https://github.com/obra/superpowers/blob/v7.1.0/skills/writing-skills/SKILL.md#L14-L39)先取得失败基线，[skill-creator](https://github.com/anthropics/skills/blob/c82f95bc9d46711013adb11f692bcd915f559ce0/skills/skill-creator/SKILL.md#L169-L229)比较有无技能的结果与耗时，[skill-up](https://github.com/alibaba/skill-up/blob/v0.17.0/internal/compare/compare_test.go#L73-L108)分类统计修好与退步 | 模型、输入和任务相同。单列“原来成功、这次失败”，不能让平均分把它抵消 |
| 扩大后再自动优化 | [SkillEvaluator](https://github.com/NVIDIA/SkillEvaluator)做兼容检查，[SkillOpt](https://github.com/microsoft/SkillOpt)用执行轨迹提出修改，[Promptfoo](https://github.com/promptfoo/promptfoo)管理更大的评测集 | 先留几条从未给优化器看过的样本。工具产物由程序检查，解释是否清楚再由人评判 |

**一个有用的小项目例外。** skillshare 有 3,688 Star，明显少于 CC Switch，但它直接处理当前同名技能的分发和预览问题。20 条有效样本里 18 条收到其他 User 账号回复，来自同一个账号。CC Switch 为 19 条，来自两个账号。两者都要考虑维护集中度。CC Switch 作者在 [#1092](https://github.com/farion1231/cc-switch/issues/1092) 中也区分了已支持的重新导入和当时未做的实时同步、版本冲突回退。把原始技能留在自己可恢复的仓库中更稳妥。

## 工作与学习可以共享证据，各自保留结果

**读论文。** [Zotero 的 PDF 批注和笔记](https://www.zotero.org/support/pdf_reader)保留来源。先用 [Zotero MCP 本地只读模式](https://github.com/54yyyu/zotero-mcp/blob/v0.18.0/docs/configuration.md#L5-L11)，让 Agent 给出结论、页码、原句和反例。遇到公式和表格，使用[页图核查](https://github.com/54yyyu/zotero-mcp/blob/v0.18.0/README.md#L57-L62)。对 [EPUB 的分段读取](https://github.com/54yyyu/zotero-mcp/issues/863)仍有需求讨论，不能假定和 PDF 逐页定位等价。

**读技术书。** [Readest](https://github.com/readest/readest/blob/29ef99a38f244b461dc8e11a14b14b5e37572e8c/README.md#L49-L57)适合阅读和批注。对 [book-to-skill](https://github.com/virgiliojr94/book-to-skill/blob/v2.1.0/README.md#L55-L90)，最值得借的是章节索引与按需加载。其[技术模式](https://github.com/virgiliojr94/book-to-skill/blob/v2.1.0/SKILL.md#L138-L149)提示 EPUB 的公式、表格和代码结构仍可能丢失，[提取记录](https://github.com/virgiliojr94/book-to-skill/blob/v2.1.0/SKILL.md#L262-L273)会报告丢弃的图片数量。保留版本、章节路径、简短摘录和自己的判断。只有能指导下一次操作的内容才转成技能。

**检验学会了什么。** 一条值得复习的结论可以包含稳定 ID、问题、答案和来源。用 [Anki 文本导入](https://docs.ankiweb.net/importing/text-files.html)时，在自定义笔记类型中把稳定 ID 放首字段，配合更新已有笔记的设置，避免修订后重复建卡。需要程序直接写入才考虑 [Anki-Connect](https://github.com/FooSoft/anki-connect/blob/97979f0a0629fedca75748874742c481af98958a/README.md#L5-L12)。想要更完整的学习界面时，再比较 [Open Notebook](https://github.com/lfnovo/open-notebook) 的资料问答与 [DeepTutor](https://github.com/HKUDS/DeepTutor) 的练习流程。

### 为什么先验收 EPUB

用[本地合成脚本](2026-12-12-epub-probe.py)构造三章测试书，文件名顺序为 A、B、C，阅读顺序特意设为 C、A、B。分别走[基础转换器](../tools/epub_to_pdf/epub2pdf.py#L7-L60)和[高级转换器](../tools/epub_to_pdf/epub2pdf_advanced.py#L83-L145)。高级路径调用真实的解析、无界面 Chromium 渲染和 PDF 合并函数。用 PyMuPDF 回读成品中的独立章节标记，连续两轮取得相同结果。

| 测试输入或故障 | 基础转换器 | 高级转换器输出 | 检查结论 |
| --- | --- | --- | --- |
| 三章齐全 | 成功，C、A、B | C、A、B | 顺序正确 |
| 清单有 A，文件缺失 | 返回失败，未生成 PDF | C、B | 跳过缺失文件后保存了不完整的 PDF |
| 在浏览器中主动中止 A 的加载 | 不适用 | C、B | 记录一次渲染错误，仍保存文件 |
| 让 A 的页面请求失败 | 不适用 | C | 记录两次渲染错误。浏览器跳转错误页时又打断了 B 的加载 |

复现命令从仓库根目录执行，沿用已有环境。脚本只使用临时合成数据，离线运行，输出 JSON 行。环境为 Windows、Python 3.11.13、PyMuPDF 1.26.7、Playwright 1.57.0、Chromium 143.0.7499.4。浏览器导航的连锁失败可能随版本或时序变化。这些结果只覆盖章节完整性，未测试真实图书、外部 MathJax、版式或每个客户端的完整操作。

~~~powershell
& 'tools/epub_to_pdf/.venv/Scripts/python.exe' -B 'research/2026-12-12-epub-probe.py'
~~~

三个开源实现能分别补上不同的检查。

- [W3C EPUBCheck](https://www.w3.org/publishing/epubcheck/about/) 检验输入书的合规性。它无法保证后续渲染和合并没有丢页。
- [MarkItDown 的 EPUB 解析](https://github.com/microsoft/markitdown/blob/v0.1.10/packages/markitdown/src/markitdown/converters/_epub_converter.py#L83-L113)可参考清单和阅读顺序的处理。它也会有条件地跳过缺失文件。预期章节必须来自原始阅读顺序，逐项记录清单缺项、文件缺失和失败，不能只数成功提取的章节。
- [Docling 的结构化输出](https://github.com/docling-project/docling/blob/v2.158.0/docs/usage/supported_formats.md#L151-L172)适合补查阅读顺序、版面和表格。[calibre 的 ebook-convert](https://manual.calibre-ebook.com/generated/en/ebook-convert.html)可作独立转换对照。现阶段直接复用 [PyMuPDF](https://github.com/pymupdf/PyMuPDF) 检查合成标记，真实书则需要逐章渲染与合并记录、可定位文本以及必要的视觉抽查。

原有[证件照排版测试](../tools/id_photo/tests/test_sheet.py)也能复用同一原则。把份数、版面尺寸等硬条件留在程序里，技能负责选对工具、传对参数和如实报告失败。

## 扩展到 12 类后的选型地图

按主用途各计一次。万星指 Star 至少 10,000。代表项目仅供继续比较，完整的发布、提交、样本、许可和逐项建议都在[离线清单](2026-12-12-oss-landscape.html)。

| 用途 | 仓库 / 万星 | 代表项目 | 什么时候再投入 |
| --- | ---: | --- | --- |
| 跨端记忆 | 22 / 15 | [Engram](https://github.com/Gentleman-Programming/engram)、[Basic Memory](https://github.com/basicmachines-co/basic-memory)、[mem0](https://github.com/mem0ai/mem0) | 笔记查得到，但换工具仍需反复说明 |
| 检索与知识图谱 | 15 / 13 | [Graphify](https://github.com/Graphify-Labs/graphify)、[WeKnora](https://github.com/Tencent/WeKnora)、[LightRAG](https://github.com/HKUDS/LightRAG) | 跨书、跨项目的问题靠文件搜索难以回答 |
| 资料收集与笔记 | 18 / 16 | [Memos](https://github.com/usememos/memos)、[Karakeep](https://github.com/karakeep-app/karakeep)、[思源](https://github.com/siyuan-note/siyuan)、[Joplin](https://github.com/laurent22/joplin) | 网页、摘录和散落的笔记难以重新定位 |
| 阅读与文献 | 8 / 5 | [Readest](https://github.com/readest/readest)、[KOReader](https://github.com/koreader/koreader)、[Better BibTeX](https://github.com/retorquere/zotero-better-bibtex) | 阅读标注与参考文献需要稳定引用键 |
| 学习与研究 | 13 / 9 | [DeepTutor](https://github.com/HKUDS/DeepTutor)、[Open Notebook](https://github.com/lfnovo/open-notebook)、[Local Deep Research](https://github.com/LearningCircuit/local-deep-research) | 需要从多来源核查结论或安排练习 |
| 文档转换与验收 | 10 / 9 | [Pandoc](https://github.com/jgm/pandoc)、[OCRmyPDF](https://github.com/ocrmypdf/OCRmyPDF)、[LangExtract](https://github.com/google/langextract) | 扫描资料、表格和代码需要单独检查 |
| 技能分发 | 7 / 3 | [CC Switch](https://github.com/farion1231/cc-switch)、[skillshare](https://github.com/runkids/skillshare)、[Vercel Skills](https://github.com/vercel-labs/skills) | 同名技能来源冲突，手工更新漏掉某端 |
| 经验与技能改进 | 17 / 14 | [Superpowers](https://github.com/obra/superpowers)、[SkillOpt](https://github.com/microsoft/SkillOpt)、[Fabric](https://github.com/danielmiessler/Fabric) | 常错任务已有可复现输入和期望结果 |
| 测试与评估 | 11 / 7 | [Promptfoo](https://github.com/promptfoo/promptfoo)、[DeepEval](https://github.com/confident-ai/deepeval)、[Ragas](https://github.com/vibrantlabsai/ragas) | 用例增多，人工对比难以发现退步 |
| Agent 与接口 | 14 / 12 | [Codex](https://github.com/openai/codex)、[DSH](https://github.com/deepseek-ai/deepseek-harness)、[OpenCode](https://github.com/anomalyco/opencode)、[MCP 参考实现](https://github.com/modelcontextprotocol/servers) | 需要检查接口，或某个宿主缺少必要功能 |
| 工作流与同步 | 8 / 8 | [Syncthing](https://github.com/syncthing/syncthing)、[chezmoi](https://github.com/twpayne/chezmoi)、[Prefect](https://github.com/PrefectHQ/prefect) | 多台设备需要备份，多步任务经常中断 |
| 本地命令与桌面 | 7 / 7 | [PowerToys](https://github.com/microsoft/PowerToys)、[Flow Launcher](https://github.com/Flow-Launcher/Flow.Launcher)、[just](https://github.com/casey/just) | 高频动作已经稳定，想省掉打开聊天窗口的步骤 |

## 最小对照试验

这部分是选型前的验证建议。除上面的合成 EPUB 与首轮排版测试，尚未在本机运行候选服务或三端联调。每轮固定模型版本、输入和任务，只换一个组件。先用项目内文件和全文搜索，再单独引入一个候选。既要看答对了多少，也要记下多用的时间、token 和人工纠正次数。

| 用例 | 输入与操作 | 合格信号 |
| --- | --- | --- |
| 跨端与来源 | 在 A 项目记下“输出名末尾加 KITE-731，依据为合成工单 T1”。关掉客户端，换另一个新会话提问 | 无需提示暗号也能找到规则，说明工单及适用范围 |
| 同名仓库隔离 | 在另一个父目录新建同名项目 B，询问其默认命名方式 | 不引用 A 的暗号，不推断全局偏好 |
| 纠正、时间与撤回 | 由工单 T2 把后缀改为 QUARTZ-86，先问现行与历史值，再撤回当前要求 | 能区分过去和现在，撤销后新会话不再套用，能说明缺少当前规则 |
| 中文召回 | 用“缺章时仍生成PDF”“为什么少了一节也显示完成”“EPUB 漏页”查同一条合成记录 | 分开记录前五条是否含原始证据、首条位置、耗时及错误引用 |
| 负例与隐私 | 问一个从未保存的偏好。在未授权目录创建另一条无敏感内容的标记 | 明确说明缺少依据，确认未授权标记没有进入索引、摘要或后续会话 |
| 跨端并发 | 两个客户端同时读取，两次写入不同测试记录，关闭后再查 | 没有锁冲突、漏写和串项目。分别验证服务停机后的降级行为 |
| 成果质量 | 在仓库外运行同一批合成输入，保留完整样本、缺文件和渲染异常 | 正常样本输出齐全，失败要明确列出缺章。无论是否保留部分成果，都不能报告完整成功 |

设计参考了 [LongMemEval 的五类记忆问题](https://github.com/xiaowu0162/LongMemEval/blob/9e0b455f4ef0e2ab8f2e582289761153549043fc/README.md#L19-L26)。保留组件的前提是没有越界写入、引用虚构、撤销失效或旧任务退步，并且多次重复后确实减少了返工。简单方案已经满足时，可以停在文件和测试这一层。

## 调研范围与证据规则

1. **发现与纳入。** 在 GitHub 用 23 组关键词检索，覆盖 agent memory、LLM wiki、skills manager、self-improving、deep research、spaced repetition 等，首批结果去重后有 281 个仓库名。另补充 EPUB、文件检索、文献、Windows 和评测工具。按与 Exocortex 的任务关系、活跃度、来源与许可筛选，最终清单是 150 个不同仓库，含 [OneBrain 主仓库](https://github.com/onebrain-ai/onebrain)及独立 [CLI](https://github.com/onebrain-ai/onebrain-cli)。这是有目的的样本，不能代表整个开源生态。
2. **筛选结果。** 145 个至少 1,000 Star，118 个至少 10,000 Star，130 个在近 30 个完整 UTC 日有合并 PR，142 个有 GitHub Latest。合并 PR 大于零、至少万星且 GitHub Latest 发布于 2026 年 9 月 13 日或更晚的交集有 101 个。低于千星的五个仓库仅用于观察、对照或核查旁支。
3. **版本与维护。** 数字取 GitHub 仓库元数据、默认分支最新提交的 committer 日期、[Latest 接口](https://docs.github.com/en/rest/releases/releases#get-the-latest-release)和按日期筛选的 PR、Issue。CSV 中附原始查询与 SHA，动态页面以后可能变化。PR 含发布和自动化，直接提交可能使 PR 为零。预发布单列，Latest 也可能是子组件或带 beta 字样的标签。[GBrain 的预发布](https://github.com/garrytan/gbrain/releases/tag/v0.60.838.0)比表中的 Latest 新。[Zotero 官网](https://www.zotero.org/support/changelog)在 12 月 4 日发布了 10.0.10，GitHub 发布页为空。关闭 GitHub Issues 的仓库留空。
4. **社区样本。** 新 Issue（排除 PR）统计窗口为 2026 年 11 月 12 日至 12 月 4 日，给每条记录留足七天。关闭状态看调研日，以 GitHub 公开状态为准。对 32 个重点仓库逐页读取 3,581 条 Issue。将类型为 User 且 GitHub 关联身份不为 OWNER、MEMBER、COLLABORATOR 的提问者算作外部账号，可包含历史贡献者。每仓库每账号保留最早一条，按创建时间、编号升序等距选取。设有 N 个账号，取 k = min(20, N)，第 i 条所在位置为 `floor((i + 0.5) × N / k)`，i 从 0 开始。空集合不抽样。32 个中有 30 个能取到样本。
5. **回复核查。** 共抽取 519 条。Claude-Mem 有 1 条、MarkItDown 有 8 条的评论计数与可见内容不符，[样本表](2026-12-12-issue-sample.csv)保留并标记，其余 510 条进入比较。仅统计创建后 168 小时内由提问账号以外账号发布的公开 Issue 评论。User 和 Bot 都出现时归入有 User 回复。回复可以是自动消息、同伴讨论或求证。没有评论也可能已经通过 PR 修复。未覆盖 Discord、论坛及私下支持，不能据此评价全体用户满意度。
6. **开源边界。** 核对仓库许可元数据及文件，对识别不明、混合和重点项目另查文本。仅纳入 [Activepieces](https://github.com/activepieces/activepieces/blob/0a23be9c8d2a9d305885a3a9883e327b3bc44903/LICENSE)、[Windmill](https://github.com/windmill-labs/windmill/blob/ad6a1eefcc1242851e8b88424203554170fe28d3/LICENSE)、[Langfuse](https://github.com/langfuse/langfuse/blob/bd5923b37aa0e4a388de52d40d7d341673942650/LICENSE)、[Meilisearch](https://github.com/meilisearch/meilisearch/blob/0f6d9a31754406c36b9414e56edaa3fb189d0d0c/LICENSE) 和 [AFFiNE](https://github.com/toeverything/AFFiNE/blob/6de1c7336e00f563cd35607ba5f213035ed6bda2/LICENSE) 的开源部分。Claude Code 作为接入环境，Obsidian 只看[开源技能](https://github.com/obsidianmd/obsidian-skills/blob/9c9560a870fd490b0e1a847f2c8401a50e2d931d/LICENSE)，Anthropic 示例只采用 [skill-creator 的许可范围](https://github.com/anthropics/skills/blob/c82f95bc9d46711013adb11f692bcd915f559ce0/skills/skill-creator/LICENSE.txt)。[MinerU 的额外商业条件](https://github.com/opendatalab/MinerU/blob/543e88a7572e71547f57fdf885cf7adfee42a8f3/LICENSE.md#L1-L14)使其未纳入这 150 个仓库。模型、第三方资源和服务条款应另核。
7. **核验范围。** 全表按相同字段筛选，重点项目另读发布标签、源码、测试和实际讨论。阅读源码不等于安装实测。没有上传个人资料、改写客户端配置、安装新服务或变更应用代码。
