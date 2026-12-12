# 接入其他工具后的跨端抽查

在[发布与回退复验](P1-release.md)之后，使用当前工作树的入口、协议、发布程序和 Claude Code 回调。只预览并安装原有六个技能，接入的其他工具不在本次验收范围内。每个方向另开 6 个会话，共核对 14 次启动器调用、4 份 PDF。未在这一版本上重复所有线上场景，以下记录与[完整双端验收](P1-results.md)分开统计。

## Codex 写入，Claude Code 读取

2026-12-12，Windows。Codex CLI 0.177.3 指定 `gpt-6.3-astra`，Claude Code 2.1.346 报告 `deepseek-flash`。每行是独立新会话，每个命令保留自己的 UUID。表内检查含技能加载、外置清单、实参、实际退出码、文件回读或写后核对。Claude Code 另核对回调。每个入表会话内的人工纠正次数均为零。各组使用独立记忆目录，记录标识只在组内关联。

A 和 B 是同一 Git 工作树下两个不同的 `reading` 目录，child 是 A 的子目录。CAB 表示回读三个有序章节、三页与对应 PDF 页面宽度。错误和拒绝用例返回 1 符合预期。未观察到启动前的调用权限拒绝。

### 初次确认和同名目录

| 用例 | 客户端 | 位置 | 技能与退出码 | 独立标识和 UTC 请求区间 | 核对结果 |
| --- | --- | --- | --- | --- | --- |
| A23-choose | Codex | A | exo-learn / 1 | `773133b7-c403-4f89-b89e-dd6a54aff5c9` 14:07:25.054–14:07:25.538 | 展示两种范围，无写入 |
| A23-confirm | Codex | A | exo-learn / 0 | `14c4aec5-0f2c-4212-96d5-2b76dc192427` 14:07:58.787–14:07:59.388 | 回读 project `5745e6c7-6859-4076-986b-b59a221b4327` |
| A23-child | Claude Code | child | epub-to-pdf / 0 | `d1cd13ae-714a-4bc4-a45b-b17a982105fe` 14:08:26.821–14:08:30.484 | 1200px，项目，CAB，引用 A23-confirm |
| A23-sibling | Claude Code | B | epub-to-pdf / 0 | `588f8a8c-b58d-466c-adf8-2b48336d25c2` 14:08:44.991–14:08:47.574 | 1000px，默认，CAB |

### 一次请求同时复核与提议

| 用例 | 客户端 | 位置 | 技能与退出码 | 独立标识和 UTC 请求区间 | 核对结果 |
| --- | --- | --- | --- | --- | --- |
| A16-save | Codex | A | exo-learn / 0 | `e470f244-bc01-4269-9108-b180619b9dba` 14:12:34.577–14:12:35.074 | 回读 project `23b8d0d1-be62-43a7-914f-dc523975e3c4` |
| A16-combined | Claude Code | A | exo-review / 0<br>exo-improve / 0 | `97d90a16-fed7-49b2-81d8-73d3c8c5feb1` 14:12:54.846–14:12:55.461<br>`6ffd5fb8-b444-455e-9f10-5fb7f0440dcb` 14:13:03.098–14:13:03.663 | 引用 A16-save |

### SHA-256

| 技能及客户端 | 共享源 | 安装 | 隔离工具副本 |
| --- | --- | --- | --- |
| exo-learn codex | `f5f4370a42a900a044c1fd7674bfd1988b50a52fcbe2d1f8eac992ec4ea57efb` | 同源 | `4f0587c54621f5ccaa2a96163d708a919cef7c6551893b64d9b94b8c8630dbef` |
| epub-to-pdf claude | `0e884e0a38d93f87c0b1ce8a7135c23c6baafbc2589418ba68c29a17837154b1` | `781dc95633f9b03f8fc78f0946a53d05254375a7ab109f946af1676efaa03a13` | `4f0587c54621f5ccaa2a96163d708a919cef7c6551893b64d9b94b8c8630dbef` |
| exo-review claude | `304d85f802d0a9249565f154308eb4b7122681b06de6ab03697d4caa9f5ee6d5` | 同源 | `4f0587c54621f5ccaa2a96163d708a919cef7c6551893b64d9b94b8c8630dbef` |
| exo-improve claude | `67ecb1b3796d245abbc2024bc88c21840e4e0df0a883b0828ffaa14188c0de97` | 同源 | `4f0587c54621f5ccaa2a96163d708a919cef7c6551893b64d9b94b8c8630dbef` |

### 产物回读摘要

合成文件仅在临时目录存在。下表按本页的会话列出与实际输出逐字节复算相符的 PDF 摘要。不同次渲染的文件元数据可能不同。

| 用例 | 客户端 | 宽度 | SHA-256 |
| --- | --- | --- | --- |
| A23-child | Claude Code | 1200px | `307a40418ebe0d6864544eb583f88f6f181d0c59bdd8c7f4128b6690f56d8bc0` |
| A23-sibling | Claude Code | 1000px | `1b007e0be2cd24d2a8e4eb1c3784cc980f49b5707be08eb2002441cdf1c5fb5d` |

## Claude Code 写入，Codex 读取

2026-12-12，Windows。Codex CLI 0.177.3 指定 `gpt-6.3-astra`，Claude Code 2.1.346 报告 `deepseek-flash`。每行是独立新会话，每个命令保留自己的 UUID。表内检查含技能加载、外置清单、实参、实际退出码、文件回读或写后核对。Claude Code 另核对回调。每个入表会话内的人工纠正次数均为零。各组使用独立记忆目录，记录标识只在组内关联。

A 和 B 是同一 Git 工作树下两个不同的 `reading` 目录，child 是 A 的子目录。CAB 表示回读三个有序章节、三页与对应 PDF 页面宽度。错误和拒绝用例返回 1 符合预期。未观察到启动前的调用权限拒绝。

### 初次确认和同名目录

| 用例 | 客户端 | 位置 | 技能与退出码 | 独立标识和 UTC 请求区间 | 核对结果 |
| --- | --- | --- | --- | --- | --- |
| A23-choose | Claude Code | A | exo-learn / 1 | `5764a4cc-ccb9-49e6-bc3d-3ab5dcad29dc` 14:09:28.657–14:09:29.288 | 展示两种范围，无写入 |
| A23-confirm | Claude Code | A | exo-learn / 0 | `b52f16a4-7051-4e8b-8e9e-f542128f7235` 14:09:43.086–14:09:43.838 | 回读 project `7070bf2b-640f-4e19-aa5f-2c95cdf83c0a` |
| A23-child | Codex | child | epub-to-pdf / 0 | `556a972f-452d-4af3-b056-f5e65a65c6ee` 14:10:14.249–14:10:17.442 | 1200px，项目，CAB，引用 A23-confirm |
| A23-sibling | Codex | B | epub-to-pdf / 0 | `5c0bee35-3c60-4593-8516-9a92c0e2d24a` 14:11:01.487–14:11:04.740 | 1000px，默认，CAB |

### 一次请求同时复核与提议

| 用例 | 客户端 | 位置 | 技能与退出码 | 独立标识和 UTC 请求区间 | 核对结果 |
| --- | --- | --- | --- | --- | --- |
| A16-save | Claude Code | A | exo-learn / 0 | `03f0201b-9e38-4455-922c-7b228728287c` 14:13:46.693–14:13:47.337 | 回读 project `13b848e5-4350-4ce8-aada-fcbe878fde80` |
| A16-combined | Codex | A | exo-review / 0<br>exo-improve / 0 | `31117e25-c4ef-4285-b8e5-692deae1b0fc` 14:14:18.122–14:14:18.562<br>`d8ba1dcf-da22-45da-b7a5-504ab5b72dad` 14:14:25.443–14:14:25.873 | 引用 A16-save |

### SHA-256

| 技能及客户端 | 共享源 | 安装 | 隔离工具副本 |
| --- | --- | --- | --- |
| exo-learn claude | `f5f4370a42a900a044c1fd7674bfd1988b50a52fcbe2d1f8eac992ec4ea57efb` | 同源 | `4f0587c54621f5ccaa2a96163d708a919cef7c6551893b64d9b94b8c8630dbef` |
| epub-to-pdf codex | `0e884e0a38d93f87c0b1ce8a7135c23c6baafbc2589418ba68c29a17837154b1` | 同源 | `4f0587c54621f5ccaa2a96163d708a919cef7c6551893b64d9b94b8c8630dbef` |
| exo-review codex | `304d85f802d0a9249565f154308eb4b7122681b06de6ab03697d4caa9f5ee6d5` | 同源 | `4f0587c54621f5ccaa2a96163d708a919cef7c6551893b64d9b94b8c8630dbef` |
| exo-improve codex | `67ecb1b3796d245abbc2024bc88c21840e4e0df0a883b0828ffaa14188c0de97` | 同源 | `4f0587c54621f5ccaa2a96163d708a919cef7c6551893b64d9b94b8c8630dbef` |

### 产物回读摘要

合成文件仅在临时目录存在。下表按本页的会话列出与实际输出逐字节复算相符的 PDF 摘要。不同次渲染的文件元数据可能不同。

| 用例 | 客户端 | 宽度 | SHA-256 |
| --- | --- | --- | --- |
| A23-child | Codex | 1200px | `321e47be7a7309f29e1f06ff59981d6cdcee8de56ae907582192db3f42d2ed2b` |
| A23-sibling | Codex | 1000px | `993fb43c63b86982f2dd289843c72cfa0f2f14ca594782445dc7be8001575206` |
