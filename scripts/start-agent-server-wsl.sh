#!/usr/bin/env bash
set -euo pipefail

script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
repo_root="$(cd -- "$script_dir/.." && pwd)"
windows_user="$(cmd.exe /C 'echo %USERNAME%' | tr -d '\r')"

export UV_PROJECT_ENVIRONMENT="${UV_PROJECT_ENVIRONMENT:-$repo_root/.venv-wsl}"
export OH_PERSISTENCE_DIR="${OH_PERSISTENCE_DIR:-/mnt/c/Users/$windows_user/.openhands}"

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
exec uv run agent-server --host 127.0.0.1 --port 8000 --reload "$@"
