# Tasks

以下条目仅用于提案获批后的实施。全部开发与自动化验证使用隔离临时合成库，禁止在未获另行授权时触碰真实 Wiki、真实 Exocortex 记忆库或真实 GitHub 仓库。

## 1. 受控草稿准备、当前有效笔记导出与脱敏核验（U1、U5）

- [x] 1.1 在 `evals/test_wiki_update.py` 先写失败用例，实现 `adapters/wiki_update_draft.py` 的受控单行 YAML Frontmatter 解析与序列化、全量本地脱敏与 DLP 预检（私钥、通用凭据、ASCII 边界 `github_pat_`/`gh[ousr]_` 含紧邻中文与下划线、`URL_USERINFO`、宿主机与项目/记忆/快照/备份敏感路径的 Windows/WSL 双形态、内部标记、不支持的 HTML/嵌入及标题合规校验）。验证错误回执零正文、零凭据回显（U1、U5）。
- [x] 1.2 在 `evals/test_wiki_update.py` 先写导出隔离与排除用例，实现 `--from-note`（单一 `project`/`personal`/`shared` 范围只读读取 `history.current()`，严禁 `visible`，`bind=False`/`verify=True`）与 `--from-file` 草稿准备逻辑。验证拒绝已替代/撤回旧 `record_id`、同主题冲突记录与 `epub-to-pdf.width_px` 工具偏好，严格排除 `history.rows` 旧文与 `feedback/`，剥离草稿内的 `record_id`/`project_id`/项目路径，并在回执和草稿元数据中附带导出局限声明；传 `--out` 时仅以独占方式写出到外部尚不存在的文件（U1、U5）。

## 2. 目标单库白名单查重、兼容碰撞与只读预览（U2、U5）

- [x] 2.1 在 `evals/test_wiki_update.py` 先写路径、白名单隔离与碰撞失败用例，实现 `adapters/wiki_update_draft.py` 的白名单内只读扫描与查重分析器及 `adapters/wiki_update.py write` 默认预览。覆盖 `--mode create`/`update`、`--allowlist` 与 `--new-wiki` 互斥、总页数/总字节上限、P0 `derive_slug` 冲突、P1 大小写与 Unicode NFC 冲突、相对链接与 `--images` 图片签名校验、精确规范化标题阻断（`duplicate_title`）、高相似度告警（`high_similarity`）及排序稳定 `dedup_candidates`。用哨兵与不可读陷阱文件证明绝不读取 `raw/`、`.git/`、`.gbrain/` 或未列明文件（U2、U5）。
- [x] 2.2 在 `evals/test_wiki_update.py` 先写预览摘要绑定与告警矩阵用例，实现确定性 `digest` 计算与参数校验（拒绝重复参数、远程挂载、符号链接/联接、硬链接、受保护目录重叠与 `path_too_long`）。验证单字节草稿、目标页、白名单、备份目录或告警变化均使摘要失效，以及无确认误带 `--accept-warnings`、有告警缺开关、无告警误带开关均被拒绝（U2、U5）。

## 3. 经核准的原子写入、外部预写备份与回滚（U3、U4）

- [x] 3.1 在 `evals/test_wiki_update.py` 先写乐观并发、双进程竞争、外部备份与故障注入失败用例，实现 `adapters/wiki_update.py write --approve`：按规范路径顺序获取多目录锁、锁内重算复核、`update` 先在外部 `--backup-dir` 独占落盘并 SHA-256 核验 `previous.md` 与 `rollback.json` 再经同目录 `staged_file` + `os.replace`（含 Windows `PermissionError` winerror 5/32 有界短重试）原子替换与写后回读；`create` 独占创建并在 `--allowlist-out` 失败时回滚新建页。验证替换失败保留上一版本、源 Wiki 零 `.bak`/临时残留且不触发任何下游操作（U3、U4）。
- [x] 3.2 在 `evals/test_wiki_update.py` 先写回滚校验失败用例，实现 `adapters/wiki_update.py rollback` 默认预览与 `--approve <digest>` 原子恢复。覆盖备份篡改、来源不符、`wiki_binding` 不匹配、回滚预览后目标页被二次编辑拦截及正常回滚回读一致（U3）。
- [x] 3.3 新增 `adapters/wiki-update.md` 写明 `draft`/`write`/`rollback` 命令、受控 Frontmatter 字段与导出局限、白名单查重与告警处置、外部 `--backup-dir` 回滚及分权衔接 P1/P0/P2 示例，并在 `adapters/README.md` 增加导航入口。按手册示例在离线合成目录跑通新建、更新与回滚演练（U1–U5）。

## 4. 跨流程离线集成、下游串联与全量回归（U1–U5）

- [x] 4.1 在 `evals/test_wiki_update_integration.py` 编写子进程端到端集成测试并挂载 `sys.addaudithook` 封锁 `socket.*`/`http.client.*`/`urllib.*`/`subprocess.Popen`：从隔离 Exocortex 库保存并更正笔记 → `draft --from-note` 脱敏导出 → `write --mode create` + `--allowlist-out` → `write --mode update` + `--backup-dir` → 验证 `rollback` 后再重演更新 → 由维护者分别独立调用 P1 `wiki_versions.py save` 与 P2 `wiki_github.py push`（本地裸远端）确认完全兼容，且源 Wiki `.git` 状态、`raw/`、Exocortex 笔记库与日用存储哨兵均零意外变更（U1–U5）。
- [x] 4.2 在 `evals/test_wiki_update_integration.py` 增加 WSL 2 实验室端到端用例（以 `EXO_GBRAIN_BIN` 为开关）：将经 P3 更新后的合成 Wiki 与导出的新白名单交给 P0 `adapters/wiki_ctl.py inspect-wiki` + `build-snapshot` 冻结独立只读快照，并通过 `tools/exo/wiki_runtime.invoke` 验证可按目标来源查回更新后的正文与脱敏出处，日常 `~/.gbrain` 哨兵未变（U4、U5）。
- [x] 4.3 核对 `tools/` 与 `skills/` 零改动且 8 个既有技能包 `tool_version` 摘要不变。运行 `evals/run.py` 全量离线回归、带固定 GBrain `0.60.887.0` 的全套 `test_wiki*.py` 专项与 `openspec validate --all --strict --no-interactive`，将完整验收证据与边界写入 `evals/curated-wiki-update.md` 并在 `evals/README.md` 补录入口（U1–U5）。

## Workflow follow-up

- 提案评审与批准后再进入实施；首次面向真实本地 Wiki 或真实 Exocortex 笔记库的演练须另行单独授权，不得在代码实施与回归阶段触碰真实资料。
- 完成验收后按 `openspec archive` 同步主规范并归档本变更，随后运行 `openspec validate --all --strict --no-interactive`。
