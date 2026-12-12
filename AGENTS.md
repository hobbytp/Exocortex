# Exocortex 工作约定

本仓库默认使用 OpenSpec 2.x 的 `spec-driven` 工作流。先读 [项目配置](openspec/config.yaml)，按任务使用 [OpenSpec 入口技能](.agents/skills/openspec/SKILL.md) 和对应的 `openspec-*` 技能。用户可以用自然语言提出需求。

## 开始工作

- 涉及需求、规划、架构或行为变更时，先运行 `openspec list --json` 和 `openspec list --specs`，核对项目根目录、现有能力及在途变更。阅读相关主规范与提案。
- `openspec/specs/` 记录已归档的能力，`openspec/changes/<id>/` 记录在途方案。用 `openspec status --change <id> --json` 定位实际文档。规划文档齐备不代表提案获批或功能已实现。
- 需求尚不清晰时先探索。新增能力、破坏性变更、架构调整、重要性能或安全改动先提交提案。修复与现有要求不符的行为、格式修订、配置维护和补充既有测试可直接处理。

## 推进变更

1. 优先延续相关变更。需要新提案时，用 `openspec new change <id>` 创建唯一的动词开头的 kebab-case 标识。按 `status` 的依赖顺序读取 `openspec instructions <artifact> --change <id> --json`，遵循当前模板和项目规则。
2. 提交评审前运行 `openspec validate <id> --strict --no-interactive`。经用户批准后再实施。范围有变化时先更新相关文档并确认。
3. 实施时读取 `openspec instructions apply --change <id> --json` 列出的文件及关联验收说明，逐项测试，按实际完成情况更新任务。保留未验证项。
4. 完成验收后按用户要求同步或归档。归档前读取 `openspec instructions archive --change <id> --json`，核对增量规范与主规范。归档后运行 `openspec validate --all --strict --no-interactive`。

OpenSpec 管理的技能由 CLI 生成。项目约定维护在本文件和 `openspec/config.yaml` 中。升级 CLI 后先用 `openspec update --dry-run` 核对范围，再刷新项目技能。
