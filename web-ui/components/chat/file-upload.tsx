"use client";

import { Button } from "@/components/ui/button";
import { Attachment } from "@/lib/types";
import { Paperclip } from "lucide-react";
import { useCallback, useState } from "react";
import { useDropzone } from "react-dropzone";
import { toast } from "sonner";

interface FileUploadProps {
    onUpload: (files: Attachment[]) => void;
    isLoading: boolean;
}

export function FileUpload({ onUpload, isLoading }: FileUploadProps) {
    const [isUploading, setIsUploading] = useState(false);

    const onDrop = useCallback(async (acceptedFiles: File[]) => {
        if (acceptedFiles.length === 0) return;

        setIsUploading(true);
        const uploadedAttachments: Attachment[] = [];

        try {
            const formData = new FormData();
            acceptedFiles.forEach((file) => {
                formData.append("files", file);
            });

            const response = await fetch("/api/upload", {
                method: "POST",
                body: formData,
            });

            if (!response.ok) {
                throw new Error("Upload failed");
            }

            const data = await response.json();
            uploadedAttachments.push(...data.attachments);

            onUpload(uploadedAttachments);
            toast.success(`Uploaded ${acceptedFiles.length} file(s)`);
        } catch (error) {
            console.error("Upload error:", error);
            toast.error("Failed to upload files");
        } finally {
            setIsUploading(false);
        }
    }, [onUpload]);

    const { getRootProps, getInputProps, isDragActive } = useDropzone({
        onDrop,
        disabled: isLoading || isUploading,
        noClick: true, // We'll bind click to the icon button specifically
        noKeyboard: true
    });

    return (
        <div {...getRootProps()} className="relative">
            <input {...getInputProps()} />
            <Button
                variant="ghost"
                size="icon"
                className="shrink-0 rounded-full"
                type="button"
                disabled={isLoading || isUploading}
                onClick={(e) => {
                    // Manually trigger file selection
                    const input = document.querySelector('input[type="file"]') as HTMLInputElement;
                    if (input) input.click();
                }}
            >
                <Paperclip className="h-5 w-5 text-muted-foreground" />
            </Button>
            {isDragActive && (
                <div className="absolute bottom-full left-0 mb-2 p-2 bg-primary text-primary-foreground rounded shadow-lg text-sm whitespace-nowrap z-50">
                    Drop files to upload
                </div>
            )}
        </div>
    );
}
