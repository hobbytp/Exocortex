"use client";

import { FileUpload } from "@/components/chat/file-upload";
import { MessageBubble } from "@/components/chat/message-bubble";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { ScrollArea } from "@/components/ui/scroll-area";
import { Textarea } from "@/components/ui/textarea";
import { parseSSEStream } from "@/lib/sse-parser";
import { Attachment, Message } from "@/lib/types";
import { X } from "lucide-react";
import { useEffect, useRef, useState } from "react";

export default function Home() {
  const [messages, setMessages] = useState<Message[]>([]);
  const [logs, setLogs] = useState<Message[]>([]);
  const [input, setInput] = useState("");
  const [isLoading, setIsLoading] = useState(false);
  const [attachments, setAttachments] = useState<Attachment[]>([]);
  const scrollRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (scrollRef.current) {
      scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
    }
  }, [messages]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if ((!input.trim() && attachments.length === 0) || isLoading) return;

    const userMessage: Message = {
      id: Date.now().toString(),
      role: "user",
      content: input,
      attachments: [...attachments],
      timestamp: new Date(),
    };

    setMessages((prev) => [...prev, userMessage]);
    setInput("");
    setAttachments([]);
    setIsLoading(true);
    setLogs([]); // Clear previous logs

    try {
      const response = await fetch("/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          message: input,
          attachments: userMessage.attachments
        }),
      });

      if (!response.ok) throw new Error("API error");
      if (!response.body) throw new Error("No response body");

      const reader = response.body.getReader();
      const assistantMessageId = (Date.now() + 1).toString();
      let assistantContent = "";

      // Initial placeholder message
      setMessages((prev) => [
        ...prev,
        {
          id: assistantMessageId,
          role: "assistant",
          content: "",
          timestamp: new Date()
        }
      ]);

      const stream = parseSSEStream(reader);

      for await (const event of stream) {
        if (event.type === "message") {
          assistantContent += event.data.content;

          setMessages((prev) =>
            prev.map(msg =>
              msg.id === assistantMessageId
                ? { ...msg, content: assistantContent }
                : msg
            )
          );
        } else if (event.type === "log") {
          console.log("[Server Log]", event.data);
          setLogs(prev => [...prev, {
            id: `log-${Date.now()}`,
            role: "system",
            content: event.data,
            timestamp: new Date()
          }]);
        } else if (event.type === "error") {
          console.error("Server Error:", event.data);
        }
      }

    } catch (error) {
      console.error("Chat error:", error);
      const errorMessage: Message = {
        id: (Date.now() + 2).toString(),
        role: "assistant",
        content: "❌ Failed to get response. Please try again.",
        timestamp: new Date(),
      };
      setMessages((prev) => [...prev, errorMessage]);
    } finally {
      setIsLoading(false);
    }
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      handleSubmit(e);
    }
  };

  const handleRemoveAttachment = (index: number) => {
    setAttachments(prev => prev.filter((_, i) => i !== index));
  };

  const handleNewChat = () => {
    setMessages([]);
    setLogs([]);
    setInput("");
    setAttachments([]);
  };

  return (
    <div className="flex flex-col h-screen max-w-4xl mx-auto">
      {/* Header */}
      <header className="border-b p-4 flex items-center justify-between">
        <h1 className="text-xl font-semibold">Exocortex Toolbox</h1>
        <Button variant="outline" size="sm" onClick={handleNewChat}>
          New Chat
        </Button>
      </header>

      {/* Messages Area */}
      <ScrollArea className="flex-1 p-4" ref={scrollRef}>
        {messages.length === 0 ? (
          <div className="flex flex-col items-center justify-center h-full text-muted-foreground">
            <div className="text-4xl mb-4">🧠</div>
            <h2 className="text-lg font-medium mb-2">Welcome to Exocortex</h2>
            <p className="text-sm text-center max-w-md">
              Your AI-powered toolbox. Try saying:
              <br />
              <span className="text-primary">&quot;Convert this epub to pdf&quot;</span>
            </p>
          </div>
        ) : (
          <div className="space-y-4">
            {messages.filter(m => m.role !== "system").map((message) => (
              <MessageBubble key={message.id} message={message} />
            ))}
            {isLoading && (
              <div className="flex flex-col gap-2 ml-4">
                <div className="flex items-center gap-2 text-sm text-muted-foreground">
                  <div className="animate-pulse">●</div>
                  {logs.length > 0 ? logs[logs.length - 1].content : "Thinking..."}
                </div>
              </div>
            )}
            {logs.length > 0 && (
              <Card className="mx-4 p-0 overflow-hidden border-dashed">
                <details className="group">
                  <summary className="flex items-center justify-between p-2 cursor-pointer hover:bg-muted/50 text-xs text-muted-foreground uppercase tracking-wider font-semibold select-none">
                    <span>Execution Logs ({logs.length})</span>
                    <span className="group-open:rotate-180 transition-transform">▼</span>
                  </summary>
                  <div className="p-3 bg-black/5 text-[10px] font-mono whitespace-pre-wrap overflow-x-auto max-h-[300px] border-t">
                    {logs.map(m => m.content).join("\n")}
                  </div>
                </details>
              </Card>
            )}
          </div>
        )}
      </ScrollArea>

      {/* Input Area */}
      <div className="border-t p-4">
        {attachments.length > 0 && (
          <div className="flex gap-2 mb-2 flex-wrap">
            {attachments.map((file, i) => (
              <div key={i} className="flex items-center gap-1 bg-secondary text-secondary-foreground px-2 py-1 rounded text-xs">
                <span>{file.name}</span>
                <button onClick={() => handleRemoveAttachment(i)} className="hover:text-destructive">
                  <X className="h-3 w-3" />
                </button>
              </div>
            ))}
          </div>
        )}

        <form onSubmit={handleSubmit} className="flex gap-2 items-end">
          <FileUpload onUpload={(files) => setAttachments(prev => [...prev, ...files])} isLoading={isLoading} />

          <Textarea
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={handleKeyDown}
            placeholder="Ask me anything... (Shift+Enter for new line)"
            className="min-h-[60px] resize-none"
            disabled={isLoading}
          />
          <Button type="submit" disabled={isLoading || (!input.trim() && attachments.length === 0)}>
            Send
          </Button>
        </form>
      </div>
    </div>
  );
}
