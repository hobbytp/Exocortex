# Spec: web-ui-core

## Purpose

The Exocortex Toolbox web interface lets users send messages, upload files, follow live tool output and download results in a chat session.

## ADDED Requirements

### Requirement: REQ-001: Chat Interface
The system SHALL provide a chat-based interface for user interaction.

#### Scenario: User sends a message
**Given** the user is on the main page  
**When** the user types a message and presses Enter  
**Then** the message appears in the chat history  
**And** the system forwards the message to Claude Code  
**And** responses stream back in real-time

#### Scenario: User uploads a file with message
**Given** the user is composing a message  
**When** the user attaches one or more files  
**And** sends the message  
**Then** files are uploaded to the workspace  
**And** file paths are included in the Claude Code prompt

### Requirement: REQ-002: Real-time Log Streaming
The system SHALL display execution logs in real-time.

#### Scenario: Tool execution with logs
**Given** Claude Code is executing a skill  
**When** the skill outputs to stdout/stderr  
**Then** the output appears in the log panel within 500ms  
**And** the log panel auto-scrolls to the latest content

### Requirement: REQ-003: Result Download
The system SHALL enable downloading of generated output files.

#### Scenario: Download generated file
**Given** a skill has completed execution  
**And** produced an output file  
**When** Claude Code reports the output path  
**Then** a download link appears in the chat  
**And** clicking the link downloads the file

### Requirement: REQ-004: Session Management
The system SHALL maintain conversation context within a session.

#### Scenario: Continuous conversation
**Given** a user has an active session  
**When** the user sends follow-up messages  
**Then** Claude Code receives the full conversation history  
**And** can reference previous uploads and results

#### Scenario: New session
**Given** the user clicks "New Chat"  
**Then** a new session is created  
**And** previous context is cleared
