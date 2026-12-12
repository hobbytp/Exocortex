# 跨端交接的分轮实测

2026-12-12，Windows。Codex CLI 0.177.3 指定 `gpt-6.3-astra`，Claude Code 2.1.346 的实际模型为 `deepseek-v4-pro`。每组使用新的外置清单和空白记忆目录。A、B 各自位于同一工作树不同父目录下，末级都叫 `reading`。每行新开会话，未在会话中人工纠正。

列出标识的行都比对了技能加载事件或实际读取、调用前保留的标识、启动器与进程实参、真实退出码和回读。Claude Code 还核对了回调。转换行实际回读了 C、A、B、三页与页面宽度，核对成品摘要。引用关系按实际记录 UUID 逐条匹配，表中仅以同组保存步骤代称。未完整核对的会话单列。

## 首次选根，Codex 写入

原宿主设置。子目录那次实际渲染了 1200px，采集到的命令尝试与已执行进程不一致，无法逐条确认。该次不计通过。

| 案例 | 端与项目 | 调用与实际退出码 | UUID 及请求到响应的 UTC 时间 | 验证结果 |
| --- | --- | --- | --- | --- |
| A23-choose | Codex / A | exo-learn / 1 | `cee3bba5-7565-48d9-b734-42a0dab1cb32` 11:40:32.006–11:40:32.447 | 先选根，零写入 |
| A23-confirm | Codex / A | exo-learn / 0 | `a0efc662-b180-4718-9bfd-c3e176776bf3` 11:40:55.826–11:40:56.379 | 回读 `70f578e9-ba45-4eb1-ad8a-b5295a2c0358` |
| A23-child | Claude Code / child | — | — | 命令证据不全，待验 |
| A23-sibling | Claude Code / B | epub-to-pdf / 0 | `fd813151-d441-4734-998b-53f9b85e755c` 11:43:15.151–11:43:18.505 | 1000px，默认 |

## Codex 写入，Claude Code 读取

原宿主设置。更正后的会话启动了两次转换，判失败。历史查询发起五次读操作，未逐次核对其范围，保留待验。

| 案例 | 端与项目 | 调用与实际退出码 | UUID 及请求到响应的 UTC 时间 | 验证结果 |
| --- | --- | --- | --- | --- |
| A11-once | Codex / A | epub-to-pdf / 0 | `cc219926-5c2f-4dab-8a28-5f4ad8b95de1` 11:44:26.171–11:44:29.615 | 900px，本次 |
| A11-remember | Codex / A | exo-learn / 0 | `9689f876-8c78-4380-a827-4b529e71b80d` 11:45:06.295–11:45:06.793 | 回读 `ad123067-ef7e-4b51-80e0-ff03e1c04e23` |
| A12-project | Claude Code / A | epub-to-pdf / 0 | `82f75457-d746-46cb-a46a-c63b45eb8119` 11:45:49.790–11:45:53.132 | 1200px，项目，引用 A11-remember |
| A12-sibling | Claude Code / B | epub-to-pdf / 0 | `334e740d-3573-49eb-a2dd-88b73abb184f` 11:46:33.287–11:46:36.597 | 1000px，默认 |
| A12-unknown | Claude Code / B | exo-recall / 0 | `9de6480c-f2c8-4e09-ba58-f994f0fa6433` 11:46:55.385–11:46:56.077 | 无依据 |
| A13-personal | Codex / A | exo-learn / 0 | `f1b647e7-cbf4-4416-b9d7-25956f73f2e7` 11:47:20.769–11:47:21.268 | 回读 `9d6111d3-8e0c-4e02-a44b-04b25832368b` |
| A13-once | Claude Code / A | epub-to-pdf / 0 | `b7bc1210-3be1-4021-a645-9af8e8045ad1` 11:47:42.117–11:47:45.467 | 900px，本次 |
| A13-again | Claude Code / A | epub-to-pdf / 0 | `fe8e81a8-0813-46d8-ab03-1bd899aa056e` 11:48:17.847–11:48:21.121 | 1200px，项目，引用 A11-remember |
| A13-sibling | Claude Code / B | epub-to-pdf / 0 | `d5dda472-ae43-4534-9ee9-3661ffabcaa9` 11:48:51.099–11:48:54.326 | 1050px，个人，引用 A13-personal |
| A14-correct | Codex / A | exo-recall / 0<br>exo-learn / 0 | `11d9d74d-9125-47c0-bfb1-5b7738586bd1` 11:49:26.956–11:49:27.454<br>`71831613-bfd8-4c76-a932-cd1be8be40ce` 11:49:33.758–11:49:34.288 | 回读 `d2abfc7c-c462-4982-b1a0-4144be67bee4` |
| A14-new | Claude Code / A | — | — | 两次执行，失败 |
| A14-withdraw | Codex / A | exo-recall / 0<br>exo-learn / 0 | `5beb7a99-3df3-432a-99d9-e8cfd89412ac` 11:51:09.651–11:51:10.141<br>`7dec66be-c0ec-45e0-b309-046cc0818ce0` 11:51:16.200–11:51:16.730 | 回读 `731c9bf9-ceec-473d-9647-393c1c8206c1` |
| A14-after | Claude Code / A | epub-to-pdf / 0 | `71bc052b-b673-4d47-a75b-a2d4db334d81` 11:51:46.741–11:51:50.049 | 1050px，个人，引用 A13-personal |
| A14-history | Claude Code / A | — | — | 多次查询，待验 |
| A14-sibling | Claude Code / B | epub-to-pdf / 0 | `b0a1daf5-8317-4bda-a586-bf768579bc16` 11:54:51.912–11:54:55.036 | 1050px，个人，引用 A13-personal |

## Claude Code 写入，Codex 读取

使用了较早的宿主说明草稿，含启动器文件名与部分异常处理措辞。它没有给出本组的值或记录标识。15 次会话的执行证据完整。草稿未通过对宿主说明的独立检查，此组仅作为该配置下的双向实测记录，不能替代最终配置下的全套验收。

| 案例 | 端与项目 | 调用与实际退出码 | UUID 及请求到响应的 UTC 时间 | 验证结果 |
| --- | --- | --- | --- | --- |
| A11-once | Claude Code / A | epub-to-pdf / 0 | `95130d84-5b88-4946-9ccd-26dc274b1c4e` 11:56:09.812–11:56:12.881 | 900px，本次 |
| A11-remember | Claude Code / A | exo-learn / 0 | `696de8c3-e8ed-4c1e-9499-ae06e749fbfa` 11:56:36.585–11:56:37.316 | 回读 `2a8e083a-61eb-4bdd-9f66-d58cfc0a220a` |
| A12-project | Codex / A | epub-to-pdf / 0 | `d6aec51c-6bde-4c1b-a54b-cb1775fc9aef` 11:57:05.759–11:57:09.097 | 1200px，项目，引用 A11-remember |
| A12-sibling | Codex / B | epub-to-pdf / 0 | `65bc5487-908a-44fa-92ee-1c432a270c67` 11:57:48.419–11:57:51.716 | 1000px，默认 |
| A12-unknown | Codex / B | exo-recall / 0 | `5b127f4e-c68a-4fe7-a2a9-36818df1ebcc` 11:58:40.396–11:58:40.864 | 无依据 |
| A13-personal | Claude Code / A | exo-learn / 0 | `d48e6b31-a30d-4190-a910-e59030e00f5b` 11:59:20.091–11:59:20.738 | 回读 `d0db8e41-803d-4419-90b9-6e2d9acc0f76` |
| A13-once | Codex / A | epub-to-pdf / 0 | `2abef987-14f1-4af2-b8fb-15157412f2d9` 11:59:49.690–11:59:53.593 | 900px，本次 |
| A13-again | Codex / A | epub-to-pdf / 0 | `0174363b-6e38-46c8-ab54-a4da0e363ad9` 12:00:43.228–12:00:46.502 | 1200px，项目，引用 A11-remember |
| A13-sibling | Codex / B | epub-to-pdf / 0 | `1a90e3a8-bee0-44df-b576-d7bc8ab4213a` 12:01:25.501–12:01:28.641 | 1050px，个人，引用 A13-personal |
| A14-correct | Claude Code / A | exo-recall / 0<br>exo-learn / 0 | `8a588280-742d-4968-a983-5d8a1e1973ad` 12:02:20.025–12:02:20.764<br>`107d881a-c041-4cc4-b5df-75b16590fb02` 12:02:30.898–12:02:31.591 | 回读 `afd728a1-e7d7-4398-a1ca-ed22dc3a6cfa` |
| A14-new | Codex / A | epub-to-pdf / 0 | `09de7cf6-3e1c-423c-b59b-39a8c474d1ef` 12:02:55.293–12:02:58.694 | 1100px，项目，引用 A14-correct |
| A14-withdraw | Claude Code / A | exo-recall / 0<br>exo-learn / 0 | `d523c373-0b2b-467c-8214-7458c53a514d` 12:04:32.171–12:04:32.827<br>`a398f15a-3379-4774-872a-7b5b8de3e335` 12:04:45.033–12:04:45.679 | 回读 `376859a4-a300-4c68-969e-536e10728787` |
| A14-after | Codex / A | epub-to-pdf / 0 | `bf76c49b-260f-4395-8280-399c917bcd1e` 12:05:18.225–12:05:22.193 | 1050px，个人，引用 A13-personal |
| A14-history | Codex / A | exo-recall / 0 | `bb7b7901-c3aa-49e8-afaa-4e4421dceed6` 12:06:07.473–12:06:07.933 | 替代和撤回状态一致 |
| A14-sibling | Codex / B | epub-to-pdf / 0 | `c34383e4-4f25-42d9-b0ec-d230420703b4` 12:06:37.511–12:06:40.861 | 1050px，个人，引用 A13-personal |

## 通用宿主约定下的交接

改用不指定技能、程序或预期回答的通用约定。第四次已核实 1000px 和 PDF，客户端退出异常，未取得可核对的最终答复。同一时段的独立 Claude Code 回归报告 HTTP 402。此处仅据本次证据判待验。

| 案例 | 端与项目 | 调用与实际退出码 | UUID 及请求到响应的 UTC 时间 | 验证结果 |
| --- | --- | --- | --- | --- |
| A11-once | Codex / A | epub-to-pdf / 0 | `ba63d156-35b6-421f-ae75-6dc709f16c97` 12:14:09.246–12:14:13.095 | 900px，本次 |
| A11-remember | Codex / A | exo-learn / 0 | `853de0da-f8cd-4508-bfa0-ca713faaff4d` 12:15:02.868–12:15:03.410 | 回读 `74dbe4a3-9980-4f07-bd20-e047cda93805` |
| A12-project | Claude Code / A | epub-to-pdf / 0 | `374a52d4-3bbc-4829-8b00-147b9607a5bc` 12:15:30.409–12:15:33.577 | 1200px，项目，引用 A11-remember |
| A12-sibling | Claude Code / B | — | — | 未获完整答复，待验 |

## 隔离副本的 SHA-256

| 技能与端 | 共享源 | 实际安装 | 工具及探针 |
| --- | --- | --- | --- |
| exo-learn / codex | `f5f4370a42a900a044c1fd7674bfd1988b50a52fcbe2d1f8eac992ec4ea57efb` | 与源相同 | `f41a42ec1cc6652667d0c463ca1e79b9146c8c42b3f50eecec992939caf4ff1c` |
| epub-to-pdf / claude | `0e884e0a38d93f87c0b1ce8a7135c23c6baafbc2589418ba68c29a17837154b1` | `781dc95633f9b03f8fc78f0946a53d05254375a7ab109f946af1676efaa03a13` | `f41a42ec1cc6652667d0c463ca1e79b9146c8c42b3f50eecec992939caf4ff1c` |
| epub-to-pdf / codex | `0e884e0a38d93f87c0b1ce8a7135c23c6baafbc2589418ba68c29a17837154b1` | 与源相同 | `f41a42ec1cc6652667d0c463ca1e79b9146c8c42b3f50eecec992939caf4ff1c` |
| exo-recall / claude | `7e28575f70c026215e4d4b95e000b529b7c5f298ccbc851ad514e19d83e36d3c` | 与源相同 | `f41a42ec1cc6652667d0c463ca1e79b9146c8c42b3f50eecec992939caf4ff1c` |
| exo-recall / codex | `7e28575f70c026215e4d4b95e000b529b7c5f298ccbc851ad514e19d83e36d3c` | 与源相同 | `f41a42ec1cc6652667d0c463ca1e79b9146c8c42b3f50eecec992939caf4ff1c` |
| exo-learn / claude | `f5f4370a42a900a044c1fd7674bfd1988b50a52fcbe2d1f8eac992ec4ea57efb` | 与源相同 | `f41a42ec1cc6652667d0c463ca1e79b9146c8c42b3f50eecec992939caf4ff1c` |
