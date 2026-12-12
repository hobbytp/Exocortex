
import { Card } from "@/components/ui/card";
import { Message } from "@/lib/types";
import { cn } from "@/lib/utils";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

interface MessageBubbleProps {
    message: Message;
}

export function MessageBubble({ message }: MessageBubbleProps) {
    const isUser = message.role === "user";

    return (
        <div className={cn("flex w-full", isUser ? "justify-end" : "justify-start")}>
            <Card
                className={cn(
                    "max-w-[85%] p-4",
                    isUser
                        ? "bg-primary text-primary-foreground"
                        : "bg-muted text-foreground"
                )}
            >
                <div className={cn("text-sm break-words", isUser ? "" : "prose dark:prose-invert prose-sm max-w-none")}>
                    {message.attachments && message.attachments.length > 0 && (
                        <div className="mb-2 flex flex-wrap gap-2">
                            {message.attachments.map((file, i) => (
                                <div key={i} className="flex items-center gap-1 bg-black/20 px-2 py-1 rounded text-xs font-mono">
                                    <span>📎 {file.name}</span>
                                </div>
                            ))}
                        </div>
                    )}
                    {isUser ? (
                        <div className="whitespace-pre-wrap">{message.content}</div>
                    ) : (
                        <ReactMarkdown
                            remarkPlugins={[remarkGfm]}
                            components={{
                                code({ className, children, ...props }) {
                                    // The Markdown syntax node is not a DOM attribute.
                                    delete props.node;
                                    const match = /language-(\w+)/.exec(className || '')
                                    return match ? (
                                        <div className="bg-black/50 rounded-md p-2 my-2 overflow-x-auto">
                                            <code className={className} {...props}>
                                                {children}
                                            </code>
                                        </div>
                                    ) : (
                                        <code className="bg-black/20 rounded px-1 py-0.5" {...props}>
                                            {children}
                                        </code>
                                    )
                                }
                            }}
                        >
                            {message.content}
                        </ReactMarkdown>
                    )}
                </div>
            </Card>
        </div>
    );
}
