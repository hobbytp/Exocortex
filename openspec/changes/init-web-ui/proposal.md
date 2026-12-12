# Proposal: init-web-ui

## Summary
Initialize the Web UI foundation for the Exocortex Toolbox - an LLM-driven polyglot tool platform powered by Claude Code and Claude Skills.

## Why
Currently, tools exist as standalone scripts. Users must:
1. Know which tool to use
2. Navigate to the correct directory
3. Run commands manually

This proposal introduces a unified Web UI where users interact via natural language chat. Claude Code understands intent, selects the appropriate skill, executes it, and returns results.

## What Changes
1. **Next.js Frontend**: Chat interface + file upload + result display
2. **Claude Code Wrapper**: Thin layer to spawn Claude CLI and stream results
3. **Native Skill System**: Use `.claude/skills/` directory (official Claude Code convention)
4. **Workspace Volume**: Shared file storage between frontend and tools

### Non-Goals
- Complex user authentication (single-user Docker deployment)
- Tool marketplace or plugin system
- Real-time collaboration features

## Capabilities

### New Capabilities

- `skill-system` defines how Claude Code discovers skills and runs tools in isolated environments.
- `web-ui-core` covers chat sessions, file uploads, live execution logs and result downloads.

### Modified Capabilities

None.

## Impact

### Architecture Simplification
- Leverage Claude Code's built-in skill discovery (no custom registry)
- Skills are just markdown files with frontmatter
- Tools live in `/tools/` with their own environments

### Dependencies
- Claude Code CLI installed in Docker container
- Existing tools migrated to Skill format

## Risks
| Risk | Mitigation |
|------|------------|
| Claude API costs | Cache common intents; direct routing for simple commands |
| Long-running tasks | Background queue + polling |
| Security (shell access) | Docker isolation + restricted workspace |

## Related Changes
- [Cross-agent tool workflow](../add-cross-agent-tool-workflow/proposal.md) also uses the Claude Code skill directory.

## Status
- [ ] Proposal approved
- [ ] Implementation started
- [ ] Implementation complete
