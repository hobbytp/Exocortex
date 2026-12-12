# EPUB to PDF Converter

提供高级 Chromium 渲染和基础 PyMuPDF 转换两种入口。下面的章节核验和覆盖保护仅适用于高级入口。

## 环境要求

- Python 3.10+（高级入口在 3.11 上验证）
- [uv](https://github.com/astral-sh/uv) (推荐)
- 浏览器内核 (Chromium)

## 安装步骤

1. **环境初始化**

   使用 `uv` 快速创建环境并安装 Python 依赖：

   ```bash
   uv venv .venv
   source .venv/Scripts/activate      # Git Bash
   # .\.venv\Scripts\Activate.ps1     # PowerShell
   uv pip install -r requirements.txt
   ```

2. **能够安装浏览器内核 (仅高级模式需要)**

   ```bash
   uv run playwright install chromium
   ```

## 使用方法

### 🚀 高级模式 (推荐)
按 EPUB 容器的第一个包文档读取阅读顺序，保留重复引用，逐项渲染，合并后逐页核对。高级入口可能访问 MathJax CDN，公式和版式还原程度需另行确认。请只转换可信书籍。

```bash
uv run epub2pdf_advanced.py "book.epub" -o "book.pdf" --width 1000px
```
- 省略 `-o` 时，在输入旁生成同名 PDF。省略 `--width` 时为 800px，也接受 `1000`、`1000px`、`21cm` 等值。技能调用按本次、当前项目、个人、默认值的顺序选择宽度，缺省为 1000px。详见[偏好和历史](../../adapters/memory.md)。
- 输入和输出不能是同一文件。已有目标默认保留，`-o` 只指定路径。确认替换本次目标时显式添加 `--overwrite`。目标在生成期间变化则重新确认。
- 高级命令仅在全部阅读项通过核对并提交后返回 0。解析、加载、渲染、合并、回读或提交失败均以非零状态退出，原因写入标准错误。旧脚本应检查退出码，避免把已有的 PDF 当成本次结果。

```powershell
uv run epub2pdf_advanced.py "book.epub" -o "reviewed.pdf" --width 1200px --overwrite
if ($LASTEXITCODE -ne 0) { throw "本次转换失败" }
```

### 🐢 快速模式 (旧版)
仅依赖 PyMuPDF，速度快但布局能力弱。

```bash
uv run epub2pdf.py "book.epub"
```

## 功能对比

| 特性 | 高级模式 (Advanced) | 快速模式 (Legacy) |
| :--- | :--- | :--- |
| **渲染核心** | Chromium 浏览器 | MuPDF 引擎 |
| **数学公式** | 按可用的 MathJax 渲染 | ❌ 仅部分支持 |
| **代码块** | ✅ 完整保留格式 | ⚠️ 可能溢出/错乱 |
| **CSS 支持** | ✅ 现代 CSS3 | ⚠️ 基础 CSS 2.1 |
| **转换速度** | 🐢 慢 (需模拟渲染) | 🚀 快 |
