export type Role = "user" | "assistant" | "system";

export interface Attachment {
    name: string;
    type: string;
    url: string; // Internal URL or path
    size: number;
}

export interface Message {
    id: string;
    role: Role;
    content: string;
    attachments?: Attachment[];
    timestamp: Date;
}

export interface ChatRequest {
    message: string;
    sessionId?: string;
    attachments?: Attachment[];
}

export type StreamEvent =
    | { type: "message"; data: { content: string } }
    | { type: "log" | "error"; data: string };
