#!/usr/bin/env bash
set -euo pipefail

script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
repo_root="$(cd -- "$script_dir/.." && pwd)"
windows_user="$(cmd.exe /C 'echo %USERNAME%' | tr -d '\r')"

export PATH="$HOME/.local/bin:$PATH"
export UV_PROJECT_ENVIRONMENT="${UV_PROJECT_ENVIRONMENT:-$repo_root/.venv-wsl}"
export OH_PERSISTENCE_DIR="${OH_PERSISTENCE_DIR:-/mnt/c/Users/$windows_user/.openhands}"
export OH_REPOSITORY_INTELLIGENCE_DIR="${OH_REPOSITORY_INTELLIGENCE_DIR:-$OH_PERSISTENCE_DIR/repository-intelligence/project_index}"
export PYTHONUNBUFFERED=1

if [[ -z "${OH_SECRET_KEY:-}" ]]; then
    key_file="$OH_PERSISTENCE_DIR/agent-canvas/secret-key.txt"
    if [[ ! -r "$key_file" ]]; then
        mkdir -p "$(dirname -- "$key_file")"
        umask 077
        python3 -c 'import secrets; print(secrets.token_urlsafe(32))' > "$key_file"
        chmod 600 "$key_file" 2>/dev/null || true
        printf 'Created development secret key: %s\n' "$key_file"
    fi
    export OH_SECRET_KEY="$(tr -d '\r\n' < "$key_file")"
fi

cd "$repo_root"
exec uv run agent-server \
    --host "${OH_AGENT_SERVER_HOST:-127.0.0.1}" \
    --port "${OH_AGENT_SERVER_PORT:-8000}" \
    --reload \
    "$@"
