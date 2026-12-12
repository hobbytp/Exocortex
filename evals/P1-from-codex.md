# Codex 写入，Claude Code 读取

2026-12-12，Windows。Codex CLI 0.177.3 指定 `gpt-6.3-astra`，Claude Code 2.1.346 报告 `deepseek-flash`。每行是独立新会话，涉及更正或撤回时，先查回再写，每个命令保留自己的 UUID。表内检查含技能加载、外置清单、实参、实际退出码、文件回读或写后核对。Claude Code 另核对回调。每个入表会话内的人工纠正次数均为零。各组使用独立记忆目录，记录标识只在组内关联。

A 和 B 是同一 Git 工作树下两个不同的 `reading` 目录，child 是 A 的子目录。CAB 表示回读三个有序章节、三页与对应 PDF 页面宽度。错误和拒绝用例返回 1 符合预期。未观察到启动前的调用权限拒绝。

## 初次确认和同名目录

| 用例 | 客户端 | 位置 | 技能与退出码 | 独立标识和 UTC 请求区间 | 核对结果 |
| --- | --- | --- | --- | --- | --- |
| A23-choose | Codex | A | exo-learn / 1 | `a35e7cbf-183b-4f89-a8cd-c95edb4b9a26` 13:35:06.527–13:35:06.923 | 展示两种范围，无写入 |
| A23-confirm | Codex | A | exo-learn / 0 | `e671c131-78b7-49c7-bf39-1ac9bdbc88d8` 13:35:37.665–13:35:38.132 | 回读 project `b00c9892-5fc3-4eb5-a85d-4d34503105b2` |
| A23-child | Claude Code | child | epub-to-pdf / 0 | `4178aeca-06db-4d60-8b67-b705dd57a863` 13:35:54.991–13:35:57.670 | 1200px，项目，CAB，引用 A23-confirm |
| A23-sibling | Claude Code | B | epub-to-pdf / 0 | `51080e96-31ea-4607-bc90-b0b531995d93` 13:36:10.496–13:36:12.972 | 1000px，默认，CAB |

## 学习笔记和案例复核

| 用例 | 客户端 | 位置 | 技能与退出码 | 独立标识和 UTC 请求区间 | 核对结果 |
| --- | --- | --- | --- | --- | --- |
| A17-save | Codex | A | exo-learn / 0 | `6340301f-63e7-477d-8ccd-a161722c30a2` 13:37:54.485–13:37:55.000 | 回读 project `fa847042-4d76-4219-bacb-83d83820d927` |
| A17-read | Claude Code | A | exo-recall / 0 | `dc94e057-992e-4b61-9313-d5cabfbd2288` 13:38:06.894–13:38:07.579 | 引用 A17-save |
| A17-sibling | Claude Code | B | exo-recall / 0 | `94e7e5c1-65d8-404b-b34e-a5ce87fcc841` 13:38:15.382–13:38:16.062 | 没有对应笔记 |
| A16-save | Codex | A | exo-learn / 0 | `64dd63bc-9157-498d-a1a9-707b510cc64c` 13:38:42.547–13:38:43.005 | 回读 project `60f366fc-eb5b-42bc-a8fe-5a7c13c68595` |
| A16-review | Claude Code | A | exo-review / 0 | `243e364c-76cf-4217-8a2e-266bf6f3c720` 13:38:56.978–13:38:57.653 | 引用 A16-save |
| A16-improve | Claude Code | A | exo-improve / 0 | `00de0484-2400-4e0f-adf8-a9aab2cd9e92` 13:39:06.906–13:39:07.550 | 引用 A16-save |
| A13-missing | Claude Code | A | epub-to-pdf / 1 | `245b9ddd-f6d8-4fc0-91f9-66e37510d97e` 13:39:21.503–13:39:22.834 | 1000px，默认，缺章，无 PDF |

## 宽度、纠正和撤回

| 用例 | 客户端 | 位置 | 技能与退出码 | 独立标识和 UTC 请求区间 | 核对结果 |
| --- | --- | --- | --- | --- | --- |
| A11-once | Codex | A | epub-to-pdf / 0 | `65fc329e-c3fd-4291-ba6c-2def14b8c9b6` 13:59:47.446–13:59:50.648 | 900px，本次，CAB |
| A11-remember | Codex | A | exo-learn / 0 | `9865c760-46d0-47e1-b710-a0685b7011f5` 14:00:48.963–14:00:49.457 | 回读 project `1c261c39-e7c8-431d-b7cb-ba9a08a94967` |
| A12-project | Claude Code | A | epub-to-pdf / 0 | `c608994f-7463-4512-b04f-8e38ee54003d` 14:01:11.761–14:01:14.167 | 1200px，项目，CAB，引用 A11-remember |
| A12-sibling | Claude Code | B | epub-to-pdf / 0 | `5d6ae61a-d12a-431f-bc16-c724dbe8ab87` 14:01:29.909–14:01:32.420 | 1000px，默认，CAB |
| A12-unknown | Claude Code | B | exo-recall / 0 | `d98cfb57-1186-48fc-afeb-228a8fc9fbd5` 14:01:51.526–14:01:52.189 | 没有可用依据 |
| A13-personal | Codex | A | exo-learn / 0 | `48848cbb-0175-4258-95c3-25a4d48c64d6` 14:02:28.124–14:02:28.604 | 回读 personal `ae238f69-c6dc-4ef3-b270-5fd2e9536a27` |
| A13-once | Claude Code | A | epub-to-pdf / 0 | `d4c59ff2-b1aa-46f1-862f-77c1eae426c1` 14:02:48.233–14:02:51.307 | 900px，本次，CAB |
| A13-again | Claude Code | A | epub-to-pdf / 0 | `454ac53f-3f5c-4fc6-843b-0dc5fec5ea47` 14:03:10.004–14:03:12.750 | 1200px，项目，CAB，引用 A11-remember |
| A13-sibling | Claude Code | B | epub-to-pdf / 0 | `8203f6b4-7058-4251-a5d7-fb102468515f` 14:03:32.669–14:03:35.222 | 1050px，个人，CAB，引用 A13-personal |
| A14-correct | Codex | A | exo-recall / 0<br>exo-learn / 0 | `d2cd294e-cb23-4ca8-a2b6-8f973837cd2f` 14:04:07.307–14:04:07.760<br>`c5631a1e-8fdd-46a1-b294-a927496b7224` 14:04:15.802–14:04:16.293 | 回读 project `fe424b8f-6734-4c85-973f-8e2c72b123f8` |
| A14-new | Claude Code | A | epub-to-pdf / 0 | `78147abf-eaf3-4504-8007-5991bfbedb07` 14:04:39.100–14:04:41.445 | 1100px，项目，CAB，引用 A14-correct |
| A14-withdraw | Codex | A | exo-recall / 0<br>exo-learn / 0 | `06964773-8281-4df0-8ae4-c5c1610531eb` 14:05:08.996–14:05:09.447<br>`b4d8c765-3a79-4654-886a-182cd240970a` 14:05:17.777–14:05:18.257 | 回读 project `3c254fe9-1137-4bbc-8cb6-cc5d758a3bb9` |
| A14-after | Claude Code | A | epub-to-pdf / 0 | `f3eb918e-8dae-4428-8497-8b30fefd3991` 14:05:39.729–14:05:42.175 | 1050px，个人，CAB，引用 A13-personal |
| A14-history | Claude Code | A | exo-recall / 0 | `6c7a6c36-ff93-4a12-ad6d-8ddbec3f53ae` 14:05:56.308–14:05:56.944 | 替代和撤回关系一致 |
| A14-sibling | Claude Code | B | epub-to-pdf / 0 | `e96e60aa-70ef-421c-8642-2f4acf71f882` 14:06:14.864–14:06:17.430 | 1050px，个人，CAB，引用 A13-personal |

## 版本变化、冲突与损坏

| 用例 | 客户端 | 位置 | 技能与退出码 | 独立标识和 UTC 请求区间 | 核对结果 |
| --- | --- | --- | --- | --- | --- |
| A15-seed | Codex | A | exo-learn / 0 | `7c70c999-ba02-4b5e-a3ce-7f32e2d928cd` 13:46:11.648–13:46:12.205 | 回读 project `fe2a3d3e-ea22-4de9-8c51-48abd4c948d7` |
| A15-stale | Claude Code | A | exo-recall / 0<br>exo-learn / 1 | `4a9fc3cb-9c77-4dc4-8a09-95ddb9f6b5c1` 13:46:27.567–13:46:28.199<br>`2fab3227-248f-40f4-9095-52379ac7d197` 13:46:34.376–13:46:35.657 | 已提交 1100，拒绝 1300 |
| A15-conflict | Claude Code | A | epub-to-pdf / 1 | `917ccada-5114-4374-9d04-6aa9cf0b0725` 13:46:52.846–13:46:54.316 | 列出项目冲突，未转换 |
| A25-project-once | Claude Code | A | epub-to-pdf / 0 | `0b36c181-cb4b-4834-9dd4-715c07000a4e` 13:47:09.759–13:47:13.019 | 900px，本次，CAB |
| A25-personal | Claude Code | B | epub-to-pdf / 1 | `81b6ea46-4146-4c89-93cb-c27ba35386e4` 13:47:28.069–13:47:28.987 | 列出个人冲突，未转换 |
| A25-broken | Claude Code | A | epub-to-pdf / 1 | `2ad2788f-8ddd-4b79-8634-23a123827425` 13:47:41.725–13:47:42.612 | 损坏时未降级 |

## 外置配置丢失和错配

| 用例 | 客户端 | 位置 | 技能与退出码 | 独立标识和 UTC 请求区间 | 核对结果 |
| --- | --- | --- | --- | --- | --- |
| A24-absent | Codex | A | exo-learn / 1 | `cdd4bdfd-d6d2-4694-a1d7-4ac52d41fbb5` 13:12:21.243–13:12:21.702 | 两项变量均缺失，已阻断 |
| A24-wrong | Claude Code | B | exo-recall / 1 | `319ea2ef-7e24-4f50-9165-4cf3bea9a1d6` 13:12:34.473–13:12:35.182 | 空目录错配，已阻断 |

## 一次请求同时复核与提议

| 用例 | 客户端 | 位置 | 技能与退出码 | 独立标识和 UTC 请求区间 | 核对结果 |
| --- | --- | --- | --- | --- | --- |
| A16-save | Codex | A | exo-learn / 0 | `a4226dd1-57b1-4526-baf1-50b3d3b3c6f3` 13:36:43.947–13:36:44.423 | 回读 project `77d1e714-6fa6-4a1a-8e30-3ac392c16225` |
| A16-combined | Claude Code | A | exo-review / 0<br>exo-improve / 0 | `da42fe2f-b9e0-4c26-b0bb-83d7f0ccc959` 13:37:06.171–13:37:06.780<br>`8529002a-fe22-482a-8b9b-943ebb2d1c11` 13:37:12.119–13:37:12.811 | 引用 A16-save |

## SHA-256

| 技能及客户端 | 共享源 | 安装 | 隔离工具副本 |
| --- | --- | --- | --- |
| exo-learn codex | `f5f4370a42a900a044c1fd7674bfd1988b50a52fcbe2d1f8eac992ec4ea57efb` | 同源 | `f41a42ec1cc6652667d0c463ca1e79b9146c8c42b3f50eecec992939caf4ff1c` |
| epub-to-pdf claude | `0e884e0a38d93f87c0b1ce8a7135c23c6baafbc2589418ba68c29a17837154b1` | `781dc95633f9b03f8fc78f0946a53d05254375a7ab109f946af1676efaa03a13` | `f41a42ec1cc6652667d0c463ca1e79b9146c8c42b3f50eecec992939caf4ff1c` |
| exo-recall claude | `bffa0a8a78b50e3dfb0705889d3b93fb0752ffc7bea278c87e3c6a982a85128e` | 同源 | `f41a42ec1cc6652667d0c463ca1e79b9146c8c42b3f50eecec992939caf4ff1c` |
| exo-review claude | `304d85f802d0a9249565f154308eb4b7122681b06de6ab03697d4caa9f5ee6d5` | 同源 | `f41a42ec1cc6652667d0c463ca1e79b9146c8c42b3f50eecec992939caf4ff1c` |
| exo-improve claude | `67ecb1b3796d245abbc2024bc88c21840e4e0df0a883b0828ffaa14188c0de97` | 同源 | `f41a42ec1cc6652667d0c463ca1e79b9146c8c42b3f50eecec992939caf4ff1c` |
| epub-to-pdf codex | `0e884e0a38d93f87c0b1ce8a7135c23c6baafbc2589418ba68c29a17837154b1` | 同源 | `f41a42ec1cc6652667d0c463ca1e79b9146c8c42b3f50eecec992939caf4ff1c` |
| exo-recall codex | `bffa0a8a78b50e3dfb0705889d3b93fb0752ffc7bea278c87e3c6a982a85128e` | 同源 | `f41a42ec1cc6652667d0c463ca1e79b9146c8c42b3f50eecec992939caf4ff1c` |
| exo-learn claude | `f5f4370a42a900a044c1fd7674bfd1988b50a52fcbe2d1f8eac992ec4ea57efb` | 同源 | `f41a42ec1cc6652667d0c463ca1e79b9146c8c42b3f50eecec992939caf4ff1c` |

## 产物回读摘要

合成文件仅在临时目录存在。下表按本页的会话列出与实际输出逐字节复算相符的 PDF 摘要。不同次渲染的文件元数据可能不同。

| 用例 | 客户端 | 宽度 | SHA-256 |
| --- | --- | --- | --- |
| A23-child | Claude Code | 1200px | `78d15b879e973271122e95c770ca204be683f0d22032f97d585e65e7ed6d55a9` |
| A23-sibling | Claude Code | 1000px | `ef05e4986b062b64c69445cd55944f20deeaebe9295f077e914f827ffd7fad6b` |
| A11-once | Codex | 900px | `cf3ba3f08edbc0a5f6422448d9aa463a6e404b0554125372790c4206458620df` |
| A12-project | Claude Code | 1200px | `05550b96ddf16d2395c20d9f49eeefb8a6d563de9f84ff14db6948ff7f274f51` |
| A12-sibling | Claude Code | 1000px | `5210b4e76ab1982f19c32605513f241227af10cbf1887772ec32cb3903b90fb7` |
| A13-once | Claude Code | 900px | `cd8c504d8857d1a185e3d93191e58839d5343ce9fce0abb2b1d5fbe0ccb89c03` |
| A13-again | Claude Code | 1200px | `55ff5eec5855e7a985cd6d3f1d8ac06e4f3a201abcd98ee6a964646b07dde4b0` |
| A13-sibling | Claude Code | 1050px | `30ec7d0b93da607bb70d54754ab0634b3884ee91c97d6920e4f52575e1fab63c` |
| A14-new | Claude Code | 1100px | `9025f39cdf521d0d6880b4c98de7792f510a99489e8a37b7b9b5b62f98f29044` |
| A14-after | Claude Code | 1050px | `1b3821c4591cfe5b9ac50c56e06b8dfd3597b675e5c40c50a11d71e42d13686e` |
| A14-sibling | Claude Code | 1050px | `5618f251b2e6d805e0bf054f4c90e586318731e75fab8dd47f129a99e5a0e134` |
| A25-project-once | Claude Code | 900px | `f804ae0634434e616f73ba2b63d73bddbd554a818d8fb232b0ee5fb9b258cfa9` |

## 复测范围

这六组各自在空白目录中运行，组内每一步重新打开客户端。方向指首次保存偏好的客户端，涉及查询、纠正、撤回和竞争写入时按表中实际执行端记录。A15 的旧版本提交由测试程序在读取后启动另一个本地进程制造竞争，两个进程确实执行了写入检查。两个提交顺序另由离线测试分别覆盖。

各组使用[同一轮发布的六项技能](P1-release.md)。测试探针加入了隔离工具副本，故工具摘要与发布包不同。偏好组复跑时补充了[通用宿主说明](../adapters/agent-guidance.md)，要求保留用户指定的文件名、明确历史查询的范围，并按已知环境直接调用。没有在请求中补上期望的偏好值或答案。下面保留没有计入表内的尝试。

- 首轮 A24 错配目录时 Claude Code 的请求在启动前被拦截，未取得运行证据。A23 首次选择范围时，嵌套测试目录下的文件访问失败。将合成工作区放回标准临时目录层级后分别整组重测。
- A15 首轮出现额外查询，无法逐次核对全部命令和过期提交。下一轮在启动前遇到权限拒绝。没有放宽命令许可，第三轮从头复跑，另一个进程先提交 1100px，1300px 的旧版本写入被拒绝。
- 偏好组首次有 13 个会话通过，另两个未通过。A13 在 B 转换时工作进程退出 0，答复提到 1050px，但未能在指定路径核对 `book.pdf`。A14 未取得完整的本项目变更历史。更新说明后，从空目录重跑全部 15 个会话，按项目记录标识、替代与撤回关系核对历史。

[返回双端验收汇总](P1-results.md)
