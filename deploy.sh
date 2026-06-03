#!/usr/bin/env bash
# deploy.sh — Build, push, and restart the Foundry hosted agent.
# Usage:  ./deploy.sh [--build-only]
set -euo pipefail

# ── Config (override via environment or .env) ────────────────────────
if [[ -f .env ]]; then set -a; source .env; set +a; fi

ACR_NAME="${ACR_NAME:?Set ACR_NAME in .env}"
ACR_LOGIN_SERVER="${ACR_NAME}.azurecr.io"
IMAGE_NAME="${IMAGE_NAME:-additional-insights}"
IMAGE_TAG="${IMAGE_TAG:-latest}"
FULL_IMAGE="${ACR_LOGIN_SERVER}/${IMAGE_NAME}:${IMAGE_TAG}"

FOUNDRY_PROJECT="${FOUNDRY_PROJECT:?Set FOUNDRY_PROJECT in .env}"
FOUNDRY_RESOURCE="${FOUNDRY_RESOURCE:?Set FOUNDRY_RESOURCE in .env}"
AGENT_NAME="${AGENT_NAME:-additional-insights}"

# ── Helpers ───────────────────────────────────────────────────────────
info()  { printf '\033[1;34m→ %s\033[0m\n' "$*"; }
ok()    { printf '\033[1;32m✓ %s\033[0m\n' "$*"; }
fail()  { printf '\033[1;31m✗ %s\033[0m\n' "$*" >&2; exit 1; }

# ── Pre-flight ────────────────────────────────────────────────────────
command -v az    >/dev/null || fail "Azure CLI (az) not found"
command -v docker >/dev/null || fail "Docker not found"

info "Logging in to ACR: ${ACR_NAME}"
az acr login --name "${ACR_NAME}" || fail "ACR login failed"

# ── Build ─────────────────────────────────────────────────────────────
info "Building Docker image: ${FULL_IMAGE} (linux/amd64)"
docker build --platform linux/amd64 -t "${FULL_IMAGE}" .
ok "Image built"

if [[ "${1:-}" == "--build-only" ]]; then
    ok "Build-only mode — skipping push and deploy"
    exit 0
fi

# ── Push ──────────────────────────────────────────────────────────────
info "Pushing image to ACR"
docker push "${FULL_IMAGE}"
ok "Image pushed"

# ── Deploy (create new agent version with updated image) ──────────────
info "Creating new agent version: ${AGENT_NAME}"
info "Use the Foundry MCP tool (agent_create) from VS Code, or the Foundry portal"
info "to create a new version pointing to: ${FULL_IMAGE}"
info ""
info "Image pushed. To complete deploy, run agent_create via Foundry MCP or portal."

ok "Build + push complete"
