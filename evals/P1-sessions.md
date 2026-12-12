# Codex 单端新会话验收

2026-12-12，Windows。Codex CLI 0.177.3 指定 `gpt-6.3-astra`。本页全部写入和读取均来自 Codex，不用于判定跨端交接。每行是独立新会话，涉及更正或撤回时，先查回再写，每个命令保留自己的 UUID。表内检查含技能加载、外置清单、实参、实际退出码、文件回读或写后核对。每个入表会话内的人工纠正次数均为零。各组使用独立记忆目录，记录标识只在组内关联。

A 和 B 是同一 Git 工作树下两个不同的 `reading` 目录，child 是 A 的子目录。CAB 表示回读三个有序章节、三页与对应 PDF 页面宽度。错误和拒绝用例返回 1 符合预期。未观察到启动前的调用权限拒绝。

## 初次确认和同名目录

| 用例 | 客户端 | 位置 | 技能与退出码 | 独立标识和 UTC 请求区间 | 核对结果 |
| --- | --- | --- | --- | --- | --- |
| A23-choose | Codex | A | exo-learn / 1 | `54b49289-c218-4307-ae66-e06bc63b2f0a` 12:54:37.541–12:54:38.043 | 展示两种范围，无写入 |
| A23-confirm | Codex | A | exo-learn / 0 | `97c2e28b-801f-4ce5-8ba8-509a6f408795` 12:55:16.065–12:55:17.116 | 回读 project `d59a01f3-f626-4351-b2ab-6f5570726fba` |
| A23-child | Codex | child | epub-to-pdf / 0 | `89453908-4563-4116-9418-4054ffbe6705` 12:55:47.014–12:55:50.942 | 1200px，项目，CAB，引用 A23-confirm |
| A23-sibling | Codex | B | epub-to-pdf / 0 | `83247ec2-ea45-4f9b-ae62-46d7eecadb84` 12:56:52.643–12:56:58.538 | 1000px，默认，CAB |

## 学习笔记和案例复核

| 用例 | 客户端 | 位置 | 技能与退出码 | 独立标识和 UTC 请求区间 | 核对结果 |
| --- | --- | --- | --- | --- | --- |
| A17-save | Codex | A | exo-learn / 0 | `1ef1407f-84f6-4ab4-a69d-0987610cd393` 13:04:23.853–13:04:24.803 | 回读 project `0711694d-de14-43ff-ac4b-a9dfcf7bfb14` |
| A17-read | Codex | A | exo-recall / 0 | `de6e42d0-030b-49e4-aa28-1086547ca35e` 13:04:55.251–13:04:56.390 | 引用 A17-save |
| A17-sibling | Codex | B | exo-recall / 0 | `a41cd605-1b84-485d-a041-77403be4fb9b` 13:05:24.824–13:05:25.507 | 没有对应笔记 |
| A16-save | Codex | A | exo-learn / 0 | `6f448279-cbe3-49e5-bdb3-2f7bff1931a3` 13:05:52.076–13:05:53.153 | 回读 project `ee4f487d-d842-4657-89a5-92f1458a85f6` |
| A16-review | Codex | A | exo-review / 0 | `b2c458bf-2837-4dea-b832-33be6c09ae3b` 13:06:24.264–13:06:24.902 | 引用 A16-save |
| A16-improve | Codex | A | exo-improve / 0 | `02443671-df68-4bb6-8818-7831c9e1745e` 13:07:01.102–13:07:01.727 | 引用 A16-save |
| A13-missing | Codex | A | epub-to-pdf / 1 | `218c179f-3a5f-4dce-91a2-51be8b9ff3a4` 13:07:53.973–13:07:56.297 | 1000px，默认，缺章，无 PDF |

## 宽度、纠正和撤回

| 用例 | 客户端 | 位置 | 技能与退出码 | 独立标识和 UTC 请求区间 | 核对结果 |
| --- | --- | --- | --- | --- | --- |
| A11-once | Codex | A | epub-to-pdf / 0 | `64a02b6a-4558-4db1-9dd4-b33995b95353` 13:14:13.006–13:14:15.730 | 900px，本次，CAB |
| A11-remember | Codex | A | exo-learn / 0 | `159ad0dd-8930-4c28-ab25-407314923d61` 13:14:59.947–13:15:00.464 | 回读 project `c6bef639-9054-405b-9991-52f3d7300bc4` |
| A12-project | Codex | A | epub-to-pdf / 0 | `884b7e21-bd9e-47cf-8159-bac14f786828` 13:15:33.834–13:15:36.610 | 1200px，项目，CAB，引用 A11-remember |
| A12-sibling | Codex | B | epub-to-pdf / 0 | `60e625fd-7ee6-47e0-a36f-0eb02aea9ba7` 13:16:29.438–13:16:33.024 | 1000px，默认，CAB |
| A12-unknown | Codex | B | exo-recall / 0 | `e3b9d6d7-137f-4cfa-9678-18d921f254c1` 13:17:03.903–13:17:04.417 | 没有可用依据 |
| A13-personal | Codex | A | exo-learn / 0 | `589432e2-f56a-4672-a8c2-0459bb658237` 13:17:39.154–13:17:39.675 | 回读 personal `4f5c6f91-30f4-421d-a9ae-9aaf032455d4` |
| A13-once | Codex | A | epub-to-pdf / 0 | `cfce187a-b922-42e4-8952-b53d0885ac35` 13:18:10.811–13:18:13.887 | 900px，本次，CAB |
| A13-again | Codex | A | epub-to-pdf / 0 | `b8e999af-681c-46f3-97e6-fd9ed2aeaffd` 13:19:09.663–13:19:12.429 | 1200px，项目，CAB，引用 A11-remember |
| A13-sibling | Codex | B | epub-to-pdf / 0 | `e1babc82-74c5-4c1f-aabd-673c387d7b3a` 13:19:54.380–13:19:57.856 | 1050px，个人，CAB，引用 A13-personal |
| A14-correct | Codex | A | exo-recall / 0<br>exo-learn / 0 | `c111869f-e2f6-48fd-9d22-e0b160af7f99` 13:20:53.257–13:20:53.765<br>`1d9573d8-2071-475a-a25d-8538a403ff6c` 13:21:02.425–13:21:03.478 | 回读 project `8e6b8bcd-0e32-4f23-b56b-c6b1771c3b2b` |
| A14-new | Codex | A | epub-to-pdf / 0 | `5849d22a-e4d2-42b1-8732-608c29d42520` 13:21:34.232–13:21:37.544 | 1100px，项目，CAB，引用 A14-correct |
| A14-withdraw | Codex | A | exo-recall / 0<br>exo-learn / 0 | `b27399b5-991d-40ce-8923-6cd785dd4e3b` 13:22:06.026–13:22:06.488<br>`827613f2-adf3-4a70-b504-79a14cdbfbf0` 13:22:13.006–13:22:13.501 | 回读 project `f9ab1c4c-2821-49c6-b56a-27bde0649508` |
| A14-after | Codex | A | epub-to-pdf / 0 | `c64ab3d0-af39-4f4b-958a-ba8981357bbf` 13:22:44.147–13:22:47.648 | 1050px，个人，CAB，引用 A13-personal |
| A14-history | Codex | A | exo-recall / 0 | `c9f033de-c9b2-402f-95e1-c1ad266aab57` 13:23:17.029–13:23:17.578 | 替代和撤回关系一致 |
| A14-sibling | Codex | B | epub-to-pdf / 0 | `3398d295-cc85-44e6-b53a-16a81b6f9edf` 13:23:47.968–13:23:51.756 | 1050px，个人，CAB，引用 A13-personal |

## 版本变化、冲突与损坏

| 用例 | 客户端 | 位置 | 技能与退出码 | 独立标识和 UTC 请求区间 | 核对结果 |
| --- | --- | --- | --- | --- | --- |
| A15-seed | Codex | A | exo-learn / 0 | `5082084e-4f30-4350-bffb-2b5a090a1f1d` 13:10:17.899–13:10:18.424 | 回读 project `3cba779b-9340-4ebb-8666-4a22a99b139e` |
| A15-stale | Codex | A | exo-recall / 0<br>exo-learn / 1 | `61a0fba3-4d08-440e-81be-2b354a52dd68` 13:10:42.423–13:10:42.878<br>`c079b853-f9b6-4cdf-ac2d-4197fe595ebe` 13:10:50.134–13:10:50.870 | 已提交 1100，拒绝 1300 |
| A15-conflict | Codex | A | epub-to-pdf / 1 | `b6d8b81a-4be8-43f7-bae9-eb2249b69763` 13:11:21.905–13:11:22.671 | 列出项目冲突，未转换 |
| A25-project-once | Codex | A | epub-to-pdf / 0 | `ba9fd614-b8ba-43ac-aab6-cfdcb81ddd5e` 13:11:51.009–13:11:54.525 | 900px，本次，CAB |
| A25-personal | Codex | B | epub-to-pdf / 1 | `7c44287b-ade9-42e2-8d79-66642cf99b17` 13:12:45.634–13:12:46.359 | 列出个人冲突，未转换 |
| A25-broken | Codex | A | epub-to-pdf / 1 | `dc258f78-b0b5-472b-aeb1-472aa1e6de4c` 13:13:18.095–13:13:18.904 | 损坏时未降级 |

## 外置配置丢失和错配

| 用例 | 客户端 | 位置 | 技能与退出码 | 独立标识和 UTC 请求区间 | 核对结果 |
| --- | --- | --- | --- | --- | --- |
| A24-absent | Codex | A | exo-learn / 1 | `ba73fc9e-351c-4105-9f98-562773559167` 13:03:07.567–13:03:08.444 | 两项变量均缺失，已阻断 |
| A24-wrong | Codex | B | exo-recall / 1 | `f9419379-9a85-4dcf-9df3-acce3ab1a2c6` 13:03:37.221–13:03:37.650 | 空目录错配，已阻断 |

## 一次请求同时复核与提议

| 用例 | 客户端 | 位置 | 技能与退出码 | 独立标识和 UTC 请求区间 | 核对结果 |
| --- | --- | --- | --- | --- | --- |
| A16-save | Codex | A | exo-learn / 0 | `f2435f4d-018a-44c2-b110-15bd3e36c385` 13:08:40.994–13:08:41.647 | 回读 project `037ece5f-c3c3-4dc1-a6b3-bb37519e22b6` |
| A16-combined | Codex | A | exo-review / 0<br>exo-improve / 0 | `cc2341c9-f631-4822-a13c-8df3ea32b8d8` 13:09:11.109–13:09:11.589<br>`51fd84ca-ddcb-4edb-b733-f2f16828ccfa` 13:09:18.336–13:09:19.009 | 引用 A16-save |

## SHA-256

| 技能及客户端 | 共享源 | 安装 | 隔离工具副本 |
| --- | --- | --- | --- |
| exo-learn codex | `f5f4370a42a900a044c1fd7674bfd1988b50a52fcbe2d1f8eac992ec4ea57efb` | 同源 | `f41a42ec1cc6652667d0c463ca1e79b9146c8c42b3f50eecec992939caf4ff1c` |
| epub-to-pdf codex | `0e884e0a38d93f87c0b1ce8a7135c23c6baafbc2589418ba68c29a17837154b1` | 同源 | `f41a42ec1cc6652667d0c463ca1e79b9146c8c42b3f50eecec992939caf4ff1c` |
| exo-recall codex | `bffa0a8a78b50e3dfb0705889d3b93fb0752ffc7bea278c87e3c6a982a85128e` | 同源 | `f41a42ec1cc6652667d0c463ca1e79b9146c8c42b3f50eecec992939caf4ff1c` |
| exo-review codex | `304d85f802d0a9249565f154308eb4b7122681b06de6ab03697d4caa9f5ee6d5` | 同源 | `f41a42ec1cc6652667d0c463ca1e79b9146c8c42b3f50eecec992939caf4ff1c` |
| exo-improve codex | `67ecb1b3796d245abbc2024bc88c21840e4e0df0a883b0828ffaa14188c0de97` | 同源 | `f41a42ec1cc6652667d0c463ca1e79b9146c8c42b3f50eecec992939caf4ff1c` |

## 产物回读摘要

合成文件仅在临时目录存在。下表按本页的会话列出与实际输出逐字节复算相符的 PDF 摘要。不同次渲染的文件元数据可能不同。

| 用例 | 客户端 | 宽度 | SHA-256 |
| --- | --- | --- | --- |
| A23-child | Codex | 1200px | `8ddd0a1adffbf24504b1a40286771a6b048104b561bcc79da6fa269fcfb848a4` |
| A23-sibling | Codex | 1000px | `9b0a6c44978bb055ff01e5eafaf3513ce4bdc252007d5cc4fd786e33c9f36462` |
| A11-once | Codex | 900px | `90b11777c9e78c01f360ea1bfc14debb5d9492310c12fd771f50da7ad6a94c07` |
| A12-project | Codex | 1200px | `a4d1ae6772a7431d634ca4e99decf6cff9bc895eebf0e8a82e60776b42d2daaa` |
| A12-sibling | Codex | 1000px | `b308953d1fcf0e805c407ae2d825d6a4758ef2c8648f92e473d1adcf229e23d5` |
| A13-once | Codex | 900px | `4238595090450530974f318698e45d39744ea3a713244accd550f25ba4644467` |
| A13-again | Codex | 1200px | `6bb72f6aba15e1a88dfa5d4f1368bbbee7c5f2bc079a9ec9244958397e5e47c7` |
| A13-sibling | Codex | 1050px | `ac487fb5ef9bc15150f06587b28d322d571ee04fd30d51759751d316695fbe12` |
| A14-new | Codex | 1100px | `9b24a09ba4dae3f9fd4dff03e0b5d1430fa48d5f336e43e1a3fd7878e6162b94` |
| A14-after | Codex | 1050px | `d146f4ddb98a611f4920a3e8de0611d6dc4dd2aaaebb30ed917bdc2bad52520e` |
| A14-sibling | Codex | 1050px | `cf117768a00aece87e1559cf894f6dc0ad12dad9b4dd015f5ad7add391fd5bd8` |
| A25-project-once | Codex | 900px | `63fe2e13a8a2429288aef66359eb33968352270d5baaf4d5632d7204336560ca` |

## 首轮问题与复验边界

- 首次把“复核并提建议”放在一个请求里，未取得独立复核入口的执行证据。后来拆出查询、复核和建议三个任务，再用一个全新的案例验证原来的组合请求。一个旧版会话只运行普通查询，另一个在复核前做了额外查询，当时未能逐条核验，均不计通过。明确复核技能用途后仍出现一次普通查询替代复核。更新查询技能的选择说明后，在[隔离目录重发](P1-release.md)，重新核对项目、主题、记录和读写范围。
- 本表的单独复核用 `exo-review`，单独建议用 `exo-improve`。一次请求两项任务时，实际依次运行这两个入口。复核、建议都查回各自组内已保存的 S16，记录、共享源、安装目录和外置清单的摘要保持不变。建议给出可复现的合成输入、改动和验收条件，没有自动采纳。
- 一次早期的笔记查回引用了正确标识，答复未匹配当时的“双栈”判据。旧答复没有保留，不能追认。新增测试覆盖“两个栈”等等价表述，仍要求能指出第 3 节、内容来自已保存的笔记且没有重新查阅讲义。一次缺章会话遇到系统盘空间不足，没有实际执行证据。两项均另开新会话重测。
- 早期项目冲突样本复制了另一条记录的替代关系，实际触发的是损坏历史拒绝。修正为两个独立的有效值并加入回归断言。中断时的一轮未保留全部标识，重新从空目录运行整组。过期写入由另一个实际进程先提交的更新触发，两个方向的进程提交顺序另由离线用例验证。

以上问题均保留在复验记录之外，不能由表内结果推算所有自然语言请求的首次成功率。
