---
name: id-photo-sheet
description: 将已裁好的一寸证件照排在一张 6 寸横版相纸上，核对可打印的张数和差额。Use for making a 6-inch print sheet from a cropped one-inch photo.
---

# 已裁好的一寸照排版

使用本次实际加载的 `SKILL.md` 同目录的[启动器](launch.py)。保留用户的工作目录。只处理用户指定的 295×413 像素、不透明、有可见内容的源图。不抠图、不换底、不缩放。

1. 找出本技能的真实加载目录。使用 `EXOCORTEX_HOME` 下的 `tools/id_photo/.venv/Scripts/python.exe`。配置或依赖缺失时说明并停止，不自动安装。
2. **先单独执行** `python -IB -X utf8 -c "import uuid; print(uuid.uuid4())"`，用上面的解释器替换 `python`。独立保留本次 UUID，再启动工具。每次调用都取新值，不从结果反推。
3. 保持原目录，按独立参数执行 `python -IB -X utf8 <启动器绝对路径> <照片> --run-id <刚才的UUID>`。按要求追加 `-o <成品.png>`、`--copies <正整数>`、`--margin-mm <毫米>`、`--gap-mm <毫米>`、`--no-cut-lines`。省略份数表示排满。默认 5 mm 边距、2 mm 间距、开启裁切线。捕获真实退出码和标准输出，**退出码 3 也要读取 JSON**。
4. 默认输出为输入主名加 `-sheet.png`。若要替换已有目标，先为新 UUID 运行工具根下的 `tools/target_snapshot.py <目标> --run-id <UUID>`，展示具体目标并获得用户本次授权，才可追加 `--overwrite --snapshot <snapshot>`。受限交付只能另存，永远不可替换输入。

启动器单独执行一次，原样保留标准输出。PowerShell 在命令末尾加 `; exit $LASTEXITCODE`，不要用管道、额外打印或其他命令覆盖退出码。Bash 直接运行。

只接受一个完整 JSON 对象。核对预留的 `run_id`、`skill_source`、版本、`effective_args`、`status`、`exit_code`、`output`、`checks` 和 `reason`。交付前另行核对实际文件的 SHA-256 与 `checks.sha256`。`ok/0` 按实际输出交付。`limited/3` 表示本张纸只放下部分，请交付实际 `output` 并明确要求张数、实排张数、差额。`failed/1` 只说明原因。

空输出、缺字段、旧标识、多对象、摘要不符、退出码矛盾或通信中断均提示“结果待核实”，不给出链接，不再次启动。已有文件不能证明本次成功。
