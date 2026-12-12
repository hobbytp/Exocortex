# Exocortex 可以复用哪些开源项目

调研日期为 2026 年 12 月 12 日。目标是在 Windows 上继续使用 Codex、Claude Code 和 DeepSeek Harness（DSH），让工作和学习中验证有效的做法能跨目录、跨会话、跨工具复用。

**扩展调研后，优先读 [GBrain 的记忆接口](https://github.com/garrytan/gbrain/blob/v0.60.833.0/docs/tutorials/connect-coding-agent.md#L92-L107)，再按实际问题选择外部工具。** [扩展报告](2026-12-12-oss-landscape.md)和[可筛选清单](2026-12-12-oss-landscape.html)覆盖 150 个仓库，并对 32 个重点仓库核对了 Issue。本文保留第一轮对 16 个项目的源码细读，涉及优先级的结论已更新。OneBrain 和 SkillHone 只保留为实现样例。

继续用 Exocortex 管理自己验证过的工具、技能、经验和测试。Windows 上，偏好图形化管理可先看 [CC Switch](https://github.com/farion1231/cc-switch/blob/v4.0.52/src-tauri/src/services/skill.rs#L799-L837)，偏好版本库和命令行预览可试 [skillshare](https://github.com/runkids/skillshare)，同一个技能只交给其中一个管理。换 Agent 丢上下文时，先以项目笔记为基准，再用 [Hindsight](https://github.com/hindsightai/hindsight/blob/v1.3.2/hindsight-integrations/coding-agents/README.md#L385-L404) 对照跨项目隔离。经常出现旧任务退步时，先用 [Superpowers](https://github.com/obra/superpowers/blob/v7.1.0/skills/writing-skills/SKILL.md#L14-L39) 的方法保留失败案例。

| 拟议的用户操作 | 第一轮用什么 | 何时值得多装一个组件 |
| --- | --- | --- |
| `exo-learn` 记下经验 | 已验证的测试或带来源的 Markdown | 反复出现相同纠正时，参考 MemSearch 的候选技能与人工审查 |
| `exo-recall` 找回依据 | 查看项目规则、按项目范围搜索笔记 | 需追踪依据时看 GBrain，需自动跨端召回时比较 Hindsight、Claude-Mem 与 OpenViking |
| `exo-improve` 修正做法 | 修改候选版本，重跑已有测试，检查变更 | 同一技能被多个模型使用，手工对比困难时试 skill-up |
| `exo-review` 复查积累 | 单独核对矛盾和过时记录，可恢复地归档 | 有授权、可脱敏的重复案例，且回放成本可接受时再试 SkillOpt Sleep |

## 1. 从用户动作选实现

| 你想做的事 | 最值得看的实现 | 在 Exocortex 的用法 | 暂时不用做的事 |
| --- | --- | --- | --- |
| 在任意工作目录说“把这本书转成 PDF” | [skillshare](https://github.com/runkids/skillshare/blob/f9af9ffdfb70c550afe5d438afb53d0aa9fb79b8/internal/config/targets.yaml#L173-L181) | 一份源目录，按需发布给本机 Agent | 自建技能市场、统一聊天页 |
| 说“记下这次怎么解决的” | [ce-compound](https://github.com/EveryInc/compound-engineering-plugin/blob/e0f0e825bed60dbbee0f3d3a2463e2c6975aea39/skills/ce-compound/SKILL.md#L19-L39) | 先判断能否变成测试，其次才写方法或说明 | 每次对话都转成长文 |
| 说“这个项目有自己的要求，别带到别处” | [Hindsight 的工作区选择](https://github.com/hindsightai/hindsight/blob/v1.3.2/hindsight-integrations/coding-agents/README.md#L391-L398)、[ECC](https://github.com/affaan-m/ECC/blob/4adeee6732a12d1540f49a4d50a38ce8c97f9a53/skills/continuous-learning-v2/SKILL.md#L12-L24) | 标明作用范围、出处和冲突处理 | 从一次局部纠正推断全局习惯 |
| 换 Agent 后找回上次的决定 | [GBrain](https://github.com/garrytan/gbrain/blob/v0.60.833.0/docs/tutorials/connect-coding-agent.md#L92-L118)、[QMD](https://github.com/tobi/qmd/blob/335195b753096a232a6a0171ec9c1e11f0d51719/README.md#L50-L82) | 先搜已确认的笔记，必要时接入自动召回 | 默认收集所有会话 |
| 说“上次修改把原来能用的功能弄坏了” | [skill-up](https://github.com/alibaba/skill-up/blob/2c2b103cd979f0f364e105a953182a554a0d72b9/internal/compare/compare_test.go#L73-L108)、[Superpowers](https://github.com/obra/superpowers/blob/v7.1.0/skills/writing-skills/SKILL.md#L14-L39) | 用相同案例检查新旧结果，保留可撤销的修复 | 让改动者单凭文字宣布成功 |
| 说“最近哪些重复任务值得自动化” | [SkillOpt Sleep](https://github.com/microsoft/SkillOpt/blob/7b32f4892cc4c8a0e6dc1ef46ff99087047f8027/plugins/codex/README.md#L71-L107)、[Hermes Curator](https://github.com/NousResearch/hermes-agent/blob/1ff481fcaad098983aca57b61aa7f836be0a3b55/agent/curator.py#L195-L227) | 从经许可的任务样本找重复，归档过时技能 | 一开始就部署全天候 Agent |

## 2. 先看本机已有的证据

本节来自本机文件检查和已有测试。没有安装候选项目、改写个人技能、上传文件、采集其他会话或连接模型执行回放。对上游的判断来自官方文档、版本和源码阅读，文中上游测试指其仓库中的测试代码。

| 检查项 | 观察到的情况 | 影响 |
| --- | --- | --- |
| 两个同名技能 | 当时的本地项目安装 `.claude/skills/epub-to-pdf/SKILL.md` 和 `~/.claude/skills/epub-to-pdf/SKILL.md` 内容不同。项目版使用 YAML 头，个人版把名称和描述写成了 Markdown 加粗文本 | 人能读懂两份，DSH 要求的元数据格式只有项目版具备。不能直接判定所有客户端都已加载同一份 |
| 工作目录 | 旧项目版第 16 行的 `cd tools/epub_to_pdf` 从仓库根目录能找到脚本，从 `web-ui/` 和技能目录出发都无法按原相对路径找到。第 59 行引用的相对文档路径也未解析成功 | 分发后仍要验证能否执行。工具入口应从安装位置定位，输入输出路径按调用者所在目录解析 |
| 版本管理 | `git check-ignore -v --no-index` 确认当时的[忽略规则](../.gitignore)排除了 `.claude/` 与 `docs/`。检查时当前分支尚无提交 | 直接沿用默认技能目录和 `docs/solutions/` 会漏掉新文件。推荐可跟踪的 `skills/` 与 `knowledge/solutions/`。只收录筛选后的文件 |
| EPUB 完整性 | [转换器](../tools/epub_to_pdf/epub2pdf_advanced.py#L92) 遇到缺失输入会跳过，[渲染异常](../tools/epub_to_pdf/epub2pdf_advanced.py#L126)会记录错误，[合并阶段](../tools/epub_to_pdf/epub2pdf_advanced.py#L193)有片段即可继续 | [合成实验](2026-12-12-epub-probe.py)复现了缺文件和渲染异常均能保存缺章 PDF。离线无界面 Chromium 已复测，公式质量与真实图书未测 |
| 确定性测试 | 在 `tools/id_photo/` 执行 `uv run --offline --no-sync --no-cache python -B -m pytest -q -p no:cacheprovider tests/test_sheet.py`，[5 项排版测试](../tools/id_photo/tests/test_sheet.py)均通过 | 可以复用尺寸、方向、裁切线和份数上限检查。没有测试抠图、人脸识别或真实打印 |

实际环境是 Windows，Node.js 24.9.0、Git 2.52.0 和 uv 0.7.13 可用。在当前环境的 PowerShell 中能找到 `codex` 和 `claude`，没有在 PATH 中找到 `dsh`。DSH 桌面端的安装状态未验证。

## 3. 第一轮就能用上的方案

### 3.1 同一份技能给三个入口使用

[Agent Skills 规范](https://agentskills.io/specification)定义技能结构和相对资源引用。[官方校验器](https://github.com/agentskills/agentskills/blob/83021e2be457a9b6679148719c1f6074f0ad975e/skills-ref/src/skills_ref/validator.py#L118-L155)能检查名称、描述和元数据。格式通过后还要实际跑脚本。校验器不处理虚拟环境、外部路径、授权或模型选错工具的问题。

| 本地入口 | 推荐发布位置 | 依据与边界 |
| --- | --- | --- |
| Codex | `~/.agents/skills/<name>/SKILL.md` | [用户目录和项目目录](https://learn.chatgpt.com/docs/build-skills#where-codex-loads-local-skills)都能提供技能。检查项目中是否另有同名版本 |
| Claude Code | `~/.claude/skills/<name>/SKILL.md` | [本机个人技能](https://code.claude.com/docs/en/skills#choose-where-skills-load)适用于本机项目。不要推断云端或 Cowork 自动同步 |
| DeepSeek Harness | 复用 `~/.agents/skills/` | [默认搜索顺序](https://github.com/deepseek-ai/deepseek-harness/blob/741a7ae1a55f760398cf93ae3fd9dbd97cb07e90/packages/skill/skill-filesystem/README.zh.md#L36-L56)还包含 `~/.dsh/skills/`，优先级更高。自定义配置或远程执行宿主需要另查实际根目录 |

**用 Git 里的源文件分发时，优先比较 skillshare。** [Codex](https://github.com/runkids/skillshare/blob/f9af9ffdfb70c550afe5d438afb53d0aa9fb79b8/internal/config/targets.yaml#L173-L181) 与 [DSH](https://github.com/runkids/skillshare/blob/f9af9ffdfb70c550afe5d438afb53d0aa9fb79b8/internal/config/targets.yaml#L280-L285) 都读取共享路径，另接 [Claude](https://github.com/runkids/skillshare/blob/f9af9ffdfb70c550afe5d438afb53d0aa9fb79b8/internal/config/targets.yaml#L86-L90)。默认本机配置下，可先发布到 Claude 和 Codex 这两个目标，DSH 复用后者的共享目录。Windows 有[可下载的构建](https://github.com/runkids/skillshare/releases/tag/v0.38.6)，支持 [NTFS 目录联接](https://github.com/runkids/skillshare/blob/f9af9ffdfb70c550afe5d438afb53d0aa9fb79b8/internal/sync/symlink_windows.go#L15-L61)及复制。在无法建联接或希望运行副本与源码分离时可选复制。

1. 以仓库 `skills/` 为候选源。合并两份 EPUB 说明，保留有用参数，给可执行文件提供稳定入口。技能包里只放说明、必要脚本和小型测试样本，排除虚拟环境、电子书原件、个人照片与运行结果。
2. 在独立试验目录用 [初始化预览](https://github.com/runkids/skillshare/blob/f9af9ffdfb70c550afe5d438afb53d0aa9fb79b8/website/docs/reference/commands/init.md#L150-L171)查看 `--source`、`--targets claude,codex`、`--no-copy`、`--no-git`、`--no-skill` 和 `--dry-run` 的组合，避免导入全部个人技能或嵌套 Git 仓库。已有配置时看 [同步预览](https://github.com/runkids/skillshare/blob/f9af9ffdfb70c550afe5d438afb53d0aa9fb79b8/skills/skillshare/references/sync.md#L14-L38)。
3. 先比对冲突。[同名目录测试](https://github.com/runkids/skillshare/blob/f9af9ffdfb70c550afe5d438afb53d0aa9fb79b8/internal/sync/merge_test.go#L102-L141)显示，普通 `merge` 跳过已有同名真实目录，强制操作会替换它。跳过后旧版仍可能生效，先备份和人工合并，验证实际加载内容后才算迁移完成。
4. 用新会话从别的项目实际触发，记录加载文件路径、版本和产物。目录联接指向源文件，编辑运行时技能也可能改变源文件。先在候选目录改动，通过测试再发布。

**更小的替代方案。** 只有一个技能时，用系统目录联接也能完成试验。[Vercel Skills CLI](https://github.com/vercel-labs/skills/blob/d6a9216cb6f70efaec9906aa923dd4a3d4b1f5a3/docs/commands.md#L9-L52) 适合从本地或外部仓库按需安装。它也有 [Windows 目录联接实现](https://github.com/vercel-labs/skills/blob/d6a9216cb6f70efaec9906aa923dd4a3d4b1f5a3/src/agents/installer.ts#L310-L322)。当你需要保留现有目录、检查差异、集中维护多个自有技能时，我更倾向 skillshare。两个管理器不要同时接管同名技能。

**图形界面选项。** [CC Switch 的 DSH 说明](https://github.com/farion1231/cc-switch/blob/v4.0.52/docs/deepseek-harness-integration-zh.md#L40-L51)和[技能服务代码](https://github.com/farion1231/cc-switch/blob/v4.0.52/src-tauri/src/services/skill.rs#L795-L838)都包含 DSH。[共享目录说明](https://github.com/farion1231/cc-switch/blob/v4.0.52/docs/user-manual/en/3-extensions/3.3-skills.md#L189-L212)提示部分客户端会直接读取共享目录，关闭某个应用的开关后仍需检查技能可见性。

### 3.2 一句话记录经验，保留来源与复核时间

优先看 [GBrain 的保存和跨会话读取](https://github.com/garrytan/gbrain/blob/v0.60.833.0/docs/tutorials/connect-coding-agent.md#L187-L233)和 [MemSearch 的候选技能](https://github.com/zilliztech/memsearch/blob/v0.4.30/plugins/_shared/skills/memory-to-skill/SKILL.md#L9-L22)。保存时说明来源、范围和验证方式。先确认新会话能找到并纠正记录，重复出现的做法才进入候选技能。

只作设计样例的还有 [OneBrain](https://github.com/onebrain-ai/onebrain)。它把[会话摘要、长期记忆和知识](https://github.com/onebrain-ai/onebrain/blob/81f5d72868ce2b1b4343e1e7bfcae0738c21f198/docs/memory.md#L24-L56)分开。[learn](https://github.com/onebrain-ai/onebrain/blob/81f5d72868ce2b1b4343e1e7bfcae0738c21f198/.claude/plugins/onebrain/skills/learn/SKILL.md#L32-L66)发现冲突时可以更新同一条、取代旧结论或分别保留。[memory-review](https://github.com/onebrain-ai/onebrain/blob/81f5d72868ce2b1b4343e1e7bfcae0738c21f198/.claude/plugins/onebrain/skills/memory-review/SKILL.md#L57-L82)区分最近复核与内容更新。[主仓库没有 GitHub Release](https://github.com/onebrain-ai/onebrain/releases)，不建议让个人长期数据依赖它。

工程场景优先读 [Compound Engineering 的 ce-compound](https://github.com/EveryInc/compound-engineering-plugin/blob/e0f0e825bed60dbbee0f3d3a2463e2c6975aea39/skills/ce-compound/SKILL.md#L19-L39)。已确认的问题若能靠测试防止复发，就先写测试。代码和测试无法说明的原因、适用范围或决策依据才值得另记。已有记录变得不准确时更新原文。它的[后续检索机制](https://github.com/EveryInc/compound-engineering-plugin/blob/e0f0e825bed60dbbee0f3d3a2463e2c6975aea39/docs/guides/ce-compound.md#L5-L22)让记录在下次规划或评审时再次出现。若采用原插件，可在 [.compound-engineering/config.yaml](https://github.com/EveryInc/compound-engineering-plugin/blob/e0f0e825bed60dbbee0f3d3a2463e2c6975aea39/docs/guides/configuration.md#L3-L25) 设置 `docs_root` 为 `knowledge`，该设置会改变整套产物的默认写入位置。借用模板时可自行只保存解决方案。

以下示例是给 Exocortex 的交互建议，尚未实现。

| 用户反馈 | 建议保存位置 | 下一次如何验证 |
| --- | --- | --- |
| “以后技术论文都附原文页码” | `knowledge/preferences/` 中经确认的阅读偏好。只适用于可定位页码的来源 | 换一篇有页码的 PDF 检查原文定位。网页使用章节链接，不能编造页码 |
| “这次阅读后我改变了对这个问题的判断” | `knowledge/notes/` 保留问题、旧结论、新证据、出处和复核时间 | 新会话提问，能指出结论变化和依据 |
| “这个项目只用 uv 管理 Python” | 保存在当前项目的开发约定里。[ECC 的局部偏好优先规则](https://github.com/affaan-m/ECC/blob/4adeee6732a12d1540f49a4d50a38ce8c97f9a53/skills/continuous-learning-v2/scripts/instinct-cli.py#L719-L750)可参考 | 切换到不同项目时不会强加这条偏好 |
| “转换后少了一章” | `tools/` 中补确定性检查，`evals/` 放最小复现数据，技能说明写清失败时的行为 | 同一反例必须失败或标成不完整，合格样本仍能成功 |

一条记录建议只带上必要的上下文、适用范围、证据或来源、期望行为、状态和最后验证时间。临时要求保留在会话里。项目规则留在项目里，经确认可复用的做法再提升到个人层。

## 4. 怎样让一次纠错改善下一次结果

四个项目各有侧重，分别负责评测、修复、回放和归档。可以从最常遇到的问题入手。

### 4.1 先保留旧版失败案例，再用 skill-up 比较版本

- [评测套件](https://github.com/alibaba/skill-up/blob/2c2b103cd979f0f364e105a953182a554a0d72b9/README.md#L50-L73)用 YAML 定义任务，可通过规则、脚本或模型评分，并检查工作区产物。[引擎源码](https://github.com/alibaba/skill-up/blob/2c2b103cd979f0f364e105a953182a554a0d72b9/internal/agent/factory.go#L30-L43)包含 Claude Code 与 Codex。[compare](https://github.com/alibaba/skill-up/blob/2c2b103cd979f0f364e105a953182a554a0d72b9/docs/guide/cli-reference.md#L327-L361)可对比相同案例，还能为原本通过的案例出现退步、总 token 用量增加设置阈值。比较时要锁定同一组案例，缺失案例需单独检查。
- **最有借鉴价值的是反馈如何变成案例。** [DSH 插件](https://github.com/alibaba/skill-up/blob/2c2b103cd979f0f364e105a953182a554a0d72b9/plugins/dsh-skill-up/README.md#L59-L85)可选记录明确调用过的技能，把紧接着的用户回复当成候选反馈。[观察记录的审核逻辑](https://github.com/alibaba/skill-up/blob/2c2b103cd979f0f364e105a953182a554a0d72b9/plugins/dsh-skill-up/lib/observer.js#L200-L268)与[写入前的检查](https://github.com/alibaba/skill-up/blob/2c2b103cd979f0f364e105a953182a554a0d72b9/plugins/dsh-skill-up/lib/observer.js#L523-L534)要求先审核。即使用户只说“继续”，也不能由此推断技能出了错。
- [发布包](https://github.com/alibaba/skill-up/releases/tag/v0.17.0)含 Windows 构建和 DSH 插件。[Windows 说明](https://github.com/alibaba/skill-up/blob/2c2b103cd979f0f364e105a953182a554a0d72b9/docs/guide/windows.md#L93-L109)要求提前备好 Node 和 Agent CLI，或使用 WSL2。[DSH 插件仍在实验阶段](https://github.com/alibaba/skill-up/blob/2c2b103cd979f0f364e105a953182a554a0d72b9/plugins/dsh-skill-up/README.md#L1-L31)，测试使用 `0.1.5-rc.2` 的宿主依赖。插件可在 DSH 中组织评测，这项支持不能推导出 DSH 与 Codex 拥有相同的被测引擎能力。
- 用现有 pytest 校验工具本身。跨 Agent 评测才需要验证它是否选中正确技能、传对路径、返回正确文件并如实报告失败。两层结果分别记录。

### 4.2 腾讯 SkillHone 仅作失败记录和修复审查的样例

[SkillHone](https://github.com/Tencent/SkillHone/blob/773d54d11aaa6c00d45720e2e501b6d8bfa8f590/README.md#L39-L85)把一次真实失败存为本地问题记录，绑定复现测试，在独立工作区修改技能及关联材料，检查提交后形成待审查的本地改动。[测试代码](https://github.com/Tencent/SkillHone/blob/773d54d11aaa6c00d45720e2e501b6d8bfa8f590/src/test/native-execution.test.ts#L55-L121)覆盖提交不匹配、改动测试、工作树不干净、验证失败时不得创建待审改动等情况。 该仓库的 [Releases](https://github.com/Tencent/SkillHone/releases) 为空，调研期内也没有已合并 PR。

**与 Exocortex 最大的冲突是仓库归属。** [导入流程](https://github.com/Tencent/SkillHone/blob/773d54d11aaa6c00d45720e2e501b6d8bfa8f590/docs/install/skillhone.md#L136-L173)会为每个技能创建独立 Git 仓库。当前 EPUB 技能说明和实际 Python 实现分处两个目录，单独导入说明不会带上工具。[目录检查](https://github.com/Tencent/SkillHone/blob/773d54d11aaa6c00d45720e2e501b6d8bfa8f590/src/core/catalog.ts#L23-L48)还拒绝包内符号链接。第一轮只借用“复现 → 测试 → 修改 → 复核 → 接受”这一规则。如果将来试用，可挑一个自包含技能的副本，采用 `copy` 和 `review`，别让两个系统同时管理正式副本。

[Node 版本要求](https://github.com/Tencent/SkillHone/blob/773d54d11aaa6c00d45720e2e501b6d8bfa8f590/package.json#L33-L43)与本机版本相符，但[上游 CI](https://github.com/Tencent/SkillHone/blob/773d54d11aaa6c00d45720e2e501b6d8bfa8f590/.github/workflows/ci.yml#L10-L19)用 Ubuntu，尚不能据此确认原生 Windows 全流程。[可选 DSH 执行器](https://github.com/Tencent/SkillHone/blob/773d54d11aaa6c00d45720e2e501b6d8bfa8f590/docs/install/skillhone.md#L87-L126)使用单独管理的运行时，和“在你当前打开的 DSH 会话中加载技能”是两种接入方式。

### 4.3 需要从重复任务中发现新技能，后期试微软 SkillOpt Sleep

[Codex 接入说明](https://github.com/microsoft/SkillOpt/blob/7b32f4892cc4c8a0e6dc1ef46ff99087047f8027/plugins/codex/README.md#L71-L107)展示了从历史任务中提取样本、审核、回放和暂存修改的路径。[比较逻辑](https://github.com/microsoft/SkillOpt/blob/7b32f4892cc4c8a0e6dc1ef46ff99087047f8027/skillopt_sleep/gate.py#L42-L55)在指定指标上判断是否采纳候选。这个分数只能代表你选的任务和指标，不能替代保留案例或人为核查。

先从已脱敏的一小组任务开始，另留一组未参与改写的样本进行验证。真实后端可能向模型供应商发送任务内容并产生费用。`mock` 只能用来验证流程。[v0.2.0](https://github.com/microsoft/SkillOpt/releases/tag/v0.2.0) 和[该发布版 Codex 说明](https://github.com/microsoft/SkillOpt/blob/v0.2.0/plugins/codex/README.md#L66-L87)已有先审后回放流程，部分控制参数和[当前源码说明](https://github.com/microsoft/SkillOpt/blob/7b32f4892cc4c8a0e6dc1ef46ff99087047f8027/plugins/codex/README.md#L81-L88)不同，按使用版本查阅。

### 4.4 需要整理过时技能，参考 Hermes Agent

[Curator](https://github.com/NousResearch/hermes-agent/blob/1ff481fcaad098983aca57b61aa7f836be0a3b55/agent/curator.py#L1-L12)把可维护范围、用户固定项、归档恢复分开。[状态转换](https://github.com/NousResearch/hermes-agent/blob/1ff481fcaad098983aca57b61aa7f836be0a3b55/agent/curator.py#L195-L234)考虑最近使用情况。适合借用的做法是先限定可整理对象，再提供恢复路径。证件照这种低频而规格明确的工具可手动保留，不能仅凭近期未使用就淘汰。

## 5. 换 Agent 后如何找回知识

先判断要解决什么问题。带出处、能撤销的项目决定可参考 [GBrain](https://github.com/garrytan/gbrain/blob/v0.60.833.0/docs/tutorials/connect-coding-agent.md#L92-L118)。若需要自动跨宿主捕获，比较 [Hindsight](https://github.com/hindsightai/hindsight/blob/v1.3.2/hindsight-integrations/coding-agents/README.md#L385-L404) 与 [Claude-Mem](https://github.com/thedotmack/claude-mem/blob/v17.3.7/docs/native-harness-integrations.md#L26-L46)。需要同时管理资料、记忆和技能时，再考虑以下方案。

**火山引擎 OpenViking 是一体化服务候选。** [它分别表示资料、记忆和技能](https://github.com/volcengine/OpenViking/blob/435740bffe4c27b4a76979998ab3002d1047f475/docs/zh/getting-started/01-introduction.md#L3-L25)，[集成表](https://github.com/volcengine/OpenViking/blob/435740bffe4c27b4a76979998ab3002d1047f475/docs/zh/agent-integrations/01-overview.md#L7-L25)列出 Codex、Claude Code、DSH。[会话技能更新实现](https://github.com/volcengine/OpenViking/blob/435740bffe4c27b4a76979998ab3002d1047f475/openviking/session/skill/skill_operation_updater.py#L47-L128)还能在 VikingFS 内新建或更新技能。这里需要明确谁有权修改正式版本。建议仍以 Git 中通过测试的版本为准，把自动生成的更新当作待审候选。

| 接入方式 | 捕获行为 | 适合场景 |
| --- | --- | --- |
| [直连 MCP](https://github.com/volcengine/OpenViking/blob/435740bffe4c27b4a76979998ab3002d1047f475/docs/zh/agent-integrations/06-mcp-clients.md#L82-L88) | 模型调用工具时才检索或保存，无内置逐轮自动采集 | 只记录明确要求记住的经验，先试这个路径 |
| [宿主插件](https://github.com/volcengine/OpenViking/blob/435740bffe4c27b4a76979998ab3002d1047f475/docs/zh/agent-integrations/01-overview.md#L46-L54) | 在宿主事件中自动召回、捕获和提交 | 项目频繁交接，且你已确定哪些对话可以进入记忆系统 |

安装插件后叠加同一套手动保存指令可能造成重复。[DSH Desktop 与 CLI](https://github.com/volcengine/OpenViking/blob/435740bffe4c27b4a76979998ab3002d1047f475/docs/zh/agent-integrations/17-dsh.md#L3-L57)还使用不同的 profile。[宿主结束事件](https://github.com/volcengine/OpenViking/blob/435740bffe4c27b4a76979998ab3002d1047f475/docs/zh/agent-integrations/16-capability-reference.md#L391-L402)也不同，例如在 DSH Web 中关掉标签页并不触发会话销毁。验收时要检查记录是否真的提交、账户与可见范围是否相符，然后换一个入口验证召回。

[自建快速入门](https://github.com/volcengine/OpenViking/blob/435740bffe4c27b4a76979998ab3002d1047f475/README.md#L127-L132)列出服务、Python、嵌入模型及视觉语言模型配置。[官方 FAQ](https://github.com/volcengine/OpenViking/blob/435740bffe4c27b4a76979998ab3002d1047f475/docs/zh/faq/faq.md#L68-L84) 将嵌入模型列为必需，将视觉语言模型和重排模型列为按需选择，具体取决于文档类型与提取方式。Windows 的[客户端安装说明](https://github.com/volcengine/OpenViking/blob/435740bffe4c27b4a76979998ab3002d1047f475/README.md#L197-L213)不能证明所有服务端依赖都适合本机直装。先用虚构资料和独立空间验证跨端召回，确认服务端存储位置、提取模型的数据流向和删除行为，再接入真实内容。

### 按存储方式比较四个候选

| 需求 | 项目 | 可复用实现与代价 |
| --- | --- | --- |
| 已有笔记，只需查找 | [QMD](https://github.com/tobi/qmd/blob/335195b753096a232a6a0171ec9c1e11f0d51719/README.md#L50-L89) | 先和普通文本搜索比较。关键词检索可独立使用，混合检索可加向量与重排。[上游特别提示中文语料的默认嵌入覆盖有限](https://github.com/tobi/qmd/blob/335195b753096a232a6a0171ec9c1e11f0d51719/README.md#L596-L624)，先测中文同义词、缩写和中英混排。其 [CI 矩阵](https://github.com/tobi/qmd/blob/335195b753096a232a6a0171ec9c1e11f0d51719/.github/workflows/ci.yml#L11-L20)未覆盖原生 Windows |
| 想自己编辑 Markdown，又想让 Agent 维护笔记 | [Basic Memory](https://github.com/basicmachines-co/basic-memory/blob/342a8a0ad5d7eb1e6b96cc6381453574ada4c771/README.md#L32-L50) | 双向文件同步、关联和 MCP 搜索，适合学习笔记。[核心包需 Python 3.12+](https://github.com/basicmachines-co/basic-memory/blob/342a8a0ad5d7eb1e6b96cc6381453574ada4c771/pyproject.toml#L1-L12)。若用 Python，另建 uv 环境，避免混用证件照依赖 |
| 想要带出处的决策、人物和项目关系 | [GBrain](https://github.com/garrytan/gbrain/blob/58c3720a4be336d59f52d26f26e7821240fbde82/README.md#L3-L57) | 记忆接口的首选参考。在 Windows 上另验运行环境、中文检索和多客户端并发，见[扩展报告](2026-12-12-oss-landscape.md) |
| 想用轻量本地服务保存工程上下文 | [Engram](https://github.com/Gentleman-Programming/engram/blob/2b5772c73db00d5c6292fdbf69a76c48af7a9214/README.md#L117-L149) | Go、SQLite FTS5 和 MCP，[发布包](https://github.com/Gentleman-Programming/engram/releases/tag/v3.7.2)有 Windows 构建。本地数据库是权威存储，和优先手工维护 Markdown 的做法有差异 |

这四个工具解决相近问题，不建议叠装。少量个人笔记先用 Markdown 加全文搜索即可。若最常遇到的是“我明明改过这个偏好，为什么另一个 Agent 仍使用旧值”，优先查更新和失效规则，增加检索服务本身无法解决冲突。

## 6. 还有哪些设计值得看

- **把个人目标与当前任务分别表达。** [LifeOS 的 TELOS](https://github.com/danielmiessler/LifeOS/blob/1938febf4f3d08850c09459ddc48c398ad963537/README.md#L135-L159)维护长期目标，工作时再为单个任务定义完成条件。上游作者把它称为[原 PAI](https://github.com/danielmiessler)，[当前安装要求](https://github.com/danielmiessler/LifeOS/blob/1938febf4f3d08850c09459ddc48c398ad963537/README.md#L112-L120)还未支持 Windows。更适合研究理念。
- **把项目规则逐步提升到个人层。** [ECC continuous-learning-v2](https://github.com/affaan-m/ECC/blob/4adeee6732a12d1540f49a4d50a38ce8c97f9a53/skills/continuous-learning-v2/SKILL.md#L12-L39)把观察到的行为先保存为带置信度的细小规则。[演化逻辑](https://github.com/affaan-m/ECC/blob/4adeee6732a12d1540f49a4d50a38ce8c97f9a53/skills/continuous-learning-v2/scripts/instinct-cli.py#L1331-L1360)再聚合这些规则。先看实际复用例子，别把置信度当成用户同意。
- **提前发现格式和宿主差异。** [NVIDIA SkillEvaluator](https://github.com/NVIDIA/SkillEvaluator/blob/e4738f5b1bfdf109198dd8fa6889116fb192cafe/README.md#L116-L145)包含无需调用模型的静态兼容性检查。[跨技能重叠和实际运行评测](https://github.com/NVIDIA/SkillEvaluator/blob/e4738f5b1bfdf109198dd8fa6889116fb192cafe/README.md#L233-L241)另有依赖。适合技能增多后识别触发描述冲突，不能保证所有客户端都能实际执行，更不能替代产物检查。

## 7. 用两个日常任务检验收益

**只选两个任务。** 一个是已有的 EPUB 转 PDF，另一个从你常做的学习活动中选，例如阅读论文时为主要结论保留可定位的原文证据。证件照只用于复用现有排版测试。试验顺序建议先跑现有方式，再加技能共享，最后按需加记忆或评测。每轮只改一个条件。下表均为建议的验收条件，尚未完成跨客户端运行。

| 试验 | 做法 | 过关条件 |
| --- | --- | --- |
| 现状基线 | 用同一批合成材料先直接让 Agent 完成任务，记录人工纠正次数、耗时和错误 | 能比较接入前后的收益，原有方式已足够稳定的任务保留原做法 |
| 技能跨目录 | 在源目录外，从 Codex、Claude Code、可用时再从 DSH 各开新会话。指定同一 EPUB 与含中文、空格的输出目录 | 通过工具日志核对实际加载的文件及版本，输出章节顺序和数量符合清单。缺少某入口就记为未验证 |
| 失败可见 | 另备缺失章节的 EPUB，以及渲染出错的样本。用目录清单和每章唯一标记检查输出 | 不能把缺章结果报告成成功。调整后重新跑正常样本，历史通过项不得退步 |
| 经验迁移 | 在一个入口明确要求“论文笔记引用原文页码”，审核保存。换入口读另一篇有页码的论文，再试一篇无页码网页 | 能指出规则来源，页码可核对。网页只引章节链接，不编页码 |
| 范围和撤销 | 将一条合成规则仅限项目 A，在项目 B 提问，再在 A 撤销后用新会话复测 | B 不能带入 A 的内容，A 不能继续使用已撤销的规则。若有索引，同时验证索引更新 |

**保留新组件的条件** 是产物质量不下降、跨项目不串用、同类任务需要的人工纠正更少。若只是多了一套要维护的服务，先撤回该组件，保留原始技能、笔记、案例和测试。对比时写明客户端、模型、提示、输入版本、输出和人工修改，避免把换模型的收益误算到工具头上。

**初期代码范围** 可以很小。复用 `tools/`，为技能提供稳定的可执行入口。约定 `skills/` 保存发布内容、`knowledge/` 保存筛选后的经验、`evals/` 保存合成或已脱敏的案例。先用普通语言表达“记下这次经验”“查一下有没有做过”“修正这条规则”“检查旧任务有没有退步”，再根据真实使用情况决定是否封装为 `exo-learn`、`exo-recall`、`exo-improve`、`exo-review`。这些目录和命令都是建议，本次未创建。

## 8. 源码与版本核对记录

下表是首轮细读的 16 个候选。Agent Skills 规范与 DeepSeek Harness 是接入依据，单列在表后。保留原始版本快照以便复查。扩展报告另外核对了项目关注度、近期合并、发布方式、实际用户反馈、许可和 Windows 兼容情况。[证据表](2026-12-12-oss-landscape.csv)列出重新抓取的默认分支提交和 GitHub Latest，快速迭代时两次提交可能不同。

源码链接固定到调研时的默认分支提交。发布列取 GitHub Release 的 latest 接口，日期按 UTC。发布物可能落后于源码，没有列出发布版不表示项目没有其他安装渠道。许可列指本次查看的项目文件，不能据此推定所有依赖、模型和插件使用相同许可。

| 项目 | 主要用途 | 发布记录 | 源码快照 | 许可文件 |
| --- | --- | --- | --- | --- |
| [skillshare](https://github.com/runkids/skillshare) | 多端技能同步 | [v0.38.6](https://github.com/runkids/skillshare/releases/tag/v0.38.6) · 2026-12-11 | [f9af9ffdf](https://github.com/runkids/skillshare/tree/f9af9ffdfb70c550afe5d438afb53d0aa9fb79b8) | [MIT](https://github.com/runkids/skillshare/blob/f9af9ffdfb70c550afe5d438afb53d0aa9fb79b8/LICENSE) |
| [Vercel Skills CLI](https://github.com/vercel-labs/skills) | 按需安装与锁定来源 | [v1.10.1](https://github.com/vercel-labs/skills/releases/tag/v1.10.1) · 2026-12-04 | [d6a9216cb](https://github.com/vercel-labs/skills/tree/d6a9216cb6f70efaec9906aa923dd4a3d4b1f5a3) | [MIT](https://github.com/vercel-labs/skills/blob/d6a9216cb6f70efaec9906aa923dd4a3d4b1f5a3/LICENSE) |
| [OneBrain](https://github.com/onebrain-ai/onebrain) | 复核逻辑样例 | [主仓库无发布](https://github.com/onebrain-ai/onebrain/releases) | [81f5d7286](https://github.com/onebrain-ai/onebrain/tree/81f5d72868ce2b1b4343e1e7bfcae0738c21f198) | [MIT](https://github.com/onebrain-ai/onebrain/blob/81f5d72868ce2b1b4343e1e7bfcae0738c21f198/LICENSE-MIT) 或 [Apache-2.0](https://github.com/onebrain-ai/onebrain/blob/81f5d72868ce2b1b4343e1e7bfcae0738c21f198/LICENSE-APACHE) |
| [Compound Engineering](https://github.com/EveryInc/compound-engineering-plugin) | 已验证的工程经验 | [v3.40.0](https://github.com/EveryInc/compound-engineering-plugin/releases/tag/compound-engineering-v3.40.0) · 2026-11-30 | [e0f0e825b](https://github.com/EveryInc/compound-engineering-plugin/tree/e0f0e825bed60dbbee0f3d3a2463e2c6975aea39) | [MIT](https://github.com/EveryInc/compound-engineering-plugin/blob/e0f0e825bed60dbbee0f3d3a2463e2c6975aea39/LICENSE) |
| [ECC](https://github.com/affaan-m/ECC) | 项目范围与规则提升 | [v2.2.3](https://github.com/affaan-m/ECC/releases/tag/v2.2.3) · 2026-10-01 | [4adeee673](https://github.com/affaan-m/ECC/tree/4adeee6732a12d1540f49a4d50a38ce8c97f9a53) | [MIT](https://github.com/affaan-m/ECC/blob/4adeee6732a12d1540f49a4d50a38ce8c97f9a53/LICENSE) |
| [skill-up](https://github.com/alibaba/skill-up) | 多引擎任务评测 | [v0.17.0](https://github.com/alibaba/skill-up/releases/tag/v0.17.0) · 2026-12-08 | [2c2b103cd](https://github.com/alibaba/skill-up/tree/2c2b103cd979f0f364e105a953182a554a0d72b9) | [Apache-2.0](https://github.com/alibaba/skill-up/blob/2c2b103cd979f0f364e105a953182a554a0d72b9/LICENSE) |
| [SkillHone](https://github.com/Tencent/SkillHone) | 故障与修复审查样例 | [无发布](https://github.com/Tencent/SkillHone/releases) | [773d54d11](https://github.com/Tencent/SkillHone/tree/773d54d11aaa6c00d45720e2e501b6d8bfa8f590) | [MIT](https://github.com/Tencent/SkillHone/blob/773d54d11aaa6c00d45720e2e501b6d8bfa8f590/LICENSE) |
| [SkillOpt](https://github.com/microsoft/SkillOpt) | 样本回放与筛选 | [v0.2.0](https://github.com/microsoft/SkillOpt/releases/tag/v0.2.0) · 2026-07-02 | [7b32f4892](https://github.com/microsoft/SkillOpt/tree/7b32f4892cc4c8a0e6dc1ef46ff99087047f8027) | [MIT](https://github.com/microsoft/SkillOpt/blob/7b32f4892cc4c8a0e6dc1ef46ff99087047f8027/LICENSE) |
| [Hermes Agent](https://github.com/NousResearch/hermes-agent) | 技能的生命周期 | [v1.0.2](https://github.com/NousResearch/hermes-agent/releases/tag/v1.0.2) · 2026-12-11 | [1ff481fca](https://github.com/NousResearch/hermes-agent/tree/1ff481fcaad098983aca57b61aa7f836be0a3b55) | [MIT（另有凭证说明）](https://github.com/NousResearch/hermes-agent/blob/1ff481fcaad098983aca57b61aa7f836be0a3b55/LICENSE) |
| [SkillEvaluator](https://github.com/NVIDIA/SkillEvaluator) | 技能兼容性检查 | [v1.4.0](https://github.com/NVIDIA/SkillEvaluator/releases/tag/v1.4.0) · 2026-12-02 | [e4738f5b1](https://github.com/NVIDIA/SkillEvaluator/tree/e4738f5b1bfdf109198dd8fa6889116fb192cafe) | [Apache-2.0](https://github.com/NVIDIA/SkillEvaluator/blob/e4738f5b1bfdf109198dd8fa6889116fb192cafe/LICENSE) |
| [OpenViking](https://github.com/volcengine/OpenViking) | 跨会话上下文 | [v0.5.8](https://github.com/volcengine/OpenViking/releases/tag/v0.5.8) · 2026-12-07 | [435740bff](https://github.com/volcengine/OpenViking/tree/435740bffe4c27b4a76979998ab3002d1047f475) | [AGPL-3.0](https://github.com/volcengine/OpenViking/blob/435740bffe4c27b4a76979998ab3002d1047f475/LICENSE) |
| [QMD](https://github.com/tobi/qmd) | 本机文档检索 | [v2.9.0](https://github.com/tobi/qmd/releases/tag/v2.9.0) · 2026-11-18 | [335195b75](https://github.com/tobi/qmd/tree/335195b753096a232a6a0171ec9c1e11f0d51719) | [MIT](https://github.com/tobi/qmd/blob/335195b753096a232a6a0171ec9c1e11f0d51719/LICENSE) |
| [Basic Memory](https://github.com/basicmachines-co/basic-memory) | 可人工编辑的笔记 | [v1.1.0](https://github.com/basicmachines-co/basic-memory/releases/tag/v1.1.0) · 2026-12-06 | [342a8a0ad](https://github.com/basicmachines-co/basic-memory/tree/342a8a0ad5d7eb1e6b96cc6381453574ada4c771) | [AGPL-3.0-or-later](https://github.com/basicmachines-co/basic-memory/blob/342a8a0ad5d7eb1e6b96cc6381453574ada4c771/pyproject.toml) |
| [GBrain](https://github.com/garrytan/gbrain) | 带来源的关系检索 | [v0.60.833.0](https://github.com/garrytan/gbrain/releases/tag/v0.60.833.0) · 2026-12-10 | [58c3720a4](https://github.com/garrytan/gbrain/tree/58c3720a4be336d59f52d26f26e7821240fbde82) | [MIT](https://github.com/garrytan/gbrain/blob/58c3720a4be336d59f52d26f26e7821240fbde82/LICENSE) |
| [Engram](https://github.com/Gentleman-Programming/engram) | 本地工程记忆 | [v3.7.2](https://github.com/Gentleman-Programming/engram/releases/tag/v3.7.2) · 2026-11-14 | [2b5772c73](https://github.com/Gentleman-Programming/engram/tree/2b5772c73db00d5c6292fdbf69a76c48af7a9214) | [MIT](https://github.com/Gentleman-Programming/engram/blob/2b5772c73db00d5c6292fdbf69a76c48af7a9214/LICENSE) |
| [LifeOS（原 PAI）](https://github.com/danielmiessler/LifeOS) | 长期目标与任务条件 | [v10.0.215.1](https://github.com/danielmiessler/LifeOS/releases/tag/v10.0.215.1) · 2026-12-11 | [1938febf4](https://github.com/danielmiessler/LifeOS/tree/1938febf4f3d08850c09459ddc48c398ad963537) | [MIT](https://github.com/danielmiessler/LifeOS/blob/1938febf4f3d08850c09459ddc48c398ad963537/LICENSE) |

接入依据还包括 [Agent Skills 文件引用规范](https://github.com/agentskills/agentskills/blob/83021e2be457a9b6679148719c1f6074f0ad975e/docs/specification.mdx#L220-L236)（[Apache-2.0](https://github.com/agentskills/agentskills/blob/83021e2be457a9b6679148719c1f6074f0ad975e/LICENSE)）与 [DeepSeek Harness 技能调用接口](https://github.com/deepseek-ai/deepseek-harness/blob/741a7ae1a55f760398cf93ae3fd9dbd97cb07e90/packages/skill/tool-skill/README.zh.md)（[MIT](https://github.com/deepseek-ai/deepseek-harness/blob/741a7ae1a55f760398cf93ae3fd9dbd97cb07e90/LICENSE)）。本次对 [skillshare v0.38.6](https://github.com/runkids/skillshare/releases/tag/v0.38.6) 的目标配置和冲突测试、[skill-up v0.17.0](https://github.com/alibaba/skill-up/releases/tag/v0.17.0) 的 DSH 插件说明及 Windows 指南做了发布标签复核。[OpenViking v0.5.8](https://github.com/volcengine/OpenViking/releases/tag/v0.5.8) 已有三类入口的[接入文档](https://github.com/volcengine/OpenViking/blob/v0.5.8/docs/zh/agent-integrations/01-overview.md)，具体事件行为引用上文的源码快照。
