# 本地 Wiki 受控更新与回滚验收

2026-12-27 在 Windows、Git for Windows 2.52.0 和本机 WSL 2 Ubuntu 上验证[维护者手册](../adapters/wiki-update.md)与 [U1 至 U5](../openspec/specs/curated-wiki-update/spec.md)。本次运行使用基于 `5a21e324f556` 的 P3 工作区。全部数据来自合成笔记、一次性 Wiki、独立快照、本地裸 Git 远端和模拟的 GitHub 元数据。未访问真实笔记、日常 GBrain 库、业务 Wiki 或 GitHub，也未启动在线客户端或向个人目录发布技能。

## 验收结果

两轮测试按用例去重后，**461 项全部通过**。两条命令退出码均为 0。P3 的 34 项已包含在总数内。

| 检查 | 结果 |
| --- | --- |
| [全量离线回归](run.py)，未设置 `EXO_GBRAIN_BIN` | 35 个 unittest 模块共 456 项，443 通过、13 按环境条件跳过。另有 5 项 pytest 排版测试通过。 |
| 全部 `test_wiki*.py`，指定 GBrain `0.60.887.0` | 12 个模块，232 项全部通过，零跳过。逐项比对测试标识，补齐上轮跳过的全部 13 项。 |
| OpenSpec 2.4.2 严格校验 | [P3 归档](../openspec/changes/archive/2026-12-27-add-curated-wiki-update/tasks.md)前为 5 个变更、6 份主规范，归档后为 4 个变更、7 份主规范。两次均为 11 项全部通过。 |

13 项分布在 Wiki 运行时 7 项、P3 更新集成 2 项，以及按来源查询、快照冻结、本地版本、GitHub 恢复集成各 1 项。其余 219 项 Wiki 用例已在全量回归通过，未重复计数。手册演练单列。

## 复测命令

按[离线环境说明](README.md)准备各工具的隔离 Python、Chromium 和 PowerShell 7。本轮 Wiki 使用 Python 3.11.6。先把 `EXO_GBRAIN_BIN` 指向已解包的 GBrain `0.60.887.0` Linux x64 程序。在仓库根目录打开独立 PowerShell 窗口，按顺序执行。

```powershell
$ErrorActionPreference = 'Stop'
$py = (Resolve-Path 'tools/epub_to_pdf/.venv/Scripts/python.exe').Path
$env:PLAYWRIGHT_BROWSERS_PATH = (Resolve-Path '.exo-local/ms-playwright').Path
$env:PATH = (Resolve-Path '.exo-local/pwsh').Path + ';' + $env:PATH
$env:EXOCORTEX_EVAL_OUTSIDE = (Resolve-Path 'D:\temp').Path
$gbrain = $env:EXO_GBRAIN_BIN
try {
    $env:EXO_GBRAIN_BIN = $null
    & $py -B -X utf8 evals/run.py
    if ($LASTEXITCODE) { throw '全量离线回归失败' }

    $expected = 'e14f21dd9a05c7e885fc06c755af2380ba2819afa898cfd12b5aaa2a2b94357c'
    if (!$gbrain -or (Get-FileHash -LiteralPath $gbrain -Algorithm SHA256).Hash -ne $expected) {
        throw '请核对 GBrain 0.60.887.0 程序路径和摘要'
    }
    $env:EXO_GBRAIN_BIN = $gbrain
    & $py -B -X utf8 -m unittest discover -s evals -p 'test_wiki*.py' -v
    if ($LASTEXITCODE) { throw 'Wiki 专项失败' }
} finally {
    $env:EXO_GBRAIN_BIN = $gbrain
}
openspec validate --all --strict --no-interactive
if ($LASTEXITCODE) { throw 'OpenSpec 严格校验失败' }
```

只复测 P3 时，在设置并校验 `EXO_GBRAIN_BIN` 后将发现模式换成 `test_wiki_update*.py`。不设该变量时，P3 的 WSL 原生目录和快照查回两项会跳过。

## P3 覆盖与边界

[单元测试](test_wiki_update.py) 30 项、[集成测试](test_wiki_update_integration.py) 4 项均通过。集成测试分别验证 P1 与 P2、P0 两条下游路径。每条路径都从同一套合成笔记和 Wiki 初始化步骤开始。

| 要求 | 实测结果 |
| --- | --- |
| U1 草稿与导出 | 项目笔记更正后，旧记录被拒。当前草稿只含有效正文、脱敏出处和导出边界，未夹带旧文、标识和项目路径。撤回、冲突、工具偏好和已退出的共享范围均被拒。凭据、双链、敏感路径及保留页的自定义字段触发阻断，覆盖 JSON 转义和紧邻中文、下划线的合成令牌。 |
| U2 预览 | 拦截目录枚举和打开清单外页面。验证路径大小写、Unicode NFC、父目录拼写、slug、标题、容量、图片签名和相对引用。复核候选顺序、告警开关和输入变化后的摘要失效。 |
| U3 原子写入与回滚 | 两个进程竞争同一份确认，仅一个成功、一个备份。模拟备份失败、替换失败及 Windows 错误 5 和 32。清单回读瞬时失败时清理已核实的清单和新页，清单被改写时保留两处并报告。备份被改写、来源或目录不符、预览后再次编辑均不能回滚。 |
| U4 独立授权 | P3 执行后，版本库尚未创建，快照目录和裸远端引用为空。单独保存再推送后，本地远端的 `refs/heads/wiki` 指向 P1 提交，文件字节一致。另一用例用新清单冻结快照，按指定来源读到第二版正文和脱敏出处，异源读取被拒。 |
| U5 宿主隔离 | P3 测试进程用 `sys.addaudithook` 拦截网络、启动子进程、写笔记库和访问反馈目录。核对成功和失败回执、空标准错误，以及合成记忆库、模拟日用目录、源 Wiki 的 `.git` 和 `raw/` 哨兵。WSL 两种 UNC 入口指向同一目录时，清单外草稿被拒，跨入口回滚恢复原字节。 |

上述进程限制针对 P3。分开运行的 P1、P2 使用本地 Git，P0 使用 WSL 隔离环境。模式检查不能识别所有业务敏感词，词项查重也可能漏掉同义改写。维护者仍需检查正文、图片、候选和目标清单。

## 手册演练

从[操作手册](../adapters/wiki-update.md)提取 PowerShell 命令，在新建的外部目录按块执行。另用隔离笔记库执行可选的 `draft --from-note`，核对导出内容和前后文件摘要。以下是自拟草稿演练的实测值。

| 步骤 | 核对结果 |
| --- | --- |
| 草稿与新建 | 两次 `draft` 预览均未生成输出文件。加 `--out` 后，摘要各自与预览相同。新建预览没有创建目录或清单。确认后清单仅列 `文档/离线冻结约定.md`。 |
| 向已有库新增 | 在另一份合成库中，重复标题被拒。改成不同标题但保留相同正文后，相似度为 1.0。缺少告警确认时拒绝写入，草稿追加一个换行后旧摘要失效。重新预览并接受告警后新增成功，原页和原清单不变。保留页自定义字段含模拟凭据时，预览被阻断且回执不含该值。 |
| 更新与回滚 | 备份 `previous.md` 和回滚后的页面都与首版逐字节一致，SHA-256 为 `cde8e122122ababd194789e6de43e1709ccd06bcf17ddba40459e4e9f254a840`。核对 `rollback.json` 中的来源、目标和前后摘要。 |
| 重新预览并更新 | 第二版 386 字节，SHA-256 为 `b8425ad9db0f3d3686d90fc13cb013ffdcce5b8edb2ed00c295456512b886bf6`。清单不变，源目录仅有目标文件。P3 未建版本库或快照。 |
| 单独保存和冻结 | P1 本地提交 `e0c83993f3abf52dfd51a4d1c17454185b441be7` 中的文件与第二版字节相同。P0 预检 1 页，零阻断、零告警。冻结快照 `285fc951b2eff50cd0119531e12294c0b8347b37c07fc6a40181139e9f5677f7` 后按 `demo` 搜索“回滚后的文件摘要”，只命中该页。选读正文与第二版输入一致，含脱敏出处，改用 `other` 来源读取被拒。 |
| 同一版本的离线推送 | 用 [P2 集成夹具](test_wiki_github_integration.py)的模拟元数据和本地 Git 传输再次核验上述 P1 提交。预览后远端仍为空，单独确认后仅有 `refs/heads/wiki`，指向原提交。远端文件与第二版逐字节一致。演练目录内所有文件的摘要保持不变。 |

页面摘要可用相同输入复核。提交号和快照摘要仅标识本次合成运行。手册中的 GitHub 模板只检查了参数解析，未执行真实远端预览。

## 共享工具版本

`git status --porcelain=v1 --untracked-files=all -- tools/ skills/` 输出为空。用 [release.build](../tools/exo/release.py) 重新计算全部 8 个包的 `tool_version`，与实施前保存的完整摘要逐项相同。这里只核对仓库中的源包，未读取或重新安装个人技能。

```powershell
@'
from pathlib import Path
import sys
root = Path.cwd()
sys.path.insert(0, str(root / "tools"))
from exo.release import PACKAGES, build
for name in sorted(PACKAGES):
    print(name, build(root, name, "codex").tool_version)
'@ | & $py -IB -X utf8 -
```

| 技能包 | SHA-256 |
| --- | --- |
| `epub-to-pdf`、`exo-improve`、`exo-learn`、`exo-recall`、`exo-review` | `a59be3bccc47a8fd1c88379bb94ed992663d565b6e91fc70c665afb6c5affad0` |
| `exo-wiki` | `b99770d35d53e72939ebcf11a8b4e7ad84caf64350ba258c715c7372bd9592bc` |
| `id-photo-sheet` | `c8b8dc57b8889085eb8e40eac73dedd9f834d76e1a2598542f9154363a3d57d9` |
| `windows-disk-cleanup` | `40c3dcdb43f40f86a14522dc98854ec0e0807fb78054060310bfa46251044fe5` |
