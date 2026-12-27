# 在本机保存和恢复选定的 Wiki 文件

在受信任的 Windows 主机上手动运行 [wiki_versions.py](wiki_versions.py)。只读查询仍按[冻结与选读说明](wiki.md)操作。查询授权不授予保存或恢复权限。接触真实文件、保存版本、恢复版本需要分别授权。

## 准备来源与清单

1. 确认本机有可信的 Git 和仓库的隔离 Python。在工具仓库根目录打开 PowerShell。下例使用合成资料，按实际位置替换 `D:\wiki-lab`。
2. 准备来源目录 `source` 和两个 UTF-8 清单。来源也可以是本机 Ubuntu 原生目录，例如 `\\wsl.localhost\Ubuntu\tmp\wiki-lab` 或 `\\wsl$\Ubuntu\tmp\wiki-lab`。不要通过 `/mnt` 绕回 Windows 盘。
3. 为版本库选择一个**尚不存在**的本地目录 `history.git`，父目录须已存在。另建一个空目录 `restore`。这两处不能位于已有 Git 工作区。来源、版本库、恢复目录、工具工作区和日用存储须相互独立。使用绝对路径，避开映射盘、联接、符号链接和硬链接。
4. 为来源选择固定标识，例如 `demo`。用小写字母或数字开头，后续可加 `_` 和 `-`。不要使用 `default`。一个库只接受同一个标识、规范根路径和目录身份。

清单每行一个区分大小写的相对路径，用 `/` 分隔。也可用非空 JSON 字符串数组。禁止目录、通配符、越界路径、大小写或 Unicode 规范化后冲突的名字。不要将凭据写入名称。预览会显示所选路径和本机目标。

| 清单 | 示例路径 | 上限 |
| --- | --- | --- |
| `pages.txt` | `文档/入门.md` | 1 至 100 页，每页 512 KiB，共 10 MiB |
| `images.txt` | `attachments/示例 图.png` | 最多 100 张，每张 10 MiB，共 50 MiB |

没有图片时省略 `--images` 和对应的文件名。仅支持扩展名与签名相符的 PNG、JPEG。逐张检查画面和元数据。签名不能证明图片没有敏感内容。`attachments` 只接受单独批准的图片。不要选取 `raw`、`.git`、`.gbrain` 等受保护目录中的文件。

## 预览并保存

将页面中的相对引用也列入相应清单。例如，`文档/入门.md` 可引用 `![图](../attachments/示例%20图.png)`。清单中保留原始空格。工具只核对片段指向的文件，不验证标题锚点。外链不会下载。

```powershell
$py = (Resolve-Path -LiteralPath 'tools/epub_to_pdf/.venv/Scripts/python.exe').Path
$cli = (Resolve-Path -LiteralPath 'adapters/wiki_versions.py').Path
$lab = 'D:\wiki-lab'
$repo = "$lab\history.git"
$save = @('save', '--source', 'demo', '--wiki-root', "$lab\source",
          '--allowlist', "$lab\pages.txt", '--images', "$lab\images.txt", '--repo', $repo)
& $py -IB -X utf8 $cli @save
```

确认退出码为 0 且 `status` 为 `preview`。核对 `repo`、`source`、`base`、`files`、`changes` 和 `warnings`。首版的 `base` 为空。`files` 中每个 SHA-256 都对应文件的原始字节。预览不建库。

- 出现 `ok=false` 时先修正输入。例如 `missing` 表示清单内文件缺失，`unapproved` 表示引用超出清单。敏感内容、无法核对的嵌入、越界或缺失依赖均阻断保存。不要用确认选项跳过。
- 遇到 `markdown_size` 或 `image_size` 时，检查对应文件是否为空、是否超过单文件或该类合计上限。遇到 `repository_path_too_long` 时，为版本库选更短的本地路径。
- 无告警时，核准后仅用第一条命令。存在 `external_url` 时，先按页面核对告警数量。只有愿意保留这些未验证外链时，才改用第二条命令。两条命令只选一条。

```powershell
& $py -IB -X utf8 $cli @save --approve '<本次保存预览的 digest>'
```

```powershell
& $py -IB -X utf8 $cli @save --approve '<本次含告警的 digest>' --accept-warnings
```

`saved` 表示新版本生效。记下 `commit` 的完整 40 位值和 `count`。`unchanged` 表示沿用原版本。摘要核对的是操作、内容、告警、来源、位置和基准状态，不能证明操作者身份。状态改变或有其他人先保存时，重新预览。不要在操作时更换挂载或编辑文件。

## 改名或移出旧文件

把本次保留的文件全部写入新清单。若返回 `removal_mismatch`，逐项核对 `removed`。仅在确实要移出这些文件时，将对应旧路径逐行写入 `remove.txt`。改名需要把旧路径列入移出清单，把新路径列入保留清单。检查所有保留页面的引用。

```powershell
$next = @('save', '--source', 'demo', '--wiki-root', "$lab\source",
          '--allowlist', "$lab\pages-next.txt", '--remove', "$lab\remove.txt", '--repo', $repo)
& $py -IB -X utf8 $cli @next
```

上例移出全部旧图。如有保留的图片，仍须提供 `--images`。核对 `changes.removed` 后使用 `@next` 和新摘要确认。移出只影响本版，源文件和历史版本仍在。以后重新列入时，路径会出现在 `changes.added`。来源根目录改名或被替换后，选一个新的版本库另行预览。旧库仍可恢复。

## 从完整版本库取回旧版

保留工具生成的整个裸库，包括隐藏文件。复制前停止写入，复制后重新预览。保持原有的单一引用与松散对象布局。不要执行 `git gc`、打包对象、添加远端或用其他工具改写库。与源文件同盘的版本无法防范整盘损坏。历史中可能保留已移出的材料，按原资料保护整个目录。

```powershell
$commit = '<已保存的完整 commit>'
$restore = @('restore', '--source', 'demo', '--repo', $repo, '--commit', $commit,
             '--dest', "$lab\restore")
& $py -IB -X utf8 $cli @restore
```

核对 `destination`、`commit`、文件清单和未验证的外链。若出现 `path_too_long`，按 `issues` 中的相对路径核对最终长度。改选路径更短的空目录后重新预览。即使首版保留了外链，恢复也只接受本次恢复预览的摘要。无需原始目录或索引。

```powershell
& $py -IB -X utf8 $cli @restore --approve '<本次恢复预览的 digest>'
```

仅当退出码为 0 且 `status` 为 `restored` 时，从 `restore\<完整提交号>\` 取回文件。交付目录只含选定页面与图片。若要回退，另选空目录取回所需版本，再人工核对。工具不会替换源目录。

若写入中断或返回 `verify_repository`，先停止写入，保存回执并重新预览核对基准。若返回 `verify_stage`，记录 `stage` 指向的暂存位置，核实目录身份和内容后再处理。不要删除来源或整个版本库，也不要把残留视为成功。离线验证范围见[合成演练](../evals/local-wiki-versioning.md)。
