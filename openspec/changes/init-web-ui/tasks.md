# Tasks: init-web-ui

## Phase 0: Skill System Setup ✅

- [x] **0.1** Create `.claude/skills/` directory structure
- [x] **0.2** Create `epub-to-pdf` SKILL.md following official format
  - Includes frontmatter: name, description, allowed-tools
  - References tool implementation in `tools/epub_to_pdf/`

## Phase 1: Foundation Setup ✅

- [x] **1.1** Initialize Next.js project with App Router in `/web-ui`
  - TypeScript, Tailwind CSS, shadcn/ui
  - Basic layout with header (Command Palette placeholder)

- [x] **1.2** Create Claude Code wrapper service
  - Created `/api/chat` SSE endpoint (mock implementation)
  - Streams log events and message responses
  - Ready for real Claude Code integration

- [x] **1.3** Setup development environment
  - Chat interface with message list
  - SSE streaming client
  - Build verified successful

## Phase 1.5: Polish UI (Robustness & UX) ✅

- [x] **1.5.1** Install Markdown & Typography dependencies
  - `react-markdown`, `remark-gfm`
  - `@tailwindcss/typography`

- [x] **1.5.2** Refactor Codebase
  - Extract types to `lib/types.ts`
  - Create robust SSE parser utility `lib/sse-parser.ts`
  - Create `MessageBubble` component with Markdown support

## Phase 2: Core Integration

- [x] **2.1** Implement file upload flow
  - Frontend: Dropzone component with drag-and-drop
  - Backend: API route `/api/upload` saves to `/workspace/uploads`
  - UI: `FileUpload` component and attachment rendering

- [x] **2.2** Implement chat interface
  - Message list (user + assistant bubbles)
  - Input box with file attachment button
  - Send message → Claude Code → stream response (Real subprocess integration!)

- [ ] **2.3** Implement real-time log streaming
  - SSE connection from frontend to backend
  - Display tool execution logs (collapsible panel)
  - Auto-scroll to latest content

## Phase 2.5: Fixes & Refinements

- [/] **2.5.1** Fix SSE Parser
  - [x] Properly parse `event:` lines to distinguish message types
- [/] **2.5.2** Clean up Log Logic
  - [x] Unify log state management to prevent duplicates
- [/] **2.5.3** Fix Path Consistency
  - [x] Ensure correct relative paths for file attachments

## Phase 3: Result Handling

- [ ] **3.1** Detect and render output files
  - Parse Claude's response for file paths
  - Generate download links
  - Preview common formats (PDF, images)

- [ ] **3.2** Session management
  - Create new session on "New Chat"
  - Clear workspace files for session
  - Optional: persist chat history

## Phase 4: Polish

- [ ] **4.1** Command Palette (Cmd+K)
  - Quick search for skills
  - Show recent chats
  - Keyboard navigation

- [ ] **4.2** Error handling & retry
  - Display friendly error messages
  - Allow re-run with modified parameters
  - Show skill documentation on failure

- [ ] **4.3** Add more skills
  - Create skill template generator
  - Migrate existing tools to skill format
  - Document skill authoring process

## Validation Criteria

- [x] Skills are stored in `.claude/skills/` (official location)
- [ ] User can chat with Claude via Web UI
- [ ] File upload → skill execution → download works end-to-end
- [ ] Adding a new skill requires only SKILL.md (no frontend code changes)
- [ ] Claude automatically discovers and uses new skills
