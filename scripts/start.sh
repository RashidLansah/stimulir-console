#!/bin/bash

# Stimulir Console Startup Script
# Orchestrates all services: backend, frontend, browser-service, etc.

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

# Print colored output
log_info() { echo -e "${BLUE}[INFO]${NC} $1"; }
log_success() { echo -e "${GREEN}[SUCCESS]${NC} $1"; }
log_warn() { echo -e "${YELLOW}[WARN]${NC} $1"; }
log_error() { echo -e "${RED}[ERROR]${NC} $1"; }

# Defaults (override via env)
FRONTEND_HOST="${STIMULIR_FRONTEND_HOST:-127.0.0.1}"
FRONTEND_PORT="${STIMULIR_FRONTEND_PORT:-5174}"
BACKEND_PORT="${STIMULIR_BACKEND_PORT:-8000}"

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

    log_success "Environment file loaded"
}

# Build and start browser-service
start_browser_service() {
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
        if curl -s http://localhost:8888/health > /dev/null 2>&1; then
            log_success "browser-service is ready"
            return 0
        fi
        attempt=$((attempt + 1))
        sleep 2
    done

    log_error "browser-service failed to start within 60 seconds"
    log_info "Check logs with: docker-compose logs browser-service"
    return 1
}

# Start backend server
start_backend() {
    log_info "Starting backend server..."
    cd "$PROJECT_ROOT/backend"

    # If backend is already up, don't try to start a second server (avoids Errno 48)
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

    # Start backend in background
    if command -v uvicorn &> /dev/null; then
        uvicorn app.main:app --host 0.0.0.0 --port "$BACKEND_PORT" --reload &
        BACKEND_PID=$!
        echo $BACKEND_PID > /tmp/stimulir_backend.pid
        log_success "Backend started (PID: $BACKEND_PID)"
    else
        log_warn "uvicorn not found. Install with: pip install uvicorn"
        log_info "Starting backend with docker-compose instead..."
        cd "$PROJECT_ROOT"
        docker-compose up -d backend
    fi
}

# Start frontend dev server (Vite)
start_frontend() {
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

    # Browser service status
    if curl -s http://localhost:8888/health > /dev/null 2>&1; then
        echo -e "browser-service API:  ${GREEN}✓ Running${NC} (http://localhost:8888)"
    else
        echo -e "browser-service API:  ${RED}✗ Not running${NC}"
    fi

    # noVNC status
    if [ -n "${NOVNC_URL:-}" ]; then
        if curl -s "$NOVNC_URL" > /dev/null 2>&1; then
            echo -e "noVNC Live View:      ${GREEN}✓ Running${NC} (${NOVNC_URL})"
        else
            echo -e "noVNC Live View:      ${RED}✗ Not reachable${NC} (${NOVNC_URL})"
        fi
    else
        echo -e "noVNC Live View:      ${YELLOW}○ Not configured${NC} (set NOVNC_URL)"
    fi

    # VNC Server status
    if nc -z localhost 5900 2>/dev/null; then
        echo -e "VNC Server:           ${GREEN}✓ Running${NC} (localhost:5900)"
    else
        echo -e "VNC Server:           ${YELLOW}○ Not exposed${NC}"
    fi

    # Backend status
    if curl -s "http://localhost:${BACKEND_PORT}/health" > /dev/null 2>&1; then
        echo -e "Backend API:          ${GREEN}✓ Running${NC} (http://localhost:${BACKEND_PORT})"
    else
        echo -e "Backend API:          ${RED}✗ Not running${NC}"
    fi

    # Frontend status
    if curl -s "http://${FRONTEND_HOST}:${FRONTEND_PORT}/" > /dev/null 2>&1; then
        echo -e "Frontend (Vite):      ${GREEN}✓ Running${NC} (http://${FRONTEND_HOST}:${FRONTEND_PORT})"
    else
        echo -e "Frontend (Vite):      ${YELLOW}○ Not running${NC} (run: cd frontend/desktop && npm run dev)"
    fi

    echo "=========================================="
    echo ""
    echo "Quick Links:"
    if [ -n "${NOVNC_URL:-}" ]; then
        echo "  - noVNC Live View: ${NOVNC_URL}"
    else
        echo "  - noVNC Live View: set NOVNC_URL in backend/.env"
    fi
    echo "  - Backend API:     http://localhost:${BACKEND_PORT}/docs"
    echo "  - Frontend:        http://${FRONTEND_HOST}:${FRONTEND_PORT}"
    echo "  - Browser Service: http://localhost:8888/health"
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
    echo "Usage: $0 [command]"
    echo ""
    echo "Commands:"
    echo "  start       Start all services (default)"
    echo "  stop        Stop all services"
    echo "  restart     Restart all services"
    echo "  status      Show status of all services"
    echo "  logs        Show logs (add service name to filter)"
    echo "  browser     Start only browser-service"
    echo "  backend     Start only backend"
    echo "  frontend    Start only frontend dev server"
    echo ""
    echo "Examples:"
    echo "  $0                    # Start all services"
    echo "  $0 start              # Start all services"
    echo "  $0 browser            # Start only browser-service"
    echo "  $0 logs browser-service   # Show browser-service logs"
    echo "  $0 status             # Show status of all services"
    echo ""
}

# Main
main() {
    case "${1:-start}" in
        start)
            check_docker
            check_env
            start_browser_service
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
            start_browser_service
            start_backend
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
            start_browser_service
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
