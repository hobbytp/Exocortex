import { Attachment } from "@/lib/types";
import { mkdir, writeFile } from "fs/promises";
import { NextRequest, NextResponse } from "next/server";
import { join } from "path";

// Configuration
const MAX_FILE_SIZE = 50 * 1024 * 1024; // 50MB
const MAX_FILES_COUNT = 10;

export async function POST(request: NextRequest) {
    try {
        const formData = await request.formData();
        const files = formData.getAll("files") as File[];

        if (!files || files.length === 0) {
            return NextResponse.json(
                { error: "No files provided" },
                { status: 400 }
            );
        }

        // Validate file count
        if (files.length > MAX_FILES_COUNT) {
            return NextResponse.json(
                { error: `Too many files. Maximum ${MAX_FILES_COUNT} files allowed.` },
                { status: 400 }
            );
        }

        // Validate file sizes
        for (const file of files) {
            if (file.size > MAX_FILE_SIZE) {
                return NextResponse.json(
                    { error: `File "${file.name}" exceeds maximum size of 50MB` },
                    { status: 413 }
                );
            }
        }

        // Keep uploads in the workspace beside the web UI directory.
        const uploadDir = join(process.cwd(), "..", "workspace", "uploads");

        // Ensure upload dir exists
        try {
            await mkdir(uploadDir, { recursive: true });
        } catch (e) {
            // Ignore if exists
        }

        const savedAttachments: Attachment[] = [];

        for (const file of files) {
            const bytes = await file.arrayBuffer();
            const buffer = Buffer.from(bytes);

            // Sanitize filename
            const safeName = file.name.replace(/[^a-zA-Z0-9.-]/g, "_");
            const uniqueName = `${Date.now()}-${safeName}`;
            const filePath = join(uploadDir, uniqueName);

            await writeFile(filePath, buffer);

            savedAttachments.push({
                name: file.name,
                type: file.type,
                url: uniqueName, // For now, storing filename as URL reference. API would process this.
                size: file.size
            });
        }

        return NextResponse.json({ attachments: savedAttachments });
    } catch (error) {
        console.error("Upload error:", error);
        return NextResponse.json(
            { error: "Internal server error" },
            { status: 500 }
        );
    }
}
