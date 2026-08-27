"""Resolve repository and workspace identities without depending on an agent host."""

from __future__ import annotations

import hashlib
import os
import re
import subprocess
from pathlib import Path
from urllib.parse import urlparse

from openhands.tools.repository_intelligence.models import RepositoryIdentity


_SCP_REMOTE = re.compile(r"^(?:[^@/]+@)?(?P<host>[^:/]+):(?P<path>.+)$")


def _git(repository: Path, *args: str) -> str | None:
    try:
        result = subprocess.run(
            ["git", "-C", str(repository), *args],
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    value = result.stdout.strip()
    return value if result.returncode == 0 and value else None


def canonicalize_repository_remote(value: str | None) -> str | None:
    """Return a credential-free host/path label for a network Git remote."""

    if not value:
        return None
    remote = value.strip()
    if remote.startswith("/") or re.match(r"^[A-Za-z]:[\\/]", remote):
        return None
    scp_match = _SCP_REMOTE.match(remote) if "://" not in remote else None
    if scp_match:
        host = scp_match.group("host").casefold()
        path = scp_match.group("path")
    else:
        parsed = urlparse(remote)
        if parsed.scheme not in {"git", "http", "https", "ssh"} or not parsed.hostname:
            return None
        host = parsed.hostname.casefold()
        if parsed.port is not None:
            host = f"{host}:{parsed.port}"
        path = parsed.path
    normalized_path = path.strip("/").removesuffix(".git")
    return f"{host}/{normalized_path}" if normalized_path else None


def repository_common_dir(repository: Path) -> str:
    """Return the path shared by all worktrees of a Git repository."""

    workspace = repository.expanduser().resolve()
    git_common_dir = _git(
        workspace,
        "rev-parse",
        "--path-format=absolute",
        "--git-common-dir",
    )
    return str(Path(git_common_dir).resolve()) if git_common_dir else str(workspace)


def repository_id(repository: Path) -> str:
    """Return the stable local ID without resolving optional repository metadata."""

    key = os.path.normcase(repository_common_dir(repository))
    return hashlib.sha256(key.encode()).hexdigest()[:20]


def resolve_repository_identity(repository: Path) -> RepositoryIdentity:
    """Resolve an ID shared by worktrees and an ID unique to this workspace."""

    workspace = repository.expanduser().resolve()
    common_dir = repository_common_dir(workspace)
    workspace_key = os.path.normcase(str(workspace))
    return RepositoryIdentity(
        repository_id=hashlib.sha256(os.path.normcase(common_dir).encode()).hexdigest()[
            :20
        ],
        workspace_id=hashlib.sha256(workspace_key.encode()).hexdigest()[:20],
        common_dir=common_dir,
        canonical_remote=canonicalize_repository_remote(
            _git(workspace, "remote", "get-url", "origin")
        ),
        revision=_git(workspace, "rev-parse", "--verify", "HEAD"),
    )
