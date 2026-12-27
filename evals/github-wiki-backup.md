# GitHub 单向 Wiki 备份与恢复验收

2026-12-27 在 Windows、Git for Windows 2.52.0 与本机 WSL 2 Ubuntu 上验证[维护者命令](../adapters/wiki-github.md)。全部自动化测试使用隔离 Python 3.11、内存元数据桩、本地裸 Git 远端与合成资料，未访问真实 GitHub 仓库、真实 Wiki、日常 `~/.gbrain` 或个人客户端配置。验收范围对应 [G1 至 G5](../openspec/specs/github-wiki-backup/spec.md)。

## 复测命令

在仓库根目录用 PowerShell 执行。`test_wiki_github*.py` 离线模式不设置 `EXO_GBRAIN_BIN`，自动跳过依赖 WSL 2 与 GBrain 的恢复建索引闭环用例（1 项）；设置已核对 SHA-256 的 GBrain `0.60.887.0` 后全套运行。

```powershell
# 1. P2 离线单元测试与本地裸远端集成测试
$py = 'tools/epub_to_pdf/.venv/Scripts/python.exe'
& $py -B -X utf8 -m unittest discover -s evals -p 'test_wiki_github*.py' -v

# 2. 带固定 GBrain 0.60.887.0 的全部 Wiki 专项（10 个模块）
$previous = $env:EXO_GBRAIN_BIN
try {
    $env:EXO_GBRAIN_BIN = (Resolve-Path -LiteralPath '<GBrain-0.60.887.0-Linux-x64-可执行文件绝对路径>' -ErrorAction Stop).Path
    & $py -B -X utf8 -m unittest discover -s evals -p 'test_wiki*.py' -v
    if ($LASTEXITCODE) { throw 'Wiki 专项验收失败' }
} finally {
    $env:EXO_GBRAIN_BIN = $previous
}

# 3. 全量离线回归（不设 EXO_GBRAIN_BIN）
$env:PLAYWRIGHT_BROWSERS_PATH = (Resolve-Path '.exo-local/ms-playwright').Path
$env:PATH = (Resolve-Path '.exo-local/pwsh').Path + ';' + $env:PATH
& $py -B -X utf8 evals/run.py
```

## 核验结果

全量离线回归与带固定 GBrain `0.60.887.0`（SHA-256 `e14f21dd9a05c7e885fc06c755af2380ba2819afa898cfd12b5aaa2a2b94357c`）的 Wiki 专项去重后，**427 项全部通过（0 失败，0 跳过）**。

| 运行方式 | 实际结果 | 耗时 |
| --- | --- | ---: |
| `evals/run.py` 全量离线回归 | 33 个 unittest 模块共 422 项（411 通过、11 项按 WSL 实验室条件跳过）；另有 5 项 `pytest` 排版测试通过 | 1,573.37 秒 |
| 指定 GBrain `0.60.887.0` 的 `test_wiki*.py` | 10 个模块共 **198 项通过（0 跳过）**，包含新增 50 项（`test_wiki_github.py` 44 项 + `test_wiki_github_integration.py` 6 项）及原有 148 项，覆盖全部 11 项离线跳过用例 | 572.03 秒 |
| `tools/` 与 `skills/` 零改动核对 | `git status --porcelain -- tools/ skills/` 为空；8 个技能包 `tool_version` 摘要前缀全部保持不变（`exo-wiki` `b99770d35d53e729`，其余 `a59be3bccc47a8fd` / `c8b8dc57b8889085` / `40c3dcdb43f40f86`） | — |
| `openspec validate --all --strict --no-interactive` | 全部在途变更与主规范严格校验通过 | — |

## 覆盖矩阵与安全证据

| 检查维度 | 实测覆盖与证据 |
| --- | --- |
| 分级策略与访问者审计（G1） | [test_wiki_github.py](test_wiki_github.py) 覆盖个人/公司矩阵：公司缺 `--policy` 报 `company_export_not_authorized`，私有个人仓（`owner_type=User`）无条件报 `personal_owner_forbidden_for_company`，公开仓/Fork/归档/`repo_id` 错配/超限分页/403/404 均 fail-closed 阻断；`GitHubApiClient` 拦截 HTTP 301/302/303/307/308 重定向、多行 `Link` 头分页及非 `api.github.com` 分页链接 |
| 全历史扫描与禁传播删除（G2） | 覆盖早先提交埋入 `github_pat_`、`gho_`、`ghu_`、`ghs_`、`ghr_`（含紧邻中文与下划线边界）、私钥及宿主机敏感路径，均报 `history_blocked` 且输出零正文/零凭据；覆盖历史残留路径 `removed_files_in_history`、相对远端删减 `delete_propagation_blocked`、merge 提交拒绝及外链告警四态矩阵 |
| 单向快进与远端变化即停（G3） | [test_wiki_github_integration.py](test_wiki_github_integration.py) 用真实本地裸远端演练空仓首推、快进增量、重复 `unchanged`，验证非空远端 `remote_not_clean`、并发推进/分叉 `remote_diverged`、预览与推送间属性/协作者/`repo_id` 变化 `preview_changed`、以及推后全引用与元数据复核漂移/断连返回 `verify_remote`（含 `refs_changed` / `metadata_changed` / `diverged` / `unknown`） |
| 打包恢复与独立索引查回（G4） | 远端执行 `git repack -ad` 并删除原 Wiki 目录与 P1 本地裸库后，按完整 40 位提交号恢复首版至 `<dest>/<commit>/` 并原子导出纯 `.md` `--allowlist-out`；核对 UTF-8 BOM、CRLF、中文路径、PNG 字节且无 `.git`、`manifest.json` 或新版文件；覆盖缩写/游离/跨源提交、超限/损坏 packfile、非空目标、原目录重叠与 `--allowlist-out` 失败自动回滚恢复目录。WSL 实验室用例实测从恢复目录与导出清单调用 `wiki_ctl.py inspect-wiki` / `build-snapshot` 冻结独立快照，与同名页异源干扰库并存时通过 `wiki_runtime.invoke` 仅按目标来源查回首版正文，日常 `~/.gbrain` 哨兵不变 |
| 凭据隔离与零泄露（G5） | 强制仅读取 `EXO_GITHUB_PERSONAL_TOKEN` / `EXO_GITHUB_COMPANY_TOKEN`（忽略 `GITHUB_TOKEN` / `GH_TOKEN` / 系统凭据助手，拒绝两分级同值）；在注入有毒 `GIT_CONFIG_GLOBAL`、自定义钩子、外部过滤器、作者与伪造令牌下运行真实子进程并挂载 `sys.addaudithook` 封锁 `socket.*`、`http.client.*`、`urllib.*` 与非 Git 子进程，确认零外联、`stderr` 为空、输出零泄露，且推送后 P1 本地裸库仍严格通过 `wiki_version_git.head()` |

## 独立安全审查与加固记录

完成首版实现（42/42 通过）后进行了独立只读安全与契约审查，发现并闭环修复 1 项 P0 与 6 项 P1 问题（另顺带补齐 6 项防御性细节），最终单测增至 44 项：

- **P0-1**：将 `EXTRA_TOKEN_RE` 从 Unicode `\b` 改为 ASCII 边界 `(?<![A-Za-z0-9_])`，堵住紧邻中文或下划线的 `github_pat_`/`gho_` 令牌绕过。
- **P1-1**：`GitHubApiClient._request_json` 改为读取全部 `Link` 响应头（`get_all("Link")`），消除多行 `Link` 头截断协作者分页的风险。
- **P1-2**：`execute_restore` 按规范路径顺序双锁 `--dest` 与 `--allowlist-out` 父目录；`deliver_restore` 在导出清单失败时校验目录身份并回滚已交付的 `<dest>/<commit>`（回滚无法确认则报 `verify_stage`）。
- **P1-3**：`execute_push` 推后复核完整远端引用集合并重跑 `audit_remote` 比对关键元数据，漂移即报 `verify_remote`。
- **P1-4**：在 `push` 与 `restore` 中均核对 `--policy`（及 `--allowlist-out` 精确路径）不得位于原 Wiki 目录内。
- **P1-5**：Windows `askpass.cmd` 改为纯 ASCII 模板并通过环境变量传递 `EXO_ASKPASS_PYTHON` / `EXO_ASKPASS_SCRIPT` / `EXO_ASKPASS_SECRET`，避免非 ASCII Python 路径导致编码崩溃且令牌不落盘。
- **P1-6**：修正 [wiki-github.md](../adapters/wiki-github.md) 中 `host`/`visibility` 必填口径、`invalid_policy`/`policy_mismatch`/`verify_remote` 字段说明，并在 [adapters/README.md](../adapters/README.md) 补录导航入口。

## 验收边界

- 本次自动化验证 100% 离线，未向 `github.com` 发起真实 HTTPS 请求、未推送真实个人或公司仓库、未读取真实 Wiki 资料，也不等同于真实 GitHub 服务端的权限与网络演练。
- 宿主命令信任本机维护者与运行环境；预览与推送之间仍存在极短的远端权限竞态窗口，操作期间不应并发更改仓库可见性或协作者。
- 如后续面向真实空私有个人仓或公司组织仓演练，须另行确认目标仓库、凭据与白名单范围。
