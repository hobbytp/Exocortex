# Design: init-web-ui

## Architecture Overview

Following Claude Code's native Skill system, the architecture is simplified to leverage Claude's built-in discovery and execution capabilities.

```
┌─────────────────────────────────────────────────────────────────┐
│                        Docker Container                          │
│                                                                  │
│  ┌────────────┐   HTTP/WS   ┌──────────────────────────────────┐│
│  │  Next.js   │◀───────────▶│        Claude Code CLI           ││
│  │  (3000)    │   SSE       │   (or Claude API + Agent SDK)    ││
│  └────────────┘             └──────────────┬───────────────────┘│
│        │                                   │                     │
│        │                                   │ Auto-discovers      │
│        │                                   ▼                     │
│        │                    ┌──────────────────────────────────┐│
│        │                    │      .claude/skills/             ││
│        │                    │  ┌────────────┐ ┌────────────┐   ││
│        │                    │  │epub-to-pdf/│ │image-resize│...││
│        │                    │  │ SKILL.md   │ │ SKILL.md   │   ││
│        │                    │  └────────────┘ └────────────┘   ││
│        │                    └──────────────────────────────────┘│
│        │                                   │                     │
│        │                                   │ Executes            │
│        │                                   ▼                     │
│        │                    ┌──────────────────────────────────┐│
│        │                    │         tools/                   ││
│        │                    │  epub_to_pdf/  image_resize/ ... ││
│        │                    │   main.py       main.rs          ││
│        │                    │   .venv/        binary           ││
│        │                    └──────────────────────────────────┘│
│        │                                                        │
│        ▼                                                        │
│  ┌─────────────────────────────────────────────────────────┐   │
│  │                   /workspace (volume)                    │   │
│  │   uploads/    │    outputs/    │    sessions/           │   │
│  └─────────────────────────────────────────────────────────┘   │
└─────────────────────────────────────────────────────────────────┘
```

## Key Design Decisions

### 1. Use Claude Code's Native Skill System

Instead of building a custom tool registry, we leverage Claude Code's built-in skill discovery:

- Skills live in `.claude/skills/<skill-name>/SKILL.md`
- Claude automatically discovers and loads skills
- No custom routing logic needed

### 2. Separation of Skills and Tools

| Directory | Purpose |
|-----------|---------|
| `.claude/skills/` | SKILL.md files (Claude instructions) |
| `tools/` | Actual implementation (scripts, binaries) |

This separation allows:
- Skills to be lightweight (just markdown)
- Tools to have their own dependencies and environments
- Easy testing of tools independent of Claude

### 3. Simplified Message Flow

```
User Message + Files
        │
        ▼
┌───────────────────────┐
│   Next.js Frontend    │
│   - Upload files      │
│   - Stream to Claude  │
└───────────┬───────────┘
            │
            ▼
┌───────────────────────┐
│    Claude Code        │
│   - Understand intent │
│   - Match to Skill    │
│   - Execute command   │
└───────────┬───────────┘
            │
            ▼
┌───────────────────────┐
│    Tool Execution     │
│   - Read input file   │
│   - Process           │
│   - Write output      │
└───────────────────────┘
```

## Component Details

### 1. Next.js Frontend (`/web-ui`)

**Technology Stack:**
- Next.js 14+ (App Router)
- TypeScript
- Tailwind CSS + shadcn/ui
- TanStack Query (async state)
- EventSource (SSE client)

**Key Features:**
- Chat interface with file upload
- Real-time log streaming
- Result preview and download

### 2. Claude Code Integration

**Option A: CLI Wrapper (Simple)**
```python
# Thin wrapper around Claude Code CLI
process = subprocess.Popen(
    ["claude", "--print", "--dangerously-skip-permissions"],
    stdin=PIPE, stdout=PIPE, stderr=STDOUT
)
```

**Option B: Agent SDK (Advanced)**
```python
# Using Anthropic's Agent SDK for more control
from anthropic import Agent
agent = Agent(skills_dir=".claude/skills")
response = await agent.run(user_message)
```

### 3. Skill Format (`.claude/skills/<name>/SKILL.md`)

Following official Claude Code skill format:

```markdown
---
name: skill-name
description: Brief description for when to use this skill.
allowed-tools: Read, Write, Bash(python:*, uv:*)
---

# Skill Name

## Quick Start
[How to use]

## Parameters
[Available options]

## Examples
[Concrete examples]
```

**Key Metadata Fields:**
| Field | Purpose |
|-------|---------|
| `name` | Identifier (kebab-case) |
| `description` | When Claude should use this skill |
| `allowed-tools` | Restrict tool access for security |
| `model` | Optional: specify model for this skill |

### 4. Tool Implementation (`/tools/<name>/`)

Each tool is a standalone project:

```
tools/epub_to_pdf/
├── main.py              # Entry point
├── requirements.txt     # Python dependencies
├── .venv/               # Isolated environment
└── README.md            # Developer docs
```

**Execution Contract:**
- Accept `--input` and `--output` as CLI args
- Write results to specified output path
- Exit 0 on success, non-zero on failure
- Output progress/errors to stderr

### 5. Workspace Volume (`/workspace`)

```
/workspace/
├── uploads/<session_id>/     # User uploaded files
├── outputs/<session_id>/     # Generated results
└── sessions/<session_id>.json # Session metadata
```

## Security Considerations

### 1. Tool Restrictions via `allowed-tools`

Each SKILL.md explicitly declares what tools Claude can use:

```yaml
allowed-tools: Read, Write, Bash(python:*, uv:*)
```

This prevents a skill from accidentally executing dangerous commands.

### 2. Docker Isolation

- Read-only root filesystem
- Only `/workspace` is writable
- No network access except localhost
- Resource limits (CPU, memory)

### 3. File Validation

- Check file size limits
- Validate extensions against expected types
- Sanitize filenames to prevent path traversal

## Future Extensions

1. **Intent Cache**: Store common intent→skill mappings to reduce API calls
2. **Skill Marketplace**: Pull skills from remote registry
3. **Multi-user**: Add auth layer + per-user workspaces
4. **MCP Integration**: Expose tools as MCP servers for external agents
