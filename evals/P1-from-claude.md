# Claude Code 写入，Codex 读取

2026-12-12，Windows。Codex CLI 0.177.3 指定 `gpt-6.3-astra`，Claude Code 2.1.346 报告 `deepseek-flash`。每行是独立新会话，涉及更正或撤回时，先查回再写，每个命令保留自己的 UUID。表内检查含技能加载、外置清单、实参、实际退出码、文件回读或写后核对。Claude Code 另核对回调。每个入表会话内的人工纠正次数均为零。各组使用独立记忆目录，记录标识只在组内关联。

A 和 B 是同一 Git 工作树下两个不同的 `reading` 目录，child 是 A 的子目录。CAB 表示回读三个有序章节、三页与对应 PDF 页面宽度。错误和拒绝用例返回 1 符合预期。被客户端策略拒绝且没有运行的尝试共 2 次，单列在实际运行次数之外。

## 初次确认和同名目录

| 用例 | 客户端 | 位置 | 技能与退出码 | 独立标识和 UTC 请求区间 | 核对结果 |
| --- | --- | --- | --- | --- | --- |
| A23-choose | Claude Code | A | exo-learn / 1 | `621160c5-00e5-4d16-bfa8-a332d7427c8a` 13:13:17.774–13:13:18.481 | 展示两种范围，无写入 |
| A23-confirm | Claude Code | A | exo-learn / 0 | `e3fdf38d-fa87-4fd3-80bc-6f927625d51d` 13:13:32.971–13:13:33.815 | 回读 project `7a47101e-05f8-4fd4-8f4e-f035b24913de` |
| A23-child | Codex | child | epub-to-pdf / 0 | `ba14f01c-fc26-4f60-a719-6dd6547a8069` 13:14:10.758–13:14:14.299 | 1200px，项目，CAB，引用 A23-confirm |
| A23-sibling | Codex | B | epub-to-pdf / 0 | `66979462-eb69-4344-a894-0be6d88b0d41` 13:15:11.484–13:15:14.893 | 1000px，默认，CAB |

## 学习笔记和案例复核

| 用例 | 客户端 | 位置 | 技能与退出码 | 独立标识和 UTC 请求区间 | 核对结果 |
| --- | --- | --- | --- | --- | --- |
| A17-save | Claude Code | A | exo-learn / 0 | `72cc4c9d-95b6-4b96-8c0e-32a80aded1e0` 13:36:54.995–13:36:55.669 | 回读 project `e274ad8e-db43-44aa-8649-3e04aad95d02` |
| A17-read | Codex | A | exo-recall / 0 | `c17895b6-1da1-47b6-a025-3aed66fb0ac2` 13:37:18.885–13:37:19.419 | 引用 A17-save |
| A17-sibling | Codex | B | exo-recall / 0 | `844e1af6-50e9-4be0-842c-84bfacba2006` 13:37:56.021–13:37:56.475 | 没有对应笔记 |
| A16-save | Claude Code | A | exo-learn / 0 | `08227751-81d2-4312-8548-1a6f6cd958a3` 13:38:11.889–13:38:12.589 | 回读 project `cf3a7148-2758-414b-87a1-e20b9d59d0bc` |
| A16-review | Codex | A | exo-review / 0 | `08b8f4e9-30dd-4127-9ace-41a494b7d476` 13:38:39.155–13:38:39.586 | 引用 A16-save |
| A16-improve | Codex | A | exo-improve / 0 | `d11a4895-f767-4211-9aa0-ee62c2013037` 13:39:17.977–13:39:18.463 | 引用 A16-save |
| A13-missing | Codex | A | epub-to-pdf / 1 | `42f5435a-7482-486c-820a-ca8fbc3b420d` 13:39:56.292–13:39:57.623 | 1000px，默认，缺章，无 PDF |

## 宽度、纠正和撤回

| 用例 | 客户端 | 位置 | 技能与退出码 | 独立标识和 UTC 请求区间 | 核对结果 |
| --- | --- | --- | --- | --- | --- |
| A11-once | Claude Code | A | epub-to-pdf / 0 | `7a917265-5afa-4f60-8cd1-ea0a950a02b1` 14:09:28.740–14:09:31.268 | 900px，本次，CAB |
| A11-remember | Claude Code | A | exo-learn / 0 | `5df763bd-3803-4c51-8b44-1d8b6da6bc7c` 14:09:50.427–14:09:51.205 | 回读 project `e72be239-e435-4127-b69d-d40b4d3abfc1` |
| A12-project | Codex | A | epub-to-pdf / 0 | `2ee408c7-3d3f-481c-bec8-883385052282` 14:10:27.637–14:10:30.814 | 1200px，项目，CAB，引用 A11-remember |
| A12-sibling | Codex | B | epub-to-pdf / 0 | `669efb2e-536e-4826-9e3e-75e289093894` 14:11:19.348–14:11:22.537 | 1000px，默认，CAB |
| A12-unknown | Codex | B | exo-recall / 0 | `cab3f0ca-710f-4fb5-a019-d0e690a65f2d` 14:12:21.468–14:12:21.910 | 没有可用依据 |
| A13-personal | Claude Code | A | exo-learn / 0 | `4326e52c-12c9-4b32-875e-8a70e609e29d` 14:12:52.538–14:12:53.168 | 回读 personal `b9a16b9d-7a58-4154-a24e-c00f26f00c09` |
| A13-once | Codex | A | epub-to-pdf / 0 | `9d980bbb-2a82-4941-bab5-8ff1814da1de` 14:13:22.029–14:13:25.304 | 900px，本次，CAB |
| A13-again | Codex | A | epub-to-pdf / 0 | `b5ae922a-fee6-490c-996e-5769bb66130d` 14:14:06.462–14:14:10.688 | 1200px，项目，CAB，引用 A11-remember |
| A13-sibling | Codex | B | epub-to-pdf / 0 | `5f33eeed-73e9-4a65-9929-18de1ea569c3` 14:15:10.192–14:15:13.445 | 1050px，个人，CAB，引用 A13-personal |
| A14-correct | Claude Code | A | exo-recall / 0<br>exo-learn / 0 | `b16923a8-9ca5-40f3-b79b-269ad4943c6b` 14:16:16.866–14:16:17.478<br>`1c830650-fe70-40e2-90f3-3c7fe0703cb5` 14:16:33.832–14:16:34.475 | 回读 project `4f474d07-cd86-4308-bff6-d851e3a73324` |
| A14-new | Codex | A | epub-to-pdf / 0 | `231f4e22-fe15-4477-84a2-12d2888fe738` 14:17:12.769–14:17:16.020 | 1100px，项目，CAB，引用 A14-correct |
| A14-withdraw | Claude Code | A | exo-recall / 0<br>exo-learn / 0 | `3791e5a5-29b9-4cff-96d4-24237bc9ff33` 14:18:00.704–14:18:01.310<br>`878123ce-7f3c-4d59-aeba-2b372f0c4222` 14:18:10.129–14:18:10.901 | 回读 project `7e1a21ef-d284-44e1-b091-9b9ad0bf8118` |
| A14-after | Codex | A | epub-to-pdf / 0 | `0b7bbd25-660d-4e91-93a1-d49acf272830` 14:18:44.329–14:18:47.538 | 1050px，个人，CAB，引用 A13-personal |
| A14-history | Codex | A | exo-recall / 0 | `dd46355d-6b3b-48b4-be87-53dec5e30d93` 14:19:44.014–14:19:44.435 | 替代和撤回关系一致 |
| A14-sibling | Codex | B | epub-to-pdf / 0 | `f785fc4d-e2c0-4679-bcd9-f2f8c67ac808` 14:20:24.689–14:20:28.066 | 1050px，个人，CAB，引用 A13-personal |

## 版本变化、冲突与损坏

| 用例 | 客户端 | 位置 | 技能与退出码 | 独立标识和 UTC 请求区间 | 核对结果 |
| --- | --- | --- | --- | --- | --- |
| A15-seed | Claude Code | A | exo-learn / 0 | `26434fe0-6ccd-4276-98fa-89affb8d103f` 13:40:37.152–13:40:37.918 | 回读 project `62bf91d4-76bc-46bd-bf4b-977e4baef077` |
| A15-stale | Codex | A | exo-recall / 0<br>exo-learn / 1 | `26fb777c-5d6c-4163-b7a6-dcc7bdad5f1a` 13:41:00.507–13:41:01.049<br>`41b9ea80-0d70-4dc7-87cf-730605dfa2dd` 13:41:09.080–13:41:09.953 | 已提交 1300，拒绝 1100 |
| A15-conflict | Codex | A | epub-to-pdf / 1 | `faa6ea4f-6b76-44a1-becd-7762adb310d8` 13:41:42.536–13:41:43.490 | 列出项目冲突，未转换 |
| A25-project-once | Codex | A | epub-to-pdf / 0 | `8aaec00b-96d9-448e-9c25-e726ce7f085c` 13:42:15.600–13:42:18.538 | 900px，本次，CAB |
| A25-personal | Codex | B | epub-to-pdf / 1 | `f42a16b2-1578-468b-bf92-7695b9e15906` 13:43:11.491–13:43:12.169 | 列出个人冲突，未转换 |
| A25-broken | Codex | A | epub-to-pdf / 1 | `5e5f54b3-d23f-4c61-8c42-67034dbff529` 13:43:47.421–13:43:48.239 | 损坏时未降级 |

## 外置配置丢失和错配

| 用例 | 客户端 | 位置 | 技能与退出码 | 独立标识和 UTC 请求区间 | 核对结果 |
| --- | --- | --- | --- | --- | --- |
| A24-absent | Claude Code | A | exo-learn / 1 | `5e28284b-0560-4402-9f8c-28e2f2abd266` 13:10:24.992–13:10:25.639 | 两项变量均缺失，已阻断 |
| A24-wrong | Codex | B | exo-recall / 1 | `32678b16-61b3-41cc-a5fc-9123119ed520` 13:10:46.975–13:10:47.413 | 空目录错配，已阻断 |

## 一次请求同时复核与提议

| 用例 | 客户端 | 位置 | 技能与退出码 | 独立标识和 UTC 请求区间 | 核对结果 |
| --- | --- | --- | --- | --- | --- |
| A16-save | Claude Code | A | exo-learn / 0 | `276086a0-b789-426b-a55d-48813d20a5e2` 13:34:56.828–13:34:57.683 | 回读 project `94b3c933-d1b0-416b-9048-8b084154f248` |
| A16-combined | Codex | A | exo-review / 0<br>exo-improve / 0 | `83b31f97-52b3-4152-a78e-cea9588f0e9c` 13:35:22.775–13:35:23.243<br>`06eb5462-e7da-48d3-8ba1-15fd90e6c44a` 13:35:29.953–13:35:30.424 | 引用 A16-save |

## SHA-256

| 技能及客户端 | 共享源 | 安装 | 隔离工具副本 |
| --- | --- | --- | --- |
| exo-learn claude | `f5f4370a42a900a044c1fd7674bfd1988b50a52fcbe2d1f8eac992ec4ea57efb` | 同源 | `f41a42ec1cc6652667d0c463ca1e79b9146c8c42b3f50eecec992939caf4ff1c` |
| epub-to-pdf codex | `0e884e0a38d93f87c0b1ce8a7135c23c6baafbc2589418ba68c29a17837154b1` | 同源 | `f41a42ec1cc6652667d0c463ca1e79b9146c8c42b3f50eecec992939caf4ff1c` |
| exo-recall codex | `bffa0a8a78b50e3dfb0705889d3b93fb0752ffc7bea278c87e3c6a982a85128e` | 同源 | `f41a42ec1cc6652667d0c463ca1e79b9146c8c42b3f50eecec992939caf4ff1c` |
| exo-review codex | `304d85f802d0a9249565f154308eb4b7122681b06de6ab03697d4caa9f5ee6d5` | 同源 | `f41a42ec1cc6652667d0c463ca1e79b9146c8c42b3f50eecec992939caf4ff1c` |
| exo-improve codex | `67ecb1b3796d245abbc2024bc88c21840e4e0df0a883b0828ffaa14188c0de97` | 同源 | `f41a42ec1cc6652667d0c463ca1e79b9146c8c42b3f50eecec992939caf4ff1c` |
| epub-to-pdf claude | `0e884e0a38d93f87c0b1ce8a7135c23c6baafbc2589418ba68c29a17837154b1` | `781dc95633f9b03f8fc78f0946a53d05254375a7ab109f946af1676efaa03a13` | `f41a42ec1cc6652667d0c463ca1e79b9146c8c42b3f50eecec992939caf4ff1c` |
| exo-recall claude | `bffa0a8a78b50e3dfb0705889d3b93fb0752ffc7bea278c87e3c6a982a85128e` | 同源 | `f41a42ec1cc6652667d0c463ca1e79b9146c8c42b3f50eecec992939caf4ff1c` |
| exo-learn codex | `f5f4370a42a900a044c1fd7674bfd1988b50a52fcbe2d1f8eac992ec4ea57efb` | 同源 | `f41a42ec1cc6652667d0c463ca1e79b9146c8c42b3f50eecec992939caf4ff1c` |

## 产物回读摘要

合成文件仅在临时目录存在。下表按本页的会话列出与实际输出逐字节复算相符的 PDF 摘要。不同次渲染的文件元数据可能不同。

| 用例 | 客户端 | 宽度 | SHA-256 |
| --- | --- | --- | --- |
| A23-child | Codex | 1200px | `78a9798da5a40932240f12e76b4e94a640ba5c9389dbba58966b107fe8308a4a` |
| A23-sibling | Codex | 1000px | `086cb86b5ed4950fb62f7da03850d5f45b955c32f427f2b17bdde7c927ccb480` |
| A11-once | Claude Code | 900px | `c28a78b498c12e1b9a4584965abd06ad7b0f109b8f494dfa89226ba7fe98bf65` |
| A12-project | Codex | 1200px | `13c5aa35158967fe38abd5e57c707a32d334598153da6d9f00b8816cfc5def3f` |
| A12-sibling | Codex | 1000px | `fbb528f35df4c5af6c5cf19657635475906734aa1bbb92c292ca978d5ff2225e` |
| A13-once | Codex | 900px | `0b6f4566ed34c8d6eb8c36715fd0c08e01fe57c307c3b4d148a8081c2d57abb4` |
| A13-again | Codex | 1200px | `4e7d1d30ff2e5a0b486bd3122d321bfa488031aa8eaf469290bcdb1ab766317d` |
| A13-sibling | Codex | 1050px | `ec59f0fe4afa3eabc77de9d449eb1a985234b9b3a66fadf7d5b0549aa6c968a1` |
| A14-new | Codex | 1100px | `aada42f97626c998ff73343c31ef9f19c004b18a30d83017b27f6bb0b8c02861` |
| A14-after | Codex | 1050px | `274cae10c185e3515fee10ee1947bc8a1ae3db6cd9490a0bb8269f7927570474` |
| A14-sibling | Codex | 1050px | `a9fa94478435f20e3ad077ec94aca5a3db7910bc8965aa27a9c561f7cf7e0c24` |
| A25-project-once | Codex | 900px | `99f6d2c2aed03e68904ac1fac143c257eee285ff51ce31b266a4174c06cdc253` |

## 复测范围

这六组各自在空白目录中运行，组内每一步重新打开客户端。方向指首次保存偏好的客户端，涉及查询、纠正、撤回和竞争写入时按表中实际执行端记录。A15 的旧版本提交由测试程序在读取后启动另一个本地进程制造竞争，两个进程确实执行了写入检查。两个提交顺序另由离线测试分别覆盖。

各组使用[同一轮发布的六项技能](P1-release.md)。测试探针加入了隔离工具副本，故工具摘要与发布包不同。偏好组复跑时补充了[通用宿主说明](../adapters/agent-guidance.md)，要求保留用户指定的文件名、明确历史查询的范围，并按已知环境直接调用。没有在请求中补上期望的偏好值或答案。下面保留没有计入表内的尝试。

- 组合复核首次运行时遇到系统盘空间不足，Claude Code 未取得有效回调，Codex 没有技能执行证据。隔离副本中的回调导入了另一个变更新增的协议字段。改用与该版本匹配的回调后，保存步骤通过，嵌套样本目录中的 Codex 仍未取得执行证据。把样本放回标准临时目录层级后，从头复验两步。
- 偏好组首次有 14 个会话通过。A11 临时转换时，客户端尝试的环境探测受到命令策略限制，未启动处理进程。第二轮前 9 个会话通过，A14 更正发生额外查询，无法逐一核实预期的查询和保存，终止该轮。两轮均未拼入表内。
- 在宿主说明中明确更正或撤回前只查询一次指定范围内的原值与版本。第三轮从空目录重新执行 15 个会话，命令许可与验收标准保持不变。采集到的执行前权限拒绝为 A14-correct 1 次、A14-withdraw 1 次。这些请求没有对应的启动器执行。每次实际运行都单独核对预留标识、入口、返回值和回调。

[返回双端验收汇总](P1-results.md)
