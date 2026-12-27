# 本地只读 Wiki 离线冻结与独立 Codex 接入验收

2026-12-26 在 Windows 11 与 WSL 2 Ubuntu 上验收 [add-readonly-local-wiki](../openspec/changes/archive/2026-12-26-add-readonly-local-wiki/proposal.md)。首轮使用合成夹具。随后经用户逐项授权，另做了一次[真实三页只读试点](#真实三页只读试点)。入口默认关闭。

## 复测命令

在仓库根目录执行下列 PowerShell：

```powershell
# 1. 全量离线回归（不设 EXO_GBRAIN_BIN）
$py = 'tools/epub_to_pdf/.venv/Scripts/python.exe'
$env:PLAYWRIGHT_BROWSERS_PATH = (Resolve-Path '.exo-local/ms-playwright').Path
$env:PATH = (Resolve-Path '.exo-local/pwsh').Path + ';' + $env:PATH
& $py -B -X utf8 evals/run.py

# 2. 带固定 GBrain 0.60.887.0 程序的全套 Wiki 专项测试
$previous = $env:EXO_GBRAIN_BIN
try {
    $env:EXO_GBRAIN_BIN = (Resolve-Path -LiteralPath '<GBrain-0.60.887.0-Linux-x64-可执行文件绝对路径>' -ErrorAction Stop).Path
    & $py -B -X utf8 -m unittest discover -s evals -p 'test_wiki*.py' -v
    if ($LASTEXITCODE) { throw 'Wiki 验收失败' }
} finally {
    $env:EXO_GBRAIN_BIN = $previous
}
```

## 首轮合成夹具运行证据

全量离线回归与带 `EXO_GBRAIN_BIN` 的 Wiki 专项去重后，**323 项全部通过（0 失败，0 跳过）**。

| 运行方式 | 结果 | 耗时 |
| --- | --- | ---: |
| `evals/run.py` 全量离线回归 | 29 个 unittest 模块共 318 项（309 通过、9 项因未设 `EXO_GBRAIN_BIN` 条件跳过）；另有 5 项 `pytest` 排版测试通过；含 `test_launch.py` 8/8 通过 | 1,174.40 秒 |
| 指定 GBrain `0.60.887.0` 的 Wiki 专项 | 6 个模块共 **94 项通过**（0 跳过），覆盖离线套件跳过的全部 9 项真实 WSL 用例 | 223.80 秒 |
| 独立 `CODEX_HOME` 端到端演练 | 真实风格夹具预检、冻结、发布、查选、撤销、重置与 Codex `skills/list` 全部通过（0 模型令牌） | 62.20 秒 |

Wiki 专项 94 项明细：
- [test_wiki.py](test_wiki.py)：23/23 通过（既有合成契约零回归）
- [test_wiki_real_auth.py](test_wiki_real_auth.py)：22/22 通过（真实模式清单、`/` 标题、双端 `body_sha256`、Codex 独占绑定、`EXOCORTEX_MEMORY_DIR` 共存、`EXOCORTEX_TEST_MODE` 拒绝与 Windows `_swap()` `WinError 5/32` 短重试）
- [test_wiki_snapshot.py](test_wiki_snapshot.py)：19/19 通过（离线白名单、符号链接/联接/硬链接/非发布目录/DLP 阻断与告警、生产 `@build` 模式及真实 WSL 中文 + `/` 标题 + frontmatter + `/root/`/`C:\`/`\\` 代码块夹具测试）
- [test_wiki_ctl.py](test_wiki_ctl.py)：17/17 通过（宿主机 CLI 预检、快照冻结、无记忆独立 `CODEX_HOME` 初始化、单次授权签发、`wiki.inflight` 阻断及先撤销再重置恢复）
- [test_wiki_runtime.py](test_wiki_runtime.py)：12/12 通过（5 项诊断 + 7 项 WSL 隔离运行时测试）
- [test_wiki_integration.py](test_wiki_integration.py)：1/1 通过（`test_scoped_lookup`，11 次启动调用、60.06 秒）

## 独立 `CODEX_HOME` 端到端与 Codex 发现核验

在仓库外的临时目录使用真实风格 Markdown 夹具（获准页 `concepts/sd-wan-active-active.md`，含 YAML frontmatter、标题 `# Active/Active 组网与 BGP/MPLS 切换`、`/root/sdwan.conf`、`C:\Program Files\tool\sdwan-cli.exe`、`\\unc\share\demo` 与中文正文；同目录另置未入白名单的 `raw/unapproved.md`）完整验证以下闭环：

1. **离线预检与冻结**：`adapters/wiki_ctl.py inspect-wiki` 返回 `ok: true`、0 阻断、1 条 `generic_local_path` 可审阅告警且标准输出不含正文；未传 `--accept-warnings` 时 `build-snapshot` 拒绝构建；确认后在断网 WSL 隔离命名空间内用固定 SHA-256（`e14f21dd9a05c7e885fc06c755af2380ba2819afa898cfd12b5aaa2a2b94357c`）的 GBrain `0.60.887.0` 生成只读快照归档（`mode=0o444`）与目录文件。
2. **独立无记忆配置与人工发布**：`wiki_ctl.py init-session --codex-home` 生成显式关闭 `features.memories`、`memories.generate_memories` 与 `memories.use_memories` 的 `config.toml` 及 `targets.json`，未自动发布；随后经 `adapters/publish.py preview` 与 `publish` 仅发布 `exo-wiki` 到 `<CODEX_HOME>/skills`。
3. **共存、越界拒绝与双端正文核验**：设置独立不重叠的 `EXOCORTEX_MEMORY_DIR` 后，`grant-search` 与安装目录 `launch.py` 命中 `Active/Active 组网与 BGP/MPLS 切换`（查未入白名单的 `raw/unapproved.md` 标记返回空列表）；注入 `EXOCORTEX_TEST_MODE=1` 时立即拒绝；`grant-read` 与 `launch.py` 按双端 `body_sha256` 校验完整交付含 `/root/`、`C:\` 与 `\\` 的获准正文。
4. **Codex CLI 发现与撤销清理**：使用本机 `codex-cli 0.179.0` 的 `app-server --stdio`（`skills/list` 强制刷新 `forceReload: true`，未调用模型）核对独立 `CODEX_HOME`，在发布前、发布后与 `publish.py revoke` 后发现 `exo-wiki` 数量依次为 **0 → 1 → 0**（无错误）；随后 `wiki_ctl.py reset-session --confirm-clean` 清理会话标记并销毁全部临时文件与程序副本。

首轮夹具演练前后，源 Wiki 目录清单和日用索引元数据清单的 SHA-256 各自一致。个人技能目录中未出现 `exo-wiki`。

## 真实三页只读试点

2026-12-26，用户指定单一来源、三篇 Markdown 和查找词，看到候选后另选第 2 项。宿主在仓库外运行[只读接入流程](../adapters/wiki.md)。以下结果来自这次试点的本机回执，复测命令仅运行合成测试，不会重放真实查询。

| 环节 | 实测结果 |
| --- | --- |
| 预检与冻结 | 3 页均通过，阻断和告警均为 0。只读快照仅含获准页，来源清单与源文件摘要逐页一致。 |
| 查找与选读 | 已安装的 `launch.py` 执行 1 次查找，返回 3 个候选，`more=unknown`。按原序号选读 1 次，原列表已消费，无待选回执。 |
| 内容校验 | 隔离端核验页面身份与重定向状态。宿主按原候选绑定核对快照、清单和正文 SHA-256。未把真实题名、正文、文件名、摘要值或授权令牌写入本报告。 |
| Codex 发现 | 独立配置关闭三项记忆开关。`skills/list` 强制刷新，在发布前、发布后、撤销后分别发现 0、1、0 个入口。模型调用、记忆输出和记忆任务均为 0。 |
| 撤销与清理 | 撤销无冲突，激活发布、授权、阻断标记、残留试点进程均为 0。临时快照、目录文件、独立会话、发布状态、程序副本及独立 `CODEX_HOME` 已删除。 |

清理后复查，3 个源文件的 SHA-256、源目录及日用索引目录的元数据、个人 Codex 配置摘要和技能目录清单与试点前一致。未读取日用索引内容，也未校验白名单外文件的正文。

## P0 修复后的合成复测

以下验证使用临时生成的资料，与上面的真实试点分开。修复前，切换发布状态目录会误清阻断标记，已有文件可能被覆盖，远程路径可能先于拒绝被解析。带引号的凭据键和部分链接漏检，告警可能回显链接目标，真实模式还能接受缺少页身份的裸正文。

- [宿主与恢复](test_wiki_ctl.py)覆盖状态目录不符、激活登记丢失、标记损坏、发布仍在、撤销后清理、受保护路径与输出冲突。两种 Ubuntu 原生 UNC 入口都读到了合成页，均拒绝经符号链接的路径。远程路径用模拟验证拒绝发生在文件访问之前。
- [预检与冻结](test_wiki_snapshot.py)覆盖带引号的凭据键、混合大小写外链、引用式链接和目录文件被其他写入者抢先创建。[选读与发布](test_wiki_real_auth.py)覆盖身份字段错误、缺失、多余、重定向及发布路径校验。
- 另用临时 Ubuntu 目录建立 4 页合成库，仅纳入 3 页。通过固定版本 GBrain 冻结、初始化关闭记忆的独立会话，临时发布后从安装的 `launch.py` 查到 3 个候选。按原序号选读第 2 页，题名、快照、内容摘要和正文 SHA-256 均匹配。重用同一授权被拒绝。复查源文件和快照未变，撤销发布、清理授权和临时目录成功。此次演练未调用模型。

## 验收边界

试点验证了宿主逐次授权、离线查询与 Codex 技能发现。未验证模型自主调用、回答质量、提示注入抵抗能力或日常使用收益。未向 GitHub 推送，未在个人配置中安装。再次接入真实资料或向模型发送材料前须另行确认范围。
