# Design

## Context

动机见 [proposal.md](proposal.md)，行为契约见 [spec.md](specs/curated-wiki-update/spec.md)。

当前可复用基础：
- **Exocortex 本地笔记只读层（`tools/exo/scope.py`、`history.py`、`worktree.py`、`storage.py`）**：`Store(ROOT)` 沿用 `EXOCORTEX_MEMORY_DIR` 与 `EXOCORTEX_TEST_MODE` 隔离；`Scope(store)`、`store.project(..., required=True, bind=False)` 与 `worktree.shared_scope(..., verify=True)` 支持严格只读解析 `personal` / `project` / `shared` 单一范围；`history.read(scope, topic)` 与 `history.current()` 区分当前有效记录、`superseded`/`withdrawn` 历史与工具偏好（`history.WIDTH`）。
- **P0/P1/P2 安全与格式基础件**：`tools/exo/wiki_snapshot.py` 提供 `derive_slug` 与敏感模式正则；`adapters/wiki_version_files.py` 提供 `Refused`、`local`、`isolated`、`outside_checkout`、`regular`、`validate_names`、`reference`、`UNSUPPORTED`、`V1_LIMITS`；`adapters/wiki_github_remote.py` 提供 ASCII 边界 `EXTRA_TOKEN_RE`；`tools/exo/files.py` 提供 `directory_lock`、`staged_file`、`_publish_new`。
- **包版本约束**：`tools/exo/release.py:tool_files()` 将 `tools/exo/*.py` 全部纳入 8 个已安装技能的 `tool_version` 摘要；因此 P3 应将全部新代码置于 `adapters/`，做到 `tools/` 与 `skills/` 零改动。

## Goals / Non-Goals

**Goals:**
- 提供纯标准库、零子进程、零网络的维护者本机 CLI（`adapters/wiki_update.py` + `adapters/wiki_update_draft.py`），实现 `draft`、`write`、`rollback` 三个显式操作。
- 严格区分“受控导出当前有效经验”、“白名单内查重预览”、“核准原子写入并外部留存上一版本”及“下游 P1/P0/P2 独立授权”，避免漏脱敏、夹带历史、同名/slug 冲突和写坏旧版。
- 兼容 Windows 本地盘与本机 WSL 2 Ubuntu 原生目录输入，不触碰 `tools/exo/`、`skills/`、日常 `~/.gbrain` 或目标 Wiki 的 `.git` 状态。

**Non-Goals:**
- 不提供客户端写入技能、自动采集或自动入库；不导出 Exocortex 完整修订历史、项目绑定或反馈事件。
- 不原地修改维护者已有白名单文件，不自动调用 `wiki_versions.py`、`wiki_ctl.py` 或 `wiki_github.py`。
- 不引入第三方 YAML/NLP 依赖，不调用在线或本地模型。

## Decisions

### 1. 模块落位与三子命令设计（`draft` / `write` / `rollback`）
- **决策**：新增 `adapters/wiki_update.py`（CLI 与状态机）和 `adapters/wiki_update_draft.py`（Exocortex 只读提取、轻量受控 Frontmatter 编解码、全量 DLP 与白名单内查重），零改动 `tools/exo/` 与 `skills/`。沿用 P1/P2 习惯，所有变更操作默认只预览，提供 `--approve <digest>` 才落盘：
  - `draft`：输入互斥 `--from-note`（单一范围当前有效 Exocortex 笔记）或 `--from-file`（维护者草稿）；不传 `--out` 时纯干跑核验，传 `--out <外部尚不存在文件>` 时经 `_publish_new` 原子写出脱敏草稿。对源笔记库与目标 Wiki 严格只读。
  - `write`：必填 `--source`、`--wiki-root`、`--draft`、`--target-path`、`--mode {create,update}`，并强制互斥 `--allowlist <path>` 或 `--new-wiki`（仅 `create` 允许 `--new-wiki`，防漏查重）；可选 `--images <path>`、`--allowlist-out <外部路径>`、`--backup-dir <外部目录>`（`update` 必填）；默认预览输出 `digest`，附 `--approve <digest>`（有告警须同时 `--accept-warnings`）才原子写入。
  - `rollback`：必填 `--source`、`--wiki-root`、`--backup-snapshot <外部回滚目录>`；默认预览核对备份完整性与当前目标页状态并输出 `digest`，附 `--approve <digest>` 才原子恢复上一版本。
- **替代方案**：将 `write` 拆为独立 `plan` 与 `apply`。复用单一 `write` 命令（默认 preview + `--approve`）可与 `wiki_versions.py` / `wiki_github.py` 保持一致的 `@args` 复核习惯，消除两次调用参数漂移风险。

### 2. Exocortex 当前有效笔记受控导出与受控 Frontmatter 元数据
- **决策**：
  - `--from-note` 必填 `--scope {project,personal,shared}`、`--topic`、`--record-id`（`project`/`shared` 另须 `--project-root`，严禁 `visible` 跨范围，且 `project` 以 `bind=False`、`shared` 以 `verify=True` 严格只读）。拒绝 `history.WIDTH` 工具偏好、`record["type"] != "note"`、已撤回/已替代旧 `record_id` 及同主题冲突记录，绝不读取 `feedback/`。
  - 在 JSON 回执 `export_limitations` 与草稿元数据 `export_scope_note` 中同时明示“仅导出选定的当前有效笔记，不包含更正/撤回历史、项目绑定、工具偏好与反馈事件，无法据此恢复完整历史”。草稿内剥离原始 `record_id`、`project_id`、`project_root`、`replaces` 链；仅在宿主本地回执的 `origin_audit` 中保留脱敏外的溯源摘要供维护者私下留档。
  - 使用标准库严格解析/序列化的受控单行 YAML Frontmatter 子集（位于页首 `---` 块，拒绝重复键、YAML 锚点/标签注入与多行任意结构）：必填 `title`（满足 P0 `_REAL_TITLE_FORBIDDEN`）、`source_kind`（`exocortex_note` | `maintainer_draft`）、`source_basis`、`revision_rationale`、`limitations`、`reviewed_at`（`YYYY-MM-DD` 或带显式时区 ISO-8601）、`revision`（正整数；`create` 须为 `1`，`update` 已有受控页须严格递增）；来源为笔记时附加 `source_scope` 与 `export_scope_note`；可选短标签数组 `tags`（最多 10 项）。
  - 全量脱敏预检在 `draft` 与 `write`（含锁内复核）均执行：硬阻断私钥、通用凭据、ASCII 边界 `EXTRA_TOKEN_RE`（`github_pat_`/`gh[ousr]_`）、`URL_USERINFO`、宿主机与项目/记忆/快照/备份敏感路径（Windows 与 WSL 双形态）、内部环境/测试标记、原始 HTML/嵌入与非法链接；`external_url` 与 `generic_local_path` 归入可审阅告警。

### 3. 允许清单内只读查重与 P0/P1 跨层兼容性门禁
- **决策**：
  - 严格只读取 `--allowlist` 列明的页面，绝不遍历目录或探测 `raw/`、`.git/`、`.gbrain/`、`.obsidian/` 与未获准文件。
  - 在写入前一次性校验所有下游约束：总页数 ≤ 100、Markdown 总量 ≤ 10 MiB、单页 ≤ 512 KiB、P1 `validate_names`（大小写与 Unicode NFC 冲突 → `path_collision`）、P0 `derive_slug` 归一化冲突（→ `slug_collision`）、相对链接与 `--images` 图片签名核验（→ `unapproved_link` / `image_signature`）。
  - 纯 stdlib 确定性查重：比较草稿与白名单现有页面的规范化标题、H1–H3 章节标题集合、CJK 双字切片 + ASCII/Unicode 词项 Jaccard 相似度及 `source_basis` 重叠，输出排序稳定的 `dedup_candidates`（仅含路径、slug、标题、命中原因与分数，不回显旧正文）。`create` 命中现有页精确规范化标题时硬阻断 `duplicate_title`；命中高文本相似度（`score >= 0.55`）列入 `warnings`（`high_similarity`），须维护者核实并显式 `--accept-warnings` 放行。

### 4. 外部预写备份目录保全上一版本与原子替换
- **决策**：`--mode update` 强制传入位于目标 Wiki、Git 仓库、工具仓库及受保护目录之外的 `--backup-dir`，而非强制依赖 P1 裸库或写入同目录 `.bak` 文件。
  - **原因**：不污染目标 Wiki 目录、不强耦合 P1 裸库存在性，且可在单次更新前就地原子写入并 `fsync` 核验 `previous.md` + `rollback.json`。
  - **执行顺序**：在按规范路径排序获取 `[wiki_root, backup_dir, allowlist_out.parent]` 的 `directory_lock` 后，锁内重算预览并比对 `digest` 与四态告警开关；`update` 先在 `--backup-dir` 独占落盘并 SHA-256 校验 `<source>-<prev_sha[:12]>-<utc>-<rand8>/`（含 `previous.md` 与 `rollback.json`），再核对目标文件身份、`st_mtime_ns` 与 `previous_sha256`（乐观并发），经同目录 `staged_file` 写入 `fsync` 校验后以 `os.replace`（Windows 对 `PermissionError` `winerror in (5, 32)` 做有界短重试）原子替换并写后回读。
  - **失败处置**：备份失败零触碰源页；替换失败复查原页仍为 `previous_sha256` 时报 `write_failed_previous_preserved` 并附 `backup_snapshot`；状态不明报 `verify_target` 且绝不删除已验备份。`create` 时若 `--allowlist-out` 独占发布失败，核验身份与哈希后回滚新建页及新建空子目录（无法确认则报 `verify_target`）。
  - `rollback` 校验 `rollback.json`、`previous.md`、`source` 与 `wiki_binding` 一致性，将当前目标页实际状态纳入预览 `digest`，经 `--approve` 原子恢复原字节并回读确认。

### 5. 下游分权衔接与 100% 离线测试策略
- **决策**：`wiki_update.py` 绝不调用子进程、网络、模型或 P0/P1/P2 模块的写入口；成功后返回可审计的 `next_steps` 与可选 `--allowlist-out` 供维护者分别独立运行 P1 `wiki_versions.py save`、P0 `wiki_ctl.py inspect-wiki` + `build-snapshot` 及 P2 `wiki_github.py push`。
- **测试策略**：
  - `evals/test_wiki_update.py`：全量离线单测覆盖导出排除、DLP 阻断、查重矩阵、路径/slug 冲突、乐观并发、双进程竞争、外部备份与失败注入回滚。
  - `evals/test_wiki_update_integration.py`：子进程挂载 `sys.addaudithook` 封锁 `socket.*`/`http.client.*`/`urllib.*`/`subprocess.Popen`，离线跑通 Exocortex 笔记 → `draft` → `write` → `rollback` → 手工串联 P1/P2 本地裸远端闭环；并设以 `EXO_GBRAIN_BIN` 为开关的 WSL 实验室用例，验证更新后页面经 P0 `wiki_ctl.py` 冻结快照并按来源查回更新正文。

## Risks / Trade-offs

- **[风险] 维护者误把未充分脱敏的业务专有名词写入草稿** → 正则 DLP 只能阻断凭据、密钥、敏感路径和内部标记，无法识别全部语义化业务代号；通过 `draft` 显式展示脱敏核验清单、强制填写 `source_basis`/`limitations` 与 `write` 二次预览摘要降低误写风险。
- **[风险] 词项 Jaccard 查重对同义改写存在漏报** → 本阶段严禁调用在线模型或嵌入服务；通过精确标题阻断 + 章节标题交集 + CJK 双字/词项 Jaccard 组合作为离线确定性基线，最终去重决定由维护者结合预览列表确认。
- **[风险] 同盘外部 `--backup-dir` 无法替代异地备份** → `--backup-dir` 仅保证单次更新失败或误写时可立即原样回滚；长期版本留痕与异地容灾仍须维护者分别授权执行 P1 本地版本保存与 P2 GitHub 备份。
- **[风险] 外部程序在写入窗口内并发修改源 Wiki** → `directory_lock` 仅约束协作进程；通过在替换前复核目标文件 `directory_id`/inode、`st_mtime_ns` 与 `previous_sha256` 并在替换后回读校验，及时拦截并发漂移。

## Migration Plan

1. 提案经维护者评审批准后，在独立分支/worktree 按 TDD 实现 `adapters/wiki_update_draft.py`、`adapters/wiki_update.py`、`adapters/wiki-update.md` 与 `evals/test_wiki_update*.py`，全部离线回归、固定程序 WSL 专项与 OpenSpec 严格校验通过后方才验收。
2. 首次面向真实本地 Wiki 演练前，由维护者另行确认单个目标 Wiki、允许清单、独立外部备份目录与拟纳入草稿；更新后按需分别手工授权 P1、P0、P2 流程。
3. **回退策略**：单次更新可通过 `wiki_update.py rollback` 凭外部 `backup_snapshot` 原子恢复上一版本；整体停用只需停止调用 `wiki_update.py`，既有 Exocortex 笔记、P0/P1/P2 契约及全部已安装技能均不受影响。

## Open Questions

以下产品口径选项在**提案评审阶段**供维护者确认（当前提案已按最保守默认值写入，若需调整可通过 `openspec-update-change` 同步）：
1. **子命令形态**：采用 `draft` + `write`（默认只读预览，`--approve <digest>` 执行，对齐 P1/P2）+ `rollback`（默认预览，`--approve` 执行），还是将 `write` 显式拆为 `plan` 与 `apply`？
2. **更新时的上一版本保全机制**：`--mode update` 强制要求独立外部 `--backup-dir`（零污染源 Wiki、不强耦合 P1），还是改为强制校验已有 P1 本地裸库最新提交？
3. **受控 Frontmatter 与已有旧页字段**：采用固定白名单单行 YAML Frontmatter（`title`、`source_kind`、`source_basis`、`revision_rationale`、`limitations`、`reviewed_at`、`revision`、可选 `tags`）；更新非本工具创建的已有旧页时，是否需要允许保留少量非敏感自定义 Frontmatter 键，还是统一收敛至受控白名单？
4. **查重阻断与告警阈值**：`create` 命中现有白名单页精确规范化标题硬阻断（`duplicate_title`），高相似度（Jaccard ≥ 0.55）作为 `--accept-warnings` 告警（`high_similarity`），其余候选列示并纳入 `digest`——是否符合预期？
