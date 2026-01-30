#!/bin/bash

# Stimulir Console Startup Script
# Orchestrates all services: backend, frontend, browser-service, growth-browser-service, etc.

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
CYAN='\033[0;36m'
NC='\033[0m' # No Color

# Print colored output
log_info() { echo -e "${BLUE}[INFO]${NC} $1"; }
log_success() { echo -e "${GREEN}[SUCCESS]${NC} $1"; }
log_warn() { echo -e "${YELLOW}[WARN]${NC} $1"; }
log_error() { echo -e "${RED}[ERROR]${NC} $1"; }
log_section() { echo -e "\n${CYAN}=== $1 ===${NC}"; }

# Defaults (override via env)
FRONTEND_HOST="${STIMULIR_FRONTEND_HOST:-127.0.0.1}"
FRONTEND_PORT="${STIMULIR_FRONTEND_PORT:-5174}"
BACKEND_PORT="${STIMULIR_BACKEND_PORT:-8000}"

# Browser service ports
BROWSER_SERVICE_PORT=8888
BROWSER_NOVNC_PORT=6080
GROWTH_BROWSER_SERVICE_PORT=8889
GROWTH_BROWSER_NOVNC_PORT=6081
AGENT_BROWSER_SERVICE_PORT=8890
AGENT_BROWSER_NOVNC_PORT=6082

# Choreo orchestration
CHOREO_PORT=8080

# Utilities
is_port_listening() {
    local port="$1"
    lsof -nP -iTCP:"$port" -sTCP:LISTEN > /dev/null 2>&1
}

is_pid_running() {
    local pid="$1"
    if [ -z "$pid" ]; then
        return 1
    fi
    kill -0 "$pid" > /dev/null 2>&1
}

# Check if Docker is running
check_docker() {
    log_info "Checking Docker status..."
    if ! docker info > /dev/null 2>&1; then
        log_error "Docker is not running!"
        log_info "Please start Docker Desktop and try again."
        exit 1
    fi
    log_success "Docker is running"
}

# Check if .env file exists and load it
check_env() {
    log_info "Checking environment configuration..."
    if [ ! -f "$PROJECT_ROOT/backend/.env" ]; then
        log_error "backend/.env file not found!"
        log_info "Please copy backend/.env.example to backend/.env and configure it."
        exit 1
    fi

    # Load environment variables from .env file
    log_info "Loading environment variables from backend/.env..."
    set -a
    source "$PROJECT_ROOT/backend/.env"
    set +a

    # Check for required env vars
    if [ -z "$NEBIUS_API_KEY" ]; then
        log_warn "NEBIUS_API_KEY is not set in backend/.env"
    fi
    
    if [ -z "$GROWTH_BROWSER_SERVICE_URL" ]; then
        log_warn "GROWTH_BROWSER_SERVICE_URL is not set - Growth Engine radar won't work"
    fi

    if [ "${CHOREO_ENABLED:-false}" = "true" ]; then
        log_info "Choreo orchestration enabled (CHOREO_ENABLED=true)"
    fi

    log_success "Environment file loaded"
}

# Start Choreo orchestration server
start_choreo() {
    log_section "Choreo Orchestration Server"
    log_info "Starting Choreo server..."
    cd "$PROJECT_ROOT"

    export DATABASE_URL

    # Check if Choreo is enabled
    if [ "${CHOREO_ENABLED:-false}" != "true" ]; then
        log_info "Choreo is disabled (CHOREO_ENABLED != true). Skipping."
        return 0
    fi

    docker-compose up -d choreo

    log_info "Waiting for Choreo to be ready..."
    local max_attempts=30
    local attempt=0
    while [ $attempt -lt $max_attempts ]; do
        if curl -s http://localhost:$CHOREO_PORT/health > /dev/null 2>&1; then
            log_success "Choreo is ready (API: http://localhost:$CHOREO_PORT)"
            return 0
        fi
        attempt=$((attempt + 1))
        sleep 2
    done

    log_error "Choreo failed to start within 60 seconds"
    log_info "Check logs with: docker-compose logs choreo"
    return 1
}

# Build and start browser-service (for verification tasks)
start_browser_service() {
    log_section "Browser Service (Verification)"
    log_info "Building browser-service container..."
    cd "$PROJECT_ROOT"

    # Export env vars for docker-compose
    export DATABASE_URL SUPABASE_URL SUPABASE_KEY SUPABASE_SERVICE_KEY NANGO_SECRET_KEY NEBIUS_API_KEY

    # Build the browser-service
    docker-compose build browser-service

    log_info "Starting browser-service container..."
    docker-compose up -d browser-service

    # Wait for service to be ready
    log_info "Waiting for browser-service to be ready..."
    local max_attempts=30
    local attempt=0
    while [ $attempt -lt $max_attempts ]; do
        if curl -s http://localhost:$BROWSER_SERVICE_PORT/health > /dev/null 2>&1; then
            log_success "browser-service is ready (API: http://localhost:$BROWSER_SERVICE_PORT)"
            log_info "noVNC Live View: http://localhost:$BROWSER_NOVNC_PORT/vnc_lite.html?autoconnect=true"
            return 0
        fi
        attempt=$((attempt + 1))
        sleep 2
    done

    log_error "browser-service failed to start within 60 seconds"
    log_info "Check logs with: docker-compose logs browser-service"
    return 1
}

# Build and start growth-browser-service (for Growth Engine)
start_growth_browser_service() {
    log_section "Growth Browser Service (Demand Radar)"
    log_info "Building growth-browser-service container..."
    cd "$PROJECT_ROOT"

    # Export env vars for docker-compose
    export DATABASE_URL SUPABASE_URL SUPABASE_KEY SUPABASE_SERVICE_KEY NANGO_SECRET_KEY NEBIUS_API_KEY

    # Build the growth-browser-service
    docker-compose build growth-browser-service

    log_info "Starting growth-browser-service container..."
    docker-compose up -d growth-browser-service

    # Wait for service to be ready
    log_info "Waiting for growth-browser-service to be ready..."
    local max_attempts=30
    local attempt=0
    while [ $attempt -lt $max_attempts ]; do
        if curl -s http://localhost:$GROWTH_BROWSER_SERVICE_PORT/health > /dev/null 2>&1; then
            log_success "growth-browser-service is ready (API: http://localhost:$GROWTH_BROWSER_SERVICE_PORT)"
            log_info "noVNC Live View: http://localhost:$GROWTH_BROWSER_NOVNC_PORT/vnc_lite.html?autoconnect=true"
            return 0
        fi
        attempt=$((attempt + 1))
        sleep 2
    done

    log_error "growth-browser-service failed to start within 60 seconds"
    log_info "Check logs with: docker-compose logs growth-browser-service"
    return 1
}

# Build and start oasis-simulation-service
start_oasis_simulation_service() {
    log_section "OASIS Simulation Service"
    log_info "Building oasis-simulation-service container..."
    cd "$PROJECT_ROOT"

    export DATABASE_URL NEBIUS_API_KEY

    docker-compose build oasis-simulation-service

    log_info "Starting oasis-simulation-service container..."
    docker-compose up -d oasis-simulation-service

    log_info "Waiting for oasis-simulation-service to be ready..."
    local max_attempts=30
    local attempt=0
    while [ $attempt -lt $max_attempts ]; do
        if curl -s http://localhost:9010/health > /dev/null 2>&1; then
            log_success "oasis-simulation-service is ready (API: http://localhost:9010)"
            return 0
        fi
        attempt=$((attempt + 1))
        sleep 2
    done

    log_error "oasis-simulation-service failed to start within 60 seconds"
    log_info "Check logs with: docker-compose logs oasis-simulation-service"
    return 1
}

# Build and start agent-browser-service (for Auto mode)
start_agent_browser_service() {
    log_section "Agent Browser Service (Auto Mode)"
    log_info "Building agent-browser-service container..."
    cd "$PROJECT_ROOT"

    # Export env vars for docker-compose
    export DATABASE_URL SUPABASE_URL SUPABASE_KEY SUPABASE_SERVICE_KEY NANGO_SECRET_KEY NEBIUS_API_KEY

    # Build the agent-browser-service
    docker-compose build agent-browser-service

    log_info "Starting agent-browser-service container..."
    docker-compose up -d agent-browser-service

    # Wait for service to be ready
    log_info "Waiting for agent-browser-service to be ready..."
    local max_attempts=30
    local attempt=0
    while [ $attempt -lt $max_attempts ]; do
        if curl -s http://localhost:$AGENT_BROWSER_SERVICE_PORT/health > /dev/null 2>&1; then
            log_success "agent-browser-service is ready (API: http://localhost:$AGENT_BROWSER_SERVICE_PORT)"
            log_info "noVNC Live View: http://localhost:$AGENT_BROWSER_NOVNC_PORT/vnc_lite.html?autoconnect=true"
            return 0
        fi
        attempt=$((attempt + 1))
        sleep 2
    done

    log_error "agent-browser-service failed to start within 60 seconds"
    log_info "Check logs with: docker-compose logs agent-browser-service"
    return 1
}

# Start all browser services
start_all_browser_services() {
    start_browser_service
    start_growth_browser_service
    start_agent_browser_service
}

# Start simulation services
start_simulation_services() {
    start_oasis_simulation_service
}

# Kill stale backend processes from previous runs
kill_stale_processes() {
    log_info "Killing stale backend processes..."
    pkill -f "uvicorn app.main:app.*--port $BACKEND_PORT" 2>/dev/null || true
    pkill -f "stimulir-console/backend/venv/bin/python3.*multiprocessing" 2>/dev/null || true
    rm -f /tmp/stimulir_backend.pid
    sleep 1
}

# Start backend server
start_backend() {
    log_section "Backend API"
    log_info "Starting backend server..."
    cd "$PROJECT_ROOT/backend"

    # Aggressively kill stale processes before checking port
    kill_stale_processes

    # If backend is still up after cleanup, skip
    if is_port_listening "$BACKEND_PORT"; then
        log_success "Backend already running on port ${BACKEND_PORT}"
        return 0
    fi

    # Check if virtual environment exists
    if [ -d "venv" ]; then
        source venv/bin/activate
    elif [ -d ".venv" ]; then
        source .venv/bin/activate
    fi

    log_info "Ensuring backend dependencies are installed..."
    pip install -r requirements.txt > /tmp/stimulir_backend_pip.log 2>&1 || log_warn "Dependency install failed. Check /tmp/stimulir_backend_pip.log"

    # Install Choreo SDK from local source if enabled
    if [ "${CHOREO_ENABLED:-false}" = "true" ]; then
        log_info "Installing Choreo SDK from local source..."
        pip install -e "$PROJECT_ROOT/../choreo/sdks/python" >> /tmp/stimulir_backend_pip.log 2>&1 || log_warn "Choreo SDK install failed"
    fi

    # Start backend in background
    if command -v uvicorn &> /dev/null; then
        uvicorn app.main:app --host 0.0.0.0 --port "$BACKEND_PORT" --reload &
        BACKEND_PID=$!
        echo $BACKEND_PID > /tmp/stimulir_backend.pid
        log_success "Backend started (PID: $BACKEND_PID)"
        log_info "API Docs: http://localhost:$BACKEND_PORT/docs"
    else
        log_warn "uvicorn not found. Install with: pip install uvicorn"
        log_info "Starting backend with docker-compose instead..."
        cd "$PROJECT_ROOT"
        docker-compose up -d backend
    fi
}

# Start frontend dev server (Vite)
start_frontend() {
    log_section "Frontend (Vite)"
    log_info "Starting frontend dev server..."
    cd "$PROJECT_ROOT/frontend/desktop"

    # If frontend is already up, don't try to start a second server.
    if is_port_listening "$FRONTEND_PORT"; then
        log_success "Frontend already running on port ${FRONTEND_PORT}"
        return 0
    fi

    # If we have a PID file from a previous run, try to reuse/clean it
    if [ -f /tmp/stimulir_frontend.pid ]; then
        local existing_pid
        existing_pid="$(cat /tmp/stimulir_frontend.pid 2>/dev/null || true)"
        if is_pid_running "$existing_pid"; then
            log_success "Frontend already running (PID: ${existing_pid})"
            return 0
        fi
        rm -f /tmp/stimulir_frontend.pid
    fi

    if ! command -v npm > /dev/null 2>&1; then
        log_warn "npm not found. Install Node.js and npm, then run: cd frontend/desktop && npm install"
        return 1
    fi

    # Start Vite in background on a deterministic port/host
    npm run dev -- --host "$FRONTEND_HOST" --port "$FRONTEND_PORT" > /tmp/stimulir_frontend.log 2>&1 &
    FRONTEND_PID=$!
    echo $FRONTEND_PID > /tmp/stimulir_frontend.pid
    log_success "Frontend started (PID: $FRONTEND_PID)"
    log_info "URL: http://${FRONTEND_HOST}:${FRONTEND_PORT}"
}

# Show status of all services
show_status() {
    echo ""
    echo "=========================================="
    echo -e "${GREEN}Stimulir Console Services Status${NC}"
    echo "=========================================="

    # Load backend env for status checks when not already present
    if [ -z "${NOVNC_URL:-}" ] && [ -f "$PROJECT_ROOT/backend/.env" ]; then
        set -a
        source "$PROJECT_ROOT/backend/.env"
        set +a
    fi

    echo ""
    echo -e "${CYAN}Verification Services:${NC}"
    
    # Browser service status
    if curl -s http://localhost:$BROWSER_SERVICE_PORT/health > /dev/null 2>&1; then
        echo -e "  browser-service API:  ${GREEN}✓ Running${NC} (http://localhost:$BROWSER_SERVICE_PORT)"
    else
        echo -e "  browser-service API:  ${RED}✗ Not running${NC}"
    fi

    # noVNC status
    if curl -s "http://localhost:$BROWSER_NOVNC_PORT" > /dev/null 2>&1; then
        echo -e "  noVNC Live View:      ${GREEN}✓ Running${NC} (http://localhost:$BROWSER_NOVNC_PORT)"
    else
        echo -e "  noVNC Live View:      ${YELLOW}○ Not available${NC}"
    fi

    echo ""
    echo -e "${CYAN}Growth Engine Services:${NC}"
    
    # Growth browser service status
    if curl -s http://localhost:$GROWTH_BROWSER_SERVICE_PORT/health > /dev/null 2>&1; then
        echo -e "  growth-browser API:   ${GREEN}✓ Running${NC} (http://localhost:$GROWTH_BROWSER_SERVICE_PORT)"
    else
        echo -e "  growth-browser API:   ${RED}✗ Not running${NC} (start with: $0 growth)"
    fi
    
    # Growth noVNC status
    if curl -s "http://localhost:$GROWTH_BROWSER_NOVNC_PORT" > /dev/null 2>&1; then
        echo -e "  growth noVNC View:    ${GREEN}✓ Running${NC} (http://localhost:$GROWTH_BROWSER_NOVNC_PORT)"
    else
        echo -e "  growth noVNC View:    ${YELLOW}○ Not available${NC}"
    fi

    echo ""
    echo -e "${CYAN}Agent Services:${NC}"

    # Agent browser service status
    if curl -s http://localhost:$AGENT_BROWSER_SERVICE_PORT/health > /dev/null 2>&1; then
        echo -e "  agent-browser API:    ${GREEN}✓ Running${NC} (http://localhost:$AGENT_BROWSER_SERVICE_PORT)"
    else
        echo -e "  agent-browser API:    ${RED}✗ Not running${NC}"
    fi

    # Agent noVNC status
    if curl -s "http://localhost:$AGENT_BROWSER_NOVNC_PORT" > /dev/null 2>&1; then
        echo -e "  agent noVNC View:     ${GREEN}✓ Running${NC} (http://localhost:$AGENT_BROWSER_NOVNC_PORT)"
    else
        echo -e "  agent noVNC View:     ${YELLOW}○ Not available${NC}"
    fi

    echo ""
    echo -e "${CYAN}Simulation Services:${NC}"

    if curl -s "http://localhost:9010/health" > /dev/null 2>&1; then
        echo -e "  oasis API:            ${GREEN}✓ Running${NC} (http://localhost:9010)"
    else
        echo -e "  oasis API:            ${RED}✗ Not running${NC}"
    fi

    echo ""
    echo -e "${CYAN}Orchestration Services:${NC}"

    # Choreo status
    if curl -s "http://localhost:$CHOREO_PORT/health" > /dev/null 2>&1; then
        echo -e "  Choreo Server:        ${GREEN}✓ Running${NC} (http://localhost:$CHOREO_PORT)"
    else
        if [ "${CHOREO_ENABLED:-false}" = "true" ]; then
            echo -e "  Choreo Server:        ${RED}✗ Not running${NC}"
        else
            echo -e "  Choreo Server:        ${YELLOW}○ Disabled${NC} (set CHOREO_ENABLED=true)"
        fi
    fi

    echo ""
    echo -e "${CYAN}Core Services:${NC}"

    # Backend status
    if curl -s "http://localhost:${BACKEND_PORT}/health" > /dev/null 2>&1; then
        echo -e "  Backend API:          ${GREEN}✓ Running${NC} (http://localhost:${BACKEND_PORT})"
    else
        echo -e "  Backend API:          ${RED}✗ Not running${NC}"
    fi

    # Frontend status
    if curl -s "http://${FRONTEND_HOST}:${FRONTEND_PORT}/" > /dev/null 2>&1; then
        echo -e "  Frontend (Vite):      ${GREEN}✓ Running${NC} (http://${FRONTEND_HOST}:${FRONTEND_PORT})"
    else
        echo -e "  Frontend (Vite):      ${YELLOW}○ Not running${NC}"
    fi

    echo ""
    echo "=========================================="
    echo ""
    echo "Quick Links:"
    echo "  - Frontend App:        http://${FRONTEND_HOST}:${FRONTEND_PORT}"
    echo "  - Backend API Docs:    http://localhost:${BACKEND_PORT}/docs"
    echo "  - Choreo Server:       http://localhost:${CHOREO_PORT}/health"
    echo "  - Verification noVNC:  http://localhost:${BROWSER_NOVNC_PORT}/vnc_lite.html?autoconnect=true"
    echo "  - Growth noVNC:        http://localhost:${GROWTH_BROWSER_NOVNC_PORT}/vnc_lite.html?autoconnect=true"
    echo "  - Agent noVNC:         http://localhost:${AGENT_BROWSER_NOVNC_PORT}/vnc_lite.html?autoconnect=true"
    echo "  - OASIS API:           http://localhost:9010/health"
    echo ""
    echo "Growth Engine (Admin):"
    echo "  - Demand Radar:        http://${FRONTEND_HOST}:${FRONTEND_PORT}/admin/growth?view=radar"
    echo "  - Lead Discovery:      http://${FRONTEND_HOST}:${FRONTEND_PORT}/admin/growth?view=leads"
    echo "  - Pipeline Kanban:     http://${FRONTEND_HOST}:${FRONTEND_PORT}/admin/growth?view=pipeline"
    echo ""
}

# Stop all services
stop_services() {
    log_info "Stopping all services..."
    cd "$PROJECT_ROOT"

    # Stop docker-compose services
    docker-compose down

    # Stop backend if running via uvicorn
    if [ -f /tmp/stimulir_backend.pid ]; then
        kill $(cat /tmp/stimulir_backend.pid) 2>/dev/null || true
        rm /tmp/stimulir_backend.pid
    fi

    # Stop frontend if running via Vite
    if [ -f /tmp/stimulir_frontend.pid ]; then
        kill $(cat /tmp/stimulir_frontend.pid) 2>/dev/null || true
        rm /tmp/stimulir_frontend.pid
    fi

    log_success "All services stopped"
}

# Show logs
show_logs() {
    cd "$PROJECT_ROOT"
    docker-compose logs -f "$@"
}

# Print usage
usage() {
    echo ""
    echo -e "${CYAN}Stimulir Console Startup Script${NC}"
    echo ""
    echo "Usage: $0 [command]"
    echo ""
    echo "Commands:"
    echo "  start         Start all services (default)"
    echo "  stop          Stop all services"
    echo "  restart       Restart all services"
    echo "  status        Show status of all services"
    echo "  logs          Show logs (add service name to filter)"
    echo ""
    echo "Individual Services:"
    echo "  choreo        Start Choreo orchestration server"
    echo "  browser       Start only browser-service (verification)"
    echo "  growth        Start only growth-browser-service (demand radar)"
    echo "  browsers      Start all browser services"
    echo "  agent         Start agent browser service (Auto mode)"
    echo "  oasis         Start oasis simulation service"
    echo "  backend       Start only backend API"
    echo "  frontend      Start only frontend dev server"
    echo ""
    echo "Examples:"
    echo "  $0                              # Start all services"
    echo "  $0 growth                       # Start growth browser service only"
    echo "  $0 browsers                     # Start all browser services"
    echo "  $0 agent                        # Start agent browser service only"
    echo "  $0 oasis                        # Start oasis simulation service only"
    echo "  $0 logs growth-browser-service  # Show growth browser logs"
    echo "  $0 status                       # Check what's running"
    echo ""
    echo "Environment Variables:"
    echo "  STIMULIR_FRONTEND_HOST    Frontend host (default: 127.0.0.1)"
    echo "  STIMULIR_FRONTEND_PORT    Frontend port (default: 5174)"
    echo "  STIMULIR_BACKEND_PORT     Backend port (default: 8000)"
    echo ""
}

# Main
main() {
    case "${1:-start}" in
        start)
            check_docker
            check_env
            start_choreo
            start_all_browser_services
            start_simulation_services
            start_backend
            start_frontend
            sleep 3
            show_status
            ;;
        stop)
            stop_services
            ;;
        restart)
            stop_services
            sleep 2
            check_docker
            check_env
            start_choreo
            start_all_browser_services
            start_simulation_services
            start_backend
            start_frontend
            sleep 3
            show_status
            ;;
        status)
            show_status
            ;;
        logs)
            shift
            show_logs "$@"
            ;;
        browser)
            check_docker
            check_env
            start_browser_service
            show_status
            ;;
        growth)
            check_docker
            check_env
            start_growth_browser_service
            show_status
            ;;
        browsers)
            check_docker
            check_env
            start_all_browser_services
            show_status
            ;;
        agent)
            check_docker
            check_env
            start_agent_browser_service
            show_status
            ;;
        oasis)
            check_docker
            check_env
            start_oasis_simulation_service
            show_status
            ;;
        choreo)
            check_docker
            check_env
            CHOREO_ENABLED=true start_choreo
            show_status
            ;;
        backend)
            check_env
            start_backend
            show_status
            ;;
        frontend)
            start_frontend
            show_status
            ;;
        -h|--help|help)
            usage
            ;;
        *)
            log_error "Unknown command: $1"
            usage
            exit 1
            ;;
    esac
}

main "$@"
