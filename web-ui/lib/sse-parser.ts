import type { StreamEvent } from "./types";

/**
 * Robust SSE parser that handles event types and data payloads.
 * Supports standard SSE format:
 * event: type
 * data: json_payload
 *
 * (Empty line separator)
 */
export async function* parseSSEStream(reader: ReadableStreamDefaultReader<Uint8Array>) {
    const decoder = new TextDecoder();
    let buffer = "";

    try {
        while (true) {
            const { done, value } = await reader.read();
            if (done) break;

            const chunk = decoder.decode(value, { stream: true });
            buffer += chunk;

            // Split by double newline to get full blocks
            const blocks = buffer.split(/\n\n/);

            // Keep the last block in buffer as it might be incomplete
            // If the buffer ended with \n\n, the last block will be empty, which is fine
            buffer = blocks.pop() || "";

            for (const block of blocks) {
                if (!block.trim()) continue;

                const lines = block.split(/\n/);
                let eventType = "message"; // Default event type
                let data: unknown = null;

                for (const line of lines) {
                    if (line.startsWith("event:")) {
                        eventType = line.substring(6).trim();
                    } else if (line.startsWith("data:")) {
                        const dataStr = line.substring(5).trim();
                        try {
                            data = JSON.parse(dataStr);
                        } catch {
                            // Fallback to plain text if JSON parsing fails
                            console.warn("SSE JSON parse failed, using plain text:", dataStr);
                            data = { content: dataStr };
                        }
                    }
                }

                if (data !== null) {
                    yield { type: eventType, data } as StreamEvent;
                }
            }
        }
    } finally {
        reader.releaseLock();
    }
}
