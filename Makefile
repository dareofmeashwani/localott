.PHONY: setup setup-backend setup-frontend start backend frontend install clean

# ── Setup ─────────────────────────────────────────────────────────────────────

setup: setup-backend setup-frontend
	@echo "\nSetup complete. Run: make start"

setup-backend:
	@echo "=== Backend setup ==="
	cd backend && python3 -m venv .venv && .venv/bin/pip install -q -r requirements.txt
	@[ -f backend/.env ] || cp backend/.env.example backend/.env && echo "Created backend/.env — set VIDEO_PATHS before running"

setup-frontend:
	@echo "=== Frontend setup ==="
	cd frontend && npm install

# ── Run ───────────────────────────────────────────────────────────────────────

start:
	@echo "Starting backend on :8000 and frontend on :3000 ..."
	@lsof -ti :8000 | xargs kill -9 2>/dev/null || true
	@cd backend && source .venv/bin/activate && python main.py &
	@cd frontend && npm run dev

backend:
	cd backend && source .venv/bin/activate && python main.py

frontend:
	cd frontend && npm run dev

# ── Misc ──────────────────────────────────────────────────────────────────────

install: setup

clean:
	rm -rf backend/.venv frontend/node_modules frontend/dist
