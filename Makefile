.PHONY: setup setup-backend setup-frontend setup-aria2 start backend frontend install clean binary

# Recipes use bash builtins like `source`; force bash so they work on Linux too
# (where /bin/sh is often dash and has no `source`).
SHELL := /bin/bash

# ── Setup ─────────────────────────────────────────────────────────────────────

setup: setup-backend setup-frontend #setup-aria2
	@echo "\nSetup complete. Run: make start"

setup-backend:
	@echo "=== Backend setup ==="
	cd backend && \
	if [ -x .venv/bin/python ] && .venv/bin/python -c "import sys" >/dev/null 2>&1; then \
		echo "Reusing existing backend virtualenv"; \
	else \
		echo "Recreating backend virtualenv"; \
		rm -rf .venv; \
		python3 -m venv .venv; \
	fi && \
	.venv/bin/python -m pip install -q -r requirements.txt
	@[ -f backend/.env ] || cp backend/.env.example backend/.env && echo "Created backend/.env — set VIDEO_PATHS before running"

setup-frontend:
	@echo "=== Frontend setup ==="
	cd frontend && npm install

setup-aria2:
	@echo "=== aria2c setup (torrent support) ==="
	@if command -v aria2c >/dev/null 2>&1; then \
		echo "aria2c already installed: $$(aria2c --version | head -1)"; \
	elif [ "$$(uname)" = "Darwin" ]; then \
		echo "Installing aria2c via Homebrew..."; \
		brew install aria2; \
	elif [ "$$(uname)" = "Linux" ]; then \
		echo "Installing aria2c via apt..."; \
		sudo apt-get install -y aria2; \
	else \
		echo "WARNING: Could not install aria2c automatically."; \
		echo "  macOS:  brew install aria2"; \
		echo "  Linux:  sudo apt install aria2"; \
		echo "  Windows: https://github.com/aria2/aria2/releases"; \
	fi

# ── Run ───────────────────────────────────────────────────────────────────────

start:
	@echo "Starting backend on :9001 and frontend on :3000 ..."
	@lsof -ti :9001 | xargs kill -9 2>/dev/null || true
	@cd backend && source .venv/bin/activate && python main.py &
	@cd frontend && npm run dev

backend:
	cd backend && source .venv/bin/activate && python main.py

frontend:
	cd frontend && npm run dev

# ── Package ─────────────────────────────────────────────────────────────────────

PY := backend/.venv/bin/python

# Optional port override: make binary PORT=8080  (default: 9001)
PORT ?= 9001

# Build a single self-contained executable (frontend + backend + ffmpeg/aria2c)
# for the host platform. Runs windowed (no terminal). Output: dist/LocalOtt.app
# on macOS, dist/localott elsewhere.
binary:
	@echo "== 1/5 building frontend =="
	cd frontend && npm install && npm run build
	@echo "== 2/5 installing python build deps =="
	$(PY) -m pip install -q -r backend/requirements.txt
	@echo "== 3/5 generating app icons =="
	python3 packaging/make_icons.py
	@echo "== 4/5 fetching native binaries (ffmpeg/ffprobe/aria2c) =="
	$(PY) packaging/fetch_binaries.py
	@echo "== 5/5 running PyInstaller (port=$(PORT)) =="
	@printf 'PORT = $(PORT)\n' > backend/_build_defaults.py
	$(PY) -m PyInstaller --noconfirm --clean --distpath dist packaging/localott.spec
	@rm -f backend/_build_defaults.py
	@if [ -d dist/LocalOtt.app ]; then \
		echo "\nDone -> dist/LocalOtt.app  (default port: $(PORT))"; \
	else \
		echo "\nDone -> dist/localott  (default port: $(PORT))"; \
	fi

# ── Misc ──────────────────────────────────────────────────────────────────────

install: setup

clean:
	rm -rf backend/.venv frontend/node_modules frontend/dist \
	       backend/vendor build dist
