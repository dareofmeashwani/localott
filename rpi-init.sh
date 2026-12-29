#!/usr/bin/env bash
set -euo pipefail

SERVICE_NAME="localott.service"
SERVICE_PATH="/etc/systemd/system/${SERVICE_NAME}"
REPO_DIR="$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")"
FORCE=false

# Parse flags
for arg in "$@"; do
  case "$arg" in
    --force)
      FORCE=true
      ;;
    *)
      echo "Unknown option: $arg" >&2
      echo "Usage: $0 [--force]" >&2
      exit 1
      ;;
  esac
done

log() {
  echo "[$(date '+%Y-%m-%d %H:%M:%S')] $*"
}

# 1. Check whether localott.service is registered
if systemctl list-unit-files --type=service --no-legend | awk '{print $1}' | grep -qx "${SERVICE_NAME}"; then
  log "${SERVICE_NAME} is already registered. Skipping creation."
else
  log "${SERVICE_NAME} not found. Creating systemd service..."

  # Detect binary name (defaulting to localott)
  BIN_NAME="dist/localott"
  if [[ -f "${REPO_DIR}/Makefile" ]]; then
    # Best-effort check if user wants a custom ExecStart later
    :
  fi

  sudo tee "${SERVICE_PATH}" >/dev/null <<EOF
[Unit]
Description=LocalOTT Service
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
WorkingDirectory=${REPO_DIR}
Environment=PORT=80
ExecStart=${REPO_DIR}/${BIN_NAME}
Restart=always
RestartSec=5
User=${USER}

# Needed if binding directly to privileged port 80 without a reverse proxy
AmbientCapabilities=CAP_NET_BIND_SERVICE
CapabilityBoundingSet=CAP_NET_BIND_SERVICE
NoNewPrivileges=true

[Install]
WantedBy=multi-user.target
EOF

  sudo systemctl daemon-reload
  sudo systemctl enable "${SERVICE_NAME}"
  sudo systemctl start "${SERVICE_NAME}"
  log "${SERVICE_NAME} created, enabled, and started."
fi

# 2. Verify we are in a Git repository
if ! git -C "${REPO_DIR}" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  echo "Error: ${REPO_DIR} is not a git repository." >&2
  exit 1
fi

# 3. Check if repo is at the latest commit on its upstream branch
UPSTREAM="$(git -C "${REPO_DIR}" rev-parse --abbrev-ref --symbolic-full-name '@{u}' 2>/dev/null || true)"
if [[ -z "${UPSTREAM}" ]]; then
  echo "Error: No upstream branch configured for current branch." >&2
  exit 1
fi

log "Fetching latest changes from remote..."
git -C "${REPO_DIR}" fetch --prune

LOCAL_HEAD="$(git -C "${REPO_DIR}" rev-parse HEAD)"
REMOTE_HEAD="$(git -C "${REPO_DIR}" rev-parse "${UPSTREAM}")"
BASE_COMMIT="$(git -C "${REPO_DIR}" merge-base HEAD "${UPSTREAM}")"

REBASED=false

if [[ "${LOCAL_HEAD}" == "${REMOTE_HEAD}" ]]; then
  log "Repository is already at the latest commit (${LOCAL_HEAD})."
else
  if [[ "${LOCAL_HEAD}" == "${BASE_COMMIT}" ]]; then
    log "Repository is behind ${UPSTREAM}. Running git pull --rebase..."
    git -C "${REPO_DIR}" restore packaging/icons/localott.ico packaging/icons/localott.png
    git -C "${REPO_DIR}" pull --rebase
    REBASED=true
  else
    log "Repository has diverged from ${UPSTREAM}. Running git pull --rebase..."
    git -C "${REPO_DIR}" restore packaging/icons/localott.ico packaging/icons/localott.png
    git -C "${REPO_DIR}" pull --rebase
    REBASED=true
  fi
fi

# 4. Rebuild & restart if rebased or --force was passed
if [[ "${REBASED}" == true || "${FORCE}" == true ]]; then
  if [[ "${FORCE}" == true ]]; then
    log "--force flag detected. Rebuilding and restarting ${SERVICE_NAME}..."
  else
    log "Rebase completed. Rebuilding and restarting ${SERVICE_NAME}..."
  fi

  sudo systemctl stop "${SERVICE_NAME}"
  PORT=80 make -C "${REPO_DIR}" binary
  sudo setcap cap_net_bind_service=+ep "${REPO_DIR}/dist/localott"
  sudo systemctl start "${SERVICE_NAME}"
  log "${SERVICE_NAME} restarted successfully."
else
  log "No rebuild or restart required."
fi
