# readonly-local-wiki Specification

## Purpose

在保留既有断网合成实验室能力不变的前提下，允许用户通过显式白名单离线冻结本地 Markdown Wiki 的单源快照，并在独立的 Codex 独占目录中通过逐次宿主授权只读查阅获准页面。

## Requirements

### Requirement: R1 按显式白名单离线冻结单源快照

系统必须（MUST）提供离线快照构建能力，仅从用户显式提供的相对 `.md` 文件白名单读取本地 Markdown，在无网络、无日常凭据且不访问日常 GBrain 库的隔离环境中生成单源冻结快照与逐页校验清单。构建过程不得修改源 Wiki 目录。

#### Scenario: 白名单构建单源快照
- **WHEN** 用户提供本地 Wiki 根目录、显式相对 `.md` 路径白名单和合法的非 `default` 来源标识执行快照构建
- **THEN** 系统在断网隔离命名空间内使用固定 SHA-256 校验的 GBrain 0.60.887.0 仅导入白名单页，输出只读的冻结快照归档（以自身 SHA-256 命名）与外部目录文件，记录每页的 `id`、`slug`、`title`、`content_hash` 和 `body_sha256`，源 Wiki 目录和日常 `~/.gbrain` 均保持不变

#### Scenario: 拒绝越界路径、链接、非发布目录或敏感阻断项
- **WHEN** 白名单包含符号链接、Windows 联接、硬链接、`..`、`:`、非 `.md` 文件、重复项、超大文件、`raw/`/`attachments/`/`.git/`/`.gbrain/` 目录下的文件，或正文命中私钥、凭据模式、宿主机私密路径、空字节或非法 UTF-8
- **THEN** 系统拒绝构建且不写出快照归档；若仅命中可审阅告警（如通用路径示例、外链或指向白名单外文件的链接），未显式传入确认参数时同样阻止构建并列出告警摘要

### Requirement: R2 真实模式清单、技术标题与正文完整性核验

系统必须（MUST）通过严格布尔字段 `synthetic` 区分合成模式与真实模式。真实模式（`synthetic: false`）必须允许技术标题中的正斜杠并基于双端 `body_sha256` 校验交付获准正文，同时不得放宽跨源、身份或版本一致性拒绝条件。

#### Scenario: 真实技术文档含斜杠标题与路径代码示例
- **WHEN** 真实模式清单中获准页面标题包含技术正斜杠（如 `Active/Active 组网`）且正文包含 `/root/`、`C:\` 或 `\\` 等代码示例，用户完成查找并选读该页
- **THEN** 系统在隔离端与宿主端分别核对来源、页编号、规范页名、无重定向标记、`content_hash` 及 `body_sha256` 与冻结清单完全一致后，正常交付该页获准正文，不因合法技术字符误拒

#### Scenario: 标题非法路径、正文摘要不符或非布尔标志
- **WHEN** 清单中 `synthetic` 为非布尔值（如整数 `1`），或页面标题含反斜杠或路径前缀，或读取返回的正文 `body_sha256`、`content_hash`、页面身份或重定向标记与冻结清单不符
- **THEN** 系统拒绝预览或拒绝交付正文，不返回部分正文，不泄露宿主机路径或原始错误流

### Requirement: R3 Codex 独占目录绑定与本地笔记环境变量共存

系统必须（MUST）允许真实模式部署到 `%TEMP%` 之外的 Codex 独占技能目录，并允许同一会话存在不重叠的 `EXOCORTEX_MEMORY_DIR`，同时继续禁止与 DSH 共享的 `.agents/skills`、禁止目录重叠、禁止在真实模式启用测试标志，并保持合成模式原隔离约束不变。

#### Scenario: 在独立 CODEX_HOME 或项目 .codex 目录发布真实会话
- **WHEN** 用户使用真实模式清单预览并发布 `exo-wiki` 到 `<CODEX_HOME>/skills`、`<home>/.codex/skills` 或 `<project>/.codex/skills`，且会话环境同时设置了与会话目录和快照目录不重叠的 `EXOCORTEX_MEMORY_DIR`
- **THEN** 预览、发布与授权执行全部通过；`exo-wiki` 不读取或修改本地笔记，不触发 `exo-recall` 自动联动；若目标为共享 `.agents/skills`、存在目录重叠或设置了 `EXOCORTEX_TEST_MODE`，系统拒绝预览或执行

#### Scenario: 兼容既有合成实验室约束
- **WHEN** 清单声明 `synthetic: true`
- **THEN** 系统继续执行既有的 `%TEMP%` 同级目录绑定并拒绝设置 `EXOCORTEX_MEMORY_DIR`，原有合成验收行为和约束保持不变

### Requirement: R4 宿主操作 CLI、无长期记忆独立配置与阻断恢复

系统必须（MUST）提供本机宿主操作 CLI 管理预检、冻结快照、独立会话初始化、逐次授权签发与状态核对，绝不自动发布技能或绕过异常阻断；独立 `CODEX_HOME` 初始化配置必须默认关闭 Codex 内置长期记忆。

#### Scenario: 初始化独立 CODEX_HOME 并逐次签发查找与选读授权
- **WHEN** 用户通过宿主 CLI 初始化独立 `CODEX_HOME` 会话并依次签发查找授权和选读授权
- **THEN** CLI 生成显式关闭 `memories`、`generate_memories` 与 `use_memories` 的独立配置及供人工预览使用的发布目标配置，不自动执行发布；每次签发校验当前激活发布、清单摘要与原查询交付标记后原子写入 `grant.json` 并输出一次性授权令牌

#### Scenario: 异常中断后阻断续查且须先撤销发布再重置
- **WHEN** 运行时异常或强制中断留下未确认清理标记 `wiki.inflight`
- **THEN** 宿主 CLI 拒绝签发新授权，且在对应发布仍处于激活状态时拒绝清除阻断标记，提示用户先撤销该发布并确认无残留后再重置会话

### Requirement: R5 Windows 发布切换瞬时重命名重试

系统必须（MUST）在 Windows 平台执行技能目录原子切换时，对瞬时文件句柄占用导致的目录重命名拒绝执行有界短重试，且不得改变技能工具版本摘要或吞掉其他文件系统错误。

#### Scenario: Windows 瞬时拒绝目录重命名后恢复
- **WHEN** 在 Windows 上执行技能发布或回退切换目录，`Path.rename` 首次因 `PermissionError` 且 `winerror` 为 `5` 或 `32` 失败，随后瞬时占用释放
- **THEN** 系统在目录锁内于有界短时间窗内重试并完成切换；若超出重试上限或遇到其他错误类型（如 `FileExistsError`、`FileNotFoundError` 或其他 `winerror`），立即失败并保持回滚保护
