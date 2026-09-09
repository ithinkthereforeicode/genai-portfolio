#!/usr/bin/env bash
# start.sh — launch the full GenAI Portfolio locally
# Usage: ./start.sh
# Access on this machine:       http://localhost:3000
# Access from phone/other Mac:  http://<your-mac-ip>:3000

set -e
ROOT="$(cd "$(dirname "$0")" && pwd)"

# ── Colours ────────────────────────────────────────────────────────
GRN='\033[0;32m'; YLW='\033[0;33m'; BLU='\033[0;34m'; RST='\033[0m'

log() { echo -e "${BLU}[start]${RST} $1"; }
ok()  { echo -e "${GRN}[  ok ]${RST} $1"; }
warn(){ echo -e "${YLW}[ warn]${RST} $1"; }

# ── Detect local IP ────────────────────────────────────────────────
LOCAL_IP=$(ipconfig getifaddr en0 2>/dev/null || ipconfig getifaddr en1 2>/dev/null || echo "unknown")

# ── Kill anything running on our ports ────────────────────────────
kill_port() {
  local port=$1
  local pid
  pid=$(lsof -ti tcp:"$port" 2>/dev/null || true)
  if [ -n "$pid" ]; then
    warn "Port $port in use (pid $pid) — killing"
    kill "$pid" 2>/dev/null || true
    sleep 0.5
  fi
}

kill_port 3000   # portal
kill_port 8000   # resume-app FastAPI
kill_port 8501   # resume-app Streamlit
kill_port 8001   # job-agent FastAPI
kill_port 8502   # job-agent Streamlit

# ── Resume App: FastAPI ────────────────────────────────────────────
log "Starting resume-app FastAPI on :8000 …"
cd "$ROOT/projects/resume-app"
source venv/bin/activate
uvicorn src.api:app --host 0.0.0.0 --port 8000 --reload \
  > /tmp/resume-api.log 2>&1 &
RESUME_API_PID=$!
ok "resume-api  pid=$RESUME_API_PID  → http://localhost:8000"

# ── Resume App: Streamlit ──────────────────────────────────────────
log "Starting resume-app Streamlit on :8501 …"
streamlit run src/app.py \
  --server.port 8501 \
  --server.address 0.0.0.0 \
  --server.headless true \
  > /tmp/resume-ui.log 2>&1 &
RESUME_UI_PID=$!
ok "resume-ui   pid=$RESUME_UI_PID  → http://localhost:8501"
deactivate 2>/dev/null || true

# ── Job Agent: FastAPI ────────────────────────────────────────────
log "Starting job-agent FastAPI on :8001 …"
cd "$ROOT/projects/job-agent"
source venv/bin/activate
uvicorn src.api:app --host 0.0.0.0 --port 8001 --reload \
  > /tmp/job-agent-api.log 2>&1 &
JOB_API_PID=$!
ok "job-agent-api  pid=$JOB_API_PID  → http://localhost:8001"

# ── Job Agent: Streamlit ───────────────────────────────────────────
log "Starting job-agent Streamlit on :8502 …"
streamlit run src/app.py \
  --server.port 8502 \
  --server.address 0.0.0.0 \
  --server.headless true \
  > /tmp/job-agent-ui.log 2>&1 &
JOB_UI_PID=$!
ok "job-agent-ui   pid=$JOB_UI_PID  → http://localhost:8502"
deactivate 2>/dev/null || true

# ── Portal ─────────────────────────────────────────────────────────
log "Starting portal on :3000 …"
cd "$ROOT/portal"
if [ ! -d venv ]; then
  log "Creating portal venv …"
  python3 -m venv venv
fi
source venv/bin/activate
pip install -q -r requirements.txt
uvicorn main:app --host 0.0.0.0 --port 3000 --reload \
  > /tmp/portal.log 2>&1 &
PORTAL_PID=$!
ok "portal      pid=$PORTAL_PID  → http://localhost:3000"
deactivate

# ── Wait for portal to be ready ────────────────────────────────────
log "Waiting for portal to be ready …"
for i in $(seq 1 15); do
  if curl -sf http://localhost:3000/healthz > /dev/null 2>&1; then
    break
  fi
  sleep 0.5
done

# ── Summary ────────────────────────────────────────────────────────
echo ""
echo -e "${GRN}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━${RST}"
echo -e "${GRN}  GenAI Portfolio is running${RST}"
echo -e "${GRN}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━${RST}"
echo ""
echo -e "  🌐 Portal        http://localhost:3000"
if [ "$LOCAL_IP" != "unknown" ]; then
echo -e "  📱 On your phone http://${LOCAL_IP}:3000"
fi
echo ""
echo -e "  Apps:"
echo -e "    📋 Resume App    http://localhost:8501  (API :8000)"
echo -e "    🤖 Job Agent     http://localhost:8502  (API :8001)"
echo ""
echo -e "  Logs:"
echo -e "    portal:          tail -f /tmp/portal.log"
echo -e "    resume-api:      tail -f /tmp/resume-api.log"
echo -e "    resume-ui:       tail -f /tmp/resume-ui.log"
echo -e "    job-agent-api:   tail -f /tmp/job-agent-api.log"
echo -e "    job-agent-ui:    tail -f /tmp/job-agent-ui.log"
echo ""
echo "  Press Ctrl-C to stop all services."
echo ""

# ── Wait and clean up ──────────────────────────────────────────────
trap 'echo ""; log "Stopping all services …"; kill $PORTAL_PID $RESUME_API_PID $RESUME_UI_PID $JOB_API_PID $JOB_UI_PID 2>/dev/null; ok "Done."' INT TERM
wait
