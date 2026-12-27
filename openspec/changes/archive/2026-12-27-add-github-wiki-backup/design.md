# Design

## Context

动机见 [proposal.md](proposal.md)，行为契约见 [spec.md](specs/github-wiki-backup/spec.md)。

现有基础：
- **P1 本地版本库（`adapters/wiki_versions.py`、`adapters/wiki_version_git.py`、`adapters/wiki_version_files.py`）** 将选定页面与获准图片以原始字节保存为专用裸 Git 仓库：固定唯一分支 `refs/heads/wiki`、固定 `config` 字节（无 `[remote]`）、纯松散对象（`objects/pack` 必须为空）、单父线性历史，每个提交仅包含 `files/<relpath>` 与 `manifest.json`（含 `format`/`rules` 版本、来源标识、追加绑定摘要、文件清单与外链计数）。`wiki_version_git.py` 的 `git()` 强制 `GIT_ALLOW_PROTOCOL=""` 以保证 P1 绝对断网。
- **P0 只读快照与宿主 CLI（`tools/exo/wiki_snapshot.py`、`tools/exo/wiki_runtime.py`、`adapters/wiki_ctl.py`）** 通过显式 `.md` 白名单离线冻结单源 GBrain 0.60.887.0 快照并按来源查回。`tools/exo/release.py:tool_files()` 将 `tools/exo/*.py` 纳入所有已安装技能的 `tool_version` 摘要。
- **本机现状**：Windows 端已安装 Git for Windows 2.52.0 与 `gh 2.88.1`（当前登录个人账号 `hobbytp`，`https` 协议）；WSL Ubuntu 未安装原生 `gh`。

## Goals / Non-Goals

**Goals:**
- 为单个经核准的 P1 本地裸库提供维护者手动触发的 `push` 与 `restore` 命令，全部默认只预览、经 `--approve <digest>` 执行。
- 用硬规则强制个人与公司目标仓隔离，推前实时核验远端归属、可见性、完整访问者清单、分支状态与待推全历史。
- 保持 P1 本地裸库绝对无远端、无 pack 污染，且零改动 `tools/exo/*.py`（不破坏任何既有技能 `tool_version`）。
- 远端恢复后可直接衔接 P0 `wiki_ctl.py` 离线重建独立只读快照，所有自动化单测/集成测试 100% 离线可复现。

**Non-Goals:**
- 不提供双向同步、自动合并、变基、强推、删除远端分支/标签、向远端传播文件删除、定时后台任务或客户端技能入口。
- 不直接上传日常 `~/.gbrain` 数据库、向量缓存、凭据、日志、Exocortex 笔记历史或反馈事件。
- 首期不修改 P1 `wiki_version_git.py` 的断网保证，不引入第三方 Python 网络库。

## Decisions

### 1. 独立宿主模块落点与零改动 `tools/exo/`
- **决策**：在 `adapters/` 新增 `wiki_github.py`（CLI 与状态机）和 `wiki_github_remote.py`（GitHub REST 只读元数据客户端、受控 HTTPS Git 传输与测试注入接缝），不触碰 `tools/exo/*.py`。
- **复用边界**：
  - 复用 `wiki_version_git.py` 的 `REF`、`CONFIG`、`OID`、`head()`、`find_git()`、`history()`、`read_version()`；绝不修改其 `GIT_ALLOW_PROTOCOL=""` 断网策略。
  - 复用 `wiki_version_files.py` 的 `Refused`、`encode`、`sha`、`binding`、`local`、`isolated`、`outside_checkout`、`path_too_long`、`V1_LIMITS`、`manifest`；并在 P2 额外追加 GitHub 新型令牌前缀检测（`github_pat_`、`gho_`、`ghu_`、`ghs_`、`ghr_`），补齐 P0 `_CREDENTIAL_TOKEN_RE` 目前仅覆盖 `ghp_` 的缺口。
  - 复用 `wiki_versions.py` 的 `staging()`、`deliver()`、`check_output()`、`remove_readonly()`，保持 `<dest>/<完整40位提交号>/` 独占交付布局。
- **替代方案**：把远程备份塞进 `adapters/wiki_versions.py` 或 `tools/exo/`。前者会破坏 P1 离线边界与测试隔离，后者会导致所有已安装技能 `tool_version` 失效；均予放弃。

### 2. 个人与公司分仓策略、实时权限审计与预览摘要绑定
- **决策**：每次调用必须显式传入 `--classification {personal|company}`、`--target <owner>/<repo>`、`--branch <name>`（默认建议显式指定，避免隐式默认值）；支持独立外部 `--policy <path>` JSON（绝不得位于源 Wiki、P1 版本库或恢复目标内）。
  - **公司分级（`company`）**：必须提供外部公司策略文件（声明允许的 `organization`、目标 `repo` / 可选锁定 `repo_id`、`visibility` 仅限 `private`/`internal`、审批单号/依据，及可选 `allowed_collaborators` / `allowed_teams` 白名单）；实时校验远端 `owner_type == "Organization"`、`is_fork == False`、`archived == False`。即使目标仓设为私有，只要 `owner_type == "User"` 一律硬阻断（`personal_owner_forbidden_for_company`）。
  - **个人分级（`personal`）**：要求 `owner_type == "User"` 且匹配当前认证个人账号，默认仅允许 `visibility == "private"`，分页列出全部协作者并纳入预览摘要（默认存在外部协作者即阻断或须显式策略声明）。
  - **Fail-closed 访问者审计**：拉取 `collaborators`（含外部协作者）与组织 `teams` 时完整处理 `Link` 分页并设页数上限；任何 `403`/`404`/分页截断均以 `collaborator_audit_unavailable` 阻断，绝不在权限不明时放行。
  - **预览摘要（`digest`）**：绑定操作类型、规则版本、本地裸库 `binding(repo)`、`source`、`manifest.binding`、`local_head`、分级与策略摘要、实时远端快照（不可变数字 `repo_id`、`full_name`、`owner_type`、`visibility`、`is_fork`、`archived`、规范排序的 `collaborators` 与 `teams`、`remote_head` 与其他 refs）、待推全历史审计摘要、外链告警汇总与 `authenticated_user`。执行阶段在 `directory_lock(repo.parent)` 内重新拉取远端元数据与引用并重算 `digest`，任一项变化即报 `preview_changed` 停止。

### 3. 全历史核查、禁传播删除与只读副本单向推送
- **决策**：
  - **干净目标与线性快进**：首次推送要求远端仓库完全为空（refs 为空，GitHub API 空仓 `409` 且 `ls-remote` 无引用），否则报 `remote_not_clean`；增量推送要求 `remote_head` 位于 `local_head` 的单父线性历史中，否则报 `remote_diverged`；两者相等返回 `unchanged`。
  - **全历史安全检查**：遍历 `remote_head..local_head`（首次为全历史）中的每一个提交，调用 `read_version(..., metadata_only=False)` 逐提交执行内容摘要、敏感模式（含扩展 GitHub 令牌）与结构核验；汇总 `history_only_paths`（曾存在于历史但不在 `local_head` 中的路径）与 `removed_since_remote`（存在于 `remote_head` 但不在 `local_head` 中的路径）。默认两者任一非空即分别以 `removed_files_in_history` / `delete_propagation_blocked` 硬阻断，提示维护者基于当前允许清单建立干净本地库或新目标仓，避免把已撤出历史上传到远端或传播删除。
  - **保护 P1 本地裸库**：推送时不直接在原裸库执行联网 Git，而是先在 `directory_lock(repo.parent)` 内校验 `wiki_version_git.head(repo)`，将松散裸库复制到同卷受控临时目录后再执行 `git push --no-tags --no-recurse-submodules -- <https-url> <local_head>:refs/heads/<branch>`（严禁 `--force`、`--force-with-lease`、`+`、`--delete`、`--prune`、`--mirror`）。推后用 `ls-remote` 复核结果；网络异常且无法确认状态时返回 `verify_remote`。

### 4. 凭据隔离、无重定向元数据通道与安全解包恢复
- **决策**：
  - **元数据通道**：使用 Python 标准库 `urllib.request` 直连 `https://api.github.com`，禁用 HTTP 301/302/307/308 自动重定向（防止 `Authorization` 令牌随重定向泄露至第三方主机），限制响应体大小并用 `strict_json` 解析。
  - **分分级凭据**：默认按分级读取专用环境变量 `EXO_GITHUB_PERSONAL_TOKEN` / `EXO_GITHUB_COMPANY_TOKEN`，绝不静默回退读取全局 `GITHUB_TOKEN`/`GH_TOKEN` 或系统 Git Credential Manager；调用 `GET /user` 核对 `authenticated_user` 与目标分级及策略一致。（如用户确认需要兼容本机 `gh`，可仅通过显式 `--auth-source gh` 查验登录账号后提取令牌，默认保持显式环境变量隔离。）
  - **受控 Git 传输**：设置 `GIT_CONFIG_NOSYSTEM=1`、`GIT_CONFIG_GLOBAL=os.devnull`、`GIT_ATTR_NOSYSTEM=1`、`GIT_TERMINAL_PROMPT=0`、`GIT_NO_REPLACE_OBJECTS=1`、`GIT_NO_LAZY_FETCH=1`、`core.hooksPath=os.devnull`、`credential.helper=`，生产模式锁定 `GIT_ALLOW_PROTOCOL=https`；令牌仅通过一次性临时 `GIT_ASKPASS` 仅对精确 `https://github.com` 主机返回，绝不进入 URL、命令行参数、stdout/stderr 或报告。
  - **Packfile 解包衔接 P1 核验**：远端 `fetch`（包括真实 GitHub 协议与打包远端）会生成 `objects/pack/*.pack`。恢复时先查 GitHub 仓库 `size` 上限，再以 `transfer.fsckObjects=true`、`fetch.fsckObjects=true`、`submodule.recurse=false` 拉取至临时暂存裸库，校验 pack 文件体积后移出 `.pack` 并执行 `git unpack-objects --strict --max-input-size=<cap>` 还原为松散对象、恢复 P1 标准 `CONFIG` 和单分支 `refs/heads/wiki`，随后直接复用 `wiki_version_git.head()`、`read_version()` 与 `wiki_versions.deliver()` 完成原子交付。

### 5. 恢复目录与 P0 独立只读索引重建的解耦衔接
- **决策**：采用组合式两步解耦而非在 `wiki_github.py` 内直接调用 WSL/GBrain。
  - `wiki_github.py restore` 在回执中返回排序后的 `markdown_files`，并支持可选 `--allowlist-out <外部路径>`（须在 `--dest`、仓库和受保护目录之外并纳入预览 `digest`），在原子交付 `<dest>/<commit>/` 后写出纯 `.md` 清单。
  - 维护者随后直接调用 P0 既有命令：`adapters/wiki_ctl.py inspect-wiki` → `build-snapshot`（指向 `<dest>/<commit>`、导出的 `.md` 清单与新的 `--snapshots-dir`/`--catalog-out`）→ `init-session` / `grant-search` / `grant-read`。
  - **衔接注意事项**：恢复目录同时包含获准图片，而 P0 白名单仅接受 `.md`（含本地图片引用的页面在 P0 预检会触发 `outside_link` 告警，需人工审阅后显式传 `--accept-warnings`），且 P0 `derive_slug()` 会对特殊字符做比 P1 更强的归一，由 `inspect-wiki` 在建快照前检出。
- **替代方案**：在 `wiki_github.py` 中内嵌 `build_snapshot` 一步执行。会把网络恢复与离线 WSL 索引冻结两道独立授权混在一起，且增加跨层耦合，予以放弃。

### 6. 100% 离线测试接缝
- **决策**：在 `adapters/wiki_github_remote.py` 中为元数据客户端与 Git 传输提供面向 Python 测试的依赖注入接口，**生产 CLI 绝不暴露 `file://` 协议或任意自定义远端主机开关**。
  - 单元测试（`evals/test_wiki_github.py`）：使用内存元数据桩与模拟 HTTP 响应覆盖重定向阻断、分页上限、`403/404/409`、分级隔离矩阵、令牌脱敏与摘要失效。
  - 离线集成测试（`evals/test_wiki_github_integration.py`）：沿用 P1 `sys.addaudithook` 封锁所有 `socket.*`/`http.client.*`/`urllib.*`/非 Git 子进程，以真实本地裸仓（含 `git repack -ad` 打包模拟）验证首推、快进增量、无变化、分叉停止、packfile 恢复与零泄露；另设 WSL 实验室用例（`@unittest.skipUnless(os.name == "nt" and os.environ.get("EXO_GBRAIN_BIN"))`）端到端验证恢复 → `wiki_ctl.py build-snapshot` → `wiki_runtime.invoke` 按来源查回。

## Risks / Trade-offs

- **[风险] 远端历史不可彻底抹除** → 删除文件或回退提交无法从 GitHub 远端清除已推送过的对象；因此推前强制全历史敏感扫描与 `history_only_paths` 阻断，并要求优先使用干净的专用空仓。
- **[风险] 预览与推送之间的远端权限竞态（TOCTOU）** → GitHub 不支持“条件于协作者/可见性未变的原子 `git push`”；在执行推送前紧邻一次重新拉取元数据并核对 `digest` 可极大缩小窗口，手册中仍须明示操作期间不要并行修改仓库权限，并在高敏场景依赖公司 Org 权限冻结。
- **[风险] 本机凭据被同权限进程访问** → 与 P0/P1 一致，宿主 CLI 假设本机维护者与运行环境可信；通过分分级独立环境变量、禁用外部凭据助手和零回显降低误用与日志泄露风险。
- **[风险] Windows 路径长度与大包恢复资源消耗** → 复用 P1 `path_too_long` 预检、仓库 `size` 预检与 `unpack-objects --max-input-size` 硬上限防止 Pack 炸弹。

## Migration Plan

1. 本提案经用户评审批准后，按 TDD 在独立分支/worktree 实现 `adapters/wiki_github_remote.py`、`adapters/wiki_github.py`、`adapters/wiki-github.md` 与 `evals/test_wiki_github*.py`，全程离线演练并通过全量回归与 OpenSpec 严格校验。
2. 首次接触真实 GitHub 仓库前，由用户另行确认真实目标仓库（建议先用新建的个人空私有测试仓演练，不直接接触公司资料）、凭据来源与白名单范围。
3. **回退策略**：随时停止使用 `wiki_github.py` 即可，P1 本地专用裸库、P0 只读快照、源 Wiki、日常 `~/.gbrain` 和所有已安装 Exocortex 技能均不受影响；如远端已发生误推送，需由维护者在 GitHub 侧手动轮换凭据/删除或重建仓库，工具绝不自动执行远端强推或删库。

## Open Questions

以下产品口径选项在**提案评审阶段**供维护者确认（当前提案已采用最保守默认值，若调整可通过 `openspec-update-change` 同步）：
1. **凭据来源**：默认仅支持按分级隔离的环境变量令牌（`EXO_GITHUB_PERSONAL_TOKEN` / `EXO_GITHUB_COMPANY_TOKEN`）和 `github.com`，是否需要同时支持显式 `--auth-source gh`（复用本机 `gh 2.88.1` 登录态并强校验账号）或公司自建 GitHub Enterprise Server 域名？
2. **个人仓库可见性**：个人备份首期默认强制 `private`，是否需要非默认开关支持推送到个人 `public` 仓库？
3. **历史残留与删除传播**：首期默认对 `history_only_paths` 与 `removed_since_remote` 一律硬阻断（要求新建干净本地库/目标仓），是否保留此最严格策略？
4. **目标分支名称**：默认固定 `wiki` 分支，还是允许 `--branch` 显式指定任意单一合法分支名（默认按显式参数且仅支持单分支 `refs/heads/<branch>`）？
