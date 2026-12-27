# Exocortex

这个代码库收集了我个人日常所用的所有小工具。

## 使用本地工具

- [EPUB 转 PDF](tools/epub_to_pdf/README.md) 的高级入口按书中声明的阅读顺序验证章节。已有文件默认保留。
- [一寸照排版](tools/id_photo/README.md) 可将已裁好的照片排到一张 6 寸纸上。一张纸放不下时会说明实排数量和差额。
- [Windows 11 C 盘清理](tools/windows_disk_cleanup/README.md) 可只读预览临时文件和浏览器缓存，按需分析大目录、开发工具缓存与 NVIDIA 旧安装包。准备好独立环境后，双击 [cleanup.bat](tools/windows_disk_cleanup/cleanup.bat) 查看明细并自行确认。NVIDIA 共享安装包、回收站和系统维护需单独选择。

**在 Codex 里使用**　先按[技能发布与撤销](adapters/README.md)预览所需技能，核对共享位置，确认后部署到选定项目。审阅并合并[宿主调用约定](adapters/agent-guidance.md)，让客户端在安装核验失败时停止。客户端需能访问指定的工具根和各自的 uv 环境。新会话里只需说明要做的事。

- “把当前目录的 `sample.epub` 转成 `book.pdf`，告诉我转换结果。” 缺章时会指出失败位置。
- “把已裁好的一寸照 `portrait.png` 排 18 张在一张六寸横版纸上，输出 `sheet.png`。” 默认版式只能放 10 张，交付时会说明还差 8 张。
- “看看 C 盘有哪些缓存可以清理，大约占多少空间？” 已部署的 `windows-disk-cleanup` 技能返回分类估算和跳过原因。Agent 不执行删除。
- “C 盘快满了，帮我查查哪些大目录占空间。” 同一技能可用 `--analyze` 查看主要分类、剩余空间及 NVIDIA 历史安装包的筛选结果。目录占用和安装包估算有重叠。
- “记住这个项目的 EPUB 默认宽度是 1200px，依据是 T1。” 首次选择范围，换会话后直接说“把书转成 PDF”。如果只说“这次用 900px”，后续仍沿用项目偏好。
- “记住队列示例用双栈实现，出自合成讲义第 3 节。” 之后可以按主题查回，也可以指定保存的缺章案例让 Agent 复核和提建议。详见[本地经验与项目隔离](adapters/memory.md)。

[Codex 工具回归](evals/P1-codex.md)覆盖项目级技能和独立工作目录。验收使用一次性安装，未自动发布到你的项目或个人目录。宿主约定能提醒客户端在启动器拒绝后停止，无法限制有写入权限的程序另行创建文件。

**在 Claude Code 里使用**　使用同样的自然语言请求。建议按[会话级核验说明](adapters/README.md#claude-code-的调用后检查)启用结果检查，防止把上一次的有效文件误当成本次结果。[Claude Code 工具回归](evals/P1-claude-flash.md)记录了版本、实际模型、回调与已知限制。

**从外部工作区积累经验**　按[个人目录接入说明](adapters/README.md#只在个人目录接入外部工作区)给两端安装 `exo-learn` 和 `exo-recall`，业务仓库里无需放置文件。先说“复盘这次排障，先别保存”，选定后说“只把第一条保存到当前项目”。换客户端可说“在本项目找跟重试有关的笔记”，再选题名看正文和出处。不同 Git 工作树默认独立，[加入共享笔记](adapters/memory.md#同一-git-仓库的多个工作树)需逐个确认。详见[双向交接和对照实测](evals/external-workspace-results.md)。

查看[双端验收结果](evals/P1-results.md)了解哪些偏好能跨客户端复用、复测中遇到的问题和 DSH 待测项。只用 Codex 时，可查看[独立会话实测](evals/P1-sessions.md)。开发者可参考[工具回归基线](evals/P0-results.md)和[复测命令](evals/README.md)。

## 用 OpenSpec 推进变更

在仓库中打开新会话，直接告诉 Agent 你想做什么。例如“先检查现有提案，解释 EPUB 缺章时应该怎样处理，先别改代码”。[工作约定](AGENTS.md) 和 [项目配置](openspec/config.yaml) 规定了提案、实施和验收流程。

也可以显式选择技能。Codex CLI 用 `$openspec`，Claude Code 用 `/openspec`。新需求从 `openspec-propose` 开始，已有提案用 `openspec-update-change` 修订，获批后用 `openspec-apply-change` 实施。项目技能位于 [共享目录](.agents/skills/openspec/SKILL.md)。

在仓库根目录使用 OpenSpec 2.x CLI 查看进度和校验文档。

```sh
openspec list
openspec list --specs
openspec validate --all --strict --no-interactive
```

用 `openspec status --change <id>` 查看规划文档，用 `openspec instructions apply --change <id> --json` 查看实际任务进度。`<id>` 取自 `openspec list`。

CLI 升级后先运行 `openspec update --dry-run`，核对范围后再运行 `openspec update`。如果已打开的客户端仍显示旧技能，重启客户端并重新打开仓库。
