# Tasks

## 1. 真实模式授权、Codex 独占绑定与 Windows 切换重试（并行分支 WS1：`wiki-auth`）

- [x] 1.1 在 `tools/exo/wiki.py` 新增 `validate_page(..., synthetic=...)`、`real_binding()` 与 `wiki_binding()`，支持 `synthetic: false` 清单（强制布尔值与 `body_sha256`）、技术标题 `/`（继续拒绝 `\` 与路径前缀）、真实模式双端 `body_sha256` 正文核验、Codex 独占目录（`<CODEX_HOME>/skills`、`<home>/.codex/skills`、`<project>/.codex/skills`）及不重叠 `EXOCORTEX_MEMORY_DIR` 共存（禁止 `EXOCORTEX_TEST_MODE`），完整保留 `synthetic: true` 原契约（R2、R3）。
- [x] 1.2 在 `adapters/publish.py` 接入 `wiki_binding()` 与可选 `codex_home` 观察位置（继续阻断共享 `.agents/skills`），并为 `_swap()` 增加 Windows 平台仅限 `PermissionError`（`winerror in (5, 32)`）的有界短重试（R3、R5）。
- [x] 1.3 新增 `evals/test_wiki_real_auth.py`，以 TDD 方式覆盖真实模式清单校验、斜杠标题、`/root/` 与 `C:\` 与 `\\` 正文 `body_sha256` 放行与篡改拒绝、Codex 独占绑定、`EXOCORTEX_MEMORY_DIR` 共存/重叠拒绝、`EXOCORTEX_TEST_MODE` 拒绝以及 `_swap()` `WinError 5/32` 重试，并回归 `test_wiki.py` 与 `test_publish.py`（R2、R3、R5）。

## 2. 离线白名单快照构建器与隔离 Build 模式（并行分支 WS2：`wiki-snapshot`）

- [x] 2.1 在 `tools/exo/wiki_snapshot.py` 实现只读白名单校验（逐段 `check_plain`、拒绝符号链接/联接/硬链接/`..`/`:`/非 `.md`/`raw/`/`attachments/`/`.git/`/`.gbrain/`、文件与批次大小上限）、确定性 `slug` 规范化与冲突检测，以及离线 DLP/路径预检（硬阻断私钥/凭据/宿主机私密路径，可审阅告警须 `--accept-warnings` 放行）（R1）。
- [x] 2.2 在 `tools/exo/wiki_guest.py` 与 `tools/exo/wiki_runtime.py` 新增生产 `"build"` 模式与 `build_snapshot()`（动态构建超时、断网隔离命名空间、固定 GBrain 0.60.887.0 SHA-256、验证 `resolved_slug is None` 与 `body_sha256` 并在 `body()` 双端校验、原子落盘只读 `<EXO_WIKI_SNAPSHOTS>/<sha256>` 与外部 catalog JSON），保留既有 `evals/wiki_lab.py` 路径不变（R1、R2）。
- [x] 2.3 新增 `evals/test_wiki_snapshot.py`，覆盖离线白名单拒绝项、DLP 阻断/告警与 catalog 校验，并加入依赖 `EXO_GBRAIN_BIN` 的真实 WSL Markdown 夹具集成测试（中文路径与标题、`/` H1 标题、YAML frontmatter、含 `/root/`/`C:\`/`\\` 代码块），回归 `test_wiki_runtime.py` 与 `test_wiki_integration.py`（R1、R2）。

## 3. 本机宿主操作 CLI（并行分支 WS3：`wiki-ctl`）

- [x] 3.1 新增无第三方依赖的 `adapters/wiki_ctl.py`，实现 `inspect-wiki`、`build-snapshot`、`init-session`（生成关闭 `memories`/`generate_memories`/`use_memories` 的独立 `CODEX_HOME` 配置与 `targets.json`，不自动发布）、`grant-search`、`grant-read`、`status` 与 `reset-session`（发布激活时拒绝清除 `wiki.inflight`）（R4）。
- [x] 3.2 新增 `evals/test_wiki_ctl.py`，离线验证从 `inspect-wiki`、`init-session`、人工 `publish.py preview/publish`、逐次 `grant-search`/`grant-read` 到 `wiki.inflight` 阻断及撤销后恢复的完整闭环，核对不保存正文、不泄露路径（R4）。

## 4. 技能说明、宿主约定与接入文档（并行分支 WS4：`wiki-docs`）

- [x] 4.1 更新 `skills/exo-wiki/SKILL.md`（保持 `release.validate_source()` 校验通过）、`adapters/agent-guidance.md`、`.gitignore`（忽略 `.codex/skills/exo-wiki/` 与 `.agents/skills/exo-wiki/`）、`adapters/README.md`，并新增 `adapters/wiki.md` 说明离线快照冻结、独立 `CODEX_HOME` 无记忆配置、外部模型传输边界核对、逐次授权与撤销回退，运行 `test_packages.py` 核对包校验通过（R3、R4）。

## 5. 联调验收与全量回归

- [x] 5.1 合并四个并行分支并在独立目录执行端到端离线回归（`evals/run.py`）与带 `EXO_GBRAIN_BIN` 的全套 `test_wiki*.py`（含真实风格 Markdown 夹具与真实 Codex CLI `skills/list` 独立 `CODEX_HOME` 发现/撤销检查），核对原有合成测试与全部离线套件零回归（R1–R5）。
- [x] 5.2 运行 `openspec validate add-readonly-local-wiki --strict --no-interactive` 与 `openspec validate --all --strict --no-interactive`，补充验收记录至 `evals/readonly-local-wiki.md` 并核对 `~/.gbrain`、`~/wiki-sd-wan` 与个人 `~/.codex` 均未改动（R1–R5）。

## Workflow follow-up

- 代码实施与回归验收完成后，再由用户确认首期 `~/wiki-sd-wan` 真实白名单文件清单、展示代称与独立 `CODEX_HOME` 模型配置，执行真实小范围只读试点与发布。
- 本次变更仍不涵盖 Markdown 的 GitHub 存储与恢复、自动回写 Wiki 或 Claude Code/DSH 接入，需另行立项确认。
