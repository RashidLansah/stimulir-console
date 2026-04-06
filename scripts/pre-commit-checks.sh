#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"

run_backend_ruff() {
  cd "$ROOT_DIR"
  if [ -f "venv/bin/activate" ]; then
    # shellcheck disable=SC1091
    source venv/bin/activate
  elif [ -f "backend/venv/bin/activate" ]; then
    # shellcheck disable=SC1091
    source backend/venv/bin/activate
  fi
  if [ "$#" -gt 0 ]; then
    RUFF_NO_CACHE=1 python -m ruff check --no-cache "$@"
  else
    RUFF_NO_CACHE=1 python -m ruff check --no-cache backend/app backend/tests
  fi
}

run_backend_pytest() {
  cd "$ROOT_DIR/backend"
  if [ -f "venv/bin/activate" ]; then
    # shellcheck disable=SC1091
    source venv/bin/activate
  fi
  python -m pytest tests -q
}

run_frontend_lint() {
  cd "$ROOT_DIR/frontend/desktop"
  local nvm_dir="${NVM_DIR:-$HOME/.nvm}"
  if [ -s "$nvm_dir/nvm.sh" ]; then
    # shellcheck disable=SC1090
    source "$nvm_dir/nvm.sh"
    nvm use 22 >/dev/null
  fi
  if [ "$#" -gt 0 ]; then
    local mapped=()
    local file
    for file in "$@"; do
      mapped+=("${file#frontend/desktop/}")
    done
    npx eslint "${mapped[@]}"
  else
    npm run lint
  fi
}

mode="${1:-all}"
shift || true

case "$mode" in
  backend-ruff)
    run_backend_ruff "$@"
    ;;
  backend-pytest)
    run_backend_pytest
    ;;
  frontend-lint)
    run_frontend_lint "$@"
    ;;
  all)
    run_backend_ruff
    run_frontend_lint
    run_backend_pytest
    ;;
  *)
    echo "Unknown mode: $mode" >&2
    exit 2
    ;;
esac
