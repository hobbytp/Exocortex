# Design

## Context

截至 2026-12-26，[add-scoped-wiki-lookup](../2026-12-26-add-scoped-wiki-lookup/design.md) 已完成断网合成库和临时 Codex 实验室的全部 7 项任务，离线与 Wiki 专项测试去重后 265 项全通过。针对下一步推进真实本地 Markdown Wiki（首期面向 `~/wiki-sd-wan` 的用户核准子集）小范围只读接入，已完成三项只读技术审计：

1. **当前代码中的合成限制**：`tools/exo/wiki.py` 强制 `manifest["synthetic"] is True`，标题正则拒绝 `/`，正文路径正则会误拒含 `/root/`、`C:\` 或 `\\` 的正常技术文档，`lab_binding()` 强制 4 个目录作为 `%TEMP%` 下的同级子目录且锁定 `<home>/.codex/skills`，`_authorize()` 禁止环境变量中出现 `EXOCORTEX_MEMORY_DIR`；`tools/exo/` 尚无生产离线快照构建器与本机宿主授权 CLI。
2. **本机 Codex 接收端现状（只读脱敏盘点）**：Windows `codex-cli 0.179.0` 默认走 OpenAI ChatGPT 托管后端（`auth_mode = "chatgpt"`、`model = "gpt-6.3-astra"`），默认 `%USERPROFILE%\.codex\config.toml` 开启了内置记忆（`memories = true`、`generate_memories = true`、`use_memories = true`）及多项钩子/远端 MCP；个人技能目录当前未安装任何 Exocortex 技能；`.agents/skills` 被 `adapters/publish.py` 视为 Codex 与 DSH 共用目录，不可用于 Codex 独占的 `exo-wiki`。
3. **源 Wiki 与 Windows 稳定性**：`~/wiki-sd-wan` 为非 Git 目录，包含 `concepts`（18 `.md`）、`entities`（2 `.md`）、`raw`（6 `.md`）、`sources`（1 `.md`）与根目录（3 `.md`），另含图片与设备树附件（审计未读取任何正文）；日常 `~/.gbrain` 仅含无本地路径的 `default` 来源，不能用来证明项目边界。此外，全量回归中旧 EPUB 启动测试（`evals/test_launch.py`）偶发 Windows 拒绝临时目录重命名，根因定位为 `adapters/publish.py:_swap()` 在 Windows 下调用 `Path.rename` 未处理杀软/索引器或刚退出子进程导致的瞬时 `WinError 5/32`。

## Goals / Non-Goals

**Goals:**
- 提供离线、只读、显式白名单驱动的单源快照构建器，从本地 Markdown 目录冻结出独立 PGlite 快照归档与可审阅清单，不读取 `~/.gbrain`、不写源目录、不产生外网流量。
- 让 `exo-wiki` 在完整保留 `synthetic: true` 合成契约的同时，支持 `synthetic: false` 真实只读模式：允许技术标题 `/`、以双端 `body_sha256` 替代正文路径正则误杀、支持真实 Codex 独占目录（优先独立 `CODEX_HOME`）、允许与不重叠的 `EXOCORTEX_MEMORY_DIR` 共存。
- 提供无第三方依赖的本机宿主操作 CLI（`adapters/wiki_ctl.py`），降低手工拼装 `manifest.json`、`targets.json`、`grant.json` 与独立 `CODEX_HOME` 无记忆配置的出错风险，同时保持逐次授权与人工预览发布。
- 消除 `adapters/publish.py:_swap()` 在 Windows 下的瞬时目录重命名竞态，不改变 `tool_version` 计算规则。

**Non-Goals:**
- 不直接挂载日常 `~/.gbrain/brain.pglite`，不在查询时动态导入、补索引、触发向量嵌入或回写源 Wiki。
- 不自动选择或读取 `~/wiki-sd-wan` 中的真实公司页面，不自动发布到日常 `~/.codex/skills` 或 `.agents/skills`。
- 不修改 `exo-recall` 自动扩查策略，不接入 Claude Code/DSH，不提供常驻守护进程或 Web UI，不纳入 GitHub 备份与推送。

## Decisions

### 1. 离线白名单单源快照构建（`tools/exo/wiki_snapshot.py` + `wiki_guest.py` `build` 模式）
- **决策**：拒绝从日常 `~/.gbrain` 按文件名反推归属，改为离线从用户显式列出的相对 `.md` 路径白名单构建独立单源冻结快照。宿主机侧 `tools/exo/wiki_snapshot.py` 逐段调用 `check_plain()` 校验源路径，拒绝符号链接、Windows 联接/重解析点、硬链接、`..`、`:`、非 `.md` 文件、以及 `raw/`、`attachments/`、`.git/`、`.gbrain/` 等非发布目录；限制单文件大小（512 KiB）和批次上限（100 页 / 10 MiB）；生成确定性规范 `slug`（处理空格与点号并做冲突检测）与离线敏感/路径预检报告。隔离端在 `tools/exo/wiki_guest.py` 内新增生产级 `"build"` 模式（不再依赖 `evals/wiki_lab.py`），在 `unshare -Urnmipf` + `tmpfs 1536M` + `chroot` + `setpriv --bounding-set=-all --no-new-privs` + SHA-256 固定校验的 GBrain 0.60.887.0 下执行 `init --pglite --no-embedding --non-interactive --no-git --db-only`、`sources add`、逐页 `put` 与 `get --json`，校验 `id`/`slug`/`source_id`/`resolved_slug is None`/`content_hash`，计算 `body_sha256 = sha256(compiled_truth.encode("utf-8"))`，将 `manifest` 与 `.gbrain` 打包到 fd 3，宿主机原子重命名为 `<EXO_WIKI_SNAPSHOTS>/<sha256>`（只读权限 `0o400`），并另行写出目录外的快照目录文件（catalog JSON）。`wiki_runtime.build_snapshot()` 按页数动态放宽构建超时 `max(300, min(900, 120 + 10 * len(pages)))`。
- **替代方案**：直接读取 `~/.gbrain` 并按 `source_path` 过滤。因默认库混用 `default` 来源、可能被日常更新改写且违反 Q1/Q4 单源与零触碰要求，予以放弃。

### 2. 真实模式清单与双端 `body_sha256` 完整性门禁
- **决策**：在 `tools/exo/wiki.py` 中用 `type(manifest["synthetic"]) is bool` 严格区分合成模式（`True`）与真实模式（`False`），继续拒绝 `1`/`0` 等非布尔值。
  - `synthetic: true`：100% 沿用既有 4 键页面清单（`id`, `slug`, `title`, `content_hash`）、`lab_binding()`、`EXOCORTEX_MEMORY_DIR` 禁用检查与既有正文路径正则，确保 `evals/test_wiki*.py` 零回归。
  - `synthetic: false`：要求每页具备 5 键（追加 64 位小写十六进制 `body_sha256`）。标题允许常规技术 `/`（如 `Active/Active 组网`、`BGP/MPLS 切换`），但继续拒绝控制字符、反斜杠 `\` 与路径前缀（`[a-z]:/`、`/(Users|home|root)/`、`~/`、`../`、前导 `/`）。查询端与宿主端均验证 `sha256(body) == page["body_sha256"]`，以此替代 `execute()` 中会误拒 `/root/`、`C:\`、`\\` 代码块的正文路径正则；配合构建期离线 DLP 预检（硬阻断私钥、凭据模式、宿主机私密路径、NUL/非 UTF-8；对普通路径示例、外链或白名单外链接给人工确认告警，需 `--accept-warnings` 放行），在防泄露与技术文档可用性间取得平衡。
- **替代方案**：仅放宽正文正则或删除检查。单纯删正则会失去宿主端防错误流误渗入保护；采用 `body_sha256` 双端加密校验既杜绝未核准正文，又不误杀真实技术 Markdown。

### 3. Codex 独占目录绑定与 `EXOCORTEX_MEMORY_DIR` 共存
- **决策**：在 `tools/exo/wiki.py` 提供 `wiki_binding(root, config, state, physical)`，按 `manifest["synthetic"]` 分派至 `lab_binding()` 或 `real_binding()`。`real_binding()` 允许目录位于 `%TEMP%` 之外，但严格要求：
  - `config` 不含 `memory_dir`，且当前进程未设置 `EXOCORTEX_TEST_MODE`。
  - `session`、`project`、`home`、`state` 均为规范实体目录（`check_plain` + `resolve()` + `directory_id`），`session` 不得等于 `home`，且不得与 `project`、`root`、`state`、`physical`、`EXO_WIKI_SNAPSHOTS` 或 `EXOCORTEX_MEMORY_DIR` 重叠；`project` 不得等于 `home` 且不得与 `session`/`state`/`physical` 重叠。
  - `physical` 必须为 Codex 独占目录：`home / ".codex" / "skills"`、`project / ".codex" / "skills"` 或 `config["codex_home"] / "skills"`（需在 `adapters/publish.py` 中为可选 `codex_home` 增加显式 Codex 观察位置与规范路径检查）。`.agents/skills` 继续因 Codex/DSH 共用而被 `publish.py` 拒绝。
  - 运行期 `_authorize()` 在 `synthetic: false` 下允许 `EXOCORTEX_MEMORY_DIR` 存在，前提是不与 `session` 或 `EXO_WIKI_SNAPSHOTS` 重叠，且严禁 `EXOCORTEX_TEST_MODE`；`exo-wiki` 不导入 `exo.memory`，`wiki_runtime` 仍以极简环境启动 WSL。
- **替代方案**：强制真实模式也禁用 `EXOCORTEX_MEMORY_DIR`。会阻断同时启用本地项目笔记的日常 Codex 会话，已由用户确认允许不重叠共存。

### 4. 独立 `CODEX_HOME` 无长期记忆配置与宿主操作 CLI（`adapters/wiki_ctl.py`）
- **决策**：新增仅依赖 Python 标准库的 `adapters/wiki_ctl.py`，覆盖 `inspect-wiki`、`build-snapshot`、`init-session`、`grant-search`、`grant-read`、`status`、`reset-session`。
  - `init-session` 支持生成或校验独立 `CODEX_HOME` 目录及其最小 `config.toml` 模板，显式关闭内置记忆（`[features] memories = false`、`[memories] generate_memories = false`、`use_memories = false`），避免将 Wiki 内容留存在客户端长期记忆中；同时输出供 `adapters/publish.py preview/publish` 使用的 `targets.json`，CLI 自身永不自动发布。
  - `grant-search` / `grant-read` 复核已激活发布、清单哈希、无 `wiki.inflight` 残留，以及（选读时）对应的未消费 `<search_run_id>.ok` 标记，原子写入 `grant.json` 并输出 `run_id`、`EXOCORTEX_WIKI_GRANT` 与单次调用参数（兼顾批处理注入与交互会话由人工显式提供本次授权令牌）。
  - `reset-session` 拒绝在发布仍处于激活状态时直接清除 `wiki.inflight`，强制遵循 Q4「先 `preview-revoke` / `revoke` 撤销发布，再确认无残留后销毁或重置会话」。

### 5. Windows `_swap()` 有界短重试（`adapters/publish.py`）
- **决策**：在 `adapters/publish.py:_swap()` 中封装 `_rename_path(src, dst)`，仅当 `os.name == "nt"` 且捕获 `PermissionError` 且 `getattr(exc, "winerror", None) in (5, 32)` 时，在 `directory_lock` 保护下做短退避重试（例如最多 10 次、间隔 0.05s–0.2s，总计约 1.5s），其余异常立即抛出。因 `adapters/publish.py` 不在 `tools/exo/release.py:tool_files()` 内，该修复不会触发 `tool_version` 变更。

### 6. 四份锁定接口契约与并行开发拆分
为支持批准后 4 个 worker 并行开发且零文件冲突，锁定以下模块接口契约：
1. **清单与页面校验契约（`tools/exo/wiki.py`）**：导出 `validate_page(page, *, synthetic: bool)` 与 `wiki_binding(root, config, state, physical)`；`active.json["wiki"]` 新增 `synthetic: bool` 键。
2. **离线构建运行契约（`tools/exo/wiki_runtime.py` + `wiki_guest.py`）**：导出 `build_snapshot(source: str, staged_pages: list[dict], snapshots_dir: Path) -> dict`（返回 `{"source": source, "snapshot": sha256, "pages": [...]}`），`wiki_guest.py` 支持 `"build"` 动作并校验 `body_sha256`。
3. **快照目录契约（`tools/exo/wiki_snapshot.py`）**：导出 `inspect_allowlist(...)` 与 `freeze_snapshot(...)`，写出 catalog JSON `{"source": str, "snapshot": str, "pages": [{"id", "slug", "title", "content_hash", "body_sha256"}], "source_files": [{"slug", "relative_path", "sha256"}], "warnings": [...]}`（不落在 `EXO_WIKI_SNAPSHOTS` 目录内）。
4. **宿主 CLI 契约（`adapters/wiki_ctl.py`）**：消费上述 catalog JSON 与 `adapters/publish.py` 预览/发布接口，不复制校验逻辑。

## Risks / Trade-offs

- **[风险] 外部模型传输边界**：即使独立 `CODEX_HOME` 关闭了本地内置记忆，若该配置仍连接到 OpenAI 托管后端，用户选读的 Wiki 标题与正文仍会发往外部模型服务 → **缓解**：默认关闭且按页显式白名单构建快照，仅放入经维护者核准的低敏页面；在 `adapters/wiki.md` 与 `init-session` 输出中显著提醒核对当前模型端点与登录配置；不得向未核准外部端点交付涉密页面。
- **[风险] 共享 `tools/exo/` 导致 `tool_version` 变更**：新增 `tools/exo/wiki_snapshot.py` 和修改 `tools/exo/wiki*.py` 会改变所有技能包的 `tool_version` → **缓解**：当前只读审计已确认本机个人目录未安装任何 Exocortex 技能；现有测试均动态计算摘要，文档中明示已有安装需重新预览发布或使用独立 worktree。
- **[风险] GBrain 0.60.887.0 对特殊 Markdown/slug 行为差异**：真实技术文档包含 YAML frontmatter、中文标题、`/`、代码块和特殊符号 → **缓解**：WS2 增加覆盖中文、`/` 标题、frontmatter、`/root/`、`C:\`、`\\` 的真实 WSL 夹具测试，在接触真实 `~/wiki-sd-wan` 之前实测 GBrain 0.60.887.0 行为。
- **[风险] 交互式 Codex 会话更新单次授权令牌的摩擦**：已启动的交互 TUI 无法从外部修改进程环境变量 → **缓解**：保持 `EXOCORTEX_WIKI_GRANT` 校验不变以保证宿主强边界；`adapters/wiki_ctl.py` 清晰输出本次命令片段及一次性环境变量值，支持批处理自动注入和交互式显式复制。

## Migration Plan

1. **开发与回归验证**：在当前分支按 4 个零冲突并行 worker 完成实现与测试，执行 `evals/run.py` 全量离线回归、带 `EXO_GBRAIN_BIN` 的 Wiki 专项测试（含真实格式 Markdown 夹具）以及 `openspec validate --all --strict --no-interactive`。
2. **首期小范围试点（另行确认白名单后执行）**：
   - 使用 `adapters/wiki_ctl.py inspect-wiki` 对用户指定的 `~/wiki-sd-wan` 小范围白名单（如少量低敏 `concepts/` 页面）执行离线预检并审阅报告。
   - 经用户确认后执行 `build-snapshot` 冻结单源快照（如 `source=wiki-sd-wan`）。
   - 使用 `init-session` 创建独立会话目录和关闭内置记忆的独立 `CODEX_HOME`，按 `adapters/publish.py preview` → 人工核对 → `publish` 仅发布 `exo-wiki`。
   - 演练一次查找、一次选读、越界拒绝与 `wiki.inflight` 恢复。
3. **回退策略**：执行 `adapters/publish.py preview-revoke` → `revoke` 撤销 `exo-wiki` 安装，验证技能消失且 `active.json` 恢复原状，随后销毁独立 `CODEX_HOME`、会话目录和冻结快照归档。日常 `~/.gbrain`、源 `~/wiki-sd-wan` 和个人日常 `~/.codex` 全程不被修改。

## Open Questions

以下为**代码开发完成后、接入真实 `~/wiki-sd-wan` 前**由用户确认的运维输入（不阻塞本次开发）：
1. 首期小范围试点拟纳入白名单的具体 `~/wiki-sd-wan` 相对文件路径列表（例如 2–5 篇低敏概念页）及展示代称（`alias`）。
2. 独立 `CODEX_HOME` 所使用的模型配置（复用现有 OpenAI 账号配合低敏白名单，或改用指定的备选模型配置文件）。
