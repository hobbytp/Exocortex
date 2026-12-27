# Tasks

以下条目仅用于提案获批后的实施。全部自动化开发与回归使用离线本地裸远端、内存元数据桩与合成库，禁止在未获另行授权时访问真实 GitHub 仓库或真实 Wiki 资料。

## 1. 元数据客户端、分级策略与传输隔离（G1、G5）

- [x] 1.1 在 `evals/test_wiki_github.py` 先写失败用例，实现 `adapters/wiki_github_remote.py` 的只读 GitHub REST 客户端与测试注入接缝。验证禁用 HTTP 301/302/307/308 重定向、响应体大小上限、`strict_json` 解析、`Link` 完整分页与超限 fail-closed、空仓 `409`、权限错误 `403/404` 及异常消息零令牌泄露（G1、G5）。
- [x] 1.2 先写个人与公司分级矩阵失败用例，实现分级凭据读取（`EXO_GITHUB_PERSONAL_TOKEN` / `EXO_GITHUB_COMPANY_TOKEN`，绝不静默回退 `GITHUB_TOKEN`/`GH_TOKEN`）与目标仓库策略校验。验证公司内容缺策略阻断、私有个人仓（`owner_type=User`）无条件阻断、公开/Fork/归档/协作者审计不可用阻断，以及认证账号与目标分级错配阻断（G1、G5）。
- [x] 1.3 在 `evals/test_wiki_github_integration.py` 先写受控 Git 传输夹具与网络审计钩子（`sys.addaudithook` 封锁 `socket`/`http`/`urllib`/非 Git 子进程），实现隔离 Git 传输封装（禁用系统/全局配置、钩子、外部凭据助手、替换对象与子模块，生产锁定 `GIT_ALLOW_PROTOCOL=https`，临时 `GIT_ASKPASS` 仅匹配精确 `https://github.com`）。验证有毒全局配置与钩子下输出和错误流均零泄露（G5）。

## 2. 推送预览、全历史核查与单向快进推送（G1、G2、G3）

- [x] 2.1 在 `evals/test_wiki_github.py` 先写全历史安全核查失败用例，实现 `adapters/wiki_github.py push` 默认预览与全历史遍历校验。覆盖 GitHub 细粒度/OAuth 令牌前缀（`github_pat_`、`gho_`、`ghu_`、`ghs_`、`ghr_`）、非法对象、`history_only_paths` 历史残留路径、`removed_since_remote` 删减阻断及外链告警矩阵（缺开关/无告警误带/告警变化失效），验证预览不写远端且本地 P1 裸库零变化（G1、G2）。
- [x] 2.2 在 `evals/test_wiki_github_integration.py` 用真实本地裸远端先写首次空仓推送、快进增量推送、重复 `unchanged`、非干净远端（`remote_not_clean`）、远端并发推进或分叉（`remote_diverged`）、元数据变更（`repo_id`/`visibility`/协作者变化致 `preview_changed`）及断连状态不明（`verify_remote`）用例，再实现只读临时副本推送与推前后复查。断言全程无强推、无自动合并、无删除传播，推送后原 P1 裸库仍严格通过 `wiki_version_git.head()`（G3、G5）。
- [x] 2.3 新增 `adapters/wiki-github.md` 写明个人与公司分仓策略文件格式、分级凭据隔离、推送预览与确认示例、远端变化停止处置和零自动入口约定，并在 `adapters/README.md` 增加导航入口。按手册示例在离线本地裸远端演练首推与增量推送（G1–G3、G5）。

## 3. 指定提交安全恢复与独立只读索引衔接（G4、G5）

- [x] 3.1 在 `evals/test_wiki_github.py` 与 `evals/test_wiki_github_integration.py` 先写 `restore` 失败用例，覆盖缩写提交、游离提交、跨来源提交、超限/损坏 packfile、目标非空、目标与原目录身份或受保护目录重叠、清理中断残留，以及 `git repack -ad` 打包远端样本。实现 `adapters/wiki_github.py restore` 默认预览、`git unpack-objects --strict --max-input-size` 松散还原并复用 `wiki_version_git.head()`、`read_version()` 与 `wiki_versions.deliver()` 交付至 `<dest>/<完整提交号>/`（G4、G5）。
- [x] 3.2 先测 `--allowlist-out` 越界/目录内落盘/未纳入摘要拒绝，实现可选纯 `.md` 白名单原子导出，并在 `adapters/wiki-github.md` 补充远端恢复、导出清单、衔接 P0 `wiki_ctl.py` 建快照（含本地图片 `outside_link` 告警审阅与 `derive_slug` 校验）及回退说明。验证在原目录和 P1 本地裸库删除后仍能完整恢复首版全部字节、中文路径与图片，不写出 `.git` 或 `manifest.json`（G4）。

## 4. 跨流程集成、独立索引查回与全量回归（G1–G5）

- [x] 4.1 在 `evals/test_wiki_github_integration.py` 增加 WSL 2 实验室端到端用例（以 `EXO_GBRAIN_BIN` 为开关）：从打包本地裸远端恢复旧提交并导出 `.md` 清单 → 调用 `adapters/wiki_ctl.py inspect-wiki` 与 `build-snapshot` 冻结独立只读快照 → 与同名页异源干扰库并存 → 通过 `tools/exo/wiki_runtime.invoke` 验证仅按目标来源查回旧版正文，且日常 `~/.gbrain` 哨兵未变（G4、G5）。
- [x] 4.2 核对 `tools/exo/` 零改动且既有技能 `tool_version` 不变。运行 `evals/run.py` 全量离线回归、带固定 GBrain 0.60.887.0 的 `test_wiki*.py` 专项与 `openspec validate --all --strict --no-interactive`，将完整验收证据、测试矩阵与验收边界写入 `evals/github-wiki-backup.md` 并在 `evals/README.md` 补录入口（G1–G5）。

## Workflow follow-up

- 提案评审与批准后再进入实施；首次面向真实个人空私有 GitHub 仓库或公司组织仓库的演练须另行单独授权，不得在代码验收阶段触碰真实仓库或公司 Wiki。
- 完成离线与实验室验收后，按 `openspec archive` 同步主规范并归档本变更，随后运行 `openspec validate --all --strict --no-interactive`。
