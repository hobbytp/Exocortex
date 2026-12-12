## 证件照生成工具（命令行）

本工具用于将一张正面头像照片处理为白底证件照，支持 1 寸/2 寸、300 DPI 输出，并提供命令行接口。

### 功能

- 输入校验：仅支持 JPG/JPEG，分辨率不低于 800×600
- 智能抠图换底：背景替换为纯白色（#FFFFFF）
- 智能裁剪：根据人脸位置进行构图，适合简历照观感
- 输出规格：
  - 1 寸（25mm×35mm）@300dpi：295×413 px
  - 2 寸（35mm×49mm）@300dpi：413×579 px
- 输出格式：JPG / PNG

### 环境要求

- Windows 11
- Python 3.10（已通过 uv 固定在本目录的虚拟环境）

### 安装依赖

在本目录执行：

```bash
uv venv
uv sync
```

### 使用方法

#### 只排版已裁好的 1 寸照片

在工具目录运行 `uv run --no-sync python sheet_only.py "一寸.png" -o "sheet.png" --copies 18`。
此入口只需要 Pillow，不进行抠图、美化或缩放。输入应为 295×413 像素的完全不透明图。允许有可见内容的白底照片。全白、透明、尺寸错误及非正整数份数会失败。

默认在 6 寸横版纸上排满，输出 1800×1200、300 DPI 的 PNG。`--margin-mm` 默认 5，`--gap-mm` 默认 2，`--no-cut-lines` 可关闭裁切线。省略 `-o` 时使用输入主名和 `-sheet.png` 后缀。

| 退出码 | 含义 |
| --- | --- |
| 0 | 按指定份数完成或自动排满 |
| 3 | 单张纸容量不足，保留已核验的结果并报告差额。默认规格请求 18 张会交付 10 张，差 8 张 |
| 1 | 无有效交付物。命令行参数解析错误另以非零码退出 |

已有文件默认保留。`--overwrite` 只授权替换本次完整结果的独立目标。受限结果永远不会覆盖旧图。如 `sheet.png` 与 `sheet-limited-1.png` 都存在，将返回 `sheet-limited-2.png`。跨客户端调用参见[统一入口](../../evals/README.md)。以下原有命令保持不变。

#### 生成 1 寸简历照（推荐）

```bash
uv run python main.py --input path/to/photo.jpg --output results --size 1inch --format PNG
```

#### 同时生成 1 寸与 2 寸

```bash
uv run python main.py --input path/to/photo.jpg --output results --size all --format JPG
```

#### 6寸/7寸照片纸打印排版（300dpi，默认自动最大张数）

用于把多张 1 寸或 2 寸证件照排到一张照片纸上，打印后手工裁剪。

自动最大排版（不传 `--copies` 就会自动计算当前纸张/边距/间距下的最大张数）：

```bash
uv run python main.py --input path/to/photo.jpg --output results --size 1inch --format PNG --sheet 6inch --orientation auto
```

6 寸照片纸（4×6 inch）示例：10 张 1 寸（5×2，默认边距/间距，横向）：

```bash
uv run python main.py --input path/to/photo.jpg --output results --size 1inch --format PNG --sheet 6inch --copies 10 --orientation landscape
```

7 寸照片纸（5×7 inch）示例：18 张 1 寸（6×3，横向）：

```bash
uv run python main.py --input path/to/photo.jpg --output results --size 1inch --format PNG --sheet 7inch --copies 18 --orientation landscape
```

7 寸照片纸（5×7 inch）示例：3 张 2 寸（纵向）：

```bash
uv run python main.py --input path/to/photo.jpg --output results --size 2inch --format PNG --sheet 7inch --copies 3 --orientation portrait
```

可选参数：

- `--margin-mm`：外边距（默认 5mm）
- `--gap-mm`：照片之间间距（默认 2mm）
- `--cut-lines/--no-cut-lines`：是否绘制裁切辅助线（默认绘制）
- `--sheet-output`：指定排版图输出文件路径或目录

#### 参数说明

- `--input/-i`：输入 JPG/JPEG 图片路径（必填）
- `--output/-o`：输出目录（可选，默认与输入同目录）
- `--size/-s`：输出尺寸，可选 `1inch` / `2inch` / `all`（可多次传入）
- `--format/-f`：输出格式，可选 `JPG` / `PNG`
- `--sheet`：排版输出（可选，支持 `6inch` / `7inch`）
- `--paper`：纸张规格预设（可选，支持 `4x6` / `5x7`；不传会随 sheet 自动选择）
- `--copies`：排版图上放置数量（可选；不传则自动最大；传了但放不下会自动按最大值放置并提示）
- `--orientation`：排版方向（`auto` / `portrait` / `landscape`）

查看完整帮助：

```bash
uv run python main.py --help
```

### 输出说明

输出文件会自动命名为：

- `{原文件名}_1inch.jpg/png`
- `{原文件名}_2inch.jpg/png`
- `{原文件名}_1inch_6inch.jpg/png`（6寸排版图）
- `{原文件名}_2inch_6inch.jpg/png`（6寸排版图）
- `{原文件名}_1inch_7inch.jpg/png`（7寸排版图）
- `{原文件名}_2inch_7inch.jpg/png`（7寸排版图）

并写入 300 DPI 信息。

### 常见问题

#### 第一次运行会下载模型

工具首次运行可能会下载 rembg 的模型文件（如 `u2net.onnx`），属于正常现象。

#### “No face detected in the image”

请确保照片为正面人像、脸部清晰且无遮挡过多；可尝试换一张更正面的照片。

### 开发与测试

```bash
uv run pytest
```
