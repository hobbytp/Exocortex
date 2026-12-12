# Spec: skill-system

## Purpose

Define how Claude Code discovers skills and uses their instructions to run tools with declared permissions and isolated dependencies.

## ADDED Requirements

### Requirement: REQ-001: Skill Directory Structure
Skills SHALL be stored in `.claude/skills/` following Claude Code conventions.

#### Scenario: Claude Code discovers project skills
**Given** a skill directory exists at `.claude/skills/<skill-name>/`  
**And** contains a valid `SKILL.md` file  
**When** Claude Code starts in the project directory  
**Then** the skill is automatically discovered  
**And** appears when user asks "What Skills are available?"

#### Scenario: User-level skills
**Given** a skill exists at `~/.claude/skills/<skill-name>/`  
**When** Claude Code starts in any directory  
**Then** the skill is available globally

### Requirement: REQ-002: SKILL.md Format
Each skill SHALL have a `SKILL.md` file with required frontmatter and instructions.

#### Scenario: Valid SKILL.md with frontmatter
**Given** a SKILL.md file contains:
```markdown
---
name: my-skill
description: Brief description of when to use this skill.
allowed-tools: Read, Write, Bash(python:*)
---

# My Skill
[Instructions here]
```
**When** Claude Code loads the skill  
**Then** the skill is registered with the specified metadata  
**And** tool access is restricted to declared tools

#### Scenario: Missing required frontmatter
**Given** a SKILL.md file is missing `name` or `description`  
**When** Claude Code attempts to load the skill  
**Then** a warning is logged  
**And** the skill may not trigger correctly

**Required Frontmatter Fields:**
| Field | Type | Description |
|-------|------|-------------|
| `name` | string | Unique skill identifier (kebab-case) |
| `description` | string | When Claude should use this skill |

**Optional Frontmatter Fields:**
| Field | Type | Description |
|-------|------|-------------|
| `allowed-tools` | string | Comma-separated list of allowed tools |
| `model` | string | Specific model to use for this skill |

### Requirement: REQ-003: Progressive Disclosure
The skill format SHALL allow optional supporting files that are loaded on demand.

#### Scenario: Multi-file skill structure
**Given** a skill directory contains:
```
my-skill/
├── SKILL.md        # Overview (always loaded)
├── reference.md    # Detailed docs (loaded when needed)
├── examples.md     # Usage examples (loaded when needed)
└── scripts/
    └── helper.py   # Utility script (executed, not loaded)
```
**When** Claude reads SKILL.md  
**And** SKILL.md references `[reference.md](reference.md)`  
**Then** Claude can load reference.md when needed for detailed information

### Requirement: REQ-004: Tool Implementation Contract
Tool scripts SHALL accept standardized command-line arguments.

#### Scenario: Execute tool with file input/output
**Given** a skill's SKILL.md specifies a command like:
```bash
python main.py --input <path> --output <path>
```
**When** Claude executes the command  
**Then** the tool reads from the input path  
**And** writes results to the output path  
**And** exits with code 0 on success

#### Scenario: Tool execution failure
**Given** a tool encounters an error during execution  
**When** it exits with non-zero code  
**Then** stderr content is captured  
**And** Claude reports the error to the user

### Requirement: REQ-005: Environment Isolation
Python tools SHALL use isolated virtual environments.

#### Scenario: Python tool with dependencies
**Given** a Python tool has `requirements.txt`  
**And** a `.venv/` directory with installed dependencies  
**When** the tool is executed via skill  
**Then** it runs using `.venv/bin/python`  
**And** has access to all declared dependencies

#### Scenario: Conflicting dependencies across tools
**Given** tool A requires `library==1.0`  
**And** tool B requires `library==2.0`  
**When** both tools are installed  
**Then** each uses its own `.venv`  
**And** no version conflicts occur

### Requirement: REQ-006: Allowed-Tools Security
Skills SHALL declare required tool permissions explicitly.

#### Scenario: Skill with restricted tools
**Given** a SKILL.md specifies:
```yaml
allowed-tools: Read, Bash(python:*, uv:*)
```
**When** Claude activates this skill  
**Then** Claude can only use Read tool and Bash with python/uv commands  
**And** other tools (Write, web search, etc.) are blocked

#### Scenario: Skill without allowed-tools
**Given** a SKILL.md does not specify `allowed-tools`  
**When** Claude activates this skill  
**Then** all tools remain available (default behavior)
