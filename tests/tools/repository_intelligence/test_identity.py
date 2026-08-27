import subprocess
from pathlib import Path

from openhands.tools.repository_intelligence.adapters import (
    PotpieAdapter,
    SourcebotAdapter,
)
from openhands.tools.repository_intelligence.identity import (
    canonicalize_repository_remote,
    resolve_repository_identity,
)


def _git(repository: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(repository), *args],
        capture_output=True,
        check=True,
        text=True,
    )
    return result.stdout.strip()


def _repository(path: Path) -> Path:
    path.mkdir(parents=True)
    _git(path, "init")
    _git(path, "config", "user.name", "RepoPilot Test")
    _git(path, "config", "user.email", "repopilot@example.com")
    (path / "app.py").write_text("value = 1\n", encoding="utf-8")
    _git(path, "add", "app.py")
    _git(path, "commit", "-m", "initial")
    return path


def test_git_worktrees_share_repository_but_not_workspace_identity(
    tmp_path: Path,
) -> None:
    repository = _repository(tmp_path / "source")
    _git(
        repository,
        "remote",
        "add",
        "origin",
        "git@github.com:acme/inventory.git",
    )
    worktree = tmp_path / "conversation-two"
    _git(repository, "worktree", "add", "-b", "conversation-two", str(worktree))

    first = resolve_repository_identity(repository)
    second = resolve_repository_identity(worktree)

    assert first.repository_id == second.repository_id
    assert first.workspace_id != second.workspace_id
    assert first.canonical_remote == "github.com/acme/inventory"
    assert first.revision == second.revision
    assert SourcebotAdapter._snapshot_key(repository) == SourcebotAdapter._snapshot_key(
        worktree
    )
    potpie = PotpieAdapter(tmp_path / "managed")
    assert potpie._baseline_path(repository) == potpie._baseline_path(worktree)


def test_same_named_unrelated_repositories_do_not_share_provider_keys(
    tmp_path: Path,
) -> None:
    first = _repository(tmp_path / "one" / "inventory")
    second = _repository(tmp_path / "two" / "inventory")

    first_identity = resolve_repository_identity(first)
    second_identity = resolve_repository_identity(second)

    assert first_identity.repository_id != second_identity.repository_id
    assert SourcebotAdapter._snapshot_key(first) != SourcebotAdapter._snapshot_key(
        second
    )
    potpie = PotpieAdapter(tmp_path / "managed")
    assert potpie._baseline_path(first) != potpie._baseline_path(second)


def test_remote_canonicalization_removes_credentials_and_transport() -> None:
    assert (
        canonicalize_repository_remote(
            "https://secret-token@github.com/acme/inventory.git"
        )
        == "github.com/acme/inventory"
    )
    assert (
        canonicalize_repository_remote("ssh://git@github.com/acme/inventory.git")
        == "github.com/acme/inventory"
    )
    assert (
        canonicalize_repository_remote("git@github.com:acme/inventory.git")
        == "github.com/acme/inventory"
    )
    assert canonicalize_repository_remote("/srv/git/inventory.git") is None
    assert canonicalize_repository_remote(r"C:\repos\inventory") is None
