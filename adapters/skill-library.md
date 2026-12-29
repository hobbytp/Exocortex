# 离线技能库

只收录用户核准的低敏资料。维护者用本机命令操作，日用客户端只用已发布的 `exo-skill`。收录包不加入发布器，不执行、不装依赖、不上传。Git 历史保留明文，更正无法清除先前内容。脚本、说明、依赖与验证结论都需人工核对。

## 在专用会话中使用

- “用 exo-learn 把刚才核对表头的做法提炼成技能候选，先不写文件。” 在对话里核对适用条件、步骤、停止条件和验收样例。只想记笔记时，按[笔记流程](memory.md)操作。
- “用 exo-skill 预览收录我指定的 csv-check 目录，先给我看完整清单。” 给出目录绝对路径。已有技能可以直接预览，省去生成草稿。确认时指明本次预览，未确认就停在预览。
- “用 exo-skill 查找适合对账导入的技能，列出最近通过验证的版本和失败依据。” 核对历史后再选择版本，恢复到新的离线目录须另行确认。

## 预览与取消

在项目根的 PowerShell 中设置以下变量。把示例中的父目录替换为已存在的独立本机目录，避开项目检出、运行时、笔记库和任何客户端发现目录。所有路径都用真实拼写的绝对路径。首次使用时 `collection.git` 和输出目录都应不存在。

```powershell
$py = 'tools/epub_to_pdf/.venv/Scripts/python.exe'
$cli = 'adapters/skill_library.py'
$folder = 'D:\offline-skills'
$repo = Join-Path $folder 'collection.git'
$src = Join-Path $folder 'csv-check'
$text = "---`nname: csv-check`ndescription: 导入表格时按列名核对`n---`n列名重复时停止。"
$draft = @('draft','--repo',$repo,'--dest',$src,'--text',$text)
& $py -IB -X utf8 $cli @draft
```

核对用户选定的完整文案、路径、文件长度和风险。取消时直接停止。确认后用本次输出的 `digest` 替换下方占位符，不要自动把预览结果管道传给确认命令。命令参数可能留痕，草稿只适合简短低敏文本。已有技能从下一步开始，直接指定原目录。

```powershell
& $py -IB -X utf8 $cli @draft --approve '<本次草稿摘要>'
$save = @('save','--repo',$repo,'--source',$src,'--origin','合成练习','--when','对账导入','--avoid','重名列','--requires','表格','--example','列顺序颠倒')
& $py -IB -X utf8 $cli @save
```

确认草稿只会生成 `SKILL.md`。收录预览递归列出完整目录和变化，包括隐藏文件、空目录及二进制资源。首版限 512 个目录项，文件和说明合计 10 MiB。

入口用 UTF-8，首部的 `name` 和 `description` 分别占一行。名称使用小写字母、数字及中间连字符。描述含冒号加空格、井号注释或类似 `null` 的特殊值时，用成对引号明确表示文本。工具只识别这个单行子集。静态检查只覆盖可识别的凭据、脚本标记和明确的 Markdown 链接。链接文件、额外数据流、LFS 指针、内嵌仓库和不安全路径整包拒绝。客户端能核实出错文件时，在 `checks.path` 返回相对路径。先核原件，需要脱敏时另备完整副本重新预览。

## 确认收录和离线恢复

先检查 `repo`、`current`、`details`、`files`、`changes`、`risks` 和每个文件摘要。同库同名视为同一条版本历史。确认后在原请求末尾加本次摘要。相同的包和说明只返回 `unchanged`，修改后须重新预览。保存成功时记下 `version` 的完整值。

```powershell
& $py -IB -X utf8 $cli @save --approve '<本次收录摘要>'
$dest = Join-Path $folder 'restored'
$restore = @('restore','--repo',$repo,'--name','csv-check','--version','<收录版本完整标识>','--dest',$dest)
& $py -IB -X utf8 $cli @restore
# 核对版本、风险、清单和未占用的目标后，单独确认。
& $py -IB -X utf8 $cli @restore --approve '<本次恢复摘要>'
```

恢复只依赖所选库。逐文件核对原始字节、相对路径和可还原的执行位，保留空目录。系统账号、时间戳、ACL 和外部依赖不属于版本内容。输出到新的离线目录，不覆盖当前项目或安装目录。核查脚本前勿执行。

遇到 `preview_changed` 要重新预览。遇到 `verify_repository`，先按返回的库、版本和 `state` 核查历史。`present` 表示候选提交已可读，`unchanged` 表示引用还在原位，`unknown` 表示无法确定。中断、结果不全、`verify_stage` 或其他无法核实时保留现场，检查目录归属和文件摘要，禁止自动重试或重置分支。

库为本工具管理的本地裸仓库，只允许一条 `skills` 分支。不要给它添加远端、钩子、工作树、额外配置、打包对象或运行清理操作。回退工具时保留库和匹配的读取器，撤销管理入口不会删除库。恢复旧版请另选新目标，再决定如何使用。

## 查找并核对使用证据

`find` 只在指定库当前各版本的名称、描述和适用条件上做连续字面匹配。查找和历史每页 10 条，`--page` 从 1 开始。首次收录前，两种查询都返回空列表，不创建库。比较时选同一技能的两个完整版本号，返回说明差异和文件增删改，不展开脚本。

```powershell
& $py -IB -X utf8 $cli find --repo $repo --query '对账'
& $py -IB -X utf8 $cli history --repo $repo --name csv-check --page 1
& $py -IB -X utf8 $cli diff --repo $repo --name csv-check --from-version '<旧版本>' --version '<新版本>'
$record = @('record','--repo',$repo,'--name','csv-check','--version','<实际测试的版本>','--outcome','passed','--example','错序列','--environment','本机合成表','--evidence','人工核对了输出列名和顺序')
& $py -IB -X utf8 $cli @record
# 仅在确有此结果并确认预览后执行。
& $py -IB -X utf8 $cli @record --approve '<本次记录摘要>'
```

使用结果由用户在外部验证后明确提供，取值 `passed` 或 `failed`。工具只追加记录，不执行样例。每个版本采用最后一条记录，未验证时显示 `unverified`。`latest_passed` 另列最近仍有通过结论的版本及适用环境。选择版本时同时查看反例和失败依据，不能从“文件完整”推断“已验证”。

## 单独接入 Codex

按[隔离预览](README.md#隔离预览)准备新的 `$lab`、`$profileRoot`、`$project` 和进程变量。使用前面选定的外部 `$repo`。仅为 Codex 独占目录选择 `exo-skill`，不要选择共享发现目录。发布器只安装管理入口的两个受审文件，库内对象不参与安装。

```powershell
$skillConfig = Join-Path $lab 'skill-targets.json'
$codexHome = Join-Path $profileRoot '.codex'
@{
  home = $profileRoot
  project = $project
  codex_home = $codexHome
  skill_library = $repo
  locations = @(@{host='codex'; directory=(Join-Path $codexHome 'skills'); skills=@('exo-skill')})
} | ConvertTo-Json -Depth 6 | Set-Content -LiteralPath $skillConfig -Encoding utf8
& $py -IB -X utf8 adapters/publish.py preview --config $skillConfig
```

仅在获准的专用进程中提供同一个 `EXOCORTEX_SKILL_LIBRARY`、匹配的工具根和发布清单。库可以尚未建立，父目录必须已存在且身份保持一致。入口缺少变量、换库或安装摘要变化时停止。不要把这些设置写入全局配置。客户端只使用已安装的 `launch.py`，省略 `--repo`，每次另带新的 `--run-id`。客户端可能记录文件名、路径、说明、预览和用户输入，不适合展示清单的包仅由本人离线处理。

共享工具变化后，现有入口需在匹配的工具副本上重新预览。未获部署授权前保留个人安装与原运行时。按[发布与撤销流程](README.md)操作时，以上面生成的 `$skillConfig` 作为 `--config` 的值。撤销时按发布标识先预览再确认，不改库和任何已恢复文件。
