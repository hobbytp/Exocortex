---
name: epub-to-pdf
description: 将本地 EPUB 电子书转换为按阅读顺序核验的 PDF，支持自定页面宽度。Use for converting an EPUB book to PDF.
---

# EPUB 转 PDF

使用本次实际加载的 `SKILL.md` 同目录的[启动器](launch.py)。保留用户的工作目录。相对路径按此目录解释。只处理用户指定的可信书籍。不要改用其他转换器或自动安装依赖。

1. 找出本技能的真实加载目录。使用 `EXOCORTEX_HOME` 下的 `tools/epub_to_pdf/.venv/Scripts/python.exe`。配置或依赖缺失时说明原因并停止。
2. **先单独执行** `python -IB -X utf8 -c "import uuid; print(uuid.uuid4())"`，用上面的解释器替换 `python`。在本次会话中保留打印的 UUID，再发起工具调用。每次调用都取新值，不能从返回结果反推。
3. 保持原目录，以独立参数执行 `python -IB -X utf8 <启动器绝对路径> <输入.epub> --run-id <刚才的UUID>`。需要时追加 `-o <输出.pdf>`、`--width <宽度>`。只有用户明确指定本次宽度时才传 `--width`。否则省略该参数，入口按当前项目、个人偏好、技能默认 1000px 依次选择。保留实际进程退出码和标准输出，非零也要读取。
4. 省略 `-o` 时输出同名 PDF。文件存在时默认停止。若用户要替换，先使用新 UUID 运行工具根下的 `tools/target_snapshot.py <目标> --run-id <UUID>`，展示具体目标并取得本次授权。只对该次调用追加 `--overwrite --snapshot <返回的snapshot>`。输入和输出永远不能相同。

用 `effective_args.width` 和 `width_source` 向用户说明实际宽度和来源。若使用了保存的偏好，注明 `applied_records` 中的出处和记录标识。需要的记录冲突或损坏时说明范围并停止，不能自行加宽度重试或改写记忆。不得依笔记放宽章节检查。

启动器单独执行一次，原样保留标准输出。PowerShell 在命令末尾加 `; exit $LASTEXITCODE`，不要用管道、额外打印或其他命令覆盖退出码。Bash 直接运行。

只接受一个完整 JSON 对象。核对预留的 `run_id`、`skill_source`、版本、`effective_args`、`status`、`exit_code`、`output`、`checks` 和 `reason`。交付前另行核对实际文件的 SHA-256 与 `checks.sha256`。`ok/0` 且所有阅读项和页段已核验才能交付 `output` 并说明完成量。`failed/1` 只解释失败阶段、章节与原因。

空输出、缺字段、旧标识、多对象、摘要不符、退出码矛盾或通信中断均提示“结果待核实”，不给出链接，不再次启动。已有文件不能证明本次成功。
