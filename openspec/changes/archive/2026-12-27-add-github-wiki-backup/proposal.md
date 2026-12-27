# Proposal

## Why

[本地 Wiki 版本保存与恢复](../../specs/local-wiki-versioning/spec.md)已在本地专用裸 Git 库中保留选定页面与配图的原始字节，但同盘历史无法应对整盘损毁或换机迁移。维护者需要一条显式、单向、可审计的 GitHub 备份与恢复路径：在不向远端泄露公司资料、不改写远端历史、不传播删除的前提下，把经核准的本地版本推送到独立的 GitHub 仓库，并在原目录与本地版本库都不可用时按指定提交恢复到空目录、重建独立只读快照并按来源查回。

## What Changes

- 依照[已归档的后续开发计划](../archive/2026-12-26-add-scoped-wiki-lookup/design.md#后续开发计划)，新增维护者手动执行的宿主命令，为单个已核准的 P1 本地 Wiki 版本库提供用户触发的单向 GitHub 备份（`push`）与指定提交恢复（`restore`），默认均只预览，须经独立 `--approve <预览摘要>` 确认后才执行写操作。
- 强制个人与公司目标仓库硬隔离：默认不出本机，不设置默认远端或自动推送；公司内容必须提供独立的公司授权策略与显式确认，即使目标仓库设为私有，只要属于个人账号（`User`）仍一律阻断；推送前实时核验远端所有者、可见性、协作者与团队权限、干净空仓或快进线性历史，并全历史复查敏感模式与已移出文件。
- 严格执行单向安全边界：远端出现并发推进或分叉时立即停止，禁止强推、自动合并或向远端传播删除；推送全程在 P1 裸库的只读临时副本上执行，不向原 P1 本地裸库写入 `remote`、凭据或 pack 文件。
- 恢复流程按指定完整 40 位提交号从远端拉取并在隔离暂存区解包校验，交付至独立空目录下的 `<空目录>/<完整提交号>/`，可选输出位于目标目录外的纯 `.md` 白名单清单，配合既有[本地只读 Wiki](../../specs/readonly-local-wiki/spec.md) 流程离线重建独立冻结快照并验证按来源查回。
- 本次只立项，不立即实施代码，也不接触真实个人/公司 GitHub 仓库或真实 Wiki 数据。全部自动化测试在离线环境使用本地裸远端与内存元数据桩验证，零外联、零真实推送。

## Capabilities

### New Capabilities

- `github-wiki-backup`: 个人与公司分仓隔离的用户触发单向 GitHub 备份、推送前权限与全历史核验、远端变化即停，以及指定提交恢复到空目录并衔接独立只读索引重建。

### Modified Capabilities

## Impact

- **受影响的工具与文件**：拟在 `adapters/` 下新增 `wiki_github.py`、`wiki_github_remote.py` 与操作手册 `wiki-github.md`，更新 `adapters/README.md` 与 `evals/README.md`，并在 `evals/` 下新增 `test_wiki_github.py`、`test_wiki_github_integration.py` 与验收记录 `github-wiki-backup.md`。
- **兼容性与无破坏性变更**：不改动 `tools/exo/*.py`，因此不会改变现有任何已安装 Exocortex 技能包的 `tool_version`；不修改 `local-wiki-versioning`、`readonly-local-wiki`、`scoped-wiki-lookup`、`workspace-knowledge`、`worktree-notes` 既有契约；不注册客户端写入技能，无历史数据迁移。
- **范围外**：首期不做双向同步、定时/自动推送、拉取合并、删除传播、回写源 Wiki、GitHub 网页编辑回流、直接提交日常 `~/.gbrain` PGlite/向量缓存/凭据/日志，或把 Exocortex 笔记与反馈事件一并上传。
