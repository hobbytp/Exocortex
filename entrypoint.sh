#!/bin/bash
set -e

# Create .claude directory if it doesn't exist
mkdir -p ~/.claude

# Generate settings.json from environment variables (Runtime Secret Injection)
# Check if ANTHROPIC_AUTH_TOKEN is provided to avoid silent failures.
if [ -z "$ANTHROPIC_AUTH_TOKEN" ]; then
    if [ "${NODE_ENV:-production}" = "production" ]; then
        echo "❌ ERROR: ANTHROPIC_AUTH_TOKEN required in production"
        exit 1
    else
        echo "⚠️  WARNING: ANTHROPIC_AUTH_TOKEN is not set. Claude Code will not work."
    fi
fi

cat > ~/.claude/settings.json <<EOF
{
  "alwaysThinkingEnabled": true,
  "env": {
    "ANTHROPIC_BASE_URL": "${ANTHROPIC_BASE_URL:-https://api.anthropic.com}",
    "ANTHROPIC_AUTH_TOKEN": "${ANTHROPIC_AUTH_TOKEN}",
    "ANTHROPIC_DEFAULT_HAIKU_MODEL": "${ANTHROPIC_DEFAULT_HAIKU_MODEL:-claude-3-haiku-20240307}",
    "ANTHROPIC_DEFAULT_SONNET_MODEL": "${ANTHROPIC_DEFAULT_SONNET_MODEL:-claude-3-5-sonnet-20241022}",
    "ANTHROPIC_DEFAULT_OPUS_MODEL": "${ANTHROPIC_DEFAULT_OPUS_MODEL:-claude-3-opus-20240229}"
  }
}
EOF

echo "✅ Generated ~/.claude/settings.json"

# Execute the main command (Next.js standalone server)
exec "$@"
