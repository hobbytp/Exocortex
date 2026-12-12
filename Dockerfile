# ==============================================================================
# Stage 1: Build Next.js
# ==============================================================================
FROM node:22-slim AS builder

WORKDIR /app

# Copy web-ui and install dependencies
COPY web-ui/package*.json ./web-ui/
WORKDIR /app/web-ui
RUN npm ci

# Copy source and build
COPY web-ui/ .
RUN npm run build

# ==============================================================================
# Stage 2: Runtime (Node.js + Python + Claude CLI + uv)
# ==============================================================================
FROM node:22-slim AS runtime

# Install Python 3 and system utilities
RUN apt-get update && apt-get install -y --no-install-recommends \
    python3 \
    python3-full \
    python3-pip \
    curl \
    ca-certificates \
    git \
    bash \
    && rm -rf /var/lib/apt/lists/*

# Install uv (The extremely fast Python package installer) via pip
RUN pip3 install uv --break-system-packages


# Install Claude Code CLI globally
RUN npm install -g @anthropic-ai/claude-code

# Create non-root user
RUN groupadd -r exocortex && useradd -r -g exocortex -m exocortex

# Set up working directory structure to match local:
# /home/exocortex/app/
#   ├── web-ui/
#   ├── tools/
#   └── workspace/
WORKDIR /home/exocortex/app

# Copy Next.js standalone output (much smaller than full node_modules)
# This requires output: "standalone" in next.config.ts
COPY --from=builder --chown=exocortex:exocortex /app/web-ui/.next/standalone ./
# Static files must be at .next/static relative to server.js location
COPY --from=builder --chown=exocortex:exocortex /app/web-ui/.next/static ./.next/static
# Public files must be at public/ relative to server.js location  
COPY --from=builder --chown=exocortex:exocortex /app/web-ui/public ./public

# Copy tools directory
COPY --chown=exocortex:exocortex tools/ ./tools/

# Copy Claude skills
COPY --chown=exocortex:exocortex .claude/skills/ ./.claude/skills/

# Copy entrypoint script
COPY --chown=exocortex:exocortex entrypoint.sh /home/exocortex/entrypoint.sh
RUN chmod +x /home/exocortex/entrypoint.sh

# Create workspace and .claude directories
RUN mkdir -p /home/exocortex/app/workspace /home/exocortex/.claude \
    && chown -R exocortex:exocortex /home/exocortex

# OPTIMIZATION: Use uv to install all tool dependencies into SYSTEM Python
# This avoids creating 50+ .venv folders, saving massive space and deduplicating libs.
# We find all requirements.txt files and install them.
RUN find ./tools -name "requirements.txt" -exec uv pip install --system -r {} \;

# Switch to non-root user
USER exocortex

# Expose Next.js port
EXPOSE 3000

# Set entrypoint
ENTRYPOINT ["/home/exocortex/entrypoint.sh"]

# Start Next.js standalone server
# The standalone output creates server.js at .next/standalone/server.js (root level)
# After COPY, it's at /home/exocortex/app/server.js
WORKDIR /home/exocortex/app
CMD ["node", "server.js"]
