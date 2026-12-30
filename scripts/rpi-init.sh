#!/usr/bin/env bash
set -euo pipefail

SERVICE_NAME="localott.service"
SERVICE_PATH="/etc/systemd/system/${SERVICE_NAME}"
REPO_DIR="$(dirname "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")")"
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

# RPi 3B+ / DietPi optimisations
# RuntimeDirectory creates /run/localott (tmpfs) so transcode segments are
# written to RAM instead of the SD card — eliminates the main I/O bottleneck.
RuntimeDirectory=localott
RuntimeDirectoryMode=0750

# Give the server slightly higher CPU priority than background system tasks.
Nice=-5

# Raise the open-file limit — each active HLS stream holds several segment fds.
LimitNOFILE=65536

# Best-effort I/O scheduling so SD card reads are not starved by other writes.
IOSchedulingClass=best-effort
IOSchedulingPriority=4

[Install]
WantedBy=multi-user.target
EOF

  sudo systemctl daemon-reload
  sudo systemctl enable "${SERVICE_NAME}"
  sudo systemctl start "${SERVICE_NAME}"
  log "${SERVICE_NAME} created, enabled, and started."
fi

# 2. DietPi / RPi 3B+ OS-level tuning (idempotent — safe to re-run)

# CPU performance governor — prevents the ARM core from throttling down during
# sustained transcoding.  Applies immediately and persists via /etc/rc.local.
if command -v cpufreq-set >/dev/null 2>&1; then
  for cpu in /sys/devices/system/cpu/cpu[0-9]*; do
    echo performance | sudo tee "${cpu}/cpufreq/scaling_governor" >/dev/null 2>&1 || true
  done
  log "CPU governor set to performance."
elif [[ -f /sys/devices/system/cpu/cpu0/cpufreq/scaling_governor ]]; then
  for cpu in /sys/devices/system/cpu/cpu[0-9]*/cpufreq/scaling_governor; do
    echo performance | sudo tee "${cpu}" >/dev/null 2>&1 || true
  done
  log "CPU governor set to performance."
fi

# Persist CPU governor across reboots (DietPi rc.local approach)
RC_LOCAL="/etc/rc.local"
if [[ -f "${RC_LOCAL}" ]] && ! grep -q "scaling_governor" "${RC_LOCAL}"; then
  sudo sed -i '/^exit 0/i for cpu in /sys/devices/system/cpu/cpu[0-9]*/cpufreq/scaling_governor; do echo performance > "$cpu" 2>/dev/null || true; done' "${RC_LOCAL}"
  log "CPU governor persistence added to ${RC_LOCAL}."
fi

# Reduce swap usage — the SD card is 10–50× slower than RAM for swap writes.
CURRENT_SWAPPINESS="$(cat /proc/sys/vm/swappiness)"
if [[ "${CURRENT_SWAPPINESS}" -gt 10 ]]; then
  echo "vm.swappiness=10" | sudo tee /etc/sysctl.d/99-localott.conf >/dev/null
  sudo sysctl -q vm.swappiness=10
  log "vm.swappiness set to 10 (was ${CURRENT_SWAPPINESS})."
fi

# Raise the system-wide open-file limit for the service user.
LIMITS_FILE="/etc/security/limits.d/99-localott.conf"
if [[ ! -f "${LIMITS_FILE}" ]]; then
  sudo tee "${LIMITS_FILE}" >/dev/null <<LIMITS
${USER} soft nofile 65536
${USER} hard nofile 65536
LIMITS
  log "Open-file limits raised for ${USER}."
fi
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
    git -C "${REPO_DIR}" restore .
    git -C "${REPO_DIR}" pull --rebase
    REBASED=true
  else
    log "Repository has diverged from ${UPSTREAM}. Running git pull --rebase..."
    git -C "${REPO_DIR}" restore .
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
